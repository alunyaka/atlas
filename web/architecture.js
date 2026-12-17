import { uiText } from './i18n.js'
import { codeFilterButton, mountCodeFilter } from './code-filter.js'
import { annotationButton } from './annotations.js'
import { architectureIndex, projectArchitecture } from './architecture-model.js'
import { esc, icon } from './model.js'
import { visible } from './trace.js'
import { overviewLink } from './summary.js'
import { drawConnections } from './architecture-wires.js'
import { layers, details, properties } from './architecture-details.js'
import { enableNavigation } from './architecture-navigation.js'

const levels = [uiText('Обзор'), uiText('Сервисы'), uiText('Таблицы'), uiText('Вызовы')]
const symbols = { service: 'box', database: 'database', table: 'rows-3' }
const clamp = (z) => Math.min(3, Math.max(0, z))
const basename = (path) => path.split('/').pop()

function mapHeader(model, state) {
  const switches = Object.entries(layers)
    .map(([key, [title, symbol]]) => {
      if (!state.allowed.has(key)) return ''
      return `<label class="am-switch am-${key}"><input type="checkbox" data-overlay="${key}"
      ${state.show[key] ? 'checked' : ''}>${icon(symbol, 15)}${title}</label>${key === 'code' ? codeFilterButton(model) : ''}`
    })
    .join('')
  return `<div class="am-heading"><h1>${uiText('Карта продукта')}</h1>${overviewLink(model)}
    <div role="group" aria-label="${uiText('Слои карты')}" class="am-layers">${switches}</div>
    <button class="icon-btn" type="button" data-panel aria-expanded="true" aria-controls="inspector"
      aria-label="${uiText('Панель сведений')}" title="${uiText('Панель сведений')}">${icon('panel-left')}</button></div>`
}

function scale() {
  return `<div class="am-zoom" role="group" aria-label="${uiText('Масштаб карты')}">
    <button type="button" data-zoom="-1" aria-label="${uiText('Отдалить')}" title="${uiText('Отдалить (−)')}">${icon('minus')}</button>
    <div class="am-stops"><input aria-label="${uiText('Масштаб')}" type="range" min="0" max="3" step="0.01">
    ${levels.map((name, i) => `<button type="button" data-level="${i}">${name}</button>`).join('')}</div>
    <button type="button" data-zoom="1" aria-label="${uiText('Приблизить')}" title="${uiText('Приблизить (+)')}">${icon('plus')}</button>
    <button type="button" data-fit aria-label="${uiText('Вписать карту')}" title="${uiText('Вписать карту (F)')}">${icon('scan')}</button>
  </div>`
}
function nodeContent(node, { active, route }) {
  const onPath = route && [...node.refs].some((ref) => route.refs.has(ref))
  if (route && !onPath) return ''
  const paths = route ? [...(route.files.get(node.id) || [])] : [...node.files]
  const remaining = node.files.size - paths.length
  const more = remaining > 0
    ? `<button type="button" class="am-file am-more" data-files="${esc(node.id)}"
        aria-label="${uiText('Технологии и файлы')} · ${esc(node.title)}">${icon('file-code-2', 14)}${uiText('Все файлы')} · ${node.files.size}</button>`
    : ''
  const file = (path) =>
    `<span class="am-file" data-code-path="${esc(path)}" title="${esc(path)}">${icon('file-code-2', 14)}${esc(basename(path))}</span>`
  function rows(entries, kind) {
    const groups = new Map()
    for (const [ref, name] of entries) {
      if (route && !route.refs.has(ref)) continue
      if (!groups.has(name)) groups.set(name, [])
      groups.get(name).push(ref)
    }
    return [...groups]
      .map(
        ([name, refs]) =>
          `<span class="am-${kind} ${refs.some((ref) => active.has(ref)) ? 'used' : ''}" data-refs="${esc(refs.join(' '))}">${esc(name)}</span>`,
      )
      .join('')
  }
  if (!node.actions.size && !node.files.size && !node.methods.size) return ''
  return `<div class="am-items"><div class="am-actions">${rows(node.actions, 'action')}</div>
    <div class="am-files"><div>${paths.map(file).join('')}${more}</div></div>
    <div class="am-methods"><div>${rows(node.methods, 'method')}</div></div></div>`
}

