import { playIcon } from './playback-view.js'
import { uiText } from './i18n.js'
import { esc, icon } from './model.js'
import { annotationButton, withAnnotation } from './annotations.js'
import { markerLink, runSummary, statusPill } from './trace.js'
import { testIdentity } from './test-catalog.js'
import { metadataCard } from './metadata.js'

export const layers = {
  scenarios: [uiText('Сценарии'), 'route'],
  code: [uiText('Код'), 'code-xml'],
  tests: [uiText('Автотесты'), 'flask-conical'],
}
const fileName = (test) =>
  test.marker ? test.marker.path.split('/').pop() + ':' + test.marker.start + '–' + test.marker.end : test.id
const link = (to, text) => `<a href="#/${esc(to)}">${esc(text)}${icon('arrow-up-right', 13)}</a>`
const refLink = (ref, text) => link('module/' + ref.replace('.', '/'), text)
const choice = (action, id, text, pressed) =>
  `<button type="button" data-${action}="${esc(id)}" aria-pressed="${!!pressed}">${text}</button>`
const testButton = (t, test) =>
  withAnnotation(choice('test', t.id, icon('flask-conical', 15) + esc(fileName(t)), test === t), t)
const heading = (kind, title, action = '') =>
  `<div class="am-section-title">${icon(layers[kind][1], 16)}${title}${action}</div>`

function checks(scenario, test) {
  const count = scenario.checks.filter((c) => (test ? c.bound.includes(test) : c.bound.length)).length
  const items = scenario.checks
    .map((check) => {
      const hit = test ? check.bound.includes(test) : check.bound.length
      const text = hit
        ? test
          ? uiText('Этот тест')
          : uiText('Есть тест')
        : check.bound.length
          ? uiText('Другой тест')
          : uiText('Без теста')
      return `<a href="#/scenario/${esc(scenario.id)}/check/${esc(check.id)}">
      <b class="${hit ? 'am-hit' : check.bound.length ? '' : 'am-warning'}">${text}</b>
      ${esc(check.title)}</a>`
    })
    .join('')
  return `<div class="am-checks"><strong>${test ? uiText('Проверки теста') : uiText('Проверки с тестами')} · ${count} ${uiText('из')} ${scenario.checks.length}</strong>${items}</div>`
}

function tests(model, scenario, test, state) {
  const buttons = scenario.tests.map((t) => testButton(t, test)).join('')
  const source = test
    ? testIdentity(test) + metadataCard(test, { state }) + markerLink(test, model.source.references?.[test.id]) + runSummary(model, test)
    : scenario.tests.length === 1
      ? runSummary(model, scenario.tests[0])
      : ''
  return `<section class="am-tests">${heading(
    'tests',
    test ? uiText('Путь по модели') : uiText('Автотесты'),
    test ? link('test/' + test.id, uiText('Карточка теста')) : '',
  )}
    ${buttons || `<span class="am-warning">${uiText('Нет связанных тестов')}</span>`}${source}${checks(scenario, test)}</section>`
}

function calls(model, item, path, level, state) {
  const binding = model.data.implements[item.ref]
  const parts = []
  if (level === 3) {
    let number = 1
    for (const hop of path) {
      const name = hop.refs.get(item.ref)
      const target = hop.target
      if (name)
        parts.push(
          choice(
            'edge',
            hop.id,
            `<b>${item.num}.${number++}</b>` +
              esc(name + (target.kind === 'table' ? ' ' + target.owner.title + '.' + target.title : '')),
            false,
          ),
        )
      if (target.id === binding?.at && binding.handler)
        parts.push(withAnnotation(refLink(item.ref, binding.handler), binding))
    }
    if (binding?.handler && !binding.at)
      parts.push(withAnnotation(refLink(item.ref, binding.handler), binding))
  }
  if (!parts.length) parts.push(withAnnotation(refLink(item.ref, item.ref), binding))
  return `<div class="am-code">${parts.join('')}${state.show.scenarios ? '' : statusPill(model, item.ref, uiText('Реализовано'))}</div>`
}

export function playbackStart({ scenario, step, playback, show }) {
  if (!show.scenarios || playback || !scenario?.steps.length) return ''
  const label = uiText('Проиграть с шага') + ' ' + (step?.num || 1)
  return `<button type="button" class="pb-start" data-pb-start aria-label="${label}">
    ${playIcon()}${uiText('Проиграть')}</button>`
}

