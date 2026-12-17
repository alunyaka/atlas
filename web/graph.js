import { uiText } from './i18n.js'
import { esc, tile, theme, icon, statesLabel, edgesLabel } from './model.js'

function describe(model, mod) {
  const nodes = mod ? Object.values(mod.states) : model.modules
  const edges = mod
    ? mod.edges.map(({ source, target, id, on, when }) => ({
        from: source,
        to: target,
        id,
        title: [model.data.triggers[on].title, when].filter(Boolean).join(' · '),
        label: id,
      }))
    : Array.from(model.links, ([id, { from, to, events }]) => {
        const names = Array.from(events, (key) => model.data.triggers[key].title)
        return {
          id,
          from,
          to,
          title: names.join(' · '),
          label: names[0] + (names.length > 1 ? ' +' + (names.length - 1) : ''),
        }
      })
  return { nodes, edges }
}

function card(item) {
  const { id, title, kind } = item
  const name = `<strong>${esc(title)}</strong><code>${esc(id)}</code>`
  const hint = esc(title + ' · ' + id)
  if (kind) {
    const badge =
      kind === 'initial'
        ? icon('circle-dot', 14) + uiText('Начало')
        : kind === 'final'
          ? icon('circle-check', 14) + uiText('Завершение')
          : ''
    return `<button type="button" class="g-card g-${esc(kind)}" title="${hint}" data-state="${esc(id)}" aria-pressed="false">
      ${badge ? `<span class="g-badge">${badge}</span>` : ''}${name}</button>`
  }
  const total = item.edges.length
  return `<a class="node g-card ${theme(id)}" data-module="${esc(id)}" title="${hint}" href="#/module/${esc(id)}" draggable="false">
    <div class="g-heading">${tile(id)}<div>${name}</div>${icon('chevron-right', 16)}</div>
    <div class="g-meta">${statesLabel(item.size)} · ${edgesLabel(total)}</div>
    <div class="g-status">${uiText('Реализовано')} <b>${item.ready} / ${total}</b></div>
    <div class="bar"><span style="width:${total ? (item.ready * 100) / total : 0}%"></span></div></a>`
}

function tag(edge, nodes, mod) {
  const { id, from, to, label, title } = edge
  const hint = esc(`${nodes.get(from).title} → ${nodes.get(to).title} · ${title}`)
  const attrs = `class="g-tag" title="${hint}" aria-label="${esc(label)} · ${hint}"`
  return mod
    ? `<a ${attrs} draggable="false" href="#/module/${esc(mod.id)}/${esc(id)}" data-transition="${esc(id)}"><code>${esc(label)}</code></a>`
    : `<button type="button" ${attrs} data-wire="${esc(id)}"><span>${esc(label)}</span></button>`
}

// Choose a rectangular footprint close to the viewport aspect ratio. Leave
// nodes at readable size when no arrangement fits, and let the user pan.
function dimensions(w, h, count, states, hideCode) {
  if (!states && w < 560 && count >= 2 && count <= 4) {
    return {
      width: 176,
      height: hideCode ? 96 : 138,
      dx: 198,
      dy: hideCode ? 192 : 244,
      cols: 2,
      compact: true,
    }
  }
  const width = states ? 184 : 244
  const height = states ? 84 : hideCode ? 104 : 150
  const dx = width + (states ? 140 : 200)
  const dy = height + (states ? 72 : 110)
  let cols = 1,
    best = Infinity
  for (let n = 1; n <= count; n++) {
    const rows = Math.ceil(count / n)
    const cost =
      Math.max((width + (n - 1) * dx) / w, (height + (rows - 1) * dy) / h) *
      (1 + ((n * rows - count) / count) * 0.3)
    if (cost < best) {
      cols = n
      best = cost
    }
  }
  const rows = Math.ceil(count / cols)
  const stretchX = Math.min(states ? 80 : 150, Math.max(0, (w - width) / (cols - 1) - dx) * 0.55)
  const stretchY = Math.min(states ? 40 : 76, Math.max(0, (h - height) / (rows - 1) - dy) * 0.42)
  return { width, height, dx: cols > 1 ? dx + stretchX : dx, dy: rows > 1 ? dy + stretchY : dy, cols }
}