function nodeView(node, state) {
  const { active, test, show } = state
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
      `<button ${attrs} class="am-actor"><i>${icon('person', 26)}</i>${esc(node.title)}</button>`,
    )
  const hasTables = node.kind === 'database'
  const children = node.children.map((child) => nodeView(child, state)).join('')
  const traced = test && used ? ' traced' : ''
  if (node.kind === 'table')
    return withNote(`<button ${attrs} class="am-table${used ? ' used' : ''}${traced}">${title}</button>`)
  const badges = `<span class="am-badges">${technology}${tested}</span>`
  const contents = nodeContent(node, state)
  if (node.kind === 'system') {
    return `<div class="am-system${traced}">
      <button ${attrs} class="am-system-title">${title}</button>${note}
      <div class="am-expand"><div><div class="am-children">${technology}${contents}${children}</div></div></div></div>`
  }
  return `<div class="am-component${traced}">
    <button ${attrs} class="am-component-title">${title}${badges}</button>${note}
    ${contents}
    ${hasTables && children ? `<div class="am-tables"><div><div>${children}</div></div></div>` : ''}
  </div>`
}

function parseState(model) {
  const p = new URLSearchParams(location.hash.split('?')[1])
  const allowed = new Set(Object.keys(layers).filter((k) => k === 'scenarios' || visible(model, k)))
  const show = Object.fromEntries([...allowed].map((k) => [k, !p.getAll('hide').includes(k)]))
  const chosenTest = model.tests.find((t) => t.id === p.get('test'))
  const scenario =
    model.scenarios.find((s) => s.id === (chosenTest?.scenario || p.get('scenario'))) || model.scenarios[0]
  const step = !chosenTest && scenario?.steps.find((s) => s.id === p.get('step'))
  return { allowed, show, scenario, chosenTest, step, zoom: clamp(Number(p.get('zoom')) || 0) }
}

function saveState(state) {
  const p = new URLSearchParams({ zoom: state.zoom.toFixed(2) })
  for (const key of state.allowed) if (!state.show[key]) p.append('hide', key)
  if (state.chosenTest) p.set('test', state.chosenTest.id)
  else if (state.scenario) {
    p.set('scenario', state.scenario.id)
    if (state.step) p.set('step', state.step.id)
  }
  history.replaceState(null, '', '#/architecture?' + p)
}

