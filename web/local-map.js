import { esc, icon } from './model.js'
import { uiText } from './i18n.js'

const symbol = (node) => ({
  actor: 'person',
  system: node.entry ? 'browser' : 'server',
  database: 'database',
  table: 'rows-3',
}[node.kind] || 'box')

const position = (r) => `left:${r.x}px;top:${r.y}px;width:${r.w}px;height:${r.h}px`
const center = (r) => ({ x: r.x + r.w / 2, y: r.y + r.h / 2 })
const clamp = (n, low, high) => Math.min(high, Math.max(low, n))
const label = (text) => `<span class="lm-label" title="${esc(text)}">${esc(text)}</span>`

// Keep one boundary per adjacent system. A sibling of the focused service,
// such as its own database, is nearer than the system containing them both.
function neighborhood(index, node) {
  const lineage = []
  for (let part = node; part; part = part.owner) lineage.unshift(part)
  const inside = new Map([[node.id, node]])
  function visit(item, branch) {
    inside.set(item.id, branch)
    for (const child of item.children) visit(child, branch)
  }
  for (const child of node.children) visit(child, child)
  const neighbors = new Map()
  const internal = new Map()
  const links = []
  for (const link of index.links) {
    const source = inside.get(link.source.id)
    const target = inside.get(link.target.id)
    if (!source && !target) continue
    links.push(link)
    if (source && target) {
      if (source === target || source === node || target === node) continue
      const key = source.id + '/' + target.id
      if (!internal.has(key)) internal.set(key, { source, target, links: [] })
      internal.get(key).links.push(link)
      continue
    }
    let peer = source ? link.target : link.source
    while (peer.owner && !lineage.includes(peer.owner)) peer = peer.owner
    if (!neighbors.has(peer)) neighbors.set(peer, { peer, in: [], out: [] })
    neighbors.get(peer)[source ? 'out' : 'in'].push(link)
  }
  return { lineage, inside, links, internal, neighbors: [...neighbors.values()] }
}

