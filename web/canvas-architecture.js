import { esc, icon } from './model.js'
import { uiText } from './i18n.js'

const types = {
  actor: [uiText('Участник'), 'person'],
  service: [uiText('Сервис'), 'box', 'system'],
  database: [uiText('База данных'), 'database', 'system'],
  system: [uiText('Система'), 'layers'],
  table: [uiText('Таблица'), 'rows-3', 'database'],
}
const width = 164, height = 72, pitch = 292, row = 118
const limits = { x: [0, 100000], y: [0, 100000], width: [120, 4096], height: [54, 4096] }
const constrain = (key, n) => Math.max(limits[key][0], Math.min(limits[key][1], Math.round(n)))
const differs = (box, other) => Object.keys(limits).some((key) => box[key] !== other[key])
const component = (id) => ({ kind: 'component', id })
const connection = (id) => ({ kind: 'connection', id })
const source = 'application/x-atlas-component'

// Assign columns by the direction of calls. Unconnected components occupy the last rows.
// The fallback depends on IDs and links, never on translated or user-edited titles.
function layout(data, nodes, links) {
  const targets = new Map(nodes.map(({ id }) => [id, new Set()]))
  const incoming = new Map(nodes.map(({ id }) => [id, 0]))
  for (const { from, to } of links) {
    if (from === to || targets.get(from).has(to)) continue
    targets.get(from).add(to)
    incoming.set(to, incoming.get(to) + 1)
  }
  const isolated = [], queue = [], levels = new Map()
  const actors = nodes.some((node) => node.kind === 'actor')
  for (const { id, kind } of nodes) {
    if (!incoming.get(id)) {
      if (!targets.get(id).size) isolated.push(id)
      else {
        levels.set(id, actors && kind !== 'actor' ? 1 : 0)
        queue.push(id)
      }
    }
  }
  for (const id of queue) {
    for (const to of targets.get(id)) {
      levels.set(to, Math.max(levels.get(to) || 0, levels.get(id) + 1))
      incoming.set(to, incoming.get(to) - 1)
      if (!incoming.get(to)) queue.push(to)
    }
  }
  // Cycles have no unique first node. Keep them in declaration order.
  for (const [id, degree] of incoming) if (degree && !levels.has(id)) levels.set(id, levels.size % 3)
  const lanes = Array.from({ length: 4 }, () => [])
  for (const [id, level] of levels) lanes[level % lanes.length].push(id)
  const rows = Math.max(...lanes.map((lane) => lane.length))
  const boxes = new Map()
  const add = (id, x, y) => {
    const placed = data.placements && Object.hasOwn(data.placements, id) ? data.placements[id] : null
    boxes.set(id, placed ? { ...placed } : { id, x: 28 + x * pitch, y: 24 + y * row, width, height })
  }
  lanes.forEach((lane, col) => lane.forEach((id, i) => add(id, col, i + (rows - lane.length) / 2)))
  const columns = lanes[3].length ? 4 : 3
  isolated.forEach((id, i) => add(id, i % columns, rows + Math.floor(i / columns)))
  return boxes
}

function vacant(boxes) {
  const existing = [...boxes.values()]
  const first = existing[0]
  const left = first?.x < 100 ? first.x : 32
  const top = existing.length ? Math.min(...existing.map((box) => box.y)) : 154
  let x, y
  for (let i = 0; ; i++) {
    x = left + (i % 3) * pitch
    y = top + Math.floor(i / 3) * row
    if (y > 100000) break
    if (!existing.some((b) => b.x < x + width && b.x + b.width > x && b.y < y + height && b.y + b.height > y))
      break
  }
  return { x, y: constrain('y', y), width, height }
}

function optionList(nodes, selected) {
  return nodes.map(({ id, title }) =>
    `<option value="${esc(id)}" ${id === selected ? 'selected' : ''}>${esc(title)} · ${esc(id)}</option>`).join('')
}

function parentField(kind, nodes, parent) {
  const expected = types[kind][2]
  if (!expected) return ''
  const required = kind === 'table'
  return `<label>${types[expected][0]}<select name="parent" ${required ? 'required' : ''}>
    ${required ? '' : `<option value="">${uiText('Без привязки')}</option>`}
    ${optionList(nodes.filter((n) => n.kind === expected), parent)}</select></label>`
}

