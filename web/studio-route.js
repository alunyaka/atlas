import { uiText } from './i18n.js'
import { casesLabel, esc, icon, stepsLabel } from './model.js'

// Prefer examples that demonstrate a route, conditions and connected layers.
// Cap each contribution to avoid a single very large suite dominating the set.
function exampleScore(scenario) {
  const links = new Set(scenario.steps.flatMap(step => step.edge.path || []))
  const conditions = scenario.steps.filter(step => step.edge.when)
  const priority = scenario.priority === 'critical' ? 4 : scenario.priority === 'high' ? 3 : 0
  return priority + Math.min(2, scenario.tests.length) * 3 + Math.min(6, links.size) +
    Math.min(16, scenario.steps.length) / 2 + Math.min(2, conditions.length) +
    (scenario.title.length <= 44 ? 3 : 0)
}

// Keep the tree and the map in sync. Prefer a different top-level group for
// each shortcut, then fill any free slots from the remaining scenarios.
export function quickScenarios(model) {
  const ranked = model.scenarios.map(scenario => ({ scenario, score: exampleScore(scenario) }))
  ranked.sort((a, b) => b.score - a.score)
  const groups = new Set()
  const choices = [], others = []
  for (const { scenario } of ranked) {
    const group = scenario.group?.[0]
    if (groups.has(group)) others.push(scenario)
    else {
      choices.push(scenario)
      groups.add(group)
    }
    if (choices.length === 3) break
  }
  return choices.concat(others).slice(0, 3)
}

function available(model, state, key) {
  const source = model.source
  return state.allowed.has(key) && state.show[key] && source?.access?.[key] !== 'none' &&
    (!source?.availability || source.availability[key] === 'available')
}

function canList(state) {
  return state.view === 'architecture' && !state.local && !state.playback && !!state.show.scenarios
}

export function studioListActive(state) {
  return !!state.list && canList(state)
}

const titleFor = (model, step) => model.data.triggers[step.edge.on].title
const stepLabel = (step, count) => uiText('Шаг') + ' ' + step.num + ' ' + uiText('из') + ' ' + count
const ordinal = step => `<i class="sr-num">${step.num}</i>`

function studioHandler(model, ref) {
  const binding = model.data.implements[ref]
  const key = 'code:' + ref
  const path = model.source?.sources?.[key]
  const name = binding?.handler || binding?.source || ref
  if (path)
    return `<button type="button" class="sr-handler" data-open-source="${esc(key)}"
      title="${esc(name)} · ${esc(path)}"><span>${esc(name)}</span>${icon('arrow-up-right', 13)}</button>`
  const text = binding ? name : uiText('Нет привязки к реализации')
  return `<a class="sr-handler${binding ? '' : ' sr-gap'}" href="#/module/${esc(ref.replace('.', '/'))}"
    title="${esc(text)} · ${uiText('Переход в модели')}"><span>${esc(text)}</span>${icon('chevron-right', 13)}</a>`
}

function scenarioChoice(scenario, tests) {
  const count = tests ? ' · ' + uiText('Автотесты') + ' ' + scenario.tests.length : ''
  return `<button type="button" data-sr-scenario="${esc(scenario.id)}" title="${esc(scenario.title)}">
    ${icon('route', 17)}<span><b>${esc(scenario.title)}</b><small>${stepsLabel(scenario.steps.length)}${count}</small></span>
    ${icon('chevron-right', 14)}</button>`
}

function testChoice(scenario, test) {
  const count = test ? scenario.checks.filter(c => c.bound.includes(test)).length : 0
  const text = test ? esc(test.id) : uiText('Автотесты')
  const value = test ? count + '/' + scenario.checks.length : scenario.tests.length
  return `<button type="button" data-sr-tests title="${text} · ${value}">
    ${icon('flask-conical', 15)}<span>${text}</span> · ${value}</button>`
}

function stepButton(model, step, selected, repeated) {
  const title = titleFor(model, step)
  const target = step.mod.states[step.edge.target].title
  const hint = [title, step.edge.when, target].filter(Boolean).join(' · ')
  // Keep an explicit response code visible even when the condition wraps.
  const status = step.edge.when?.match(/\(([1-5]\d{2})\)$/)
  const label = status ? status[1] + ' · ' + title : repeated.has(title) ? target : title
  return `<button type="button" data-sr-step="${esc(step.id)}" aria-pressed="${step === selected}"
    title="${esc(hint)}">${ordinal(step)}<span>${esc(label)}</span></button>`
}