function content(model, area, state, node, depth, preferredRef) {
  const { show, allowed } = state
  const code = !!show.code && allowed.has('code')
  const sources = model.source?.sources || {}
  const steps = show.scenarios && state.scenario ? state.scenario.steps : []
  const active = show.scenarios || state.test ? state.active : new Set()
  const current = preferredRef || (show.scenarios && state.step?.ref)
  const selected = (refs) => [...refs].some((ref) => active.has(ref))
  const emphasis = (refs) => (refs.has(current) ? ' lm-current' : selected(refs) ? ' lm-active' : '')
  const rank = (refs) => {
    if (refs.has(current)) return -1
    const order = steps.find((step) => refs.has(step.ref))
    return order?.num ?? (selected(refs) ? 0 : Infinity)
  }
  const linkRefs = (links) => new Set(links.flatMap((link) => [...link.refs.keys()]))
  const stepButtons = (matches) => matches.map((step) => {
    const title = uiText('Шаг') + ' ' + step.num + ' · ' + model.data.triggers[step.edge.on].title
    return `<button type="button" class="lm-step" data-local-step="${esc(step.id)}"
      aria-label="${esc(title)}" title="${esc(title)}" aria-pressed="${step === state.step}">${step.num}</button>`
  }).join('')

  function card(child) {
    const items = []
    if (code && child.technology) items.push(esc(child.technology))
    if (child.children.length) items.push(uiText('Таблицы') + ' · ' + child.children.length)
    if (show.scenarios && child.scenarios.size) items.push(uiText('Сценарии') + ' · ' + child.scenarios.size)
    const related = steps.find((step) => step.ref === current && child.refs.has(step.ref))
    return `<button type="button" class="lm-node${emphasis(child.refs)}" data-local-node="${esc(child.id)}">
      <span class="lm-row"><i>${icon(symbol(child), 18)}</i>${label(child.title)}${state.riskBadge?.(child.id) || ''}${icon('chevron-right', 15)}</span>
      ${items.length ? `<span class="lm-meta">${items.join(' · ')}</span>` : ''}
      ${related ? `<span class="lm-context">${related.num} · ${esc(model.data.triggers[related.edge.on].title)}</span>` : ''}
    </button>`
  }

  function neighbor(group) {
    const links = [...group.in, ...group.out]
    const refs = linkRefs(links)
    const first = links.slice().sort((a, b) => rank(a.refs) - rank(b.refs))[0]
    const call = current && first.refs.get(current)
    const summary = code && depth >= 2 && call ? call : first.title
    const incoming = group.in.length, outgoing = group.out.length
    const direction = incoming && outgoing ? uiText('В обе стороны') : incoming ? uiText('Вход') : uiText('Выход')
    return `<button type="button" class="lm-neighbor${emphasis(refs)}" data-neighbor="${esc(group.peer.id)}"
      title="${esc(links.map((link) => link.title).join(' · '))}">
      <span class="lm-direction">${direction} · ${links.length}</span>
      <span class="lm-row">${icon(symbol(group.peer), 15)}${label(group.peer.title)}</span>
      <span class="lm-summary">${esc(summary)}</span>
    </button>`
  }

  function rows() {
    const methods = depth === 3
    if (methods && !code) return `<p class="lm-empty">${allowed.has('code')
      ? uiText('Включите слой «Код», чтобы увидеть обработчики.')
      : uiText('Нет доступа к коду.')}</p>`
    const groups = new Map()
    const files = new Set()
    function add(key, title, ref, text, binding) {
      if (!groups.has(key)) groups.set(key, { title, refs: new Set(), labels: new Set(), binding })
      const item = groups.get(key)
      if (ref) item.refs.add(ref)
      if (text) item.labels.add(text)
    }
    if (methods) {
      for (const [ref, binding] of Object.entries(model.data.implements)) {
        if (!area.inside.has(binding.at)) continue
        const title = binding.handler || ref
        const key = JSON.stringify([binding.at, title, binding.source])
        if (binding.source) files.add(binding.source)
        add(key, title, ref, Object.values(binding.calls || {}).join(' → '), binding)
      }
      // An artifact can have a source but no per-transition implementation.
      for (const path of node.files) {
        if (files.has(path)) continue
        const key = Object.keys(sources).find((key) => key.startsWith('artifact:') && sources[key] === path)
        add(path, path, null, null, { key, source: path })
      }
    } else {
      for (const link of area.links) {
        const endpoints = link.source.title + ' → ' + link.target.title
        if (!link.refs.size) add(link.id, link.title, null, endpoints)
        for (const [ref, call] of link.refs) {
          const title = (code && call) || link.title
          add(JSON.stringify([link.id, title]), title, ref, endpoints)
        }
      }
    }
    if (!groups.size) return `<p class="lm-empty">${methods
      ? uiText('Обработчики и файлы не привязаны.')
      : uiText('Связи не заданы.')}</p>`
    const ordered = [...groups.values()].sort((a, b) => rank(a.refs) - rank(b.refs))
    const tiles = ordered.map(({ title, refs, labels, binding }) => {
      const matches = steps.filter((step) => refs.has(step.ref))
      const first = refs.has(current) ? current : matches[0]?.ref || [...refs][0]
      // One handler may serve entirely different requests. Do not mix other
      // scenarios' calls into a highlighted row, even when the file is shared.
      const relevant = refs.has(current) ? [current] : matches.map((step) => step.ref)
      const calls = methods && relevant.length
        ? new Set(relevant.map((ref) => Object.values(model.data.implements[ref].calls || {}).join(' → ')))
        : labels
      const text = [...calls].filter(Boolean).join(' · ')
      const badges = stepButtons(matches)
      const attr = methods ? 'data-local-method' : 'data-local-call'
      let action = '', note = '', glyph = ''
      if (methods) {
        const key = first ? 'code:' + first : binding.key
        const available = key && binding.source && sources[key] === binding.source
        if (available) {
          action = `data-open-source="${esc(key)}"`
          glyph = icon('arrow-up-right', 15)
        }
        note = binding.source && title !== binding.source ? label(binding.source) : ''
        if (!available) note += `<span class="lm-gap">${binding.source
          ? uiText('Файл недоступен') : uiText('Нет привязки к файлу')}</span>`
      } else if (first && code) {
        action = 'data-local-deeper'
        glyph = icon('chevron-right', 15)
      }
      const tag = action ? 'button' : 'div'
      const inline = note && matches.length === 1 ? ' lm-inline' : ''
      return `<div class="lm-entry${emphasis(refs)}${inline}">
        <${tag} ${action ? 'type="button"' : ''} ${first ? `${attr}="${esc(first)}"` : ''} ${action} class="lm-open">
          <span class="lm-row">${icon(methods ? 'code-xml' : 'arrow-right', 15)}${label(title)}${glyph}</span>
          ${note ? `<span class="lm-source">${note}</span>` : ''}
          ${text ? label(text) : ''}
        </${tag}>
        ${badges ? `<div class="lm-steps">${badges}</div>` : ''}
      </div>`
    }).join('')
    return `<div class="lm-section">
        <span>${methods ? uiText('Реализация') : uiText('Связи')} · ${ordered.length}</span>
        <div class="lm-scroll" hidden>
          <button type="button" data-local-scroll="-1" aria-label="${uiText('Прокрутить вверх')}">${icon('chevron-down', 14)}</button>
          <span></span>
          <button type="button" data-local-scroll="1" aria-label="${uiText('Прокрутить вниз')}">${icon('chevron-down', 14)}</button>
        </div>
      </div>
      <div class="lm-list" tabindex="0">${tiles}</div>`
  }
  return { card, neighbor, rows, selected, linkRefs }
}