function ends(nodes, link) {
  return `<label>${uiText('Откуда')}<select name="from" required>${optionList(nodes, link.from)}</select></label>
    <label>${uiText('Куда')}<select name="to" required>${optionList(nodes, link.to)}</select></label>
    <label>${uiText('Протокол')}<input name="protocol" value="${esc(link.protocol || '')}" placeholder="HTTPS, gRPC, SQL"></label>`
}

function idInput(table, prefix) {
  let value = prefix
  for (let i = 2; Object.hasOwn(table, value); i++) value = prefix + i
  return `<label>ID<input name="id" required pattern="[A-Za-z_][A-Za-z_0-9]*" spellcheck="false" value="${esc(value)}"></label>`
}

function titleInput(title = '', isLink = false) {
  return `<label>${isLink ? uiText('Смысл связи') : uiText('Название')}<input name="title" required value="${esc(title)}"></label>`
}

function newId(fields, table) {
  const id = fields.get('id').trim()
  if (Object.hasOwn(table, id)) throw Error(uiText('Этот ID уже занят. Выберите другой.'))
  return id
}

function editComponent(ctx, nodes, kind, box) {
  if (!ctx.writable('analysis') || !Object.hasOwn(types, kind)) return
  const parent = nodes.find((node) => node.id === ctx.selection?.id && node.kind === types[kind][2])
  ctx.dialog({
    title: types[kind][0],
    submit: uiText('Добавить'),
    body: `<div class="ec-fields">${titleInput()}${idInput(ctx.data.components, kind[0].toUpperCase() + kind.slice(1))}
      ${parentField(kind, nodes, parent?.id)}</div>`,
    onSubmit(form) {
      const fields = new FormData(form)
      const id = newId(fields, ctx.data.components)
      return ctx.apply([
        { op: 'component', id, title: fields.get('title').trim(), kind, parent: fields.get('parent') || '' },
        { op: 'placement', id, ...box },
      ], component(id))
    },
  })
}

function linkOperation(fields, id) {
  return {
    op: 'connection', id, title: fields.get('title'),
    from: fields.get('from'), to: fields.get('to'), protocol: fields.get('protocol'),
  }
}

function editConnection(ctx, nodes, from, to) {
  if (!ctx.writable('analysis')) return
  const target = to || nodes.find((node) => node.id !== from)?.id
  ctx.dialog({
    title: uiText('Новая связь'),
    submit: uiText('Связать'),
    body: `<div class="ec-fields">${titleInput('', true)}${idInput(ctx.data.connections, 'link')}
      ${ends(nodes, { from, to: target })}</div>`,
    onSubmit(form) {
      const fields = new FormData(form)
      const id = newId(fields, ctx.data.connections)
      return ctx.apply([linkOperation(fields, id)], connection(id))
    },
  })
}

function deleteObject(ctx, item, isNode) {
  const { data } = ctx
  const { id } = item
  const kind = isNode ? 'component' : 'connection'
  const dependencies = []
  if (isNode) {
    for (const node of Object.values(data.components))
      if (node.parent === id) dependencies.push(node.title + ' · ' + node.id)
    for (const edge of Object.values(data.connections))
      if (edge.from === id || edge.to === id) dependencies.push(edge.title + ' · ' + edge.id)
    if (ctx.visible('code') && Object.hasOwn(data.artifacts || {}, id)) dependencies.push('artifact ' + id)
  } else {
    for (const mod of Object.values(data.modules))
      for (const edge of Object.values(mod.transitions))
        if (edge.path?.includes(id)) dependencies.push(mod.id + '.' + edge.id)
  }
  if (ctx.visible('code')) {
    for (const [ref, binding] of Object.entries(data.implements || {}))
      if (isNode ? binding.at === id : Object.hasOwn(binding.calls || {}, id)) dependencies.push('implement ' + ref)
  }
  const warning = uiText('Сначала измените зависимые объекты.')
  const form = ctx.dialog({
    title: isNode ? uiText('Удалить компонент?') : uiText('Удалить связь?'),
    submit: uiText('Удалить'),
    body: `<div class="ec-stack"><b>${esc(item.title)} · ${esc(id)}</b>
      ${dependencies.length
        ? `<div class="ec-warn" data-ca-blocked>${warning}<ul>${dependencies.map((s) => `<li>${esc(s)}</li>`).join('')}</ul></div>`
        : isNode ? uiText('Компонент и его расположение будут удалены из проекта.') : uiText('Связь будет удалена из проекта.')}
      </div>`,
    onSubmit() {
      if (dependencies.length) throw Error(warning)
      return ctx.apply([{ op: 'delete', kind, id }], null)
    },
  })
  if (dependencies.length) form.querySelector('[type=submit]').disabled = true
}

