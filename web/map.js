import { uiText } from './i18n.js'
import { icon, button, esc, statesLabel, edgesLabel, theme, tile } from './model.js'

const labels = new Map([
  ['Payment/Order', uiText('Списание')],
  ['Order/Seller', uiText('Оплата заказа')],
  ['Seller/Shipment', uiText('Сборка')],
  ['Shipment/Order', uiText('Вручение')],
  ['Order/Refund', uiText('Заявка')],
  ['Refund/Order', uiText('Результат')],
])
const prefs = { labels: true, status: true, grid: true }
const camera = { x: 0, y: 0, zoom: 1 }

export function overviewHeader(isMap, allowMap, href = '#/') {
  return `<div class="view-tools">
    ${
      allowMap
        ? `<div class="switch" aria-label="${uiText('Вид')}">
      <a href="${href}" aria-label="${uiText('Карта')}" title="${uiText('Карта')}" class="${isMap ? 'active' : ''}">${icon('workflow', 17)}<span>${uiText('Карта')}</span></a>
      <a href="#/list" aria-label="${uiText('Список')}" title="${uiText('Список')}" class="${!isMap ? 'active' : ''}">${icon('list', 17)}<span>${uiText('Список')}</span></a>
    </div>`
        : ''
    }
    ${
      isMap
        ? `<div class="layer-settings">
      <button class="layers" data-action="layers" aria-expanded="false">${icon('layers', 17)}<span>${uiText('Слои')}</span>${icon('chevron-down', 14)}</button>
      <div class="popover" hidden>${Object.entries({
        labels: uiText('Подписи связей'),
        status: uiText('Реализация'),
        grid: uiText('Сетка'),
      })
        .map(
          ([id, name]) =>
            `<label><input data-layer="${id}" type="checkbox" ${prefs[id] ? 'checked' : ''}>${name}</label>`,
        )
        .join('')}</div>
    </div>`
        : ''
    }
  </div>`
}

function node(mod) {
  const part = mod.edges.length ? (mod.ready / mod.edges.length) * 100 : 0
  return `<a class="node ${theme(mod.id)}" data-module="${mod.id}" href="#/module/${mod.id}">
    <div class="node-head">${tile(mod.id, 23)}<div><strong>${esc(mod.title)}</strong><code>${mod.id}</code></div>${icon('chevron-right', 16)}</div>
    <div class="node-meta">${statesLabel(mod.size)}<i></i>${edgesLabel(mod.edges.length)}</div>
    <div class="node-status"><div>${uiText('Реализовано')} <b>${mod.ready} <span>/ ${mod.edges.length}</span></b></div>
      <div class="bar"><span style="width:${part}%"></span></div></div>
  </a>`
}

// Position a fixed marketplace view. Every link still comes from a causal relation in the DSL.
function geometry(width, height, portrait) {
  const w = portrait ? 392 : Math.max(970, Math.min(width - 38, 1280))
  const h = portrait ? 630 : Math.max(548, Math.min(height - 50, 850))
  const a = portrait ? 95 : Math.max(145, w * 0.163)
  const x = w / 2,
    y = h / 2,
    b = portrait ? 82 : Math.max(101, h * 0.179)
  const c = w - a,
    d = h - b
  const positions = portrait
    ? { Payment: [a, b], Refund: [c, b], Order: [x, y], Seller: [a, d - 24], Shipment: [c, d - 24] }
    : { Payment: [a, b], Refund: [a, d], Order: [x, y], Seller: [c, b], Shipment: [c, d] }
  const half = portrait ? 84 : Math.min(125, Math.max(108, w * 0.107))
  const tall = portrait ? 64 : 78
  const l = half,
    t = prefs.status ? tall : portrait ? 41 : 49
  const midX = (a + x) / 2,
    midY = (y + b) / 2
  // Each wire has an orthogonal polyline and a label anchor.
  function elbow(a, b, c, d, offset = (a + c) / 2) {
    return [
      [
        [a, b],
        [offset, b],
        [offset, d],
        [c, d],
      ],
      [offset, (b + d) / 2],
    ]
  }
  const lines = portrait
    ? {
        'Payment/Order': [
          [
            [a, b + t],
            [a, midY],
            [x - 51, midY],
            [x - 51, y - t],
          ],
          [a, midY - 19],
        ],
        'Order/Refund': [
          [
            [x + 8, y - t],
            [x + 8, midY - 39],
            [c - 48, midY - 39],
            [c - 48, b + t],
          ],
          [x + 11, midY + 6],
        ],
        'Refund/Order': [
          [
            [c + 22, b + t],
            [c + 22, midY + 21],
            [x + 55, midY + 21],
            [x + 55, y - t],
          ],
          [c + 26, midY - 10],
        ],
        'Order/Seller': [
          [
            [x - 42, y + t],
            [x - 42, y + 102],
            [a, y + 102],
            [a, d - 24 - t],
          ],
          [a + 8, y + 103],
        ],
        'Shipment/Order': [
          [
            [c, d - 24 - t],
            [c, y + 102],
            [x + 42, y + 102],
            [x + 42, y + t],
          ],
          [c - 8, y + 103],
        ],
        'Seller/Shipment': [
          [
            [a, d - 24 + t],
            [a, h - 15],
            [c, h - 15],
            [c, d - 24 + t],
          ],
          [x, h - 15],
        ],
      }
    : {
        'Payment/Order': elbow(a + l, b, x - l, y - 28, midX),
        'Order/Seller': elbow(x + l, y - 28, c, b, w - midX),
        'Seller/Shipment': [
          [
            [c, b + t],
            [c, d - t],
          ],
          [c, y],
        ],
        'Shipment/Order': elbow(c - l, d, x + l, y + 28, w - midX),
        'Refund/Order': [
          [
            [a, d - t],
            [a, y + 28],
            [x - l, y + 28],
          ],
          [(a + x - l) / 2, y + 28],
        ],
        'Order/Refund': [
          [
            [x, y + t],
            [x, d],
            [a + l, d],
          ],
          [(a + l + x) / 2, d],
        ],
      }
  return { w, h, positions, lines, half, t }
}

