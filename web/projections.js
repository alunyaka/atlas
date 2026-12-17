import { playbackStart } from './architecture-details.js'
import { uiText } from './i18n.js'
import { esc, icon } from './model.js'
import { runSummary, statusPill, visible } from './trace.js'
import { testIdentity } from './test-catalog.js'

function append(map, key, value) {
  if (!map.has(key)) map.set(key, [])
  map.get(key).push(value)
}

// Keep every occurrence of a transition: retries and multiple instances
// of a module have separate positions in the ordered route.
export function projectionIndex(model, index) {
  const byScenario = new Map(), byTransition = new Map(), byRule = new Map()
  const bySource = new Map(), byHandler = new Map()
  const scenarioRules = new Map(), edgeRules = new Map()
  for (const rule of model.requirements) {
    byRule.set(rule.id, { rule, scenarios: [], steps: [] })
    for (const id of rule.scenarios) append(scenarioRules, id, rule)
    for (const ref of rule.transitions) append(edgeRules, ref, rule)
  }
  for (const scenario of model.scenarios) {
    const rules = scenarioRules.get(scenario.id) || []
    for (const rule of rules) byRule.get(rule.id).scenarios.push(scenario)
    const tests = visible(model, 'tests') ? scenario.tests : []
    const steps = index.routes.get(scenario.id).map(({ step, path }) => {
      const binding = visible(model, 'code') ? model.data.implements[step.ref] : null
      const item = { scenario, step, path, binding, rules: edgeRules.get(step.ref) || [], tests }
      for (const rule of item.rules) byRule.get(rule.id).steps.push(item)
      append(byTransition, step.ref, item)
      if (binding?.source) append(bySource, binding.source, item)
      if (binding?.handler) append(byHandler, binding.handler, item)
      return item
    })
    byScenario.set(scenario.id, { scenario, rules, steps, tests })
  }
  return { byScenario, byTransition, byRule, bySource, byHandler, flows: index.flows }
}

const label = (name, title) => `<span class="ap-label">${icon(name, 15)}${esc(title)}</span>`
const title = (name, text) => `<h3 class="ap-heading">${icon(name, 16)}${esc(text)}</h3>`
const gap = (kind, text) =>
  `<div class="ap-gap" data-p-gap="${kind}">${icon('circle-dashed', 16)}${esc(text)}</div>`
const choose = (key, id, body, style, pressed) =>
  `<button type="button" class="${style}" data-p-${key}="${esc(id)}"${
    pressed == null ? '' : ` aria-pressed="${pressed}"`
  }>${body}</button>`
const group = (path, glyph) => path?.length
  ? `<span class="ap-group">${icon(glyph, 16)}<span>${path.map(esc).join(icon('chevron-right', 13))}</span></span>`
  : ''
const action = (model, step) => model.data.triggers[step.edge.on].title
const stateName = (step, key) => esc(step.mod.states[step.edge[key]].title)
const ordinal = (step) => `<b class="ap-number">${step.num}</b>`
const pathTitle = (item) => `${esc(item.step.mod.title)} · ${esc(item.step.ref)}`
const view = (name, glyph, text) =>
  choose('view', name, label(glyph, text) + icon('arrow-up-right', 14), 'ap-link')

function trail({ model, state, current, show }) {
  const { step, scenario, binding } = current
  const parts = []
  if (show.scenarios) {
    const heading = label('route', scenario.title)
    parts.push(state.view === 'scenarios' ? `<span class="ap-crumb">${heading}</span>`
      : choose('view', 'scenarios', heading, 'ap-crumb'))
    if (state.view !== 'scenarios')
      parts.push(choose('step', step.id, ordinal(step) + esc(action(model, step)), 'ap-crumb', step === state.step))
  }
  if (show.code && binding?.handler && state.view !== 'code')
    parts.push(choose('view', 'code', label('code-xml', binding.handler), 'ap-crumb ap-code'))
  if (show.tests && state.test && state.view !== 'tests')
    parts.push(choose('view', 'tests', label('flask-conical', state.test.id), 'ap-crumb ap-test'))
  return parts.length ? `<div class="ap-trail">${parts.map((part, i) =>
    `<span class="ap-part">${i ? icon('chevron-right', 14) : ''}${part}</span>`).join('')}</div>` : ''
}