function palette(ctx, nodes, links, writable, view) {
  const hasDatabase = nodes.some((node) => node.kind === 'database')
  const option = ([kind, [title, symbol]]) => {
    const blocked = kind === 'table' && !hasDatabase
    return `<button type="button" data-ca-add="${kind}" draggable="${!blocked}"
        ${blocked ? `disabled title="${uiText('Сначала добавьте базу данных')}"` : ''}>
      ${icon(symbol, 16)}${title}${icon('grip-vertical', 14)}</button>`
  }
  const catalog = (items, key, active) => items.map((item) => {
    const label = item.title + ' · ' + item.id
    return `<button type="button" data-ca-${key}="${esc(item.id)}" title="${esc(label)}"
      aria-pressed="${ctx.selection?.kind === active && item.id === ctx.selection.id}">
      ${icon(item.kind ? types[item.kind][1] : 'arrow-right', 15)}<span>${esc(item.title)}</span></button>`
  }).join('')
  ctx.palette.innerHTML = `${writable ? `<h3 class="ec-heading">${icon('plus', 16)}${uiText('Добавить')}</h3>
    <div class="ca-library">${Object.entries(types).map(option).join('')}</div>` : ''}
    <h3 class="ec-heading">${icon('boxes', 16)}${uiText('Каталог проекта')}</h3>
    ${nodes.length ? `<label class="ca-search">${icon('search', 15)}
      <input type="search" placeholder="${uiText('Название или ID')}" aria-label="${uiText('Поиск по каталогу')}" value="${esc(view.query || '')}"></label>
      <div class="ca-catalog">${catalog(nodes, 'catalog', 'component')}</div>
      ${links.length ? `<div class="ca-library-title">${uiText('Связи')} · ${links.length}</div>
        <div class="ca-catalog">${catalog(links, 'link', 'connection')}</div>` : ''}
      <p class="ec-muted" data-ca-no-match hidden>${uiText('Ничего не найдено')}</p>`
      : `<p class="ec-muted">${uiText('Компонентов пока нет')}</p>`}`
  const search = ctx.palette.querySelector('input')
  if (!search) return
  search.oninput = () => {
    view.query = search.value
    const query = search.value.trim().toLowerCase()
    const panel = ctx.palette
    for (const entry of panel.querySelectorAll('.ca-catalog button'))
      entry.hidden = !entry.title.toLowerCase().includes(query)
    panel.querySelector('[data-ca-no-match]').hidden = !!panel.querySelector('.ca-catalog button:not([hidden])')
    const heading = panel.querySelector('.ca-library-title')
    if (heading) heading.hidden = !panel.querySelector('[data-ca-link]:not([hidden])')
  }
  search.oninput()
  ctx.palette.scrollTop = view.catalogTop || 0
  ctx.palette.addEventListener('scroll', () => { view.catalogTop = ctx.palette.scrollTop }, { signal: ctx.signal })
}

function geometry(box) {
  const titles = { x: 'X', y: 'Y', width: uiText('Ширина'), height: uiText('Высота') }
  const controls = Object.entries(limits).map(([key, [min, max]]) =>
    `<label>${titles[key]}<input type="number" name="${key}" required min="${min}" max="${max}" value="${box[key]}"></label>`)
  return `<div class="ca-dimensions">${controls.join('')}</div>`
}

