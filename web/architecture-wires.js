import { esc } from './model.js'

// Anchor each end to a real DOM box, including when a system is expanding or
// the mobile layout stacks the same components vertically.
export function drawConnections(board, elements, bundles, state, level) {
  const bounds = board.getBoundingClientRect()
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
    const parts = elements.get(node.id).parentElement.querySelectorAll('.am-' + kind)
    const row = [...parts].find((part) => part.dataset.refs.split(' ').some((ref) => link.refs.has(ref)))
    return row ? box(row).cy : fallback
  }
  const groups = new Map()
  for (const b of bundles) {
    const id = [b.source.id, b.target.id].sort().join('/')
    if (!groups.has(id)) groups.set(id, [])
    groups.get(id).push(b)
  }
  const labelPositions = []
  let svg = `<defs>${['on', 'off', 'plain']
    .map(
      (k) => `<marker id="am-${k}" markerWidth="8" markerHeight="8"
    refX="7" refY="4" orient="auto" markerUnits="userSpaceOnUse"><path class="am-${k}" d="M0 0L8 4 0 8z"/></marker>`,
    )
    .join('')}</defs>`
  let tags = ''
  for (const [i, bundle] of bundles.entries()) {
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
    } else {
      x = Math.max(a.right, b.right) + 16
      y = (a.cy + b.cy) / 2
      d = `M${a.right} ${a.cy - 10} H${x} V${b.cy + 10} H${b.right + 3}`
    }
    svg += `<path class="am-wire am-${style}" d="${d}" marker-end="url(#am-${style})"/>`
    if (!level || !state.show.code || !calls.size) continue
    const names = [...calls]
    let text = names[0].split(' ')[0]
    if (names.length > 1) {
      if (names.every((n) => /^(GET|HEAD|POST|DELETE|PUT|PATCH|OPTIONS)\b/i.test(n))) text = 'HTTP'
      else if (names.every((n) => /^(SELECT|UPDATE|INSERT|DELETE|MERGE)\b/i.test(n))) text = 'SQL'
      else text = '×' + names.length
    }
    const sequence = level === 3 && active ? state.order.get(links[0].id) : null
    const width = horizontal
      ? Math.min(98, Math.max(46, Math.abs(b.cx - a.cx) - (a.w + b.w) / 2 - 4))
      : Math.min(112, Math.max(60, b.w / 2 - 8))
    if (labelPositions.some((p) => Math.abs(x - p.x) < (width + p.width) / 2 && Math.abs(y - p.y) < 32))
      continue
    labelPositions.push({ x, y, width })
    tags += `<button type="button" class="am-wire-label am-${style}" data-bundle="${i}"
      style="left:${x}px;top:${y}px;max-width:${width}px" title="${esc(names.join(' · '))}">${sequence ? '<b>' + sequence.join(', ') + '</b>' : ''}${esc(text)}</button>`
  }
  board.querySelector(':scope > svg').innerHTML = svg
  board.querySelector('.am-wires').innerHTML = tags
}
