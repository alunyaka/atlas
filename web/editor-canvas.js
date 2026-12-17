import { uiText } from './i18n.js'
import { esc, icon } from './model.js'
import { renderArchitectureCanvas } from './canvas-architecture.js'
import { renderFlowCanvas } from './canvas-flow.js'
import { renderBindings } from './canvas-bindings.js'

const layers = { analysis: uiText('Аналитика'), code: uiText('Код'), tests: uiText('Тесты') }
const tabNames = { architecture: uiText('Архитектура'), flow: uiText('Сценарии') }
const panelNames = { palette: uiText('Каталог'), field: uiText('Холст'), inspector: uiText('Свойства') }

export function mountEditorCanvas(root, api) {
  const host = root.querySelector('.ed-canvas')
  const toolbar = root.querySelector('.ec-toolbar')
  const ui = {}
  const { source } = api
  const visible = (layer) => source.access?.[layer] !== 'none'
  const writable = Object.keys(layers).filter((layer) => api.writable(layer))
  const readonly = Object.keys(layers).filter((layer) => visible(layer) && !api.writable(layer))
  let controller, cleanup, selected, opened = false, tab = 'architecture'
  const selection = { architecture: null, flow: null }

  toolbar.innerHTML = `<div class="ec-tabs">${Object.entries(tabNames).map(([key, name]) =>
    `<button type="button" data-canvas-tab="${key}">${icon(key === 'architecture' ? 'network' : 'route', 16)}${name}</button>`).join('')}</div>
    <div class="ec-origins">
      ${writable.length ? `<span class="ec-rights">${uiText('Правка')} · ${writable.map((key) => layers[key]).join(', ')}</span>` : ''}
      ${readonly.map((key) => {
      const api = source.layers?.[key]?.source === 'api'
      return `<span ${api ? 'data-ec-api="' + key + '"' : ''} title="${uiText('Только чтение')}">
        ${icon('eye', 14)}${layers[key]}${api ? ' · API' : ''}</span>`
    }).join('')}</div>`
  host.innerHTML = `<div class="ec-panel-tabs">${Object.entries(panelNames).map(([key, name]) =>
    `<button type="button" data-ec-panel="${key}">${name}</button>`).join('')}</div>
    <div class="ec-panels"><aside class="ec-palette"></aside>
    <div class="ec-field"></div><aside class="ec-inspector"></aside></div>`
  const field = host.querySelector('.ec-field')
  const palette = host.querySelector('.ec-palette')
  const inspector = host.querySelector('.ec-inspector')
  function panel(name) {
    host.dataset.panel = name
    for (const button of host.querySelectorAll('[data-ec-panel]'))
      button.setAttribute('aria-pressed', button.dataset.ecPanel === name)
  }
  function release() {
    controller?.abort()
    cleanup?.()
    controller = cleanup = null
  }
  function draw() {
    if (!opened) return
    release()
    controller = new AbortController()
    for (const button of toolbar.querySelectorAll('[data-canvas-tab]'))
      button.setAttribute('aria-pressed', button.dataset.canvasTab === tab)
    host.querySelector('[data-ec-panel=field]').textContent = tab === 'flow' ? uiText('Маршрут') : uiText('Схема')
    host.dataset.view = tab
    selected = selection[tab]
    for (const element of [field, inspector, palette]) {
      element.replaceChildren()
      element.scrollTop = element.scrollLeft = 0
    }
    const ctx = {
      ui, selection: selected, data: api.read(), source, revision: api.currentRevision(), field, palette, inspector,
      dialog: api.dialog, notice: api.notice, writable: api.writable, visible,
      form: api.form, signal: controller.signal, panel,
      select(value) {
        selection[tab] = value
        panel('inspector')
        draw()
      },
      async apply(commands, next = selected) {
        await api.apply(commands)
        selection[tab] = next
        panel('field')
        draw()
      },
      bindings(container, context) { renderBindings(ctx, container, context) },
    }
    cleanup = tab === 'architecture' ? renderArchitectureCanvas(ctx) : renderFlowCanvas(ctx)
  }
  function switchView(next) {
    tab = next
    panel('field')
    draw()
  }
  for (const button of toolbar.querySelectorAll('[data-canvas-tab]'))
    button.onclick = () => switchView(button.dataset.canvasTab)
  for (const button of host.querySelectorAll('[data-ec-panel]'))
    button.onclick = () => panel(button.dataset.ecPanel)

  return {
    get active() { return opened },
    get selection() { return selected || (tab === 'flow' ? ui.flowSelection : null) },
    open(initial) {
      opened = true
      root.dataset.canvas = 'true'
      host.hidden = toolbar.hidden = false
      if (initial) {
        tab = ['component', 'connection'].includes(initial.kind) ? 'architecture' : 'flow'
        selection[tab] = initial
      }
      switchView(tab)
    },
    draw,
    close() {
      release()
      opened = false
      delete root.dataset.canvas
      host.hidden = toolbar.hidden = true
    },
  }
}
