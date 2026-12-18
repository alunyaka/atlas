import { uiText } from './i18n.js'
import { esc, icon } from './model.js'

// Keep extension values separate from the object's own fields. A dot never
// occurs in a DSL property name, so a qualified key identifies its namespace.
const kinds = ['components', 'connections', 'modules', 'requirements', 'scenarios',
  'artifacts', 'implements', 'tests']
const subtype = '@subtype'
const caption = (key) => key === subtype ? uiText('Подтип') : key

function properties(item, state) {
  const rows = []
  if (item?.subtype != null) rows.push({ key: subtype, value: item.subtype })
  for (const [key, value] of Object.entries(item?.meta || {})) rows.push({ key, value })
  for (const { layer, namespace, meta } of item?.extensions || []) {
    const role = layer.split('.')[0]
    if (state?.hiddenExtra?.has(layer) || (role !== 'analysis' && state?.show?.[role] === false)) continue
    for (const [key, value] of Object.entries(meta)) rows.push({ key: namespace + '.' + key, value, layer })
  }
  return rows
}

function* projectFields(model) {
  for (const kind of kinds) {
    const role = kind === 'tests' ? 'tests' : ['implements', 'artifacts'].includes(kind) ? 'code' : 'analysis'
    if (model.source?.access?.[role] === 'none') continue
    for (const item of Object.values(model.data[kind] || {})) yield* properties(item)
  }
}

