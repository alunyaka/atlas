import { mountPlayback } from './playback.js'
import { mountReview, reviewBar } from './review.js'
import { uiText } from './i18n.js'
import { codeFilterButton, mountCodeFilter } from './code-filter.js'
import { annotationButton } from './annotations.js'
import { architectureIndex, projectArchitecture } from './architecture-model.js'
import { mountStudioRoute, studioListActive } from './studio-route.js'
import { esc, icon, count, casesLabel, stepsLabel } from './model.js'
import { visible } from './trace.js'
import { overviewLink } from './summary.js'
import { revealCoverageCheck } from './coverage-table.js'
import { drawConnections } from './architecture-wires.js'
import { layers, details, properties } from './architecture-details.js'
import { extraLayerMenu, positionExtraLayers } from './metadata.js'
import { enableNavigation } from './architecture-navigation.js'

import { projectionIndex } from './projections.js'
import { mountLocalMap } from './local-map.js'
import { canView, pinnedSelection, projectionCameras, projectionCanvas, viewbar } from './projection-shell.js'

const levels = [uiText('Обзор'), uiText('Сервисы'), uiText('Структура'), uiText('Вызовы')]
const symbols = { service: 'box', database: 'database', table: 'rows-3' }
const clamp = (z) => Math.min(3, Math.max(0, z))
const basename = (path) => path.split('/').pop()

function runCaption(model, scenario, test) {
  const { report, revision } = model.source || {}
  if (!report) return uiText('Нет отчёта')
  if (!revision || !report.revision) return uiText('Версия запуска не подтверждена')
  if (report.revision !== revision) return uiText('Запуск для другой версии')
  if (test) {
    const run = report.results.find(r => r.test === test.id)
    if (!run) return uiText('Нет результата')
    const statuses = {
      passed: uiText('Тест пройден'), failed: uiText('Не пройден'),
      skipped: uiText('Пропущен'), incomplete: uiText('Не завершён'),
    }
    const status = statuses[run.status] || uiText('Нет результата')
    // A passing test alone is not evidence for any particular expectation.
    if (!run.checks?.length && !Object.keys(run.outcomes || {}).length) return status
    const confirmed = scenario.checks.filter(({ id }) => Object.hasOwn(run.outcomes || {}, id)
      ? run.outcomes[id] === 'passed' : run.checks?.includes(id))
    return `${status} · <span class="studio-result">${uiText('Подтверждено')} · ${confirmed.length} ${uiText('из')} ${scenario.checks.length}</span>`
  }
  const ids = new Set(scenario.tests.map(t => t.id))
  const results = report.results.filter(r => ids.has(r.test))
  if (!results.length) return uiText('Нет результата')
  const failed = results.filter(r => r.status === 'failed').length
  if (failed) return `<span class="studio-gap">${uiText('Ошибки запуска')} · ${failed}</span>`
  const passed = results.filter(r => r.status === 'passed').length
  return `${uiText('Пройдено тестов')} · ${passed} ${uiText('из')} ${ids.size}`
}

function studioHeading(model, state) {
  const { scenario, show, test } = state
  const project = model.data.product.title
  const parts = []
  const selected = scenario && (show.scenarios || test)
  const requirements = selected
    ? model.requirements.filter((r) => r.scenarios.includes(scenario.id))
    : model.requirements
  const total = count(requirements.length, [uiText('требование'), uiText('требования'), uiText('требований')])
  if (selected) {
    if (show.scenarios) parts.push(stepsLabel(scenario.steps.length), total)
    if (show.tests) {
      const covered = scenario.checks.filter(c => c.bound.length).length
      const n = scenario.checks.length
      if (n) {
        parts.push(`<span class="${covered === n ? 'studio-hit' : 'studio-gap'}">${uiText('С тестами')} · ${covered} ${uiText('из')} ${n}</span>`)
        if (test) parts.push(`<span class="studio-hit">${uiText('Этот тест')} · ${scenario.checks.filter(c => c.bound.includes(test)).length} ${uiText('из')} ${n}</span>`)
      } else parts.push(uiText('Проверок не задано'))
      parts.push(runCaption(model, scenario, test))
    }
  } else {
    parts.push(total, count(model.modules.length, [uiText('модуль'), uiText('модуля'), uiText('модулей')]))
    if (show.scenarios) parts.push(casesLabel(model.scenarios.length))
    if (show.tests) parts.push(count(model.tests.length, [uiText('автотест'), uiText('автотеста'), uiText('автотестов')]))
  }
  const title = esc(selected ? (show.scenarios ? scenario.title : test.id) : project)
  return `<h1 title="${title}">${title}</h1><div class="studio-meta">${parts.join(' · ')}</div>`
}