function inspector(ctx, nodes, links, boxes, writable) {
  const { selection, data, inspector } = ctx
  const isNode = selection?.kind === 'component'
  const item = isNode ? nodes.find((n) => n.id === selection.id)
    : selection?.kind === 'connection' ? links.find((link) => link.id === selection.id) : null
  if (!item) {
    inspector.innerHTML = `<div class="ec-stack">
      <h3 class="ec-heading">${icon('network', 16)}${uiText('Архитектура')}</h3>
      <div class="ca-counts"><span>${uiText('Компоненты')}<b>${nodes.length}</b></span>
        <span>${uiText('Связи')}<b>${links.length}</b></span></div>
      <p class="ec-muted">${uiText('Выберите компонент или связь на схеме или в каталоге проекта.')}</p>
      ${writable ? `<div class="ca-tips"><p>${icon('move', 16)}${uiText('Перемещайте компоненты мышью или стрелками.')}</p>
        <p>${icon('keyboard', 16)}${uiText('Удерживайте Shift для шага в один пиксель.')}</p>
        <p>${icon('maximize-2', 16)}${uiText('Потяните за угол выделенного компонента, чтобы изменить размер.')}</p></div>`
        : `<p class="ec-muted">${uiText('Только просмотр')}</p>`}
    </div>`
    return
  }
  const { id } = item
  const box = boxes.get(id)
  const [name, symbol] = isNode ? types[item.kind] : [uiText('Связь'), 'arrow-right']
  const related = links.filter((link) => isNode ? link.from === id || link.to === id
    : link.from === item.from && link.to === item.to)
  const rows = related.map((link) => {
    const route = data.components[link.from].title + ' → ' + data.components[link.to].title
    return `<button type="button" data-ca-related="${esc(link.id)}" aria-pressed="${!isNode && link.id === id}">
      <strong>${esc(link.title)}</strong><span>${esc(route)}</span></button>`
  })
  inspector.innerHTML = `<div class="ec-stack">
    <h3 class="ec-heading">${icon(symbol, 16)}${name}<code class="ca-id">${esc(id)}</code></h3>
    <form class="ec-fields" data-ca-properties>
      <fieldset class="ca-fields" ${writable ? '' : 'disabled'}>
        ${titleInput(item.title, !isNode)}
        ${isNode ? parentField(item.kind, nodes, item.parent) + geometry(box) : ends(nodes, item)}
      </fieldset>
      ${writable ? `<div class="ec-row"><button type="submit" data-ca-apply class="ec-primary">${uiText('Применить')}</button>
        <button type="button" class="ec-danger" data-ca-delete>${uiText('Удалить')}</button></div>`
        : `<span class="ec-muted">${uiText('Только просмотр')}</span>`}
    </form>
    ${item.annotation ? `<p class="ec-muted">${esc(item.annotation)}</p>` : ''}
    ${writable ? `<button class="ec-link" type="button" data-ca-form>${uiText('Открыть в форме')}${icon('arrow-up-right', 15)}</button>` : ''}
    ${isNode || related.length > 1 ? `<div class="ca-related">
      <h3>${isNode ? uiText('Связи') : uiText('Между этими компонентами')} · ${related.length}</h3>${rows.join('')}</div>` : ''}
  </div>`
  const form = inspector.querySelector('form')
  form.onsubmit = (event) => {
    event.preventDefault()
    if (!writable) return
    const fields = new FormData(form)
    const operations = []
    if (isNode) {
      const title = fields.get('title'), parent = fields.get('parent') || ''
      if (title !== item.title || parent !== (item.parent || ''))
        operations.push({ op: 'component', id, title, kind: item.kind, parent })
      const next = { op: 'placement', id }
      for (const key of Object.keys(limits)) next[key] = Number(fields.get(key))
      if (differs(box, next)) operations.push(next)
    } else operations.push(linkOperation(fields, id))
    if (operations.length) ctx.apply(operations, selection).catch((e) => ctx.notice(e.message))
  }
  if (writable) {
    inspector.querySelector('[data-ca-delete]').onclick = () => deleteObject(ctx, item, isNode)
    inspector.querySelector('[data-ca-form]').onclick = () => ctx.form(selection.kind, id)
  }
  for (const link of inspector.querySelectorAll('[data-ca-related]'))
    link.onclick = () => ctx.select(connection(link.dataset.caRelated))
}

function drawNode(node, data, selected, writable) {
  const [kind, symbol] = types[node.kind]
  const parent = node.parent ? ' · ' + data.components[node.parent].title : ''
  return `<button type="button" class="ca-node" data-ca-node="${esc(node.id)}"
    title="${esc(node.title + ' · ' + node.id + parent)}" aria-pressed="${selected}" aria-label="${esc(kind + ' ' + node.title)}">
    <span class="ca-symbol">${icon(symbol, 18)}</span>
    <span class="ca-caption"><strong>${esc(node.title)}</strong><small>${esc(kind + parent)}</small></span>
    ${selected && writable ? `<span class="ca-resize" title="${uiText('Изменить размер')}"></span>` : ''}
  </button>`
}

function position(el, box) {
  el.classList.toggle('ca-short', box.height < 67)
  Object.assign(el.style, {
    left: box.x + 'px', top: box.y + 'px', width: box.width + 'px', height: box.height + 'px',
  })
}

