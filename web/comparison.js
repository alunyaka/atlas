import { mountImpact } from './impact.js'
import { comparisonReadiness } from './review.js'
import { uiText, locale, historyTitle } from './i18n.js'
import { icon, esc, count } from './model.js'
import { mountGraph } from './graph.js'
import { markerLink } from './trace.js'
import { changesForMap, projectChanges } from './comparison-model.js'
import { recheckChanges } from './recheck-model.js'
import { recheckEntry, recheckPanel } from './recheck.js'
import { metadataComparison } from './metadata.js'
import { layerName } from './pipeline.js'

const labels = {
  components: uiText('Компоненты'),
  placements: uiText('Расположение компонентов'),
  connections: uiText('Связи'),
  modules: uiText('Модули'),
  dependencies: uiText('Связи модулей'),
  artifacts: uiText('Файлы компонентов'),
  implements: uiText('Реализация'),
  sourceFiles: uiText('Изменённые исходники'),
  testFiles: uiText('Изменённые файлы тестов'),
  tests: uiText('Автотесты'),
  requirements: uiText('Требования'),
  scenarios: uiText('Сценарии'),
  triggers: uiText('События'),
  product: uiText('Продукт'),
}
const operations = { added: uiText('Добавлено'), changed: uiText('Изменено'), removed: uiText('Удалено') }
const symbols = { added: '+', changed: '~', removed: '−' }
const sideLabels = { left: uiText('Было'), right: uiText('Стало') }
const short = (sha) => sha.slice(0, 8)
const opLabel = (op) =>
  op ? `<b class="cm-sign" data-op="${op}" title="${operations[op]}">${symbols[op]}</b>` : ''
const caption = (row) => row.after?.title || row.before?.title || row.id
const option = (value, text, selected) =>
  `<option value="${esc(value)}" ${value === selected ? 'selected' : ''}>${esc(text)}</option>`

function picker(side, state, branches, history) {
  const branch = state[side + 'Branch']
  const revision = state[side + 'Revision']
  const tags = history.tags || []
  const fixed = [...tags, ...history.commits].some((c) => c.sha === revision)
  return `<div class="cm-picker"><strong>${sideLabels[side]}</strong>
    <select aria-label="${sideLabels[side]} ${uiText('· Ветка')}" data-pick="${side}Branch">
      ${branches.map((b) => option(b, b, branch)).join('')}</select>
    <select aria-label="${sideLabels[side]} ${uiText('· Версия')}" data-pick="${side}Revision">
      ${option('', uiText('Вершина ветки'), revision)}
      ${revision && !fixed ? option(revision, short(revision), revision) : ''}
      ${tags.length ? `<optgroup label="${uiText('Теги')}">${tags.map((t) => option(t.sha, t.name + ' · ' + short(t.sha), revision)).join('')}</optgroup>` : ''}
      <optgroup label="${uiText('Снимки и коммиты')}">${history.commits.map((c) => option(c.sha, short(c.sha) + ' · ' + new Date(c.date).toLocaleDateString(locale) + ' · ' + historyTitle(c), tags.some((t) => t.sha === revision) ? null : revision)).join('')}</optgroup>
    </select></div>`
}