function mapHeader(model, state) {
  const switches = Object.entries(layers)
    .map(([key, [title, symbol]]) => {
      if (!state.allowed.has(key)) return ''
      return `<label class="am-switch am-${key}"><input type="checkbox" data-overlay="${key}"
      ${state.show[key] ? 'checked' : ''}>${icon(symbol, 15)}${title}</label>${key === 'code' ? codeFilterButton(model) : ''}`
    })
    .join('')
  return `<div class="am-heading"><div class="studio-heading" aria-live="polite"></div>
    <span class="studio-label">${uiText('Карта продукта')}</span>
    <div class="studio-tools">${overviewLink(model)}
    <div role="group" aria-label="${uiText('Слои карты')}" class="am-layers">${switches}${extraLayerMenu(model)}</div>
    <button class="icon-btn" type="button" data-panel aria-expanded="true" aria-controls="inspector"
      aria-label="${uiText('Панель сведений')}" title="${uiText('Панель сведений')}">${icon('panel-left')}</button></div></div>`
}

function scale() {
  return `<div class="am-zoom" role="group" aria-label="${uiText('Масштаб карты')}">
    <button type="button" data-zoom="-1" aria-label="${uiText('Отдалить')}" title="${uiText('Отдалить (−)')}">${icon('minus')}</button>
    <div class="am-stops"><input aria-label="${uiText('Масштаб')}" type="range" min="0" max="3" step="0.01">
    ${levels.map((name, i) => `<button type="button" data-level="${i}">${name}</button>`).join('')}</div>
    <button type="button" data-zoom="1" aria-label="${uiText('Приблизить')}" title="${uiText('Приблизить (+)')}">${icon('plus')}</button>
    <button type="button" data-fit aria-label="${uiText('Вписать карту')}" title="${uiText('Вписать карту (F)')}">${icon('scan')}</button>
    <button type="button" data-sr-toggle></button>
  </div>`
}
function nodeContent(node, { active, route, step, show }) {
  const onPath = route && [...node.refs].some((ref) => route.refs.has(ref))
  if (route && !onPath) return ''
  const files = [...node.files]
  const paths = route ? [...(route.files.get(node.id) || [])] : files
  const more = (route ? paths.length < files.length : files.length > 3)
    ? `<button type="button" class="am-file am-more" data-files="${esc(node.id)}"
        aria-label="${uiText('Технологии и файлы')} · ${esc(node.title)}">${icon('file-code-2', 14)}${uiText('Все файлы')} · ${node.files.size}</button>`
    : ''
  const file = (path, i) =>
    `<span class="am-file${!route && i >= 3 ? ' am-extra' : ''}" data-code-path="${esc(path)}" title="${esc(path)}">${icon('file-code-2', 14)}${esc(basename(path))}</span>`
  function rows(entries, kind) {
    const groups = new Map()
    for (const [ref, name] of entries) {
      if (route && !route.refs.has(ref)) continue
      if (!groups.has(name)) groups.set(name, [])
      groups.get(name).push(ref)
    }
    // A component can have hundreds of handlers. Keep the current scenario
    // in the drawing and leave the full catalogue in its local view.
    const visible = route || groups.size <= 4 ? [...groups]
      : [...groups].filter(([, refs]) => refs.some(ref => active.has(ref))).slice(0, 4)
    return visible
      .map(
        ([name, refs]) =>
          `<span class="am-${kind}${show.scenarios && step && refs.includes(step.ref) ? ' studio-current' : ''} ${refs.some((ref) => active.has(ref)) ? 'used' : ''}" data-refs="${esc(refs.join(' '))}">${esc(name)}</span>`,
      )
      .join('')
  }
  if (!node.actions.size && !node.files.size && !node.methods.size) return ''
  return `<div class="am-items"><div class="am-actions">${rows(node.actions, 'action')}</div>
    <div class="am-files"><div>${paths.map(file).join('')}${more}</div></div>
    <div class="am-methods"><div>${rows(node.methods, 'method')}</div></div></div>`
}