function scenarioLink(scenario) {
  return choose('scenario', scenario.id, label('route', scenario.title) + icon('arrow-right', 15), 'ap-link')
}

function stepButton(ctx, step) {
  const { edge } = step
  // A retry or refusal can leave the state unchanged. Its condition explains
  // why the same action appears twice in the route.
  const reason = edge.when ? esc(edge.when) : stateName(step, 'source')
  const change = edge.source === edge.target ? icon('rotate-ccw', 13) + reason
    : reason + icon('arrow-right', 13) + stateName(step, 'target')
  const multiple = Object.values(ctx.route.scenario.use).filter(id => id === step.mod.id).length > 1
  const cause = [multiple && step.instance, step.viaStep && uiText('Из шага') + ' ' + step.viaStep.num]
    .filter(Boolean).join(' · ')
  const content = `<span><strong>${esc(action(ctx.model, step))}</strong>
    ${cause ? `<span class="ap-cause">${esc(cause)}</span>` : ''}
    <span class="ap-small">${change}</span></span>`
  if (ctx.state.view === 'functions' && step === ctx.current.step)
    return choose('view', 'scenarios', ordinal(step) + content + icon('arrow-up-right', 15), 'ap-card ap-step ap-current')
  return choose('step', step.id, ordinal(step) + content, 'ap-card ap-step', step === ctx.current.step)
}

function functionsMap(ctx) {
  const { links, current, state, route, show } = ctx
  // Distinguish rules declared for a whole scenario from a rule attached
  // directly to one of its transitions. A group name is not a relationship.
  const related = new Set([...current.rules, ...route.rules, ...route.steps.flatMap((item) => item.rules)])
  const rules = [...related]
  const rule = rules.find((r) => r.id === state.rule) || rules[0]
  if (!rule) return gap('requirement', uiText('Для этого сценария нет требования'))
  const cards = rules.map((r) => {
    const active = r === rule
    const body = `${group(r.group, 'layers')}<strong>${esc(r.title)}</strong><code>${esc(r.id)}</code>
      ${active ? `<span class="ap-copy">${esc(r.text)}</span>` : ''}`
    return choose('rule', r.id, body, 'ap-card ap-rule', active)
  })
  const direct = route.steps.filter((item) => item.rules.includes(rule))
  const scenarios = links.byRule.get(rule.id).scenarios
  const relatedCases = scenarios.filter((s) => !direct.length || s !== current.scenario)
  let destination = ''
  if (show.scenarios) {
    if (direct.length)
      destination += title('workflow', uiText('Шаги требования')) +
        branch(direct.map(({ step }) => stepButton(ctx, step)))
    if (relatedCases.length)
      destination += title('route', uiText('Связанные сценарии')) + branch(relatedCases.map((s) =>
        s === current.scenario ? view('scenarios', 'route', s.title) : scenarioLink(s)))
  } else {
    destination = title('workflow', uiText('Переходы')) + branch(rule.transitions.map((ref) =>
      `<div class="ap-card"><code>${esc(ref)}</code></div>`))
  }
  const jump = show.scenarios ? (direct.length ? uiText('К шагам') : uiText('К сценариям')) : uiText('К переходам')
  return columns(title('layers', uiText('Требования')) + cards.join(''), destination, jump)
}

function columns(left, right, jump) {
  const shortcut = right ? choose('jump', 'detail', esc(jump) + icon('arrow-down', 14), 'ap-jump') : ''
  return `<div class="ap-columns"><div>${shortcut}${left}</div>
    <div class="ap-destination" tabindex="-1">${right}</div></div>`
}

function branch(cards) {
  return cards.length ? `<div class="ap-fork">${cards.map((card) => `<div>${card}</div>`).join('')}</div>` : ''
}