// Fixed slots in declaration order keep existing coordinates when a service is
// appended. The minimap uses these same world rectangles, including unmounted ones.
function layout(area, children, width, height) {
  const count = children.length
  const narrow = width < 540
  const side = narrow ? 88 : clamp(Math.floor(width * 0.19), 106, 170)
  const gap = narrow ? 20 : clamp(Math.floor(width * 0.07), 34, 72)
  const inner = clamp(width - (side + gap) * 2 - 26, narrow ? 228 : 242, 414)
  const large = count > 6
  const cols = large ? 8 : count > 3 && inner >= 344 ? 2 : 1
  const tile = large ? 232 : (inner - 28 - (cols - 1) * 20) / cols
  const panelWidth = large ? 28 + cols * (tile + 20) - 20 : inner
  const normal = large ? 1 : Math.min(1, width / (panelWidth + 2 * (12 + gap + side)))
  const panelHeight = count ? 42 + Math.ceil(count / cols) * 130 : clamp(height / normal - 36, 308, 526)
  const incoming = area.neighbors.filter((group) => group.in.length)
  const outgoing = area.neighbors.filter((group) => !group.in.length)
  const h = Math.max(panelHeight, Math.max(incoming.length, outgoing.length) * 130 - 24) + 24
  const panel = { x: 12 + gap + side, y: (h - panelHeight) / 2, w: panelWidth, h: panelHeight }
  const w = panelWidth + 2 * panel.x
  const cards = new Map()
  for (const [i, child] of children.entries()) {
    cards.set(child, {
      x: panel.x + 14 + (i % cols) * (tile + 20), y: panel.y + 60 + Math.floor(i / cols) * 130,
      w: tile, h: 94,
    })
  }
  const neighbors = new Map()
  for (const column of [incoming, outgoing]) {
    column.forEach((group, i) => {
      const row = i - (column.length - 1) / 2
      neighbors.set(group, {
        x: column === incoming ? 12 : w - side - 12,
        y: large ? 54 + i * 130 : h / 2 + row * 130 - 53, w: side, h: 106,
      })
    })
  }
  return { w, h, panel, neighbors, cards, large, normal }
}