export function renderStudioRoute(model, state) {
  const { scenario, step, test } = state
  const tests = available(model, state, 'tests')
  if (!state.show.scenarios)
    return `<div class="sr-head"><b>${uiText('Сценарий скрыт')}</b>
      <button type="button" data-enable-layer="scenarios">${uiText('Включить слой')}</button></div>`
  if (!scenario) {
    if (!model.scenarios.length) return ''
    return `<div class="sr-head"><b>${uiText('Выберите сценарий')}</b>
      <button type="button" data-sr-catalog>${uiText('Все')} · ${model.scenarios.length}${icon('arrow-right', 14)}</button></div>
      <div class="sr-samples">${quickScenarios(model).map(s => scenarioChoice(s, tests)).join('')}</div>`
  }
  const total = scenario.steps.length
  const current = step
    ? `<button type="button" data-sr-details>${stepLabel(step, total)}${icon('chevron-right', 13)}</button>`
    : `<b>${uiText('Маршрут по модели')}</b>`
  const hint = step ? step.edge.when || step.mod.states[step.edge.target].title : scenario.given
  const code = step && available(model, state, 'code') ? studioHandler(model, step.ref) : ''
  const seen = new Set(), repeated = new Set()
  for (const item of scenario.steps) {
    const title = titleFor(model, item)
    if (seen.has(title)) repeated.add(title)
    seen.add(title)
  }
  const navigation = (side, label, disabled) =>
    `<button type="button" data-sr-${side} aria-label="${label}" title="${label}" ${disabled ? 'disabled' : ''}>
      ${icon(side === 'prev' ? 'chevron-left' : 'chevron-right', 16)}</button>`
  return `<div class="sr-head">${current}
      ${tests ? testChoice(scenario, test) : ''}
      <button type="button" data-sr-whole aria-pressed="${!step}">${icon('route', 15)}${uiText('Весь путь')}</button>
    </div>
    <div class="sr-tape">${navigation('prev', uiText('Предыдущий шаг'), !step || step.num === 1)}
      <div class="sr-reel">${scenario.steps.map(item => stepButton(model, item, step, repeated)).join('')}</div>
      ${navigation('next', uiText('Следующий шаг'), !total || step?.num === total)}</div>
    <div class="sr-hint"><span title="${esc(hint)}">${esc(hint)}</span>${code}</div>`
}

const glyphs = { actor: 'person', system: 'network', service: 'box', database: 'database', table: 'rows-3' }

function component(node) {
  return `<button type="button" class="sr-component" data-node="${esc(node.id)}">
    ${icon(glyphs[node.kind] || 'box', 14)}<span>${esc(node.title)}</span></button>`
}

// Only explicit implementation calls are numbered, in the same order as on
// the map. Architecture-only hops keep their own title even without code.
function callPath(step, path, code) {
  if (!path.length) return `<span class="sr-gap">${uiText('Путь не задан')}</span>`
  let previous, order = 0
  return path.map(link => {
    const call = code && link.refs.get(step.ref)
    const number = call ? step.num + '.' + ++order : ''
    const source = previous === link.source ? '' : component(link.source)
    previous = link.target
    return `<span class="sr-hop">${source}<button type="button" class="sr-connection" data-edge="${esc(link.id)}"
        ${number ? `data-sr-call="${number}"` : ''}><span>${number ? number + ' ' : ''}${esc(call || link.title)}</span>
        ${icon('arrow-right', 12)}</button>${component(link.target)}</span>`
  }).join('')
}

export function renderStudioList(model, index, state) {
  const { scenario, step } = state
  if (!scenario) {
    const tests = available(model, state, 'tests')
    return `<div class="sr-title"><b>${uiText('Выберите сценарий')}</b><span>${casesLabel(model.scenarios.length)}</span></div>
      <div class="sr-catalog">${model.scenarios.map(item => scenarioChoice(item, tests)).join('')}</div>`
  }
  const code = available(model, state, 'code')
  const rows = index.routes.get(scenario.id).map(({step: item, path}) => {
    const name = esc(titleFor(model, item))
    const outcome = esc(item.edge.when || item.mod.states[item.edge.target].title)
    return `<li data-sr-row="${esc(item.id)}"${step === item ? ' aria-current="step"' : ''}>
      <button type="button" data-sr-select="${esc(item.id)}" aria-pressed="${step === item}">
        ${ordinal(item)}<span>${name}<small title="${outcome}">${outcome}</small></span></button>
      <div class="sr-flow">${callPath(item, path, code)}</div>
      ${code ? studioHandler(model, item.ref) : ''}</li>`
  }).join('')
  return `<div class="sr-title"><b>${code ? uiText('Вызовы по шагам') : uiText('Шаги сценария')}</b>
    <span>${uiText('Путь по модели')} · ${stepsLabel(scenario.steps.length)}</span></div>
    <ol class="sr-rows${code ? '' : ' sr-rows-simple'}">${rows}</ol>`
}