function scenariosMap(ctx) {
  const { route, current, show, links, model } = ctx
  const { step, scenario, binding } = current
  const { edge, mod } = step
  const variants = [current, ...links.flows.alternatives(step)]
  const outcomes = variants.map((item) => {
    const other = item.scenario !== scenario
    const condition = item.step.edge.when
    const caption = other ? scenarioLink(item.scenario)
      : `<span class="ap-small">${uiText('Шаг')} ${item.step.num}</span>`
    return `<div class="ap-card ap-result${item === current ? ' ap-current' : ''}">
      ${caption}${condition ? `<span class="ap-copy">${esc(condition)}</span>` : ''}
      <strong>${icon('corner-down-right', 15)}${stateName(item.step, 'target')}</strong></div>`
  })
  const given = `<div class="ap-origin">${label('circle-dot', mod.title)}
    <strong>${stateName(step, 'source')}</strong>
    ${label('arrow-down', action(model, step))}</div>`
  const steps = route.steps.map(({ step }) => stepButton(ctx, step))
  const handoff = step.viaStep
    ? label('git-branch', uiText('Событие шага') + ' ' + step.viaStep.num) : ''
  const target = show.code && binding?.handler
    ? view('code', 'code-xml', binding.handler) : view('architecture', 'network', ctx.index.nodes.size ? uiText('Архитектура') : uiText('Карта модулей'))
  const chain = route.steps.some(row => row.step.viaStep) ? 'ap-causal' : 'ap-chain'
  return columns(title('route', uiText('Маршрут')) + playbackStart(ctx.state) + `<div class="${chain}">${steps.join('')}</div>`,
    title('git-fork', uiText('Условия и результаты')) + handoff + given + branch(outcomes) + target, uiText('К условиям'))
}

function source(model, key, name) {
  const body = label('file-code-2', name)
  return model.source?.sources?.[key]
    ? `<button type="button" class="ap-link ap-source" data-open-source="${esc(key)}">${body}${icon('arrow-up-right', 15)}</button>`
    : `<span class="ap-unavailable">${body}<span class="ap-small">${uiText('Файл недоступен')}</span></span>`
}

function callChain({ current, state }) {
  const { step, path, binding } = current
  if (!path.length) return gap('path', uiText('Путь не задан'))
  function component(node) {
    if (node.kind === 'actor')
      return `<div class="ap-card ap-endpoint">${label('person', node.title)}</div>`
    const glyph = node.kind === 'database' || node.kind === 'table' ? 'database' : 'box'
    const name = node.kind === 'table' && node.owner ? node.owner.title + '.' + node.title : node.title
    return choose('node', node.id, label(glyph, name) + icon('arrow-up-right', 14),
      'ap-card ap-endpoint', node.id === binding?.at)
  }
  let n = 0
  return component(path[0].source) + path.map((link) => {
    const call = link.refs.get(step.ref)
    const number = call ? step.num + '.' + ++n : ''
    const tag = state.playback?.mode === 'model'
      ? ` data-pb-number="${number}" class="${state.playback.number === number ? 'pb-now' : ''}"` : ''
    return `<div class="ap-call">${call
      ? `<b${tag}>${number}</b><code>${esc(call)}</code>`
      : `<span>${esc(link.title)}</span>`}</div>${component(link.target)}`
  }).join('')
}

function codeMap(ctx) {
  const { model, current, links, show } = ctx
  const { step, binding } = current
  const repo = model.source?.layers?.code
  const revision = repo?.sha || model.source?.revision
  const origin = [repo?.repository || model.source?.project, revision?.slice(0, 8)].filter(Boolean)
  const file = binding?.source
  const location = `<div class="ap-card">
    ${group(origin, 'git-branch')}${group(binding?.group, 'boxes')}
    <span class="ap-small">${pathTitle(current)}</span></div>`
  const code = binding?.handler
    ? `<div class="ap-card ap-current">${label('square-code', uiText('Обработчик'))}
      <strong><code>${esc(binding.handler)}</code></strong>
      ${statusPill(model, step.ref, uiText('Реализовано'))}</div>`
    : gap('handler', uiText('Обработчик не привязан'))
  const fileCard = file
    ? `<div class="ap-card">${source(model, 'code:' + step.ref, file)}</div>`
    : gap('source', uiText('Исходник не привязан'))
  const neighbors = show.scenarios && file ? links.bySource.get(file)
    .filter((item) => item.scenario === current.scenario && item.step !== step) : []
  const others = neighbors.length ? title('workflow', uiText('Другие шаги в этом файле')) +
    branch(neighbors.map((item) => stepButton(ctx, item.step))) : ''
  const tests = show.tests && current.tests.length
    ? `<button type="button" class="ap-link" data-tc-scenario-tests data-p-view="tests">
      ${label('flask-conical', uiText('Тесты сценария') + ' · ' + current.tests.length)}${icon('arrow-up-right', 14)}</button>`
    : ''
  return columns(title('code-xml', uiText('Реализация')) +
    `<div class="ap-chain">${location}${fileCard}${code}</div>${tests}${others}`,
    title('waypoints', uiText('Вызовы')) + callChain(ctx), uiText('К вызовам'))
}

