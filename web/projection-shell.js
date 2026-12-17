import { uiText } from './i18n.js'
import { esc, icon } from './model.js'
import { renderProjection } from './projections.js'

const views = new Map([
  ['functions', ['layers', uiText('Функции')]],
  ['architecture', ['network', uiText('Архитектура')]],
  ['scenarios', ['route', uiText('Сценарии')]],
  ['code', ['code-xml', uiText('Код')]],
  ['tests', ['flask-conical', uiText('Тесты')]],
])

export function canView(allowed, id) {
  return views.has(id) && (id === 'functions' || id === 'architecture' || allowed.has(id))
}

export function viewbar(state, hasArchitecture = true) {
  const tabs = [...views].filter(([id]) => (hasArchitecture || id !== 'architecture') && canView(state.allowed, id))
  return `<nav class="am-viewbar" aria-label="${uiText('Проекции карты')}">
    ${tabs.map(([id, [glyph, name]]) =>
      `<button type="button" data-view="${id}">${icon(glyph, 16)}${name}</button>`).join('')}
  </nav>`
}

export function pinnedSelection(model, { show, scenario, step, test }) {
  const parts = []
  if (show.scenarios && step)
    parts.push(`<button type="button" data-jump="step">${icon('route', 15)}
      <span>${step.num} · ${esc(model.data.triggers[step.edge.on].title)}</span></button>`)
  if (test) {
    const count = scenario.checks.filter((c) => c.bound.includes(test)).length
    parts.push(`<button type="button" data-jump="test">${icon('flask-conical', 15)}
      <span>${esc(test.id)}</span><b>${uiText('Связано')} ${count} ${uiText('из')} ${scenario.checks.length}</b></button>`)
  }
  return parts.join('')
}

export function projectionCanvas() {
  return `<div class="am-projection" tabindex="0" role="group" hidden></div>
    <div class="am-projection-tools" role="group" aria-label="${uiText('Масштаб карты')}" hidden>
      <button type="button" data-projection-zoom="-1" aria-label="${uiText('Отдалить')}">${icon('minus', 16)}</button>
      <output></output>
      <button type="button" data-projection-zoom="1" aria-label="${uiText('Приблизить')}">${icon('plus', 16)}</button>
      <button type="button" data-projection-zoom="0" aria-label="${uiText('Вписать карту')}">${icon('scan', 16)}</button>
    </div>`
}

// Camera positions belong to this mounted project version, never to its DSL.
export function projectionCameras(page, model, index, links, state) {
  const cameras = new Map()
  const viewport = page.querySelector('.am-projection')
  const controls = page.querySelector('.am-projection-tools')
  let camera, sheet

  function remember() {
    if (camera) Object.assign(camera, { x: viewport.scrollLeft, y: viewport.scrollTop })
  }
  function place() {
    if (!camera) return
    sheet.style.width = viewport.clientWidth + 'px'
    sheet.style.zoom = camera.scale
    controls.querySelector('output').textContent = Math.round(camera.scale * 100) + '%'
    viewport.scrollTo(camera.x, camera.y)
  }
  function zoom(delta) {
    if (!camera) return
    remember()
    const old = camera.scale
    if (delta) {
      camera.scale = Math.min(2, Math.max(0.45, old * 1.2 ** delta))
      camera.x = (camera.x + viewport.clientWidth / 2) * camera.scale / old - viewport.clientWidth / 2
      camera.y = (camera.y + viewport.clientHeight / 2) * camera.scale / old - viewport.clientHeight / 2
    } else {
      camera.x = camera.y = 0
      camera.scale = Math.min(1, viewport.clientWidth / sheet.offsetWidth,
        viewport.clientHeight / Math.max(1, sheet.offsetHeight))
    }
    place()
  }
  function render() {
    remember()
    camera = sheet = null
    viewport.replaceChildren()
    const { view } = state
    controls.hidden = viewport.hidden = view === 'architecture'
    if (viewport.hidden) return
    viewport.setAttribute('aria-label', views.get(view)[1])
    if (state.allowed.has(view) && !state.show[view]) {
      controls.hidden = true
      viewport.innerHTML = `<div class="am-suppressed">
        ${icon(views.get(view)[0], 24)}
        <strong>${uiText('Слой скрыт')} · ${views.get(view)[1]}</strong>
        <button type="button" data-enable-layer="${view}">${uiText('Включить слой')}</button>
        <button type="button" data-p-view="architecture">${index.nodes.size ? uiText('К архитектуре') : uiText('Карта модулей')}</button></div>`
      return
    }
    if (!cameras.has(view)) cameras.set(view, { x: 0, y: 0, scale: 1 })
    camera = cameras.get(view)
    viewport.innerHTML = `<div class="am-projection-surface">${renderProjection(model, index, links, state)}</div>`
    sheet = viewport.firstElementChild
    place()
  }
  const observer = new ResizeObserver(() => {
    remember()
    place()
  })
  observer.observe(viewport)
  return { render, zoom, cleanup: () => observer.disconnect() }
}