function countChanges(rows) {
  return Object.entries(operations)
    .map(
      ([op, label]) =>
        `<span data-op="${op}" title="${label}">${symbols[op]}${rows.filter((r) => r.op === op).length}</span>`,
    )
    .join('')
}
function criticalGaps(model) {
  const covered = new Set(
    Object.values(model.tests).flatMap((t) => t.covers.map((id) => t.scenario + '/' + id)),
  )
  return Object.values(model.scenarios)
    .filter((s) => s.priority === 'critical')
    .flatMap((s) => Object.keys(s.expects).filter((id) => !covered.has(s.id + '/' + id))).length
}
function summary(data, graph) {
  const { left, right, changes } = data
  const warnings = []
  for (const [side, label] of Object.entries(sideLabels)) {
    for (const [layer, state] of Object.entries(data[side].source.availability)) {
      if (state === 'missing' || state === 'invalid')
        warnings.push(
          `<p class="cm-warning">${icon('circle-alert', 15)}${label} · ${esc(layerName(layer))} · ${state === 'missing' ? uiText('Нет данных') : uiText('Ошибка модели')}</p>`,
        )
    }
  }
  const tests = [left, right].map((v) =>
    v.source.availability.tests === 'available' ? Object.keys(v.model.tests).length : null,
  )
  const haveTests = tests.every((n) => n !== null)
  const diagram = [...graph.nodes, ...graph.edges.filter((e) => !e.previous).flatMap((e) => e.links)]
  return `<div class="cm-summary">
    <h2>${uiText('Сводка')}</h2><p><code>${short(left.source.revision)}</code> ${icon('arrow-right', 14)} <code>${short(right.source.revision)}</code></p>
    ${warnings.join('')}${Object.values(left.source.availability).includes('hidden') ? `<p>${uiText('Сравниваются только доступные вам слои.')}</p>` : ''}
    <div class="cm-totals cm-diagram"><b>${uiText('Узлы и связи')}</b>${countChanges(diagram)}</div>
    ${
      left.source.availability.tests === 'hidden'
        ? ''
        : `<div class="cm-totals cm-test-totals">${uiText('Автотесты')} <strong>${tests[0] ?? '—'} → ${tests[1] ?? '—'}</strong>
      ${haveTests ? countChanges(changes.filter((r) => r.kind === 'tests')) : ''}</div>`
    }
    ${haveTests ? `<p class="cm-gaps">${uiText('Критические проверки без теста')} <b>${criticalGaps(left.model)} → ${criticalGaps(right.model)}</b></p>` : ''}
    ${comparisonReadiness(data)}${recheckEntry(data.rechecks)}</div>`
}

function changeList(data, indices = null) {
  const groups = new Map()
  for (const i of indices || data.changes.keys()) {
    const row = data.changes[i]
    if (!groups.has(row.kind)) groups.set(row.kind, [])
    groups.get(row.kind).push({ row, i })
  }
  return (
    Object.keys(labels)
      .filter((k) => groups.has(k))
      .map((kind) => {
        const rows = groups.get(kind)
        return `<details open class="cm-group"><summary>${labels[kind]} <span>${rows.length}</span></summary>${rows
          .map(
            ({ row, i }) =>
              `<button type="button" data-row="${i}">${opLabel(row.op)}<span>${esc(caption(row))}</span>${icon('chevron-right', 14)}</button>`,
          )
          .join('')}</details>`
      })
      .join('') || `<p class="empty">${uiText('В доступных слоях модели изменений нет.')}</p>`
  )
}

function sourceLinks(view, side, kind, id, value) {
  const refs = []
  if (kind === 'sourceFiles' || kind === 'testFiles') refs.push([value.refs[0], id])
  if (kind === 'tests') refs.push(['tests:' + id, uiText('Код теста')])
  if (kind === 'implements') refs.push(['code:' + id, uiText('Код обработчика')])
  if (kind === 'artifacts') value.files.forEach((f, i) => refs.push(['artifact:' + id + ':' + i, f]))
  const links = refs
    .filter(([key]) => view.source.sources?.[key])
    .map(
      ([key, title]) =>
        `<button type="button" data-side="${side}" data-file-ref="${esc(key)}">${icon('file-code-2', 15)}${esc(title)}</button>`,
    )
  if (kind === 'tests') links.push(markerLink(value, view.source.references?.[id]))
  return links.join('')
}