function rounded(points) {
  let path = 'M' + points[0].join(' ')
  for (let i = 1; i < points.length - 1; i++) {
    const [x, y] = points[i],
      [u, v] = points[i - 1],
      [a, b] = points[i + 1]
    const lenA = Math.hypot(u - x, v - y),
      lenB = Math.hypot(a - x, b - y)
    const r = Math.min(20, lenA / 2, lenB / 2)
    if (!r) continue
    path += ` L${x + ((u - x) * r) / lenA} ${y + ((v - y) * r) / lenA} Q${x} ${y} ${x + ((a - x) * r) / lenB} ${y + ((b - y) * r) / lenB}`
  }
  return path + ' L' + points.at(-1).join(' ')
}

function wires(model, g) {
  const arrows = [],
    titles = []
  for (const [key, link] of model.links) {
    if (!Object.hasOwn(g.lines, key)) continue
    const [points, [x, y]] = g.lines[key]
    const [ax, ay] = points[0]
    arrows.push(`<g data-link="${key}"><path d="${rounded(points)}" marker-end="url(#end)"></path>
      <circle cx="${ax}" cy="${ay}" r="3.7"></circle></g>`)
    titles.push(`<button class="wire-name" data-link="${key}" style="left:${x}px;top:${y}px" data-wire="${key}"
      title="${uiText('События ·')} ${[...link.events].join(', ')}">${labels.get(key)}</button>`)
  }
  return `<svg class="wires" width="${g.w}" height="${g.h}" aria-hidden="true">
    <defs><marker id="end" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="10" markerHeight="10" markerUnits="userSpaceOnUse" orient="auto-start-reverse"><path fill="#8a9ab2" d="M1 0 L10 5 1 10 3 5Z"/></marker></defs>
    ${arrows.join('')}</svg>${titles.join('')}`
}