// Preserve type information even for a string containing a literal like "false".
function display(value) {
  if (typeof value !== 'string' || value.trim() !== value || !value) return JSON.stringify(value)
  if (!/^(?:true$|false$|null$|[-\d"\[{])/.test(value)) return value
  try {
    JSON.parse(value)
    return JSON.stringify(value)
  } catch {
    return value
  }
}

function propertyRow(row, changed = false) {
  const { key, value, layer } = row
  return `<div data-meta-key="${esc(key)}"${layer ? ` data-meta-layer="${esc(layer)}"` : ''}
    ${key === subtype ? 'data-subtype' : ''}${changed ? ' class="cm-highlight"' : ''}>
    <dt>${esc(caption(key))}${layer ? `<small>${esc(layer)}</small>` : ''}</dt>
    <dd dir="auto">${esc(display(value))}</dd></div>`
}

export function metadataCard(item, { state, label, id } = {}) {
  const rows = properties(item, state)
  if (!rows.length) return ''
  const type = rows[0].key === subtype && rows.shift()
  const identity = id || item.id || item.module + '.' + item.transition
  return `<div class="md-card" data-meta-card="${esc(identity)}">
    ${label ? `<b>${esc(label)}</b>` : ''}
    ${type ? `<dl class="md-fields">${propertyRow(type)}</dl>` : ''}
    ${rows.length ? `<details ${rows.length <= 6 ? 'open' : ''}>
      <summary>${uiText('Свойства')} <span>${rows.length}</span>${icon('chevron-down', 14)}</summary>
      <dl class="md-fields">${rows.map(row => propertyRow(row)).join('')}</dl></details>` : ''}</div>`
}

// Compare by key and source layer. JSON arrays retain their order, whereas
// a change in declaration order is not itself a change to a property.
export function metadataComparison(value, other) {
  const rows = properties(value)
  if (!rows.length) return ''
  const previous = new Map(properties(other).map(row => [row.key, row]))
  return `<dl class="md-fields md-comparison">${rows.sort((a, b) => a.key.localeCompare(b.key)).map(row => {
    const old = previous.get(row.key)
    const changed = other && (!old || old.layer !== row.layer || JSON.stringify(old.value) !== JSON.stringify(row.value))
    return propertyRow(row, changed)
  }).join('')}</dl>`
}

export function metadataSearch(model) {
  const keys = [...new Set(Array.from(projectFields(model), row => row.key))].sort()
  if (!keys.length) return ''
  return `<button type="button" data-meta-toggle title="${uiText('Фильтр свойств')}"
      aria-label="${uiText('Фильтр свойств')}" aria-controls="md-filter" aria-expanded="false">
      ${icon('settings-2', 16)}</button>
    <div id="md-filter" hidden>
      <label>${uiText('Свойство')}<select data-meta-filter>
        <option value="">${uiText('Все свойства')}</option>
        ${keys.map(key => `<option value="${esc(key)}">${esc(caption(key))}</option>`).join('')}
      </select></label>
      <label>${uiText('Точное значение')}<input type="text" data-meta-value placeholder="${uiText('Любое значение')}" disabled></label>
      <div><small>${uiText('Текст или JSON')} · <code>0, false, []</code></small>
        <button type="button" data-meta-reset>${uiText('Сбросить')}</button></div>
    </div>`
}

export function mountMetadataSearch(side, filter, refresh) {
  const toggle = side.querySelector('[data-meta-toggle]')
  if (!toggle) return
  const panel = side.querySelector('#md-filter')
  const key = panel.querySelector('[data-meta-filter]')
  const value = panel.querySelector('[data-meta-value]')
  function open(show) {
    panel.hidden = !show
    toggle.setAttribute('aria-expanded', String(show))
    if (show) key.focus()
    else toggle.focus()
  }
  function change() {
    value.disabled = !key.value
    filter.key = key.value
    const text = value.value.trim()
    filter.exact = undefined
    if (text) {
      try { filter.exact = JSON.parse(text) }
      catch { filter.exact = text }
    }
    toggle.classList.toggle('md-active', !!filter.key)
    refresh()
  }
  toggle.onclick = () => open(panel.hidden)
  panel.onkeydown = event => {
    if (event.key !== 'Escape') return
    event.stopPropagation()
    open(false)
  }
  key.onchange = () => {
    value.value = ''
    change()
  }
  value.oninput = change
  panel.querySelector('[data-meta-reset]').onclick = () => {
    key.value = value.value = ''
    change()
    key.focus()
  }
}

// null excludes an object, '' keeps it without a property hint.
export function metadataMatch(item, query, filter = {}) {
  if (!query && !filter.key) return ''
  const rows = properties(item)
  const selected = filter.key && rows.find(row => row.key === filter.key &&
    (filter.exact === undefined || JSON.stringify(row.value) === JSON.stringify(filter.exact)))
  if (filter.key && !selected) return null
  const hit = query && rows.find(row =>
    [row.key, row.layer, display(row.value)].join(' ').toLowerCase().includes(query))
  if (query && !hit) return ''
  return hit || selected || ''
}

export function metadataHint(row) {
  if (!row) return ''
  const text = caption(row.key) + ' · ' + display(row.value)
  return `<small data-meta-hit="${esc(row.key)}" title="${esc(text)}">${esc(text)}</small>`
}

export function extraLayerMenu(model) {
  const layers = new Set()
  for (const row of projectFields(model)) if (row.layer?.includes('.')) layers.add(row.layer)
  if (!layers.size) return ''
  return `<button type="button" data-extra-layers aria-haspopup="dialog" aria-controls="md-layers"
      popovertarget="md-layers" aria-label="${uiText('Дополнительные слои')}" title="${uiText('Дополнительные слои')}">
      <span>${uiText('Ещё')}</span>${icon('chevron-down', 14)}</button>
    <div id="md-layers" popover role="dialog" aria-label="${uiText('Дополнительные слои')}">
      <strong>${uiText('Дополнительные слои')}</strong>
      ${[...layers].sort().map(k => `<label><input type="checkbox" checked data-extra-layer="${esc(k)}">
        <span>${esc(k)}</span></label>`).join('')}
      <small>${uiText('Управляет свойствами в панели сведений.')}</small>
    </div>`
}

export function positionExtraLayers(page) {
  const menu = page.querySelector('#md-layers')
  if (!menu) return
  const button = page.querySelector('[data-extra-layers]')
  menu.addEventListener('beforetoggle', () => {
    const bounds = button.getBoundingClientRect()
    menu.style.top = (bounds.bottom + 6) + 'px'
    menu.style.right = Math.max(10, Math.min(innerWidth - 278, innerWidth - bounds.right)) + 'px'
  })
}