export function details(model, index, state, level) {
  const { scenario, step, test, show } = state
  const parts = []
  if (!scenario) return `<p class="empty">${uiText('Выберите узел карты, чтобы увидеть его связи.')}</p>`
  const route = index.routes.get(scenario.id)
  const selected = show.scenarios ? step : null
  if (show.scenarios) {
    const scenarios = model.scenarios
      .map((s) => `<option value="${esc(s.id)}" ${scenario === s ? 'selected' : ''}>${esc(s.title)}</option>`)
      .join('')
    parts.push(`<section class="am-scenarios">${heading('scenarios', uiText('Сценарий') + annotationButton(scenario), link('scenario/' + scenario.id, uiText('Все шаги')))}
      <select aria-label="${uiText('Сценарий')}" data-scenario>${scenarios}</select>
      <p>${esc(scenario.given)}</p>${metadataCard(scenario, { state })}
      ${model.requirements
        .filter((r) => r.scenarios.includes(scenario.id))
        .map((r) => link('requirement/' + r.id, r.title))
        .join('')}</section>`)
  }
  if (show.tests && test) parts.push(tests(model, scenario, test, state))
  if (show.scenarios || test) {
    const steps = route
      .map(({ step: item, path }) => {
        const { edge, mod } = item
        const title = esc(model.data.triggers[edge.on].title)
        let content = ''
        if (show.scenarios) {
          content = choice(
            'step',
            item.id,
            `<b>${item.num}</b><span>${title}</span>${show.code ? statusPill(model, item.ref, uiText('Реализовано')) : ''}`,
            item === selected,
          )
          if (!selected || item === selected) {
            content += `<div class="am-result">${edge.when ? esc(edge.when) + '<br>' : ''}
            ${esc(mod.states[edge.source].title)} ${icon('arrow-right', 12)}
            ${esc(mod.states[edge.target].title)}${selected ? link('scenario/' + scenario.id + '/' + item.id, uiText('К шагу')) : ''}</div>`
            if (selected && test && show.code)
              content += `<code class="tc-transition">${esc(item.ref)}</code>`
          }
        }
        if (!path.length) content += `<span class="am-warning">${uiText('Путь не задан')}</span>`
        if (show.code && level >= 2 && (!selected || item === selected))
          content += calls(model, item, path, level, state)
        if (show.code && item === selected)
          content += metadataCard(model.data.implements[item.ref], { state, id: item.ref })
        if (show.code && item === selected && !model.data.implements[item.ref]?.source)
          content += `<span class="am-warning">${uiText('Исходник не привязан')}</span>`
        if (show.scenarios && (!selected || item === selected)) {
          for (const [other, condition] of index.alternatives(item, scenario)) {
            const missing = show.tests && other.checks.filter((c) => !c.bound.length).length
            content += choice(
              'case',
              other.id,
              icon('git-fork', 13) +
                `<span>${esc(condition || uiText('Другая ветка'))} → ${esc(other.title)}${missing ? ' · ' + missing + ` ${uiText('без теста')}` : ''}</span>`,
              false,
            )
          }
        }
        return content && `<li>${content}</li>`
      })
      .join('')
    if (steps)
      parts.push(
        `<section class="am-scenarios">${heading(
          'scenarios',
          uiText('Маршрут'),
          playbackStart(state) + (show.scenarios ? choice('step', '', uiText('Весь путь'), !selected) : ''),
        )}<ol>${steps}</ol></section>`,
      )
  }
  if (show.tests && !test) parts.push(tests(model, scenario, null, state))
  if (show.scenarios) {
    const related = model.requirements.filter((rule) => rule.scenarios.includes(scenario.id) ||
      rule.transitions.some((ref) => state.active.has(ref)))
    for (const rule of related) {
      if (selected && !rule.transitions.includes(selected.ref)) continue
      parts.push(`<section>${heading('scenarios', uiText('Требование') + annotationButton(rule), link('requirement/' + rule.id, rule.title))}
        <p>${esc(rule.text)}</p>${metadataCard(rule, { state })}</section>`)
    }
    if (selected) {
      const remaining = related.filter((rule) => !rule.transitions.includes(selected.ref))
      if (remaining.length)
        parts.push(`<section>${heading('scenarios', uiText('Другие требования сценария'))}
          ${remaining.map((rule) => link('requirement/' + rule.id, rule.title)).join('')}</section>`)
    }
  }
  return parts.join('') || `<p class="empty">${uiText('Выберите компонент на карте или включите слой.')}</p>`
}

export function properties(model, state, node, links) {
  const refs = node ? node.refs : new Set(links.flatMap((l) => [...l.refs.keys()]))
  const related = node
    ? [...node.scenarios]
    : model.scenarios.filter((s) => s.steps.some((step) => refs.has(step.ref)))
  const title = (node ? [node] : links).map((item) => esc(item.title) + annotationButton(item)).join(' · ')
  const parts = [
    `<div><strong>${title}</strong>
    <button type="button" data-close aria-label="${uiText('Закрыть сведения')}">${icon('x')}</button></div>`,
  ]
  if (node) parts.push(metadataCard(node, { state }))
  else for (const edge of links)
    parts.push(metadataCard(edge, { state, label: links.length > 1 ? edge.title : '' }))
  if (state.show.code) {
    if (node) parts.push(metadataCard(model.data.artifacts?.[node.id],
      { state, id: 'artifact:' + node.id, label: uiText('Технологии и файлы') }))
    if (node?.technology) parts.push(esc(node.technology))
    if (node) {
      const available = new Map(
        Object.entries(model.source?.sources || {})
          .filter(([ref]) => !ref.startsWith('tests:'))
          .map(([ref, path]) => [path, ref]),
      )
      for (const path of node.files) {
        const label = `<code>${esc(path)}</code>`
        parts.push(
          available.has(path)
            ? `<button type="button" data-open-source="${esc(available.get(path))}">${icon('file-code-2', 14)}${label}</button>`
            : label,
        )
      }
    }
    for (const ref of refs) {
      const binding = model.data.implements[ref]
      const name = binding?.handler || ref
      parts.push(
        `<div>${withAnnotation(refLink(ref, name === ref ? ref : ref + ' · ' + name), binding)}${statusPill(model, ref, uiText('Реализовано'))}</div>`,
      )
      if (!node)
        for (const edge of links) {
          const call = edge.refs.get(ref)
          if (call)
            parts.push(`<code>${esc(edge.source.title)} → ${esc(edge.target.title)} · ${esc(call)}</code>`)
        }
    }
  }
  for (const s of related) {
    if (state.show.scenarios) parts.push(choice('case', s.id, esc(s.title), s === state.scenario))
    if (state.show.tests && s !== state.scenario) parts.push(...s.tests.map((t) => testButton(t, state.test)))
  }
  return parts.filter(Boolean).join('')
}