// A breadth-first seed keeps disconnected components together. Refine the
// grid by swapping nearby cells to favour short edges and forward flow.
function arrange(nodes, edges, cols, initial) {
  const info = new Map(nodes.map((n) => [n.id, { id: n.id, out: [], incoming: [] }]))
  for (const { from, to } of edges) {
    if (from === to) continue
    const a = info.get(from),
      b = info.get(to)
    a.out.push(b)
    b.incoming.push(a)
  }
  const roots = [...info.values()].sort((a, b) => a.incoming.length - b.incoming.length)
  const order = new Set(initial ? [info.get(initial)] : [])
  function visit(root) {
    const queue = [root]
    order.add(root)
    for (const v of queue) {
      for (const n of [...v.out, ...v.incoming]) {
        if (order.has(n)) continue
        queue.push(n)
        order.add(n)
      }
    }
  }
  if (initial) visit(info.get(initial))
  for (const root of roots) if (!order.has(root)) visit(root)
  const cells = [...order]
  cells.length = Math.ceil(cells.length / cols) * cols
  function place(i, v) {
    cells[i] = v
    if (v) {
      v.x = i % cols
      v.y = Math.floor(i / cols)
    }
  }

  function distance(a, b) {
    const dx = b.x - a.x,
      dy = b.y - a.y
    const length = Math.abs(dx) + Math.abs(dy)
    return (
      length +
      (dx < 0 ? 0.45 : 0) +
      (dy < 0 ? 0.45 : 0) +
      (length > 1 ? 1 : 0) +
      (Math.abs(dx) > 1 || Math.abs(dy) > 1 ? 1 : 0)
    )
  }
  function cost(v) {
    if (!v) return 0
    return v.out.reduce((s, n) => s + distance(v, n), 0) + v.incoming.reduce((s, n) => s + distance(n, v), 0)
  }
  let best,
    score = Infinity
  const rows = cells.length / cols
  const tries = nodes.length <= 40 ? 8 : 1
  for (let seed = 0; seed < tries; seed++) {
    // Start from rows, columns and interleaved rows to avoid local minima.
    const init = Array.from(order)
    if (seed >= 4)
      for (let k = 1; k + 1 < init.length; k += 2) [init[k], init[k + 1]] = [init[k + 1], init[k]]
    for (let i = 0; i < cells.length; i++) {
      const n = seed % 2 ? rows : cols
      const a = i % n,
        b = Math.floor(i / n)
      const c = seed & 2 && b % 2 ? n - 1 - a : a
      place(seed % 2 ? c * cols + b : b * cols + c, init[i])
    }
    for (let pass = 0; pass < 6; pass++) {
      let better = false
      for (let i = 1; i < cells.length; i++) {
        for (let j = i + 1; j < Math.min(cells.length, i + 48); j++) {
          const a = cells[i],
            b = cells[j]
          const old = cost(a) + cost(b)
          place(i, b)
          place(j, a)
          if (cost(a) + cost(b) < old - 0.01) better = true
          else {
            place(i, a)
            place(j, b)
          }
        }
      }
      if (!better) break
    }
    const total = cells.reduce((sum, node) => sum + cost(node), 0)
    if (total < score) {
      best = cells.slice()
      score = total
    }
  }
  best.forEach((n, i) => place(i, n))
  for (const node of info.values()) {
    node.x *= 2
    node.y *= 2
  }
  return info
}

function path(points) {
  let d = 'M' + points[0].join(' ')
  for (let i = 1; i < points.length - 1; i++) {
    const [x, y] = points[i],
      [a, b] = points[i - 1],
      [c, e] = points[i + 1]
    const r = Math.min(17, Math.hypot(a - x, b - y) / 2, Math.hypot(c - x, e - y) / 2)
    d += ` L${x + Math.sign(a - x) * r} ${y + Math.sign(b - y) * r} Q${x} ${y} ${x + Math.sign(c - x) * r} ${y + Math.sign(e - y) * r}`
  }
  return d + ' L' + points.at(-1).join(' ')
}