function testsMap({ route, model, state }) {
  const active = route.tests.find((test) => test.id === state.test?.id)
  const report = model.source?.report
  const reported = active && report?.revision && report.revision === model.source.revision &&
    report.results.some((r) => r.test === active.id)
  const suite = route.tests.map((test) => {
    const marker = test.marker
    const name = marker ? `${marker.path} · ${marker.start}–${marker.end}` : test.target
    const file = marker ? source(model, 'tests:' + test.id, name) : `<code>${esc(name)}</code>`
    const button = choose('test', test.id, label('flask-conical', test.id), 'ap-test-name', test === active)
    const result = active !== test ? '' : reported ? runSummary(model, test)
      : `<div class="ap-no-run">${label('clock-3', uiText('Нет данных о запуске'))}</div>`
    return `<div class="ap-card ap-suite${active === test ? ' ap-current' : ''}">
      ${group(test.group, 'layers')}${button}${testIdentity(test)}${file}${result}</div>`
  })
  const checks = route.scenario.checks
  const hits = new Set(checks.filter((c) => active ? c.bound.includes(active) : c.bound.length))
  const outcomes = checks.map((c) => {
    const hit = hits.has(c)
    const status = hit ? 'hit' : c.bound.length ? 'other' : 'missing'
    const hint = hit ? active ? uiText('Этот тест') : uiText('Есть тест')
      : c.bound.length ? uiText('Другой тест') : uiText('Без теста')
    const mark = status === 'other'
      ? c.bound.map((test) => choose('test', test.id,
        label('split', hint) + `<span>${esc(test.id)}</span>`, 'tc-other-test')).join('')
      : label(hit ? 'link-2' : 'circle-dashed', hint)
    return `<div class="ap-card ap-check" data-p-check="${esc(c.id)}" data-p-status="${status}">
        <span class="ap-mark">${mark}<code>${esc(c.id)}</code></span>
        <span class="ap-copy">${esc(c.title)}</span></div>`
  })
  const covered = checks.filter((c) => c.bound.length).length
  const scenarioTotal = active && covered > hits.size
    ? `<div data-tc-scenario-total>${uiText('Сценарий')} <b>${covered} ${uiText('из')} ${checks.length}</b></div>`
    : ''
  const summary = `<div class="ap-summary">${active ? uiText('Выбранный тест') : uiText('Проверки с тестами')}
    <strong><span>${uiText('По модели')} · </span>${hits.size} ${uiText('из')} ${checks.length}</strong>
    ${scenarioTotal}</div>`
  return columns(title('flask-conical', uiText('Автотесты')) +
    (suite.join('') || gap('tests', uiText('Нет связанных тестов'))) + (active ? '' : summary),
    (active ? summary : title('list', uiText('Ожидаемые результаты'))) + branch(outcomes), uiText('К проверкам'))
}

export function renderProjection(model, index, links, state) {
  const show = Object.fromEntries(['scenarios', 'code', 'tests'].map((key) =>
    [key, state.allowed.has(key) && state.show[key] && visible(model, key)]))
  const route = links.byScenario.get(state.scenario?.id)
  const current = route?.steps.find(({ step }) => step.id === state.step?.id) || route?.steps[0]
  const ctx = { model, index, links, state, route, current, show }
  const render = { functions: functionsMap, scenarios: scenariosMap, code: codeMap, tests: testsMap }
  let html
  if (state.view !== 'functions' && !show[state.view])
    html = view('architecture', 'network', uiText('Архитектура'))
  else if (!current) html = gap('scenario', uiText('Нет связанных сценариев'))
  else html = trail(ctx) + render[state.view](ctx)
  return `<div class="ap-sheet ap-${esc(state.view)}">${html}</div>`
}