function nodeView(node, state) {
  const { active, show } = state
  const attrs = `type="button" data-node="${esc(node.id)}"`
  const used = [...node.refs].some((ref) => active.has(ref))
  const tested =
    state.allowed.has('tests') && node.scenarios.size
      ? `<span class="am-linked${show.tests && used && state.scenario?.tests.length ? '' : ' inactive'}" title="${uiText('Есть связанный тест')}">${icon('flask-conical', 15)}</span>`
      : ''
  const technology = node.technology ? `<span class="am-tech">${esc(node.technology)}</span>` : ''
  const title = `<span class="am-title">${icon(node.kind === 'system' ? (node.entry ? 'browser' : 'server') : symbols[node.kind])}<strong>${esc(node.title)}</strong></span>`
  const note = annotationButton(node)
  const withNote = (body) => (note ? `<div class="am-noted">${body}${note}</div>` : body)
  if (node.kind === 'actor')
    return withNote(
      `<button ${attrs} class="am-actor${used ? ' traced' : ''}"><i>${icon('person', 26)}</i>${esc(node.title)}</button>`,
    )
  const hasTables = node.kind === 'database'
  const children = state.collapsed ? '' : node.children.map((child) => nodeView(child, state)).join('')
  const traced = used ? ' traced' : ''
  if (node.kind === 'table')
    return withNote(`<button ${attrs} class="am-table${used ? ' used' : ''}${traced}">${title}</button>`)
  const badges = `<span class="am-badges">${technology}${tested}</span>`
  const contents = nodeContent(node, state)
  if (node.kind === 'system') {
    return `<div class="am-system${traced}">
      <button ${attrs} class="am-system-title">${title}${node.children.length ? `<small>${node.children.length}</small>` : ''}</button>${note}
      <div class="am-expand"><div><div class="am-children">${technology}${contents}${children}</div></div></div></div>`
  }
  return `<div class="am-component${traced}">
    <button ${attrs} class="am-component-title">${title}${badges}</button>${note}
    ${contents}
    ${hasTables && children ? `<div class="am-tables"><div><div>${children}</div></div></div>` : ''}
  </div>`
}

function parseState(model, index, links) {
  const p = new URLSearchParams(location.hash.split('?')[1])
  const allowed = new Set(Object.keys(layers).filter((k) => k === 'scenarios' || visible(model, k)))
  const show = Object.fromEntries([...allowed].map((k) => [k, !p.getAll('hide').includes(k)]))
  const chosenTest = allowed.has('tests') && model.tests.find((t) => t.id === p.get('test'))
  const landing = index.nodes.size && model.scenarios.length > 3 &&
    (!p.get('view') || p.get('view') === 'architecture') && !chosenTest && !p.has('scenario') && !p.has('step')
  const scenario = landing ? null :
    model.scenarios.find((s) => s.id === (chosenTest?.scenario || p.get('scenario'))) || model.scenarios[0]
  const step = scenario?.steps.find((s) => s.id === p.get('step'))
  const overview = index.nodes.size ? 'architecture' : 'functions'
  const view = canView(allowed, p.get('view')) && (index.nodes.size || p.get('view') !== 'architecture')
    ? p.get('view') : overview
  const metric = p.get('metric')
  const rule = links.byRule.has(p.get('rule')) ? p.get('rule') : null
  const node = index.nodes.get(p.get('local'))
  const local = node && node.kind !== 'actor'
    ? { id: node.id, depth: depthFor(node, Number(p.get('depth'))), camera: {} } : null
  const check = view === 'tests' && show.tests && p.get('scenario') === scenario?.id
    ? scenario.checks.find(c => c.id === p.get('check')) : null
  const zoom = p.has('zoom') ? clamp(Number(p.get('zoom')) || 0) : landing && index.nodes.size <= 70 ? 1 : 0
  return { allowed, show, hiddenExtra: new Set(), metric, scenario, chosenTest, step, view, rule, local, check, zoom,
    list: p.get('list') === '1', panel: p.has('panel') ? p.get('panel') === '1' : !landing }
}

function depthFor(node, value) {
  return Math.max(node.kind === 'system' ? 1 : 2, clamp(Math.round(value) || 0))
}