export function mountArchitecture(main, model, sidebar, highlightRoute) {
  const index = architectureIndex(model)
  const state = parseState(model)
  main.className = 'architecture'
  main.innerHTML = `<section class="am-page">${mapHeader(model, state)}
    <div class="am-panel"><div class="am-map"><div class="am-field" aria-label="${uiText('Архитектура продукта')}" role="group">
      <div class="am-board"><div class="am-roots"></div><svg aria-hidden="true"></svg><div class="am-wires"></div></div>
    </div>${scale()}</div>
    <aside id="inspector" class="am-inspector" aria-label="${uiText('Сведения о выбранном объекте')}">
      <div class="am-info" hidden></div><div class="am-details" aria-live="polite"></div></aside></div></section>`
  const page = main.firstElementChild
  const find = (selector) => page.querySelector(selector)
  const board = find('.am-board'),
    roots = find('.am-roots'),
    range = find('.am-zoom input')
  const info = find('.am-info'),
    inspector = find('.am-inspector'),
    field = find('.am-field')
  let elements,
    level = -1,
    frame,
    target = state.zoom,
    bundles
  const draw = () => drawConnections(board, elements, bundles, state, level)
  // Fit the overview to the space left by the two panels. On detailed maps
  // keep a readable minimum size, so very large models can still be panned.
  function sizeMap() {
    roots.style.zoom = ''
    if (matchMedia('(min-width: 761px)').matches) {
      const ratio = Math.min(
        1,
        field.clientWidth / board.offsetWidth,
        field.clientHeight / board.offsetHeight,
      )
      const minScale = (state.test ? 0.72 : 0.82) * Math.min(1, state.zoom)
      if (ratio < 1) roots.style.zoom = Math.max(minScale, ratio)
    }
    draw()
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
      board.dataset.level = level
      bundles = projectArchitecture(index, level, state.active)
      find('.am-details').innerHTML = details(model, index, state, level)
    }
    sizeMap()
  }
  function panel(open) {
    inspector.hidden = !open
    find('[data-panel]').setAttribute('aria-expanded', open)
  }
  function clearInfo() {
    info.hidden = true
    info.replaceChildren()
    for (const current of roots.querySelectorAll('.selected')) current.classList.remove('selected')
  }
  function render() {
    const { step, scenario, show } = state
    state.test = show.tests ? state.chosenTest : null
    highlightRoute({ scenario: show.scenarios ? scenario?.id : null, test: state.test?.id })
    const steps = state.test || show.scenarios ? (step && !state.test ? [step] : scenario?.steps || []) : []
    state.active = new Set(steps.map((s) => s.ref))
    // Keep geometry independent of the visible layers. Only the card summary
    // narrows to the chosen test. The inspector and file filter retain every binding.
    state.route = null
    if (state.chosenTest && scenario) {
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
    roots.innerHTML = index.roots.map((node) => nodeView(node, state)).join('')
    elements = new Map([...roots.querySelectorAll('[data-node]')].map((el) => [el.dataset.node, el]))
    level = -1
    update()
    if (key)
      [...page.querySelectorAll('[data-' + key + ']')]
        .find((el) => el.dataset[key] === focus.dataset[key])
        ?.focus({ preventScroll: true })
  }
  function zoom(to, animate = true, anchor) {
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
    clearInfo()
    panel(true)
    const endpoints = node ? [node] : links.flatMap((l) => [l.source, l.target])
    for (const part of endpoints) {
      let current = part
      while (current.owner && getComputedStyle(elements.get(current.id)).visibility === 'hidden')
        current = current.owner
      elements.get(current.id).classList.add('selected')
    }
    info.innerHTML = properties(model, state, node, links)
    info.hidden = false
    inspector.scrollTop = 0
  }
  function reset() {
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
    state.scenario = model.data.scenarios[id]
    state.step = state.chosenTest = null
  }
  function chooseFromTree(event) {
    const entry = event.target.closest('[data-map-entry]')
    if (!entry || event.ctrlKey || event.shiftKey || event.altKey || event.metaKey || event.button) return
    event.preventDefault()
    const { mapEntry, id } = entry.dataset
    const layer = mapEntry === 'test' ? 'tests' : 'scenarios'
    state.show[layer] = true
    find(`[data-overlay="${layer}"]`).checked = true
    if (layer === 'scenarios') selectScenario(id)
    else {
      selectScenario(model.data.tests[id].scenario)
      state.chosenTest = model.data.tests[id]
    }
    panel(true)
    render()
    inspector.scrollTop = 0
    if (state.test) zoom(3)
    else saveState(state)
  }
  sidebar.addEventListener('click', chooseFromTree)
  page.addEventListener('click', (event) => {
    const button = event.target.closest('button')
    if (!button) return
    const d = button.dataset
    if ('zoom' in d) return increment(+d.zoom)
    if ('fit' in d) return fit()
    if ('level' in d) return zoom(Number(d.level))
    if ('panel' in d) return panel(inspector.hidden)
    if ('close' in d) return clearInfo()
    if ('files' in d) return inspect(index.nodes.get(d.files))
    if ('node' in d) return inspect(index.nodes.get(d.node))
    if ('bundle' in d) return inspect(null, bundles[Number(d.bundle)].links)
    if ('edge' in d) return inspect(null, [index.links.find((v) => v.id === d.edge)])
    if ('step' in d) {
      state.chosenTest = null
      state.step = state.scenario.steps.find((s) => s.id === d.step)
    } else if ('test' in d) {
      state.chosenTest = state.test?.id === d.test ? null : model.tests.find((t) => t.id === d.test)
      if (state.chosenTest) state.scenario = model.data.scenarios[state.chosenTest.scenario]
      state.step = null
    } else if ('case' in d) selectScenario(d.case)
    else return
    render()
    inspector.scrollTop = 0
    if (state.test) zoom(3)
    else saveState(state)
  })
  page.addEventListener('change', (event) => {
    const el = event.target
    if (el.dataset.overlay) state.show[el.dataset.overlay] = el.checked
    else if (el.hasAttribute('data-scenario')) selectScenario(el.value)
    else return
    render()
    saveState(state)
  })
  render()
  const requestedNode = new URLSearchParams(location.hash.split('?')[1]).get('node')
  if (index.nodes.has(requestedNode)) {
    inspect(index.nodes.get(requestedNode))
    elements.get(requestedNode).scrollIntoView({ block: 'nearest', inline: 'nearest' })
  }
  const cleanFilter = mountCodeFilter(main, model)
  const cleanup = enableNavigation({ board, field, range, increment, zoom, fit, reset, state })
  const observer = new ResizeObserver(sizeMap)
  observer.observe(field)
  return () => {
    sidebar.removeEventListener('click', chooseFromTree)
    cleanup()
    cleanFilter?.()
    observer.disconnect()
    cancelAnimationFrame(frame)
  }
}
