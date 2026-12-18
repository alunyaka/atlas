import { esc } from './model.js'
import { focusStep } from './playback-focus.js'

// Anchor each end to a real DOM box, including when a system is expanding or
// the mobile layout stacks the same components vertically.
export function drawConnections(board, elements, bundles, state, level) {
  const bounds = board.getBoundingClientRect()
  focusStep(board, elements, state.playback, level)
  for (const el of board.querySelectorAll('.pb-endpoint')) el.classList.remove('pb-endpoint')
  // A call inside a collapsed container has no visible line. Keep its
  // nearest visible endpoint marked even when both ends collapse into one.
  if (state.playback && !level && state.step) {
    for (const el of elements.values()) {
      if (state.playback.roots.has(el.dataset.node)) el.classList.add('pb-endpoint')
    }
  }
  if (!bounds.width) return
  const boxes = new Map()
  function box(el) {
    if (!boxes.has(el)) {
      const r = el.getBoundingClientRect()
      const x = r.x - bounds.x,
        y = r.y - bounds.y
      boxes.set(el, {
        x,
        y,
        w: r.width,
        h: r.height,
        cx: x + r.width / 2,
        cy: y + r.height / 2,
        right: x + r.width,
        bottom: y + r.height,
      })
    }
    return boxes.get(el)
  }
  function endpoint(node) {
    const el = elements.get(node.id)
    if (node.kind === 'actor') return box(el.querySelector('i'))
    if (node.kind === 'table') return { ...box(el.closest('.am-component')), cx: box(el).cx }
    return box(el.parentElement)
  }
  function port(node, kind, link, fallback) {
    if (level !== 3 || !state.show[kind === 'action' ? 'scenarios' : 'code']) return fallback
    if (node.kind === 'actor' || node.kind === 'table') return fallback
    const parts = elements.get(node.id).parentElement.querySelectorAll(':scope > .am-items .am-' + kind)
    const row = [...parts].find(
      (part) => part.offsetHeight && part.dataset.refs.split(' ').some((ref) => link.refs.has(ref)),
    )
    return row ? box(row).cy : fallback
  }
  const groups = new Map()
  for (const b of bundles) {
    const id = [b.source.id, b.target.id].sort().join('/')
    if (!groups.has(id)) groups.set(id, [])
    groups.get(id).push(b)
  }
  const labelPositions = []
  const stacked = matchMedia('(max-width:760px)').matches
  const narrow = bounds.width <= 780 || board.querySelector('.am-roots').children.length >= 4
  const columns = stacked ? [] : [...board.querySelector('.am-roots').children].map(box)
  const obstacles = [...board.querySelectorAll('.am-component,.am-system-title')]
    .filter((el) => getComputedStyle(el).visibility !== 'hidden')
    .map(box)
  let svg = `<defs>${['on', 'off', 'plain']
    .map(
      (k) => `<marker id="am-${k}" markerWidth="8" markerHeight="8"
    refX="7" refY="4" orient="auto" markerUnits="userSpaceOnUse"><path class="am-${k}" d="M0 0L8 4 0 8z"/></marker>`,
    )
    .join('')}</defs>`
  let tags = '',
    routeWires = ''
  // Lay out route numbers before secondary labels, keeping original indices
  // so opening a label always resolves to the same connections.
  const ordered = [...bundles.entries()].sort(([, a], [, b]) => Number(b.active) - Number(a.active))
  for (const [i, bundle] of ordered) {
    const { source, target, active, links } = bundle
    const calls = active ? bundle.calls : bundle.allCalls
    const a = endpoint(source),
      b = endpoint(target)
    const group = groups.get([source.id, target.id].sort().join('/'))
    const n = group.length,
      offset = group.indexOf(bundle) - (n - 1) / 2
    const style = active ? 'on' : state.active.size ? 'off' : 'plain'
    let d, x, y
    const horizontal = a.right <= b.x || b.right <= a.x
    if (horizontal) {
      const right = a.cx < b.cx
      const start = right ? a.right : a.x,
        end = right ? b.x - 3 : b.right + 3
      const delta = Math.min(42, (Math.min(a.h, b.h) - 12) / n) * offset
      const anchor = Math.max(a.y + 10, Math.min(a.bottom - 10, b.cy))
      const from = port(source, 'action', links[0], anchor + delta)
      const to = port(target, 'method', links[0], b.cy + delta)
      x = (start + end) / 2
      y = (from + to) / 2
      d = `M${start} ${from} C${x} ${from} ${x} ${to} ${end} ${to}`
      // A link may skip a whole system. Use the outer margin instead of
      // drawing a dashed route across an unrelated service or its label.
      const lo = Math.min(start, end), hi = Math.max(start, end)
      const between = columns.filter(p => p.x > lo && p.right < hi)
      if (between.length) {
        const first = Math.min(...between.map(p => p.x))
        const last = Math.max(...between.map(p => p.right))
        const entry = (lo + first) / 2, exit = (hi + last) / 2
        const top = Math.min(...between.map(p => p.y)), bottom = Math.max(...between.map(p => p.bottom))
        const routeAbove = from + to < top + bottom
        const lane = routeAbove ? Math.max(6, top - 14) : Math.min(bounds.height - 6, bottom + 14)
        x = right ? entry : exit
        y = from + (lane - from) / 2
        d = `M${start} ${from} H${x} V${lane} H${right ? exit : entry} V${to} H${end}`
      }
    } else if (a.bottom <= b.y || b.bottom <= a.y) {
      const down = a.cy < b.cy
      const start = down ? a.bottom : a.y,
        end = down ? b.y - 3 : b.bottom + 3
      const shift = Math.min(145, Math.min(a.w, b.w) / n) * offset
      const from = (target.kind === 'table' ? b.cx : a.cx) + shift
      const to = (source.kind === 'table' ? a.cx : b.cx) + shift
      x = (from + to) / 2
      y = (start + end) / 2
      d = `M${from} ${start} C${from} ${y} ${to} ${y} ${to} ${end}`
      // On a stacked map, bypass intervening cards in the margin. Starting
      // the bend in the first gap also leaves room for the label there.
      if (
        stacked &&
        obstacles.some((p) => p.y >= Math.min(start, end) && p.bottom <= Math.max(start, end))
      ) {
        const left = from <= bounds.width / 2
        const lane = left ? 5 : bounds.width - 5
        const dest = left ? b.x - 2 : b.right + 2
        const entry = b.y + Math.min(b.h - 10, 15 + group.indexOf(bundle) * 12)
        x = from
        y = start + (down ? 22 : -22)
        d = `M${from} ${start} V${y} H${lane} V${entry} H${dest}`
      }
    } else {
      x = Math.max(a.right, b.right) + 16
      y = (a.cy + b.cy) / 2
      d = `M${a.right} ${a.cy - 10} H${x} V${b.cy + 10} H${b.right + 3}`
    }
    const current = state.step && state.show.scenarios && links.some(link =>
      state.playback?.wire ? link.id === state.playback.wire : link.refs.has(state.step.ref))
    const onStep = state.playback?.focus && state.step && links.some(link => link.refs.has(state.step.ref))
    const prominent = (current ? ' am-current' : '') + (onStep ? ' pb-step-wire' : '')
    const wire = `<path class="am-wire am-${style}${prominent}" d="${d}" marker-end="url(#am-${style})"/>`
    if (active) routeWires += wire
    else svg += wire
    if (!level || !state.show.code || !calls.size) continue
    if (state.test && !active) continue
    // At service scale show multiplicity, reserving protocols for calls.
    const multiple = !active && level < 3
    if (multiple && links.length < 2) continue
    const names = [...calls]
    let text = names[0].split(' ')[0]
    if (names.length > 1) {
      if (names.every((n) => /^(GET|HEAD|POST|DELETE|PUT|PATCH|OPTIONS)\b/i.test(n))) text = 'HTTP'
      else if (names.every((n) => /^(SELECT|UPDATE|INSERT|DELETE|MERGE)\b/i.test(n))) text = 'SQL'
      else text = '×' + names.length
    }
    if (multiple) text = String(links.length)
    const sequence = level === 3 && active ? state.order.get(links[0].id) : null
    const width = horizontal
      ? Math.min(98, Math.max(46, Math.abs(b.cx - a.cx) - (a.w + b.w) / 2 - 4))
      : Math.min(112, Math.max(60, b.w / 2 - 8))
    const height = sequence && narrow ? 40 : 30
    const collides = (at) =>
      labelPositions.some(
        (p) => Math.abs(x - p.x) < (width + p.width) / 2 && Math.abs(at - p.y) < (height + p.height) / 2,
      )
    if (stacked && !horizontal) {
      const start = Math.min(a.bottom, b.bottom),
        end = Math.max(a.y, b.y)
      const candidates = [y, start + 22, end - 22, ...obstacles.flatMap((p) => [p.y - 22, p.bottom + 22])]
      const slot = candidates
        .filter(
          (at) =>
            at >= start + 19 &&
            at <= end - 19 &&
            !obstacles.some((p) => at > p.y - 19 && at < p.bottom + 19) &&
            !collides(at),
        )
        .sort((u, v) => Math.abs(u - y) - Math.abs(v - y))[0]
      if (slot === undefined) continue
      y = slot
    } else if (collides(y)) {
      if (!sequence || !horizontal) continue
      // Several endpoints can have the same handler. Keep their labels in
      // the gutter, next to the line that leads to the shared handler.
      const slots = labelPositions.flatMap((p) => [
        p.y + (height + p.height) / 2,
        p.y - (height + p.height) / 2,
      ])
      const slot = slots
        .filter(
          (at) =>
            Math.abs(at - y) <= height * 2 &&
            at > height / 2 &&
            at < bounds.height - height / 2 &&
            !collides(at),
        )
        .sort((u, v) => Math.abs(u - y) - Math.abs(v - y))[0]
      if (slot === undefined) continue
      y = slot
    }
    if (!active && !stacked && obstacles.some(p => x + 12 > p.x && x - 12 < p.right &&
      y + 10 > p.y && y - 10 < p.bottom)) continue
    labelPositions.push({ x, y, width, height })
    const numbers = sequence?.map(number => {
      if (state.playback?.mode !== 'model') return number
      const active = state.playback.number === number ? ' class="pb-now"' : ''
      return `<span data-pb-number="${number}"${active}>${number}</span>`
    }).join(', ')
    tags += `<button type="button" class="am-wire-label am-${style}${prominent}" data-bundle="${i}"
      style="left:${x}px;top:${y}px;max-width:${width}px" title="${esc((multiple ? links.map(l => l.title) : names).join(' · '))}">${numbers ? '<b>' + numbers + '</b>' : ''}${esc(text)}</button>`
  }
  board.querySelector(':scope > svg').innerHTML = svg + routeWires
  board.querySelector('.am-wires').innerHTML = tags
}