// A single selectable arrow represents parallel calls. Both the inspector and the
// catalog still expose every individual connection, including its name and protocol.
function wires(ctx, links) {
  const groups = new Map()
  const { selection } = ctx
  const [module, step] = selection?.ref?.split('.') || []
  const path = ctx.data.modules[module]?.transitions?.[step]?.path || []
  for (const link of links) {
    const key = link.from + ':' + link.to
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key).push(link)
  }
  const result = []
  for (const group of groups.values()) {
    const { from, to } = group[0]
    const chosen = group.find((link) => selection?.kind === 'connection' && selection.id === link.id)
    const via = group.find((link) => path.includes(link.id))
    const link = chosen || via || group[0]
    const hot = chosen || via || (selection?.kind === 'component' && [from, to].includes(selection.id))
    const endpoints = ctx.data.components[from].title + ' → ' + ctx.data.components[to].title
    const descriptions = group.map((item) => [item.title, item.protocol].filter(Boolean).join(' · '))
    const title = [endpoints, ...descriptions].join('\n')
    const pill = `<button type="button" class="ca-edge ${hot ? 'ca-hot' : ''}" data-ca-edge="${esc(link.id)}"
      aria-label="${esc(title)}" aria-pressed="${!!chosen}">
      <i aria-hidden="true">${icon('link-2', 16)}${group.length > 1 ? group.length : ''}</i>
      <span>${esc(link.title)}</span>${group.length > 1 ? `<b>+${group.length - 1}</b>` : ''}
      ${link.protocol ? `<small>${esc(link.protocol)}</small>` : ''}</button>`
    const marker = hot ? 'ca-hot' : 'ca-plain'
    result.push({ from, to, pill, other: groups.has(to + ':' + from),
      wire: `<path class="${marker}" marker-end="url(#${marker})"/>` })
  }
  return result
}

function connectors(wires) {
  const markers = ['ca-plain', 'ca-hot'].map((key) =>
    `<marker id="${key}" markerWidth="7" markerHeight="7" refX="6" refY="3.5" orient="auto">
       <path class="${key}" d="M0 0L7 3.5L0 7Z"/></marker>`).join('')
  return `<svg class="ca-arrows" aria-hidden="true" width="1" height="1">
    <defs>${markers}</defs>${wires.map((w) => w.wire).join('')}</svg>
    ${wires.map((w) => w.pill).join('')}`
}

function route(wire, boxes) {
  const a = boxes.get(wire.from), b = boxes.get(wire.to)
  const ax = a.x + a.width / 2, ay = a.y + a.height / 2
  const bx = b.x + b.width / 2, by = b.y + b.height / 2
  const tx = bx < ax ? -1 : 1, ty = by < ay ? -1 : 1
  let d, x, y, available = 108
  if (wire.from === wire.to) {
    x = ax
    y = a.y + a.height + 28
    d = `M${ax - 44} ${y - 28}v30h88v-28`
  } else if (Math.abs(bx - ax) >= (a.width + b.width) / 2 + 18) {
    const start = ax + tx * a.width / 2, end = bx - tx * (b.width / 2 + 2)
    available = Math.max(42, Math.min(108, Math.abs(end - start) - 20))
    x = (start + end) / 2
    const offset = wire.other ? -16 * tx : 0
    y = (ay + by) / 2 + offset
    d = `M${start} ${ay + offset} C${x} ${ay + offset} ${x} ${by + offset} ${end} ${by + offset}`
  } else {
    const start = ay + ty * a.height / 2, end = by - ty * (b.height / 2 + 2)
    if (Math.abs(end - start) < 58 || wire.other) available = 52
    const offset = wire.other ? -34 * ty : 0
    x = (ax + bx) / 2 + offset
    y = (start + end) / 2
    d = `M${ax + offset} ${start} C${ax + offset} ${y} ${bx + offset} ${y} ${bx + offset} ${end}`
  }
  wire.path.setAttribute('d', d)
  const compact = available < 86
  wire.label.classList.toggle('ca-compact', compact)
  if (compact) wire.label.removeAttribute('title')
  else wire.label.title = wire.label.getAttribute('aria-label')
  wire.label.style.maxWidth = available + 'px'
  wire.label.style.left = x + 'px'
  wire.label.style.top = y + 'px'
}

function moveNode(ctx, next, rollback) {
  ctx.apply([{ op: 'placement', ...next }], component(next.id)).catch((error) => {
    rollback()
    ctx.notice(error.message)
  })
}