function wires(area, scene, parts) {
  const { w, h, panel, neighbors, cards } = scene
  const paths = []
  function arrow(d, links, attrs = '') {
    const active = parts.selected(parts.linkRefs(links))
    const color = active ? 'route' : 'regular'
    const title = links.map((item) => item.title).join(' · ')
    paths.push(`<path class="lm-${color}" d="${d}" ${attrs} marker-end="url(#lm-${color})"><title>${esc(title)}</title></path>`)
  }
  for (const [group, rect] of neighbors) {
    const left = rect.x < panel.x
    const a = left ? rect.x + rect.w : rect.x
    const b = left ? panel.x : panel.x + panel.w
    const m = (a + b) / 2
    const y = center(rect).y
    const end = clamp(y, panel.y + 26, panel.y + panel.h - 26)
    const adj = group.in.length && group.out.length ? 9 : 0
    const id = esc(group.peer.id)
    if (group.in.length) arrow(`M${a} ${y - adj}C${m} ${y - adj} ${m} ${end - adj} ${b} ${end - adj}`,
      group.in, `data-local-in="${id}"`)
    if (group.out.length) arrow(`M${b} ${end + adj}C${m} ${end + adj} ${m} ${y + adj} ${a} ${y + adj}`,
      group.out, `data-local-out="${id}"`)
  }
  for (const { source, target, links } of area.internal.values()) {
    const a = cards.get(source), b = cards.get(target)
    if (!a || !b) continue
    const from = center(a), to = center(b)
    if (a.x === b.x && Math.abs(a.y - b.y) === 130) {
      const sign = Math.sign(b.y - a.y)
      const x = from.x - 10 * sign
      arrow(`M${x} ${from.y + sign * a.h / 2}V${to.y - sign * b.h / 2}`, links)
      if (!scene.large) paths.push(`<text x="${x + 20 * sign}" y="${(from.y + to.y) / 2 + 4}"
        text-anchor="${sign > 0 ? 'start' : 'end'}">${uiText('Связи')} · ${links.length}</text>`)
    } else if (a.y === b.y && Math.abs(a.x - b.x) === a.w + 20) {
      const sign = Math.sign(b.x - a.x)
      arrow(`M${from.x + sign * a.w / 2} ${from.y}H${to.x - sign * b.w / 2}`, links)
    } else {
      const lane = b.x - 10
      arrow(`M${from.x} ${a.y + a.h}v12H${lane}V${to.y}H${b.x}`, links)
    }
  }
  return `<svg class="lm-wires" width="${w}" height="${h}" aria-hidden="true">
    <defs>${['route', 'regular'].map((key) => `<marker id="lm-${key}" markerWidth="8" markerHeight="8"
      refX="7" refY="4" orient="auto" markerUnits="userSpaceOnUse"><path class="lm-${key}" d="M0 0L7 4L0 8Z"/></marker>`).join('')}</defs>
    ${paths.join('')}</svg>`
}

function header(lineage) {
  return `<div class="lm-path">
    <button type="button" data-local-back title="${uiText('Назад')} (Esc)" aria-label="${uiText('Назад')}">${icon('arrow-left', 16)}</button>
    <button type="button" data-local-exit title="${uiText('Карта продукта')}" aria-label="${uiText('Карта продукта')}">
      ${icon('map', 15)}<span>${uiText('Обзор')}</span></button>
    ${lineage.map((part, i) => icon('chevron-right', 13) +
      (i === lineage.length - 1
        ? `<strong>${label(part.title)}</strong>`
        : `<button type="button" data-local-parent="${esc(part.id)}">${label(part.title)}</button>`)).join('')}
  </div>`
}

function controls(depth) {
  const button = (n, glyph, title) =>
    `<button type="button" data-local-zoom="${n}" title="${title}" aria-label="${title}">${icon(glyph, 16)}</button>`
  return `<div class="lm-footer">
    <svg data-minimap tabindex="0" role="group" aria-label="${uiText('Мини-карта')}" preserveAspectRatio="none"></svg>
    <div class="lm-dock">
      ${button(-1, 'minus', uiText('Отдалить'))}
      <div class="lm-levels">${[uiText('Сервисы'), uiText('Данные'), uiText('Вызовы')].map((name, i) =>
        `<button type="button" data-local-level="${i+1}" aria-pressed="${depth === i+1}">${name}</button>`).join('')}</div>
      ${button(1, 'plus', uiText('Приблизить'))}
    </div>
    <button type="button" class="lm-fit" data-local-fit title="${uiText('Вписать карту (F)')}" aria-label="${uiText('Вписать карту')}">
      ${icon('scan', 16)}<span>${uiText('Вписать')}</span></button>
  </div>`
}