const fields = {
  title: uiText('Название'),
  text: uiText('Описание'),
  annotation: uiText('Аннотация'),
  link: uiText('Ссылка'),
  kind: uiText('Тип'),
  parent: uiText('Родитель'),
  protocol: uiText('Протокол'),
  x: uiText('Координата X'),
  y: uiText('Координата Y'),
  width: uiText('Ширина'),
  height: uiText('Высота'),
  technology: uiText('Технология'),
  files: uiText('Файлы'),
  at: uiText('Компонент'),
  calls: uiText('Вызовы'),
  status: uiText('Статус'),
  handler: uiText('Обработчик'),
  source: uiText('Файл'),
  from: uiText('Откуда'),
  to: uiText('Куда'),
  scenario: uiText('Сценарий'),
  target: uiText('Маркер теста'),
  covers: uiText('Проверки'),
  scenarios: uiText('Сценарии'),
  group: uiText('Группа'),
  given: uiText('Предусловия'),
  steps: uiText('Шаги'),
  expects: uiText('Ожидания'),
  transitions: uiText('Переходы'),
  priority: uiText('Приоритет'),
  events: uiText('События'),
  states: uiText('Состояния'),
}
function detail(data, row, fromRecheck = false) {
  const blocks = Object.entries(sideLabels).map(([side, label]) => {
    const value = side === 'left' ? row.before : row.after
    const other = side === 'left' ? row.after : row.before
    if (!value) return ''
    return `<section class="cm-values"><h3>${label} · <code>${short(data[side].source.revision)}</code></h3>
      ${sourceLinks(data[side], side, row.kind, row.id, value)}
      ${metadataComparison(value, other)}
      ${Object.entries(value)
        .filter(([k, v]) => v != null && !['id', 'marker', 'refs', 'subtype', 'meta', 'extensions'].includes(k))
        .map(([key, v]) => {
          const changed = other && JSON.stringify(v) !== JSON.stringify(other[key])
          const plain = typeof v === 'string' || typeof v === 'number'
          return `<div class="${changed ? 'cm-highlight' : ''}"><small>${esc(fields[key] || key)}</small><pre>${esc(plain ? v : JSON.stringify(v, null, 2))}</pre></div>`
        })
        .join('')}</section>`
  })
  const back = fromRecheck ? uiText('К списку перепроверки') : uiText('Все изменения')
  return `<button type="button" class="cm-back" ${fromRecheck ? 'data-rc-return' : 'data-back'}>${icon('arrow-left', 15)}${back}</button>
    <div class="cm-object">${opLabel(row.op)}${operations[row.op]} · ${labels[row.kind]}<h2>${esc(caption(row))}</h2><code>${esc(row.id)}</code></div>${blocks.join('')}`
}

function renderMap(container, model, graph, inspect) {
  if (!graph.nodes.length) {
    container.innerHTML = `<p class="cm-clear">${uiText('На этом уровне нет изменений')}</p>`
    return () => {}
  }
  graph.card = (
    node,
    i,
  ) => `<button class="g-card" type="button" data-cm-node="${i}" data-op="${node.op}" title="${esc(node.title)}">
    ${opLabel(node.op)}<strong>${esc(node.title)}</strong><code>${esc(node.id)}</code></button>`
  graph.tag = (edge) => {
    const title = edge.links.map((l) => l.title).join(' · ')
    const label =
      edge.links.length === 1
        ? title
        : count(edge.links.length, [uiText('связь'), uiText('связи'), uiText('связей')])
    return `<button class="g-tag" type="button" data-cm-link="${graph.edges.indexOf(edge)}" data-op="${edge.op}" title="${esc(title)}">
      ${opLabel(edge.op)}<span>${edge.previous ? uiText('Было') : esc(label)}</span></button>`
  }
  const clean = mountGraph(container, model, null, graph)
  container.onclick = (e) => {
    const item = e.target.closest('[data-cm-node],[data-cm-link]')
    if (!item || e.defaultPrevented) return
    const node = graph.nodes[item.dataset.cmNode] || graph.edges[item.dataset.cmLink]
    inspect([...new Set(node.rows)], node)
  }
  return () => {
    container.onclick = null
    clean()
  }
}