export function mountStudioRoute(page, { model, index, state, select, selectScenario, details, tests, toggle }) {
  const route = page.querySelector('.sr-route')
  const list = page.querySelector('.sr-list')
  const switcher = page.querySelector('[data-sr-toggle]')

  function reveal() {
    const current = route.querySelector('[data-sr-step][aria-pressed=true]')
    if (current) {
      const reel = current.parentElement
      reel.scrollLeft = current.offsetLeft - (reel.clientWidth - current.offsetWidth) / 2
    }
    const row = list.querySelector('[aria-current=step]')
    if (row) {
      const top = row.offsetTop - list.scrollTop
      const head = list.firstElementChild.offsetHeight
      if (top < head || top + row.offsetHeight > list.clientHeight)
        list.scrollTop = row.offsetTop - Math.max(head, (list.clientHeight - row.offsetHeight) / 2)
    }
  }

  function render() {
    const active = studioListActive(state)
    const shown = state.view === 'architecture' && !state.local && !state.playback
    const focus = document.activeElement
    const scroll = list.scrollTop
    const selected = focus?.matches('[data-sr-step],[data-sr-select]') && page.contains(focus)
    const previous = focus?.matches('[data-sr-prev],[data-sr-next],[data-sr-whole]') && page.contains(focus)
    switcher.hidden = !canList(state) || !model.scenarios.length
    const label = active ? uiText('Схема') : uiText('Список')
    switcher.setAttribute('aria-pressed', active)
    switcher.setAttribute('aria-label', label)
    switcher.title = label
    switcher.innerHTML = icon(active ? 'network' : 'rows-3', 16) + `<span>${label}</span>`
    route.innerHTML = shown ? renderStudioRoute(model, state) : ''
    route.hidden = !route.childElementCount
    list.hidden = !active
    list.innerHTML = active ? renderStudioList(model, index, state) : ''
    list.scrollTop = scroll
    reveal()
    if (selected) {
      const host = focus.hasAttribute('data-sr-step') ? route : list
      host.querySelector('[aria-pressed=true]')?.focus({ preventScroll: true })
    }
    if (previous) {
      const attr = focus.getAttributeNames().find(name => name.startsWith('data-sr-'))
      const button = route.querySelector('[' + attr + ']:enabled') || route.querySelector('[data-sr-step][aria-pressed=true]')
      button?.focus({ preventScroll: true })
    }
  }

  function move(delta) {
    const next = state.scenario?.steps[(state.step?.num || 0) + delta - 1]
    if (next) select(next.id)
  }

  function click(event) {
    const button = event.target.closest('button')
    if (!button) return
    const d = button.dataset
    if ('srToggle' in d || 'srCatalog' in d) toggle()
    else if ('srScenario' in d) selectScenario(d.srScenario)
    else if ('srStep' in d || 'srSelect' in d) select(d.srStep || d.srSelect)
    else if ('srWhole' in d) select('')
    else if ('srPrev' in d) move(-1)
    else if ('srNext' in d) move(1)
    else if ('srDetails' in d) details()
    else if ('srTests' in d) tests()
  }

  function keydown(event) {
    if (!event.target.matches('[data-sr-step],[data-sr-select]') || event.ctrlKey || event.metaKey || event.altKey) return
    if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
      event.preventDefault()
      move(event.key === 'ArrowRight' ? 1 : -1)
    }
  }

  page.addEventListener('click', click)
  page.addEventListener('keydown', keydown)
  const observer = new ResizeObserver(reveal)
  observer.observe(route)
  observer.observe(list)
  return { render, cleanup() {
    observer.disconnect()
    page.removeEventListener('click', click)
    page.removeEventListener('keydown', keydown)
  } }
}