// Preview locally. Pointer capture keeps a drag intact outside the original box.
// A completed gesture is one undoable placement command even after many pointer moves.
function enableMovement(ctx, boxes, elements, routes, view, choosing) {
  let drag = null
  const paint = (box) => {
    boxes.set(box.id, box)
    position(elements.get(box.id), box)
    for (const wire of routes)
      if (wire.from === box.id || wire.to === box.id) route(wire, boxes)
  }
  const finish = (event) => {
    if (!drag || event.pointerId !== drag.pointer) return
    const { initial, current, node } = drag
    drag = null
    node.classList.remove('ca-moving')
    if (!current) return
    if (event.type !== 'pointerup') return paint(initial)
    // Suppress the synthetic click after pointerup, which would reopen the inspector.
    node.addEventListener('click', (e) => e.stopPropagation(), { once: true, signal: ctx.signal })
    if (differs(initial, current)) moveNode(ctx, current, () => paint(initial))
  }
  const vectors = new Map([['ArrowLeft', [-1, 0]], ['ArrowRight', [1, 0]], ['ArrowUp', [0, -1]], ['ArrowDown', [0, 1]]])
  for (const [id, node] of elements) {
    node.onpointerdown = (e) => {
      if (choosing() || e.button !== 0 || drag) return
      drag = { node, initial: boxes.get(id), pointer: e.pointerId, x: e.clientX, y: e.clientY,
        resize: e.target.classList.contains('ca-resize') }
      node.setPointerCapture(e.pointerId)
    }
    node.onpointermove = (e) => {
      if (!drag || e.pointerId !== drag.pointer) return
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y
      if (!drag.current && Math.hypot(dx, dy) < 4) return
      const [u, v] = drag.resize ? ['width', 'height'] : ['x', 'y']
      drag.current = { ...drag.initial,
        [u]: constrain(u, drag.initial[u] + dx / view.zoom),
        [v]: constrain(v, drag.initial[v] + dy / view.zoom) }
      node.classList.add('ca-moving')
      paint(drag.current)
    }
    node.onpointerup = node.onpointercancel = node.onlostpointercapture = finish
    node.onkeydown = (event) => {
      if (choosing() || !vectors.has(event.key) || event.ctrlKey || event.metaKey || event.altKey) return
      event.preventDefault()
      if (event.repeat || drag) return
      const [dx, dy] = vectors.get(event.key)
      const delta = event.shiftKey ? 1 : 8
      const box = boxes.get(id)
      const next = { ...box, x: constrain('x', box.x + dx * delta), y: constrain('y', box.y + dy * delta) }
      if (!differs(box, next)) return
      view.refocus = id
      moveNode(ctx, next, () => { view.refocus = null })
    }
  }
}

function emptyCanvas(writable) {
  const actions = ['actor', 'service', 'database'].map((key) =>
    `<button type="button" class="ec-btn" data-ca-empty="${key}">${icon(types[key][1], 16)}${types[key][0]}</button>`)
  return `<div class="ca-empty"><span>${icon('network', 28)}</span><h2>${uiText('Архитектура проекта')}</h2>
    ${writable ? `<p>${uiText('Перетащите компонент из палитры или выберите, с чего начать.')}</p>
      <div>${actions.join('')}</div>` : `<p>${uiText('Компонентов пока нет')}</p>`}</div>`
}

function controls(writable) {
  return `<div class="ca-toolbar">
    <div class="ca-zoom">
      <button type="button" data-ca-zoom="-1" title="${uiText('Уменьшить')}">${icon('minus', 15)}</button>
      <button type="button" data-ca-fit title="${uiText('Вписать')}" aria-label="${uiText('Вписать')}">
        <span></span>${icon('maximize', 14)}</button>
      <button type="button" data-ca-zoom="1" title="${uiText('Увеличить')}">${icon('plus', 15)}</button>
    </div>
    ${writable ? `<button type="button" class="ec-primary" data-ca-connect>${icon('git-fork', 16)}${uiText('Связать')}</button>
      <div class="ca-drawing" hidden><strong></strong>
        <button type="button" class="ec-link" data-ca-ends>${uiText('Выбрать из списка')}</button>
        <button type="button" data-ca-cancel title="${uiText('Отмена')}">${icon('x', 16)}</button>
      </div>` : ''}
  </div>`
}