export function mountComparison(main, model, request, openFile) {
  const { branches, branch, revision, head, base } = model.source
  const params = new URLSearchParams(location.hash.split('?')[1])
  const state = {
    leftBranch: params.get('leftBranch') || base,
    leftRevision: params.get('leftRevision') || '',
    rightBranch: params.get('rightBranch') || branch,
    rightRevision: params.get('rightRevision') || (head !== revision ? revision : ''),
  }
  let kind = params.get('map'),
    only = params.get('only') === '1'
  let cleanImpact, clean,
    sequence = 0,
    comparison,
    graph
  const cache = new Map()
  main.className = 'cm-page'
  main.innerHTML = `<div class="cm-head"><h1>${uiText('Сравнить версии')}</h1><div class="cm-pickers"></div></div>
    <div class="cm-content"><div class="cm-work"><div class="cm-tools"></div><div class="cm-plot"></div></div>
    <aside class="cm-aside" aria-live="polite"></aside></div>`
  const find = (s) => main.querySelector(s)
  const picks = find('.cm-pickers'),
    aside = find('.cm-aside'),
    plot = find('.cm-plot'),
    tools = find('.cm-tools')
  function persist() {
    const query = new URLSearchParams({ ...state, map: kind, only: only ? '1' : '0' })
    history.replaceState(null, '', '#/compare?' + query)
  }
  async function historyFor(branch) {
    if (!cache.has(branch)) cache.set(branch, request('history', undefined, { branch, revision: '' }))
    return cache.get(branch)
  }
  function clearImpact() {
    cleanImpact?.()
    cleanImpact = null
  }
  function inspect(rows, node) {
    clearImpact()
    if (rows.length === 1) aside.innerHTML = detail(comparison, comparison.changes[rows[0]])
    else if (rows.length)
      aside.innerHTML =
        `<button type="button" class="cm-back" data-back>${icon('arrow-left', 15)}${uiText('Все изменения')}</button>` +
        changeList(comparison, rows)
    else if (node)
      aside.innerHTML = `<button type="button" class="cm-back" data-back>${icon('arrow-left', 15)}${uiText('Все изменения')}</button><div class="cm-object"><h2>${esc(node.title)}</h2>${uiText('Без изменений')}</div>`
    else aside.innerHTML = summary(comparison, graph) + changeList(comparison)
    aside.scrollTop = 0
  }
  function showRechecks() {
    const top = aside.scrollTop
    const list = document.createElement('section')
    list.className = 'rc-panel'
    list.innerHTML = recheckPanel(comparison)
    const focus = (button, offset = 0) => {
      aside.scrollTop = offset
      button.focus({ preventScroll: true })
      if (matchMedia('(max-width:760px)').matches) button.scrollIntoView({ block: 'start' })
    }
    list.querySelector('[data-rc-close]').onclick = () => {
      inspect([])
      focus(find('[data-review="recheck"]'), top)
    }
    list.addEventListener('click', (event) => {
      const source = event.target.closest('[data-rc-source]')
      if (!source) return
      const offset = aside.scrollTop
      aside.innerHTML = detail(comparison, comparison.changes[source.dataset.rcSource], true)
      const back = find('[data-rc-return]')
      back.onclick = () => {
        // Keep disclosure state and focus on the exact link that opened this change.
        aside.replaceChildren(list)
        focus(source, offset)
      }
      focus(back)
    })
    aside.replaceChildren(list)
    focus(list.querySelector('[data-rc-close]'))
  }
  function display() {
    clean?.()
    plot.replaceChildren()
    const types = ['components', 'modules'].filter((k) =>
      [comparison.left, comparison.right].some((v) => Object.keys(v.model[k] || {}).length),
    )
    if (!types.includes(kind)) kind = types[0] || 'modules'
    tools.innerHTML = `<div>${types.map((k) => `<button type="button" aria-pressed="${kind === k}" data-map-kind="${k}">${k === 'components' ? uiText('Архитектура') : uiText('Модули')}</button>`).join('')}</div>
      <label><input type="checkbox" data-only ${only ? 'checked' : ''}>${uiText('Только изменения')}</label>
      <div class="cm-legend">${Object.keys(operations)
        .map((op) => `<span data-op="${op}">${symbols[op]} ${operations[op]}</span>`)
        .join('')}</div>`
    graph = projectChanges(comparison, kind, only)
    inspect([])
    clean = renderMap(plot, model, graph, inspect)
    persist()
  }
  async function load(first = false) {
    const current = ++sequence
    clean?.()
    clearImpact()
    comparison = null
    tools.replaceChildren()
    plot.innerHTML = `<p class="cm-clear">${uiText('Сравниваем версии…')}</p>`
    aside.replaceChildren()
    try {
      const [a, b] = await Promise.all([historyFor(state.leftBranch), historyFor(state.rightBranch)])
      if (current !== sequence) return
      if (first && !params.has('leftBranch') && state.leftBranch === state.rightBranch) {
        const previous = a.commits.find((c) => c.sha !== (state.rightRevision || revision))
        if (previous) state.leftRevision = previous.sha
      }
      picks.innerHTML =
        picker('left', state, branches, a) +
        `<button class="icon-btn" type="button" data-swap title="${uiText('Поменять местами')}" aria-label="${uiText('Поменять местами')}">${icon('refresh-ccw', 16)}</button>` +
        picker('right', state, branches, b)
      const result = await request('compare', undefined, { ...state, revision: '' })
      if (current !== sequence) return
      comparison = changesForMap(result)
      comparison.rechecks = recheckChanges(comparison)
      display()
    } catch (error) {
      if (current !== sequence) return
      cache.clear()
      plot.innerHTML = `<div class="cm-clear"><p>${esc(error.message)}</p><button type="button" data-retry>${uiText('Повторить')}</button></div>`
    }
  }
  async function click(e) {
    const button = e.target.closest('button')
    if (!button) return
    const d = button.dataset
    if (d.review === 'recheck') return showRechecks()
    if (d.review === 'impact') {
      const top = aside.scrollTop
      const host = document.createElement('section')
      host.className = 'review-panel'
      aside.replaceChildren(host)
      const close = () => {
        inspect([])
        aside.scrollTop = top
        find('[data-review="impact"]')?.focus({ preventScroll:true })
      }
      cleanImpact = mountImpact(host, {comparison, model, close})
      host.querySelector('button')?.focus({preventScroll:true})
      aside.scrollTop = 0
      return
    }
    if ('retry' in d) {
      if (!picks.children.length) {
        state.leftBranch = base
        state.rightBranch = branch
        state.leftRevision = state.rightRevision = ''
      }
      return load(!picks.children.length)
    }
    if ('swap' in d) {
      for (const field of ['Branch', 'Revision']) {
        const k = 'left' + field,
          r = 'right' + field
        ;[state[k], state[r]] = [state[r], state[k]]
      }
      load()
    } else if (d.mapKind) {
      kind = d.mapKind
      display()
    } else if (d.row !== undefined) inspect([Number(d.row)])
    else if ('back' in d) inspect([])
    else if (d.fileRef) {
      const side = comparison[d.side]
      try {
        await openFile(d.fileRef, { source: side.source, data: side.model })
      } catch (err) {
        button.textContent = err.message
      }
    }
  }
  function change(e) {
    const el = e.target
    if (el.dataset.pick) {
      const key = el.dataset.pick
      state[key] = el.value
      if (key.endsWith('Branch')) state[key.replace('Branch', 'Revision')] = ''
      load()
    } else if ('only' in el.dataset) {
      only = el.checked
      display()
    }
  }
  main.addEventListener('change', change)
  main.addEventListener('click', click)
  load(true)
  return () => {
    clearImpact()
    sequence++
    clean?.()
    main.removeEventListener('change', change)
    main.removeEventListener('click', click)
  }
}