// Cards occupy the even/even cells. The intervening rows and columns form
// routing channels. Reserve one free cell per label, including return edges.
function route(positions, edges, grid) {
  const { width, height, dx, dy } = grid
  const reserved = new Set()
  const ways = new Map()
  const taken = new Set()
  const ends = new Map()
  function register(point, side, other) {
    const key = [point.x, point.y, side].join(',')
    if (!ends.has(key)) ends.set(key, [])
    const ports = ends.get(key)
    const port = { other, ports }
    ports.push(port)
    return port
  }
  function port([x, y], [u, v], node, other) {
    return register(node, [Math.sign(u - x), Math.sign(v - y)], x === u ? other.x : other.y)
  }
  function length({ from, to }) {
    const a = positions.get(from),
      b = positions.get(to)
    return Math.abs(a.x - b.x) + Math.abs(a.y - b.y)
  }
  for (const edge of [...edges].sort((a, b) => (length(a) || 3) - (length(b) || 3))) {
    const start = positions.get(edge.from),
      end = positions.get(edge.to)
    const { x, y } = start,
      { x: u, y: v } = end
    if (Math.abs(x - u) === 2 && Math.abs(y - v) === 2) {
      const label = [(x + u) / 2, (y + v) / 2]
      if (!reserved.has(label.join(','))) {
        reserved.add(label.join(','))
        edge.route = {
          label,
          pts: [
            [x, y],
            [u, v],
          ],
          diagonal: true,
        }
        continue
      }
    }
    const candidates = []
    function propose(...middle) {
      const pts = [[x, y], ...middle, [u, v]]
      const slots = []
      let score = 0
      const exits = []
      for (const [a, b] of [
        [pts[0], pts[1]],
        [pts.at(-1), pts.at(-2)],
      ]) {
        const exit = [...a, Math.sign(b[0] - a[0]), Math.sign(b[1] - a[1])].join(',')
        if (taken.has(exit)) score += 4
        exits.push(exit)
      }
      for (let i = 1; i < pts.length; i++) {
        const [a, b] = pts[i - 1],
          [c, d] = pts[i]
        for (let l = a, t = b; l !== c || t !== d;) {
          l += Math.sign(c - a)
          t += Math.sign(d - b)
          if (l === u && t === v) continue
          const key = l + ',' + t
          score += 1 + (ways.get(key) || 0) * 1.3 + (reserved.has(key) ? 6 : 0)
          slots.push([l, t])
        }
      }
      const free = slots.filter((p) => !reserved.has(p.join(',')))
      if (!free.length) return
      const label = free[Math.floor(free.length / 2)]
      candidates.push({ pts, label, score, slots, exits })
    }
    if (start === end) {
      for (const [a, b] of [
        [0, 1],
        [1, 0],
        [0, -1],
        [-1, 0],
      ])
        propose([x + a, y + b])
    } else {
      if (length(edge) === 2 && (!grid.compact || x === u)) propose()
      for (const dir of [-1, 1]) {
        const left = x + dir,
          top = y + dir
        if (x === u) propose([left, y], [left, v])
        else if (y === v) {
          if (!grid.compact || (y === 0) === (dir === -1)) propose([x, top], [u, top])
        } else {
          if (left === u - dir) propose([left, y], [left, v])
          if (top === v - dir) propose([x, top], [u, top])
          for (const s of [-1, 1]) {
            propose([left, y], [left, v + s], [u, v + s])
            propose([x, top], [u + s, top], [u + s, v])
          }
        }
      }
    }
    // A dense fan or repeated parallel edges may fill the adjacent channels.
    for (let radius = 3; !candidates.length; radius += 2) {
      if (start === end) propose([x + 1, y], [x + 1, y + radius], [x - 1, y + radius], [x - 1, y])
      else {
        const channel = x < u ? u + 1 : u - 1
        propose([x + 1, y], [x + 1, y + radius], [channel, y + radius], [channel, v])
      }
    }
    const best = candidates.sort((a, b) => a.score - b.score)[0]
    const { pts, label, slots } = best
    for (const slot of slots) {
      const key = slot.join(',')
      ways.set(key, (ways.get(key) || 0) + 1)
    }
    for (const exit of best.exits) taken.add(exit)
    reserved.add(label.join(','))
    edge.route = {
      pts,
      label,
      first: port(pts[0], pts[1], start, end),
      last: port(pts.at(-1), pts.at(-2), end, start),
    }
  }
  for (const ports of ends.values()) ports.sort((a, b) => a.other - b.other)
  const pixel = ([x, y]) => [(x * dx) / 2, (y * dy) / 2]
  function trim(points, port) {
    const { ports } = port
    const offsetIndex = ports.indexOf(port)
    const [x, y] = points[0],
      [u, v] = points[1]
    const horizontal = x !== u
    const side = horizontal ? 1 : 0
    const spacing = Math.min(46, ((horizontal ? height : width) - 28) / Math.max(1, ports.length - 1))
    const offset = (offsetIndex - (ports.length - 1) / 2) * spacing
    points[0] = [x + Math.sign(u - x) * (width / 2 + 2), y + Math.sign(v - y) * (height / 2 + 2)]
    points[0][side] += offset
    if (points.length > 2) points[1][side] += offset
  }
  for (const edge of edges) {
    const { pts, label, first, last } = edge.route
    const points = pts.map(pixel)
    if (edge.route.diagonal) {
      // A neighbouring diagonal can cross the empty corner directly.
      const fraction = Math.min((width - 2) / dx, (height - 2) / dy) / 2
      edge.points = points.map(([x, y], i) => [
        x + (points[1 - i][0] - x) * fraction,
        y + (points[1 - i][1] - y) * fraction,
      ])
      edge.anchor = pixel(label)
      continue
    }
    if (points.length === 3) points.splice(1, 0, [...points[1]])
    if (points.length === 2 && (first.ports.length > 1 || last.ports.length > 1))
      points.splice(1, 0, pixel(label), pixel(label))
    trim(points, first)
    points.reverse()
    trim(points, last)
    points.reverse()
    edge.points = points
    edge.anchor = pixel(label)
  }
}