export function mountMap(main, model) {
  if (model.source?.access.code === 'none') {
    prefs.status = false
    main.querySelector('[data-layer=status]').closest('label').hidden = true
  }
  main.insertAdjacentHTML(
    'beforeend',
    `<div class="canvas" aria-label="${uiText('Схема связей')}">
    <div class="world"><div class="nodes">${model.modules.map(node).join('')}</div><div class="connections"></div></div>
    <div class="zoom">${button('minus', 'minus', uiText('Отдалить'))}<button data-action="reset" title="${uiText('Исходный масштаб')}" id="amount"></button>${button('plus', 'plus', uiText('Приблизить'))}<i></i>${button('fit', 'scan', uiText('Вписать карту в экран'), 19)}</div>
    <div class="mini" aria-hidden="true"></div>
  </div>`,
  )
  const $ = (sel) => main.querySelector(sel)
  const area = $('.canvas'),
    world = $('.world'),
    slider = $('.mini')
  const nodes = [...main.querySelectorAll('.node')]
  let base, g, width, height, factor, drag, isMobile
  function move() {
    const s = base * camera.zoom
    const limitX = Math.max(0, (g.w * s - width) / 2 + width * 0.34)
    const limitY = Math.max(0, (g.h * s - height) / 2 + height * 0.34)
    camera.x = Math.max(-limitX, Math.min(limitX, camera.x))
    camera.y = Math.max(-limitY, Math.min(limitY, camera.y))
    const dx = (width - g.w * s) / 2 + camera.x,
      dy = (height - g.h * s) / 2 + camera.y
    world.style.transform = `translate(${dx}px,${dy}px) scale(${s})`
    $('#amount').textContent = Math.round(camera.zoom * 100) + '%'
    $('[data-action=minus]').disabled = camera.zoom <= 0.55
    $('[data-action=plus]').disabled = camera.zoom >= 2.2
    const rect = slider.querySelector('i')
    slider.hidden = camera.zoom <= 1 && Math.abs(camera.x) + Math.abs(camera.y) < 5
    Object.assign(rect.style, {
      width: (width * factor) / s + 'px',
      height: (height * factor) / s + 'px',
      left: (-dx * factor) / s + 'px',
      top: (-dy * factor) / s + 'px',
    })
  }
  function layout() {
    width = area.clientWidth
    height = area.clientHeight - (width < 630 ? 73 : 53)
    if (width < 1 || height < 1) return
    isMobile = width < 630
    g = geometry(width, height, isMobile)
    base = Math.min(width / g.w, height / g.h, 1.08)
    world.classList.toggle('portrait', isMobile)
    world.classList.toggle('no-status', !prefs.status)
    world.classList.toggle('no-labels', !prefs.labels)
    main.classList.toggle('no-grid', !prefs.grid)
    Object.assign(world.style, { width: g.w + 'px', height: g.h + 'px' })
    $('.connections').innerHTML = wires(model, g)
    factor = 120 / g.w
    slider.style.height = g.h * factor + 18 + 'px'
    const dots = nodes.map((el) => {
      const id = el.dataset.module,
        [x, y] = g.positions[id]
      Object.assign(el.style, {
        left: x - g.half + 'px',
        top: y - g.t + 'px',
        width: g.half * 2 + 'px',
        height: g.t * 2 + 'px',
      })
      return `<b class="${theme(id)}" style="left:${(x - g.half) * factor}px;top:${(y - g.t) * factor}px;width:${g.half * 2 * factor}px;height:${g.t * 2 * factor}px"></b>`
    })
    slider.innerHTML = `<div style="width:120px;height:${g.h * factor}px">${dots.join('')}<i></i></div>`
    move()
  }
  function zoom(to, x = width / 2, y = height / 2) {
    const value = Math.min(2.2, Math.max(0.55, to))
    const ratio = value / camera.zoom
    camera.x = (x - width / 2) * (1 - ratio) + camera.x * ratio
    camera.y = (y - height / 2) * (1 - ratio) + camera.y * ratio
    camera.zoom = value
    move()
  }
  function fit() {
    Object.assign(camera, { x: 0, y: 0, zoom: 1 })
    move()
  }
  for (const el of nodes) {
    function highlight(on) {
      for (const item of world.querySelectorAll('[data-link]')) {
        item.classList.toggle('lit', on && item.dataset.link.split('/').includes(el.dataset.module))
      }
    }
    el.onmouseenter = el.onfocus = () => highlight(true)
    el.onmouseleave = el.onblur = () => highlight(false)
    el.ondragstart = () => false
  }
  function point(e) {
    const r = area.getBoundingClientRect()
    return [e.clientX - r.left, e.clientY - r.top]
  }
  area.addEventListener(
    'wheel',
    (e) => {
      if (e.ctrlKey || e.metaKey) return
      e.preventDefault()
      zoom(camera.zoom * Math.exp(-Math.sign(e.deltaY) * 0.1), ...point(e))
    },
    { passive: false },
  )
  area.onpointerdown = (e) => {
    if (e.button !== 0 || e.target.closest('button,a')) return
    const mini = e.target.closest('.mini')
    drag = { x: e.clientX, y: e.clientY, dx: camera.x, dy: camera.y, mini }
    area.setPointerCapture(e.pointerId)
    area.classList.add('dragging')
    if (mini) area.onpointermove(e)
  }
  area.onpointermove = (e) => {
    if (!drag || !area.hasPointerCapture(e.pointerId)) return
    if (drag.mini) {
      const r = slider.getBoundingClientRect()
      camera.x = ((r.left + r.width / 2 - e.clientX) / factor) * base * camera.zoom
      camera.y = ((r.top + r.height / 2 - e.clientY) / factor) * base * camera.zoom
    } else {
      camera.x = drag.dx + e.clientX - drag.x
      camera.y = drag.dy + e.clientY - drag.y
    }
    move()
  }
  area.onlostpointercapture = () => {
    drag = null
    area.classList.remove('dragging')
  }
  const popover = $('.popover')
  function open(on) {
    popover.hidden = !on
    $('.layers').setAttribute('aria-expanded', on)
  }
  $('.layers').onclick = () => open(popover.hidden)
  popover.onchange = (e) => {
    prefs[e.target.dataset.layer] = e.target.checked
    layout()
  }
  for (const [action, fn] of Object.entries({
    minus: () => zoom(camera.zoom - 0.15),
    plus: () => zoom(camera.zoom + 0.15),
    reset: fit,
    fit,
  })) {
    $('[data-action=' + action + ']').onclick = fn
  }
  const outside = (e) => {
    if (!e.target.closest('.layer-settings')) open(false)
  }
  const keyboard = (e) => {
    if (e.key === 'Escape') open(false)
  }
  document.addEventListener('click', outside)
  document.addEventListener('keydown', keyboard)
  const observer = new ResizeObserver(layout)
  observer.observe(area)
  layout()
  return () => {
    observer.disconnect()
    document.removeEventListener('click', outside)
    document.removeEventListener('keydown', keyboard)
  }
}