function camera(ctx, view, boxes, elements) {
  const scroll = ctx.field.querySelector('.ca-scroll')
  const sheet = ctx.field.querySelector('.ca-sheet')
  const world = ctx.field.querySelector('.ca-world')
  const fit = ctx.field.querySelector('[data-ca-fit]')
  const all = [...boxes.values()]
  const w = Math.max(...all.map((box) => box.x + box.width)) + 28
  const h = Math.max(...all.map((box) => box.y + box.height)) + 48
  const selected = ctx.field.querySelector('[aria-pressed=true]')
  // Keep the description outside the scaled, clipped drawing. A selected
  // marker stays readable after the pointer leaves or keyboard focus moves.
  const detail = document.createElement('div')
  detail.className = 'ca-edge-detail'
  detail.hidden = true
  scroll.parentElement.append(detail)
  function describe() {
    const marker = world.querySelector('.ca-compact:hover') || world.querySelector('.ca-compact:focus') ||
      (selected?.classList.contains('ca-compact') && selected)
    detail.hidden = true
    if (!marker || !scroll.clientWidth) return
    const rect = marker.getBoundingClientRect()
    const area = scroll.getBoundingClientRect()
    if (rect.right < area.left || rect.left > area.right || rect.bottom < area.top || rect.top > area.bottom) return
    detail.textContent = marker.getAttribute('aria-label')
    detail.hidden = false
    const left = rect.left - area.left + (rect.width - detail.offsetWidth) / 2
    const top = rect.top - area.top - detail.offsetHeight - 7
    detail.style.left = Math.max(8, Math.min(left, area.width - detail.offsetWidth - 8)) + 'px'
    detail.style.top = scroll.offsetTop + (top >= 0 ? top : rect.bottom - area.top + 7) + 'px'
  }
  for (const marker of world.querySelectorAll('.ca-edge')) {
    marker.onmouseenter = marker.onmouseleave = marker.onfocus = marker.onblur = describe
  }
  let initial = true
  function resize() {
    if (!scroll.clientWidth || !scroll.clientHeight) return
    const scale = Math.min(1, scroll.clientWidth / w, scroll.clientHeight / h)
    const narrow = scroll.clientWidth < 500
    view.zoom = view.manual ?? Math.max(narrow ? .78 : .68, scale)
    world.classList.toggle('ca-overview', view.zoom < .88)
    fit.querySelector('span').textContent = Math.round(view.zoom * 100) + '%'
    world.style.transform = 'scale(' + view.zoom + ')'
    sheet.style.width = Math.floor(w * view.zoom) + 'px'
    sheet.style.height = Math.floor(h * view.zoom) + 'px'
    if (!initial) return describe()
    initial = false
    scroll.scrollTo(view.x || 0, view.y || 0)
    const center = narrow && selected?.hasAttribute('data-ca-edge')
    selected?.scrollIntoView({ block: 'nearest', inline: center ? 'center' : 'nearest' })
    describe()
    if (view.refocus) {
      elements.get(view.refocus)?.focus({ preventScroll: true })
      view.refocus = null
    }
  }
  scroll.onscroll = () => {
    view.x = scroll.scrollLeft
    view.y = scroll.scrollTop
    describe()
  }
  fit.onclick = () => {
    view.manual = Math.min(1, scroll.clientWidth / w, scroll.clientHeight / h)
    resize()
  }
  for (const button of ctx.field.querySelectorAll('[data-ca-zoom]')) {
    button.onclick = () => {
      const halfX = scroll.clientWidth / 2, halfY = scroll.clientHeight / 2
      const centerX = (scroll.scrollLeft + halfX) / view.zoom
      const centerY = (scroll.scrollTop + halfY) / view.zoom
      view.manual = Math.max(.25, Math.min(2, view.zoom + Number(button.dataset.caZoom) * .1))
      resize()
      scroll.scrollTo(centerX * view.zoom - halfX, centerY * view.zoom - halfY)
    }
  }
  const observer = new ResizeObserver(resize)
  observer.observe(scroll)
  ctx.signal.addEventListener('abort', () => observer.disconnect(), { once: true })
  resize()
}