let sequence = 0
export function mountGraph(container, model, mod = null, projection = null) {
  const { nodes, edges } = projection || describe(model, mod)
  const compact = !!mod || !!projection
  const byId = new Map(nodes.map((node) => [node.id, node]))
  const graph = document.createElement('div')
  graph.className = 'atlas-graph'
  container.append(graph)
  if (!nodes.length) {
    graph.innerHTML = `<p class="empty">${uiText('В проекте пока нет модулей')}</p>`
    return () => graph.remove()
  }
  const id = 'g-end-' + ++sequence
  const control = (name, label, body) =>
    `<button type="button" data-action="${name}" title="${label}" aria-label="${label}">${body}</button>`
  graph.innerHTML = `
    <div class="g-world">
      <svg class="g-wires" width="1" height="1" aria-hidden="true">
        <defs>
          ${['#879ab8', 'var(--blue)'].map((color, index) => `<marker id="${id}-${index}" viewBox="0 0 10 10" orient="auto" markerWidth="10" markerHeight="10" refX="9" refY="5" markerUnits="userSpaceOnUse"><path d="M0 0 L10 5 0 10 2 5Z" fill="${color}"/></marker>`).join('')}
        </defs>
        ${edges.map((edge) => `<g data-op="${esc(edge.op || '')}"><path/><circle r="3.3"/></g>`).join('')}
      </svg>
      ${nodes.map(projection?.card || card).join('')}
      ${edges.map((edge) => (projection ? projection.tag(edge) : tag(edge, byId, mod))).join('')}
    </div>
    <div class="g-controls" role="group" aria-label="${uiText('Масштаб схемы')}">
      ${control('minus', uiText('Отдалить'), icon('minus'))}
      ${control('reset', uiText('Исходный масштаб'), '100%')}
      ${control('plus', uiText('Приблизить'), icon('plus'))}
      <i></i>
      ${control('fit', uiText('Вписать схему в экран'), icon('scan', 19))}
    </div>`
  const world = graph.querySelector('.g-world')
  const controls = graph.querySelector('.g-controls')
  const [minus, reset, plus, fit] = controls.querySelectorAll('button')
  const cards = [...world.querySelectorAll('.g-card')]
  const tags = [...world.querySelectorAll('.g-tag')]
  const wires = [...world.querySelectorAll('.g-wires g')]
  let w, h, bounds, scale, fitScale, tx, ty, selected, hover
  function highlight() {
    const active = hover || selected
    const index = tags.indexOf(active)
    const node = nodes[cards.indexOf(active)]
    const near = new Set([node?.id])
    edges.forEach(({ from, to }, i) => {
      const lit = i === index || (node && (node.id === from || node.id === to))
      if (lit) {
        near.add(from)
        near.add(to)
      }
      for (const item of [tags[i], wires[i]]) {
        item.classList.toggle('g-lit', !!lit)
        item.classList.toggle('g-dim', !!active && !lit)
      }
      wires[i].firstElementChild.setAttribute('marker-end', `url(#${id}-${lit ? 1 : 0})`)
    })
    cards.forEach((card, i) => {
      card.classList.toggle('g-dim', !!active && !near.has(nodes[i].id))
      card.classList.toggle('g-lit', !!active && near.has(nodes[i].id))
      if (mod) card.setAttribute('aria-pressed', card === selected)
    })
  }
  const clamp = (n, min, max) => Math.min(max, Math.max(min, n))
  function update() {
    tx = clamp(tx, w * 0.32 - bounds.right * scale, w * 0.68 - bounds.left * scale)
    ty = clamp(ty, h * 0.32 - bounds.bottom * scale, h * 0.68 - bounds.top * scale)
    world.style.transform = `translate(${tx}px,${ty}px) scale(${scale})`
    if (mod) graph.style.touchAction = scale <= fitScale ? 'pan-y' : 'none'
    reset.textContent = Math.max(1, Math.round(scale * 100)) + '%'
    plus.disabled = scale >= 2
    minus.disabled = scale <= Math.min(0.5, fitScale)
  }
  function center(all) {
    scale = all
      ? fitScale
      : Math.max(graph.classList.contains('g-compact') ? 0.79 : 0.9, Math.min(1, fitScale))
    const { left, right, top, bottom } = bounds
    tx = Math.max((w - (right - left) * scale) / 2, 10) - left * scale
    if (!all && (right - left) * scale > w - 24 && left < 0) tx = Math.min(tx, w / 2)
    ty = Math.max((h - (bottom - top) * scale) / 2, 10) - top * scale
    update()
  }
  function zoom(value, x = w / 2, y = h / 2) {
    const target = clamp(value, Math.min(0.5, fitScale), 2)
    tx = x - ((x - tx) * target) / scale
    ty = y - ((y - ty) * target) / scale
    scale = target
    update()
  }
  function layout() {
    w = graph.clientWidth
    h = graph.clientHeight - 64
    if (w < 1 || h < 1) return
    const hiddenCode = !!container.closest('.hide-code') || model.source?.access?.code === 'none'
    graph.classList.toggle('g-no-code', hiddenCode)
    const grid = dimensions(Math.max(1, w - 24), Math.max(1, h - 24), nodes.length, compact, hiddenCode)
    const { width, height, dx, dy, cols } = grid
    graph.classList.toggle('g-compact', !!grid.compact)
    const positions = arrange(nodes, edges, cols, mod?.initial)
    route(positions, edges, grid)
    bounds = { left: Infinity, right: -Infinity, top: Infinity, bottom: -Infinity }
    function include(x, y, width, height) {
      bounds.left = Math.min(bounds.left, x - width / 2)
      bounds.right = Math.max(bounds.right, x + width / 2)
      bounds.top = Math.min(bounds.top, y - height / 2)
      bounds.bottom = Math.max(bounds.bottom, y + height / 2)
    }
    function place(el, x, y, width, height) {
      include(x, y, width, height)
      Object.assign(el.style, { left: x + 'px', top: y + 'px' })
    }
    cards.forEach((el, i) => {
      const { x, y } = positions.get(nodes[i].id)
      Object.assign(el.style, { width: width + 'px', height: height + 'px' })
      place(el, (x * dx) / 2, (y * dy) / 2, width, height)
    })
    edges.forEach(({ anchor, points }, i) => {
      const [x, y] = anchor
      for (const [a, b] of points) include(a, b, 0, 0)
      const tagWidth = grid.compact ? 162 : Math.min(compact ? 134 : 190, dx - width - 32)
      tags[i].style.maxWidth = tagWidth + 'px'
      const [line, dot] = wires[i].children
      line.setAttribute('d', path(points))
      dot.setAttribute('cx', points[0][0])
      dot.setAttribute('cy', points[0][1])
      place(tags[i], x, y, tagWidth, compact ? 30 : 48)
    })
    fitScale = Math.max(
      0.01,
      Math.min(1.13, (w - 24) / (bounds.right - bounds.left), (h - 24) / (bounds.bottom - bounds.top)),
    )
    center(!!projection)
  }
  function point(e) {
    const rect = graph.getBoundingClientRect()
    return { x: e.clientX - rect.left, y: e.clientY - rect.top }
  }
  minus.onclick = () => zoom(scale / 1.2)
  plus.onclick = () => zoom(scale * 1.2)
  fit.onclick = () => center(true)
  reset.onclick = () => center(false)
  graph.addEventListener(
    'wheel',
    (e) => {
      if (e.ctrlKey || e.metaKey || !e.deltaY) return
      e.preventDefault()
      const { x, y } = point(e)
      zoom(scale * Math.exp(-Math.sign(e.deltaY) * 0.12), x, y)
    },
    { passive: false },
  )
  const pointers = new Map()
  let dragged = false
  graph.onpointerdown = (e) => {
    if (e.button !== 0 || controls.contains(e.target)) return
    if (!pointers.size) dragged = false
    pointers.set(e.pointerId, point(e))
    e.target.setPointerCapture(e.pointerId)
  }
  graph.onpointermove = (e) => {
    const old = pointers.get(e.pointerId)
    if (!old) return
    const now = point(e)
    if (!dragged && pointers.size === 1 && Math.hypot(now.x - old.x, now.y - old.y) < 5) return
    dragged = true
    graph.classList.add('g-drag')
    pointers.set(e.pointerId, now)
    const other = Array.from(pointers.values()).find((p) => p !== now)
    if (other) {
      const distance = (p) => Math.max(1, Math.hypot(p.x - other.x, p.y - other.y))
      zoom((scale * distance(now)) / distance(old), other.x, other.y)
    } else {
      tx += now.x - old.x
      ty += now.y - old.y
      update()
    }
  }
  graph.onlostpointercapture = (e) => {
    pointers.delete(e.pointerId)
    if (!pointers.size) graph.classList.remove('g-drag')
  }
  graph.onclick = (e) => {
    if (controls.contains(e.target)) return
    if (dragged && e.detail) {
      e.preventDefault()
      e.stopPropagation()
      return
    }
    const card = e.target.closest('[data-state]')
    selected = card === selected ? null : card
    hover = null
    highlight()
  }
  for (const item of [...cards, ...tags]) {
    item.onpointerenter = (e) => {
      if (!pointers.size && e.pointerType !== 'touch') {
        hover = item
        highlight()
      }
    }
    item.onpointerleave = item.onblur = () => {
      if (hover === item) {
        hover = null
        highlight()
      }
    }
    item.onfocus = () => {
      if (pointers.size) return
      hover = item
      highlight()
      const x = parseFloat(item.style.left) * scale + tx
      const y = parseFloat(item.style.top) * scale + ty
      const padX = Math.min(w / 2, (item.offsetWidth * scale) / 2 + 12)
      const padY = Math.min(h / 2, (item.offsetHeight * scale) / 2 + 12)
      tx += clamp(x, padX, w - padX) - x
      ty += clamp(y, padY, h - padY) - y
      update()
    }
    item.onkeydown = (e) => {
      if (e.key === 'Escape') {
        selected = null
        hover = null
        highlight()
      }
    }
  }
  const observer = new ResizeObserver(layout)
  observer.observe(graph)
  layout()
  highlight()
  return () => {
    observer.disconnect()
    graph.remove()
  }
}