function saveState(state) {
  const p = new URLSearchParams({ view: state.view, zoom: state.zoom.toFixed(2) })
  for (const key of state.allowed) if (!state.show[key]) p.append('hide', key)
  if (state.list) p.set('list', '1')
  if (state.panel !== Boolean(state.scenario)) p.set('panel', state.panel ? '1' : '0')
  if (state.chosenTest) p.set('test', state.chosenTest.id)
  else if (state.scenario) p.set('scenario', state.scenario.id)
  if (state.step) p.set('step', state.step.id)
  if (state.check && state.view === 'tests' && state.show.tests && !state.chosenTest && state.scenario.checks.includes(state.check))
    p.set('check', state.check.id)
  else state.check = null
  if (state.playback) {
    p.set('play', '1')
    if (state.playback.number) p.set('call', state.playback.call + 1)
    if (state.playback.mode === 'run') p.set('mode', 'run')
  }
  if (state.metric) p.set('metric', state.metric)
  if (state.rule) p.set('rule', state.rule)
  if (state.local) {
    p.set('local', state.local.id)
    p.set('depth', state.local.depth)
  }
  history.replaceState(null, '', '#/architecture?' + p)
}

export function mountArchitecture(main, model, sidebar, highlightRoute, fitPanels) {
  const index = architectureIndex(model)
  const links = projectionIndex(model, index)
  const state = parseState(model, index, links)
  main.className = 'architecture'
  main.innerHTML = `<section class="am-page">${mapHeader(model, state)}${reviewBar(viewbar(state, index.nodes.size))}
    <div class="am-panel"><div class="am-map"><div class="am-field" aria-label="${uiText('Архитектура продукта')}" role="group">
      <div class="am-board"><div class="am-roots"></div><svg aria-hidden="true"></svg><div class="am-wires"></div></div>
    </div><section class="sr-list" hidden></section>${scale()}<section class="sr-route" hidden></section><div class="am-local" hidden></div>${projectionCanvas()}</div>
    <aside id="inspector" class="am-inspector" aria-label="${uiText('Сведения о выбранном объекте')}">
      <div class="am-pinned"></div>
      <section class="pb-screen" hidden><div class="pb-controls"></div><div class="pb-body"></div></section>
      <div class="am-info" hidden></div><div class="am-details" aria-live="polite"></div></aside></div></section>`
  const page = main.firstElementChild
  positionExtraLayers(page)
  const find = (selector) => page.querySelector(selector)
  const board = find('.am-board'),
    roots = find('.am-roots'),
    range = find('.am-zoom input')
  const info = find('.am-info'),
    inspector = find('.am-inspector'),
    field = find('.am-field')
  panel(state.panel)
  const local = find('.am-local')
  const projections = projectionCameras(page, model, index, links, state)
  const review = mountReview(page, {model, index, state, panel, enableLayer, sizeMap, save:saveState})
  const trail = []
  let disposeLocal, overview = { x: 0, y: 0 }
  let elements,
    level = -1,
    frame,
    target = state.zoom,
    bundles
  const draw = () => drawConnections(board, elements, bundles, state, level)
  // Fit the overview to the space left by the two panels. On detailed maps
  // keep a readable minimum size, so very large models can still be panned.
  function sizeMap() {
    if (field.hidden) return
    roots.style.zoom = ''
    if (matchMedia('(min-width: 761px)').matches) {
      const ratio = Math.min(
        1,
        field.clientWidth / board.offsetWidth,
        field.clientHeight / board.offsetHeight,
      )
      const minScale = (state.test ? 0.65 : 0.82) * Math.min(1, state.zoom)
      // CSS zoom can wrap service names onto another line. Re-measure the
      // actual columns before positioning the wires and the bottom toolbar.
      let scale = Math.max(minScale, ratio)
      for (let attempt = 0; scale < 1 && attempt < 3; attempt++) {
        roots.style.zoom = scale
        const fit = Math.min(field.clientWidth / board.offsetWidth, field.clientHeight / board.offsetHeight)
        if (fit >= 1 || scale <= minScale) break
        scale = Math.max(minScale, scale * fit * 0.985)
      }
    }
    draw()
  }
  function paintNodes() {
    state.collapsed = index.nodes.size > 70 && (field.hidden || !level)
    roots.innerHTML = index.roots.map((node) => nodeView(node, state)).join('')
    if (state.riskBadge)
      for (const button of roots.querySelectorAll('[data-node]'))
        button.insertAdjacentHTML('beforeend', state.riskBadge(button.dataset.node))
    elements = new Map([...roots.querySelectorAll('[data-node]')].map((el) => [el.dataset.node, el]))
  }
  function update() {
    const next = Math.round(state.zoom)
    const changed = next !== level
    level = next
    range.value = state.zoom
    range.setAttribute('aria-valuetext', levels[next])
    find('[data-zoom="-1"]').disabled = target <= 0
    find('[data-zoom="1"]').disabled = target >= 3
    for (const btn of page.querySelectorAll('[data-level]'))
      btn.setAttribute('aria-pressed', Number(btn.dataset.level) === next)
    page.style.setProperty('--position', (state.zoom / 3) * 100 + '%')
    for (const [i, name] of ['services', 'data', 'calls'].entries()) {
      const t = Math.min(1, Math.max(0, state.zoom - i))
      board.style.setProperty('--' + name, t)
      board.style.setProperty('--' + name + '-rows', t + 'fr')
    }
    if (changed) {
      if (!elements || (index.nodes.size > 70 && state.collapsed !== (field.hidden || !level))) paintNodes()
      board.dataset.level = level
      bundles = projectArchitecture(index, level, state.active)
      find('.am-details').innerHTML = details(model, index, state, field.hidden ? 3 : level)
    }
    sizeMap()
  }
  function panel(open) {
    if (index.roots.length >= 4) fitPanels?.(open)
    state.panel = open
    inspector.hidden = !open
    find('[data-panel]').setAttribute('aria-expanded', open)
  }
  let inspected
  function clearInfo() {
    inspected = null
    info.hidden = true
    info.replaceChildren()
    for (const current of roots.querySelectorAll('.selected')) current.classList.remove('selected')
  }
  function render(anchor) {
    cancelAnimationFrame(frame)
    target = state.zoom
    if (!field.hidden) overview = { x: field.scrollLeft, y: field.scrollTop }
    disposeLocal?.()
    disposeLocal = null
    local.replaceChildren()
    const architecture = state.view === 'architecture'
    const tools = find('.am-zoom')
    tools.hidden = !architecture || !!state.local
    field.hidden = tools.hidden || studioListActive(state)
    local.hidden = !architecture || !state.local
    page.dataset.projection = state.view
    for (const tab of page.querySelectorAll('[data-view]'))
      tab.setAttribute('aria-pressed', tab.dataset.view === state.view)
    const { step, scenario, show } = state
    state.test = show.tests ? state.chosenTest : null
    find('.studio-heading').innerHTML = studioHeading(model, state)
    route.render()
    highlightRoute({ scenario: show.scenarios ? scenario?.id : null, test: state.test?.id })
    const steps = state.test || show.scenarios ? (step && !state.test && !state.playback ? [step] : scenario?.steps || []) : []
    state.active = new Set(steps.map((s) => s.ref))
    // Keep the complete selected route in view even without access to tests.
    // Inspector and file filter retain every binding.
    state.route = null
    if ((state.chosenTest || state.playback) && scenario) {
      const refs = new Set(scenario.steps.map((item) => item.ref))
      const files = new Map()
      for (const ref of refs) {
        const binding = model.data.implements[ref]
        if (!binding?.at || !binding.source) continue
        if (!files.has(binding.at)) files.set(binding.at, new Set())
        files.get(binding.at).add(binding.source)
      }
      state.route = { refs, files }
    }
    state.order = new Map()
    for (const item of index.routes.get(scenario?.id) || []) {
      if (!steps.includes(item.step)) continue
      let number = 1
      for (const hop of item.path) {
        if (!hop.refs.get(item.step.ref)) continue
        if (!state.order.has(hop.id)) state.order.set(hop.id, [])
        state.order.get(hop.id).push(item.step.num + '.' + number++)
      }
    }
    for (const key in layers) page.classList.toggle('no-' + key, !show[key])
    page.classList.toggle('am-tracing', !!state.test)
    const focus = page.contains(document.activeElement) && document.activeElement
    const key = focus && ['test', 'step', 'scenario', 'node'].find((k) => Object.hasOwn(focus.dataset, k))
    clearInfo()
    find('.am-pinned').innerHTML = pinnedSelection(model, state)
    elements = null
    level = -1
    update()
    projections.render()
    if (!field.hidden) field.scrollTo(overview.x, overview.y)
    if (!local.hidden) {
      const { id, camera, depth } = state.local
      disposeLocal = mountLocalMap(local, {
        model, index, state, node: index.nodes.get(id), depth, camera, anchor,
        focus: focusLocal, back, exit, inspect: (id) => inspect(index.nodes.get(id)),
        select: (id) => {
          if (playback.selectStep(id)) return
          selectStep(id)
          refresh()
        },
      })
    }
    review.refresh()
    if (key && !(key === 'node' && field.hidden))
      [...page.querySelectorAll('[data-' + key + ']')]
        .find((el) => el.dataset[key] === focus.dataset[key])
        ?.focus({ preventScroll: true })
  }
  function zoom(to, animate = true, anchor) {
    if (studioListActive(state)) {
      state.list = false
      render()
    }
    if (field.hidden) return
    cancelAnimationFrame(frame)
    target = clamp(to)
    const from = state.zoom,
      start = performance.now()
    const duration = animate && !matchMedia('(prefers-reduced-motion: reduce)').matches ? 320 : 0
    const rect = field.getBoundingClientRect()
    const x = anchor ? anchor.clientX - rect.x : rect.width / 2
    const y = anchor ? anchor.clientY - rect.y : rect.height / 2
    const fractionX = (field.scrollLeft + x) / board.offsetWidth
    const fractionY = (field.scrollTop + y) / board.offsetHeight
    function tick(now) {
      const t = duration ? Math.min(1, Math.max(0, (now - start) / duration)) : 1
      state.zoom = from + (target - from) * t * t * (3 - 2 * t)
      update()
      field.scrollTo(fractionX * board.offsetWidth - x, fractionY * board.offsetHeight - y)
      if (t < 1) frame = requestAnimationFrame(tick)
      else saveState(state)
    }
    tick(start)
  }
  function inspect(node, links) {
    if (node && review.select(node)) return
    playback.close()
    if (!node) review.close()
    clearInfo()
    panel(true)
    const endpoints = field.hidden ? [] : node ? [node] : links.flatMap((l) => [l.source, l.target])
    for (const part of endpoints) {
      let current = part
      while (current.owner && (!elements.has(current.id) || getComputedStyle(elements.get(current.id)).visibility === 'hidden'))
        current = current.owner
      elements.get(current.id).classList.add('selected')
    }
    inspected = { node, links }
    paintInfo()
    info.hidden = false
    inspector.scrollTop = 0
  }
  function paintInfo() {
    const { node, links } = inspected
    const drill = node && node.kind !== 'actor' && state.view === 'architecture' && state.local?.id !== node.id
    info.innerHTML = properties(model, state, node, links)
    if (drill) info.firstElementChild.insertAdjacentHTML('afterend',
      `<button type="button" data-drill="${esc(node.id)}">${icon('focus', 15)}${uiText('Раскрыть на карте')}</button>`)
  }
  function focusLocal(id, depth, anchor) {
    const node = index.nodes.get(id)
    if (!node || node.kind === 'actor') return false
    playback.pause()
    if (state.local) trail.push(state.local)
    state.view = 'architecture'
    state.local = { id, depth: depthFor(node, depth), camera: {} }
    render(anchor)
    saveState(state)
    return true
  }
  function back() {
    state.local = trail.pop() || null
    refresh()
  }
  function exit() {
    trail.length = 0
    back()
  }
  function reset() {
    if (!local.hidden) return back()
    if (!info.hidden) return clearInfo()
    state.step = state.chosenTest = null
    render()
    saveState(state)
  }
  const increment = (delta) => zoom(delta > 0 ? Math.floor(target + 0.01) + 1 : Math.ceil(target - 0.01) - 1)
  function fit() {
    clearInfo()
    zoom(0, false)
    field.scrollTo(0, 0)
  }
  function selectScenario(id) {
    const scenario = model.data.scenarios[id]
    if (!scenario || scenario === state.scenario) return
    state.scenario = scenario
    state.rule = state.step = state.chosenTest = null
  }
  function selectTest(id, toggle) {
    if (!state.allowed.has('tests')) return
    const test = model.data.tests[id]
    if (!test) return
    selectScenario(test.scenario)
    state.chosenTest = toggle && state.test === test ? null : test
  }
  function selectStep(id) {
    state.step = state.scenario?.steps.find((s) => s.id === id)
    state.rule = null
  }
  function selectRule(id) {
    const rule = links.byRule.get(id)
    if (!rule) return
    if (!rule.scenarios.includes(state.scenario) && !rule.steps.some((e) => e.scenario === state.scenario)) {
      const scenario = rule.scenarios[0] || rule.steps[0]?.scenario
      if (scenario) selectScenario(scenario.id)
    }
    state.rule = id
  }
  function revealStep() {
    if (!state.step || !state.show.scenarios || inspector.hidden || matchMedia('(max-width:760px)').matches) return
    const selected = find('.am-details [data-step][aria-pressed="true"]')
    if (!selected) return
    // Keep the selected transition in view even after neighbouring cards fold.
    const pinned = find('.am-pinned').offsetHeight
    const { top, bottom } = inspector.getBoundingClientRect()
    const offset = selected.getBoundingClientRect().top - top
    let delta = offset - Math.max(pinned + 20, inspector.clientHeight * 0.38)
    // Keep playback and the expanded step together when both fit below the sticky header.
    const heading = find('.am-details [data-pb-start]')?.closest('.am-section-title')
    if (heading) {
      const min = selected.closest('li').getBoundingClientRect().bottom - bottom
      const max = heading.getBoundingClientRect().top - top - pinned
      if (min <= max) {
        const gap = Math.min(8, (max - min) / 2)
        delta = Math.min(max - gap, Math.max(min + gap, delta))
      }
    }
    inspector.scrollTop += delta
  }
  function refresh(trace = false) {
    const top = inspector.scrollTop
    render()
    inspector.scrollTop = trace ? 0 : top
    revealStep()
    saveState(state)
    if (trace && state.test && !field.hidden && state.zoom !== 3) zoom(3)
  }
  function enableLayer(key) {
    if (!state.allowed.has(key)) return
    const input = find(`[data-overlay="${key}"]`)
    if (!input.checked) input.click()
  }
  function chooseFromTree(event) {
    const entry = event.target.closest('[data-map-entry]')
    if (!entry || event.ctrlKey || event.shiftKey || event.altKey || event.metaKey || event.button) return
    event.preventDefault()
    const { mapEntry, id } = entry.dataset
    const layer = mapEntry === 'test' ? 'tests' : 'scenarios'
    if (!state.allowed.has(layer)) return
    playback.close(false)
    enableLayer(layer)
    if (layer === 'scenarios') {
      selectScenario(id)
      state.chosenTest = null
    }
    else selectTest(id, false)
    panel(true)
    refresh(true)
    inspector.scrollTop = 0
  }
  function locate(initial) {
    if (!initial && index.nodes.size && (state.view !== 'architecture' || state.local)) {
      state.view = 'architecture'
      exit()
    }
    const viewport = field.hidden ? find('.am-projection') : field
    if (viewport.hidden) return
    const focus = field.hidden
      ? find('.am-projection .pb-now') || find('.am-projection [data-p-step][aria-pressed=true]') || find('.ap-current')
      : find('.am-board .pb-now') || find('.am-wire-label.am-current') || find('.pb-endpoint') || find('.pb-anchor')
    // Reveal a clipped target once, on explicit navigation only. The clock
    // never takes the camera away from a reader who panned the map manually.
    if (focus) {
      const box = viewport.getBoundingClientRect()
      const r = focus.getBoundingClientRect()
      if (!initial || r.top < box.top || r.bottom > box.bottom || r.left < box.left || r.right > box.right)
        viewport.scrollBy(r.x + r.width / 2 - box.x - box.width / 2, r.y + r.height / 2 - box.y - box.height / 2)
    }
    if (!initial && matchMedia('(max-width:760px)').matches) viewport.scrollIntoView({block:'center'})
  }
  const playback = mountPlayback(page, {
    model, index, state, panel, render, review, save: saveState, reveal: revealStep,
    redraw(stepChanged) {
      route.render()
      if (!local.hidden && stepChanged) render()
      else if (state.view !== 'architecture') projections.render()
      else draw()
    },
    showMap: locate,
  })
  function showDetails(tests) {
    review.close()
    panel(true)
    const section = tests && find('.am-details .am-tests')
    if (section) section.scrollIntoView({block: 'center', inline: 'nearest'})
    else if (state.step) revealStep()
    else inspector.scrollTop = 0
    if (!section && matchMedia('(max-width:760px)').matches) inspector.scrollIntoView({block: 'start'})
    saveState(state)
  }
  const route = mountStudioRoute(page, {
    model, index, state,
    select(id) {
      if (playback.selectStep(id)) return
      selectStep(id)
      refresh()
    },
    selectScenario(id) {
      state.list = false
      selectScenario(id)
      refresh()
    },
    details: () => showDetails(false),
    tests: () => showDetails(true),
    toggle() {
      state.list = !state.list
      refresh()
    },
  })
  sidebar.addEventListener('click', chooseFromTree)
  page.addEventListener('click', (event) => {
    const button = event.target.closest('button')
    if (!button) return
    const d = button.dataset
    if ('view' in d || 'pView' in d) {
      const view = d.view || d.pView
      if (view === 'architecture' && !index.nodes.size) {
        location.hash = '#/'
        return
      }
      if (!canView(state.allowed, view) || view === state.view) return
      if (view !== 'architecture' && !state.scenario && model.scenarios.length)
        selectScenario(model.scenarios[0].id)
      state.view = view
      refresh()
      if (state.playback) locate(true)
      return
    }
    if ('pJump' in d) return find('.ap-destination')?.scrollIntoView({ block: 'start', inline: 'nearest' })
    if ('via' in d && state.scenario?.steps.some((step) => step.id === d.via)) {
      event.stopPropagation()
      if (playback.selectStep(d.via)) return
      selectStep(d.via)
      return refresh()
    }
    if ('drill' in d || 'pNode' in d) return focusLocal(d.drill || d.pNode)
    if ('enableLayer' in d) return enableLayer(d.enableLayer)
    if ('projectionZoom' in d) return projections.zoom(Number(d.projectionZoom))
    if ('jump' in d) {
      const selected = find(`.am-details [data-${d.jump}][aria-pressed="true"]`)
      selected?.scrollIntoView({ block: 'center', inline: 'nearest' })
      return selected?.focus({ preventScroll: true })
    }
    if ('zoom' in d) return increment(+d.zoom)
    if ('fit' in d) return fit()
    if ('level' in d) return zoom(Number(d.level))
    if ('panel' in d) {
      if (review.close()) return
      panel(inspector.hidden)
      if (!inspector.hidden) revealStep()
      return saveState(state)
    }
    if ('close' in d) return clearInfo()
    if ('files' in d) return inspect(index.nodes.get(d.files))
    if ('node' in d) return inspect(index.nodes.get(d.node))
    if ('bundle' in d) return inspect(null, bundles[Number(d.bundle)].links)
    if ('edge' in d) return inspect(null, [index.links.find((v) => v.id === d.edge)])
    if (['test', 'pTest', 'case', 'pScenario', 'pRule'].some(key => key in d)) playback.close(false)
    if ('step' in d || 'pStep' in d) {
      const id = d.step ?? d.pStep
      if (playback.selectStep(id)) return
      selectStep(id)
    }
    else if ('test' in d || 'pTest' in d) selectTest(d.test || d.pTest, 'test' in d)
    else if ('case' in d || 'pScenario' in d) selectScenario(d.case || d.pScenario)
    else if ('pRule' in d) selectRule(d.pRule)
    else return
    refresh('test' in d || 'pTest' in d)
  })
  page.addEventListener('change', (event) => {
    const el = event.target
    if (el.dataset.extraLayer) {
      if (el.checked) state.hiddenExtra.delete(el.dataset.extraLayer)
      else state.hiddenExtra.add(el.dataset.extraLayer)
      if (inspected) paintInfo()
      find('.am-details').innerHTML = details(model, index, state, field.hidden ? 3 : level)
      return
    }
    if (el.dataset.overlay) {
      state.show[el.dataset.overlay] = el.checked
      if (playback.layersChanged()) return
    } else if (el.hasAttribute('data-scenario')) {
      playback.close(false)
      selectScenario(el.value)
    } else return
    render()
    saveState(state)
  })
  render()
  revealStep()
  playback.start()
  review.start()
  revealCoverageCheck(page, state.check)
  const requestedNode = new URLSearchParams(location.hash.split('?')[1]).get('node')
  const requestedEdge = new URLSearchParams(location.hash.split('?')[1]).get('connection')
  const edge = index.links.find(link => link.id === requestedEdge)
  if (edge) inspect(null, [edge])
  if (index.nodes.has(requestedNode)) {
    inspect(index.nodes.get(requestedNode))
    elements.get(requestedNode)?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  }
  const cleanFilter = mountCodeFilter(main, model, (id) => {
    if (field.hidden || state.collapsed) {
      focusLocal(id)
      inspect(index.nodes.get(id))
      return true
    }
    return false
  })
  if (location.hash.includes('view=') || location.hash.includes('test=') || state.local) saveState(state)
  const cleanup = enableNavigation({
    board, field, range, increment, zoom, fit, reset, state, focusLocal, projectZoom: projections.zoom,
  })
  const observer = new ResizeObserver(sizeMap)
  observer.observe(field)
  return () => {
    fitPanels?.(false)
    sidebar.removeEventListener('click', chooseFromTree)
    cleanup()
    route.cleanup()
    playback.cleanup()
    review.cleanup()
    projections.cleanup()
    disposeLocal?.()
    cleanFilter?.()
    observer.disconnect()
    cancelAnimationFrame(frame)
  }
}