export function renderArchitectureCanvas(ctx) {
  const { data, selection, field, signal } = ctx
  if (!ctx.visible('analysis')) {
    ctx.palette.innerHTML = ctx.inspector.innerHTML = ''
    field.innerHTML = `<p class="ca-empty">${uiText('Нет доступа к аналитике')}</p>`
    return
  }
  const nodes = Object.values(data.components), links = Object.values(data.connections)
  const writable = ctx.writable('analysis')
  const view = ctx.ui.architecture ??= {}
  const boxes = layout(data, nodes, links)
  palette(ctx, nodes, links, writable, view)
  inspector(ctx, nodes, links, boxes, writable)
  const routes = wires(ctx, links)
  const cards = nodes.map((node) => drawNode(node, data,
    selection?.kind === 'component' && node.id === selection.id, writable)).join('')
  field.innerHTML = nodes.length
    ? `<div class="ca-stage ${writable ? 'ca-writable' : ''}">${controls(writable)}
      <div class="ca-scroll"><div class="ca-sheet"><div class="ca-world">
        ${connectors(routes)}${cards}</div></div></div></div>`
    : emptyCanvas(writable)
  const elements = new Map()
  for (const el of field.querySelectorAll('[data-ca-node]')) {
    elements.set(el.dataset.caNode, el)
    position(el, boxes.get(el.dataset.caNode))
  }
  const paths = field.querySelectorAll('.ca-arrows > path'), labels = field.querySelectorAll('[data-ca-edge]')
  routes.forEach((wire, i) => {
    wire.path = paths[i]
    wire.label = labels[i]
    route(wire, boxes)
  })
  if (nodes.length) camera(ctx, view, boxes, elements)

  let drawing = false, from = null
  const stage = field.querySelector('.ca-stage')
  function choose(active, start = null) {
    drawing = active
    from = start
    stage.classList.toggle('ca-choosing', active)
    for (const [id, button] of elements) button.classList.toggle('ca-start', id === from)
    field.querySelector('.ca-drawing').hidden = !active
    field.querySelector('.ca-drawing strong').textContent = from ? uiText('Выберите цель') : uiText('Выберите источник')
    field.querySelector('[data-ca-connect]').hidden = active
    field.querySelector('.ca-zoom').hidden = active
  }
  function click(event) {
    const target = event.target.closest('button')
    if (!target || target.disabled) return
    const { caNode, caCatalog, caEdge, caLink, caAdd, caEmpty } = target.dataset
    const id = caNode || caCatalog
    if (drawing) {
      if (target.hasAttribute('data-ca-cancel')) choose(false)
      else if (target.hasAttribute('data-ca-ends') || (from && id)) {
        const start = from || nodes[0].id
        choose(false)
        editConnection(ctx, nodes, start, id)
      } else if (id) {
        choose(true, id)
        if (caCatalog) ctx.panel('field')
      }
      return
    }
    if (id) {
      view.refocus = id
      ctx.select(component(id))
    }
    else if (caEdge || caLink) ctx.select(connection(caEdge || caLink))
    else if (writable && (caAdd || caEmpty)) editComponent(ctx, nodes, caAdd || caEmpty, vacant(boxes))
    else if (writable && target.hasAttribute('data-ca-connect')) choose(true)
  }
  field.addEventListener('click', click, { signal })
  ctx.palette.addEventListener('click', click, { signal })
  if (!writable) return
  document.addEventListener('keydown', (event) => {
    if (drawing && event.key === 'Escape') {
      event.preventDefault()
      event.stopPropagation()
      choose(false)
    }
  }, { signal, capture: true })
  enableMovement(ctx, boxes, elements, routes, view, () => drawing)
  ctx.palette.addEventListener('dragstart', (event) => {
    const add = event.target.closest('[data-ca-add]')
    if (!add || add.disabled || drawing) return
    event.dataTransfer.setData(source, add.dataset.caAdd)
    event.dataTransfer.effectAllowed = 'copy'
  }, { signal })
  field.addEventListener('dragover', (event) => {
    if (!event.dataTransfer.types.includes(source)) return
    event.preventDefault()
    event.dataTransfer.dropEffect = 'copy'
  }, { signal })
  field.addEventListener('drop', (event) => {
    const kind = event.dataTransfer.getData(source)
    if (!Object.hasOwn(types, kind) || drawing) return
    event.preventDefault()
    const sheet = field.querySelector('.ca-sheet')
    const rect = (sheet || field).getBoundingClientRect()
    const scale = sheet ? view.zoom : 1
    const x = constrain('x', (event.clientX - rect.left) / scale - width / 2)
    const y = constrain('y', (event.clientY - rect.top - (sheet ? 0 : 52)) / scale - height / 2)
    editComponent(ctx, nodes, kind, { x, y, width, height })
  }, { signal })
}