export function mountLocalMap(host, { model, index, state, node, depth, camera, anchor, focus, back, exit, inspect, select }) {
  const area = neighborhood(index, node)
  const parts = content(model, area, state, node, depth, anchor?.ref)
  const children = depth < 3 ? node.children : []
  const controller = new AbortController()
  const listen = (element, type, fn, options) =>
    element.addEventListener(type, fn, { ...options, signal: controller.signal })
  host.innerHTML = `<div class="lm-map${state.test ? ' lm-testing' : ''}" data-local-depth="${depth}">
    ${header(area.lineage)}
    <div class="lm-viewport" tabindex="0" role="group" aria-label="${esc(node.title)}">
      <div class="lm-space"><div class="lm-plane"></div></div>
    </div>${controls(depth)}</div>`
  const viewport = host.querySelector('.lm-viewport')
  const space = host.querySelector('.lm-space')
  const plane = host.querySelector('.lm-plane')
  const mini = host.querySelector('[data-minimap]')
  const mounted = new Map()
  let scene, visible, scale, padX, padY, width, height, frame
  const bounds = () => ({
    x: (viewport.scrollLeft - padX) / scale, y: (viewport.scrollTop - padY) / scale,
    w: width / scale, h: height / scale,
  })

  function refresh() {
    const view = bounds()
    const left = clamp(view.x, 0, scene.w), top = clamp(view.y, 0, scene.h)
    visible.setAttribute('x', left)
    visible.setAttribute('y', top)
    visible.setAttribute('width', Math.min(scene.w, view.x + view.w) - left)
    visible.setAttribute('height', Math.min(scene.h, view.y + view.h) - top)
    for (const [child, r] of scene.cards) {
      const show = r.x < view.x + view.w + 90 && r.x + r.w > view.x - 90 &&
                   r.y < view.y + view.h + 90 && r.y + r.h > view.y - 90
      if (show && !mounted.has(child)) {
        plane.insertAdjacentHTML('beforeend', parts.card(child))
        const el = plane.lastElementChild
        el.style.cssText = position(r)
        mounted.set(child, el)
      } else if (!show && mounted.has(child)) {
        mounted.get(child).remove()
        mounted.delete(child)
      }
    }
    camera.x = viewport.scrollLeft
    camera.y = viewport.scrollTop
    camera.scale = scale
  }

  function scroll(x, y) {
    viewport.scrollTo(x, y)
    refresh()
  }
  // Real padding on both edges lets the pointer stay fixed, even if a dimension
  // of the map is smaller than the viewport.
  function resize(scaleTo) {
    scale = scaleTo
    padX = Math.floor(width / 2)
    padY = Math.floor(height / 2)
    space.style.width = Math.ceil(scene.w * scale + 2 * padX) + 'px'
    space.style.height = Math.ceil(scene.h * scale + 2 * padY) + 'px'
    plane.style.transform = `translate(${padX}px, ${padY}px) scale(${scale})`
  }
  function fit() {
    resize(Math.min(1, width / scene.w, height / scene.h))
    scroll(scene.w * scale / 2, scene.h * scale / 2)
  }

  function render() {
    if (!viewport.clientWidth || !viewport.clientHeight) return
    if (viewport.clientWidth === width && viewport.clientHeight === height) return
    width = viewport.clientWidth
    height = viewport.clientHeight
    const initial = !scene
    scene = layout(area, children, width, height)
    const { w, h, panel } = scene
    mounted.clear()
    plane.style.cssText = `width:${w}px;height:${h}px`
    plane.innerHTML = `<section class="lm-panel" style="${position(panel)}">
        <div class="lm-title">
          <button type="button" data-local-info="${esc(node.id)}" data-local-node="${esc(node.id)}">
            ${icon(symbol(node), 18)}${label(node.title)}${icon('info', 15)}</button>
          ${children.length ? `<b>${children.length}</b>` : ''}
        </div>
        ${children.length ? '' : parts.rows()}
      </section>
      ${wires(area, scene, parts)}
      ${[...scene.neighbors].map(([group, rect]) =>
        `<div class="lm-side" style="${position(rect)}">${parts.neighbor(group)}</div>`).join('')}`
    const rect = (r, id) => `<rect ${id ? `data-mini-node="${esc(id)}"` : ''}
      x="${r.x}" y="${r.y}" width="${r.w}" height="${r.h}" rx="7"/>`
    mini.setAttribute('viewBox', `0 0 ${w} ${h}`)
    mini.innerHTML = rect(panel) + [...scene.neighbors.values()].map((r) => rect(r)).join('') +
      [...scene.cards].map(([child, r]) => rect(r, child.id)).join('') + '<rect data-viewport rx="3"/>'
    visible = mini.querySelector('[data-viewport]')
    resize(camera.scale || scene.normal)
    if (initial && Number.isFinite(camera.x) && Number.isFinite(camera.y)) {
      scroll(camera.x, camera.y)
    } else if (scene.large) {
      scroll(initial ? padX : camera.x, initial ? padY : camera.y)
    } else {
      const box = viewport.getBoundingClientRect()
      const x = initial && anchor ? clamp(anchor.x - box.left, 0, width) : padX
      const y = initial && anchor ? clamp(anchor.y - box.top, 0, height) : padY
      const keep = (size, span, pos) => size >= span ? span / 2
        : clamp(clamp(span / 2, pos - size / 2 + 26, pos + size / 2 - 26), size / 2, span - size / 2)
      // When the whole map fits, keep the focus region under the pointer
      // without cropping either adjacent column.
      const offsetX = keep(w * scale, width, x)
      const offsetY = keep(h * scale, height, y)
      scroll(padX + w * scale / 2 - offsetX, padY + h * scale / 2 - offsetY)
    }
    const list = plane.querySelector('.lm-list')
    if (list) {
      const key = [state.scenario?.id, state.step?.id, state.test?.id, state.show.code].join('/')
      const current = list.querySelector('.lm-current')
      if (camera.selection === key) list.scrollTop = camera.list || 0
      else if (current) list.scrollTop = current.offsetTop - 3
      camera.selection = key
      const pager = plane.querySelector('.lm-scroll')
      pager.hidden = list.scrollHeight <= list.clientHeight
      const [up, down] = pager.querySelectorAll('button')
      const counter = pager.querySelector('span')
      const rows = [...list.children]
      function updateList() {
        camera.list = list.scrollTop
        if (pager.hidden) return
        const bottom = list.scrollTop + list.clientHeight
        const first = rows.findIndex((item) => item.offsetTop + item.offsetHeight > list.scrollTop + 1)
        const end = rows.findIndex((item) => item.offsetTop >= bottom)
        counter.textContent = (first + 1) + '–' + (end < 0 ? rows.length : end)
        up.disabled = list.scrollTop < 1
        down.disabled = bottom >= list.scrollHeight - 1
      }
      updateList()
      listen(list, 'scroll', updateList)
    }
  }

  function magnify(amount, event) {
    const rect = viewport.getBoundingClientRect()
    const dx = event ? event.clientX - rect.left - padX : 0
    const dy = event ? event.clientY - rect.top - padY : 0
    const x = (viewport.scrollLeft + dx) / scale
    const y = (viewport.scrollTop + dy) / scale
    resize(clamp(scale * amount, Math.min(0.35, width / scene.w, height / scene.h), 2))
    scroll(x * scale - dx, y * scale - dy)
  }

  function drill(id, targetDepth, event, ref) {
    const point = event && event.clientX ? { x: event.clientX, y: event.clientY } : null
    focus(id, targetDepth, ref ? { ...point, ref } : point)
  }

  function change(targetDepth, event) {
    if (targetDepth === depth) return
    if (targetDepth < 1 || targetDepth > 3) return magnify(targetDepth < 1 ? 0.8 : 1.25, event)
    let target = node
    if (targetDepth === 1) target = area.lineage[0]
    else if (targetDepth > depth && node.kind === 'system' && children.length) {
      target = children.find((child) => state.step && child.refs.has(state.step.ref)) ||
        children.find((child) => parts.selected(child.refs)) || children[0]
    }
    drill(target.id, targetDepth, event)
  }

  function zoom(direction, event) {
    if ((direction > 0 && scale < scene.normal - 0.01) || (direction < 0 && scale > scene.normal + 0.01))
      return magnify(direction > 0 ? Math.min(1.25, scene.normal / scale) : Math.max(0.8, scene.normal / scale), event)
    if (event && direction > 0) {
      const child = event.target.closest('.lm-node')
      if (child) return drill(child.dataset.localNode, Math.min(3, depth + 1), event)
    }
    change(depth + direction, event)
  }

  listen(host, 'click', (event) => {
    const button = event.target.closest('button')
    if (!button) return
    const d = button.dataset
    if ('localBack' in d) return back()
    if ('localExit' in d) return exit()
    if ('localFit' in d) return fit()
    if ('localInfo' in d) return inspect(d.localInfo)
    if ('localLevel' in d) return change(+d.localLevel)
    if ('localZoom' in d) return zoom(+d.localZoom)
    if ('localScroll' in d) {
      const list = plane.querySelector('.lm-list')
      return list.scrollBy(0, +d.localScroll * (list.clientHeight - 45))
    }
    if ('localParent' in d) return drill(d.localParent, index.nodes.get(d.localParent).owner ? 2 : 1)
    if ('neighbor' in d) {
      const peer = index.nodes.get(d.neighbor)
      return peer.kind === 'actor' ? inspect(peer.id) : drill(peer.id, peer.owner ? 2 : 1)
    }
    if ('localNode' in d) return drill(d.localNode, Math.min(depth + 1, 3), event)
    if ('localStep' in d) return select(d.localStep)
    if ('localDeeper' in d) return drill(node.id, 3, event, d.localCall)
  })
  listen(viewport, 'dblclick', (event) => {
    if (!event.target.closest('button,.lm-list')) zoom(1, event)
  })
  listen(viewport, 'wheel', (event) => {
    if (event.ctrlKey || event.shiftKey || !event.deltaY) return
    const list = event.target.closest('.lm-list')
    if (list && list.scrollHeight > list.clientHeight) return
    event.preventDefault()
    if (scene.large && !event.target.closest('.lm-node'))
      return magnify(Math.exp(clamp(-event.deltaY / 450, -0.3, 0.3)), event)
    zoom(Math.sign(-event.deltaY), event)
  }, { passive: false })

  listen(document, 'keydown', (event) => {
    if (event.ctrlKey || event.altKey || event.metaKey || document.querySelector('dialog[open]') ||
        event.target.closest('input, textarea, select, [contenteditable=true]')) return
    if (event.key === '+' || event.key === '=') zoom(1)
    else if (event.key === '-') zoom(-1)
    else if (['0', 'f', 'F', 'а', 'А'].includes(event.key)) fit()
    else if (host.contains(event.target) && event.key.startsWith('Arrow')) {
      const dx = Number(event.key === 'ArrowRight') - Number(event.key === 'ArrowLeft')
      const dy = Number(event.key === 'ArrowDown') - Number(event.key === 'ArrowUp')
      scroll(viewport.scrollLeft + dx * width / 3, viewport.scrollTop + dy * height / 3)
    } else return
    event.preventDefault()
  })

  let drag
  listen(viewport, 'pointerdown', (event) => {
    if (event.button || event.pointerType === 'touch' || event.target.closest('button,.lm-list')) return
    drag = { x: viewport.scrollLeft + event.clientX, y: viewport.scrollTop + event.clientY }
    viewport.setPointerCapture(event.pointerId)
    viewport.classList.add('lm-grabbing')
  })
  listen(viewport, 'pointermove', (event) => {
    if (drag) viewport.scrollTo(drag.x - event.clientX, drag.y - event.clientY)
  })
  listen(viewport, 'lostpointercapture', () => {
    drag = null
    viewport.classList.remove('lm-grabbing')
  })
  function jump(event) {
    const box = mini.getBoundingClientRect()
    const to = (ratio, size, pad) => size < 2 * pad ? size / 2 : clamp(ratio * size, pad, size - pad)
    scroll(to((event.clientX - box.left) / box.width, scene.w * scale, padX),
      to((event.clientY - box.top) / box.height, scene.h * scale, padY))
  }
  listen(mini, 'pointerdown', (event) => {
    if (event.button) return
    mini.setPointerCapture(event.pointerId)
    jump(event)
  })
  listen(mini, 'pointermove', (event) => {
    if (mini.hasPointerCapture(event.pointerId)) jump(event)
  })
  listen(viewport, 'scroll', () => {
    cancelAnimationFrame(frame)
    frame = requestAnimationFrame(refresh)
  })
  const observer = new ResizeObserver(render)
  observer.observe(viewport)
  render()
  if (document.activeElement === document.body) viewport.focus({ preventScroll: true })
  return () => {
    observer.disconnect()
    controller.abort()
    cancelAnimationFrame(frame)
    host.replaceChildren()
  }
}
