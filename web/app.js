import { indexModel, icon, button, esc, tile, count, edgesLabel, casesLabel } from './model.js'
import { mountMap, overviewHeader } from './map.js'
import { moduleView, moduleList, gapsView, routeView, wireView } from './views.js'

const $ = (selector) => document.querySelector(selector)
const main = $('main'),
  side = $('#sidebar'),
  modal = $('#modal')
const narrow = matchMedia('(max-width: 930px)')
const expanded = new Set(['modules'])
let model, source, release, toastTimer
const hash = () => location.hash || '#/'
const groups = {
  modules: ['Модули', 'boxes', 'module'],
  scenarios: ['Сценарии', 'route', 'scenario'],
  tests: ['Автотесты', 'flask-conical', 'test'],
}

function header() {
  $('#top').innerHTML = `<div class="brand">
      ${button('menu', 'menu', 'Открыть навигацию', 22)}
      <a href="#/" aria-label="Atlas, главная"><img src="assets/atlas.svg" alt="" width="34"><b>Atlas</b></a>
      ${button('collapse', 'panel-left', 'Свернуть навигацию', 19)}
    </div>
    <div class="project">${icon('store', 18)}<strong>${esc(model.data.product.title)}</strong></div>
    ${source.branch ? `<button class="branch" data-action="source">${icon('git-branch', 15)}${esc(source.branch)}</button>` : ''}
    <div class="header-end">
      ${button('help', 'circle-help', 'Как пользоваться Atlas', 20)}
      <button class="primary" data-action="share" aria-label="Поделиться">${icon('share-2', 16)}<span>Поделиться</span></button>
    </div>`
}

function sidebar() {
  const { ready, total, gaps } = model
  side.innerHTML = `<div class="side-search"><label>${icon('search', 17)}
    <input id="query" type="search" autocomplete="off" placeholder="Поиск по проекту" aria-label="Поиск по проекту"><kbd>/</kbd></label></div>
    <nav></nav>
    <a class="coverage" href="#/gaps"><div><strong>Проверки с тестами</strong><span>${ready}<em> / ${total}</em></span></div>
      <div class="meter" aria-hidden="true">${Array.from({ length: Math.min(total, 50) }, (_, i) => `<i class="${i < Math.round((ready / Math.max(1, total)) * Math.min(total, 50)) ? 'filled' : ''}"></i>`).join('')}</div>
      <span class="gap-count">${gaps.length} без теста${icon('arrow-up-right', 14)}</span></a>`
  $('#query').oninput = navigation
  $('#query').onkeydown = (e) => {
    if (e.key === 'Enter') $('nav a')?.click()
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      $('nav a')?.focus()
    }
  }
  navigation()
}

function navigation() {
  const q = $('#query').value.toLowerCase().trim()
  const has = (...parts) => parts.join(' ').toLowerCase().includes(q)
  const active = hash().slice(2).split('/').slice(0, 2).join('/')
  const link = (to, body, cls = '') =>
    `<a href="#/${to}" class="nav-link ${cls}" ${(active === 'list' ? '' : active) === to ? 'aria-current="page"' : ''}>${body}</a>`
  let html = q ? '' : link('', icon('workflow', 19) + 'Карта продукта', 'home')
  for (const [key, [title, symbol, section]] of Object.entries(groups)) {
    const entries = model[key].filter(
      (m) =>
        !q ||
        has(
          m.id,
          m.title || '',
          m.target || '',
          m.scenario || '',
          m.given || '',
          ...Object.values(m.expects || {}),
        ),
    )
    if (!entries.length && q) continue
    const open = q || expanded.has(key)
    html += `<button class="group" data-group="${key}" aria-expanded="${!!open}" ${q ? 'disabled' : ''}>
      ${icon(symbol, 18)}${title}<span>${entries.length}</span>${!q ? icon('chevron-right', 15) : ''}
    </button><div class="subnav" ${open ? '' : 'hidden'}>`
    for (const entry of entries) {
      const body =
        key === 'modules'
          ? `${tile(entry.id, 16)}<span>${esc(entry.title)}</span>`
          : key === 'tests'
            ? `${icon('flask-conical', 15)}<span>${entry.id}</span>`
            : `<i class="case-dot"></i><span>${esc(entry.title)}</span>`
      html += link(section + '/' + entry.id, body, key)
    }
    html += '</div>'
  }
  if (q) {
    const hits = model.modules.flatMap((mod) =>
      mod.edges.flatMap((t) => {
        const ref = mod.id + '.' + t.id,
          imp = model.data.implements[ref]
        return has(
          ref,
          t.on,
          t.when || '',
          imp?.handler || '',
          imp?.ticket || '',
          model.data.triggers[t.on].title,
        )
          ? [link('module/' + mod.id + '/' + t.id, `${icon('square-code', 16)}<span>${ref}</span>`)]
          : []
      }),
    )
    if (hits.length) html += `<div class="group">Переходы<span>${hits.length}</span></div>${hits.join('')}`
  }
  $('nav').innerHTML = html || '<p class="empty">Ничего не найдено</p>'
  $('.coverage').classList.toggle('current', hash() === '#/gaps')
}

function render() {
  const [type, id, sub] = hash().slice(2).split('/')
  release?.()
  release = null
  modal.close()
  menu(false)
  const group = Object.keys(groups).find((k) => groups[k][2] === type)
  if (group) {
    expanded.clear()
    expanded.add(group)
  } else if (!type || type === 'list') {
    expanded.clear()
    expanded.add('modules')
  }
  $('#query').value = ''
  navigation()
  $('nav [aria-current]')?.scrollIntoView({ block: 'nearest' })
  main.className = ''
  const picked = group && model[group].find((item) => item.id === id)
  const available =
    model.modules.length === 5 &&
    ['Order', 'Refund', 'Shipment', 'Seller', 'Payment'].every((id) => Object.hasOwn(model.data.modules, id))
  let title = 'Карта продукта'
  if (type === '' || type === 'list') {
    const map = available && type !== 'list'
    const stats = [
      count(model.modules.length, ['модуль', 'модуля', 'модулей']),
      edgesLabel(model.modules.reduce((n, m) => n + m.edges.length, 0)),
      casesLabel(model.scenarios.length),
    ]
    main.className = map ? 'map-view' : 'list-view'
    main.innerHTML = `<div class="map-title"><div><h1>${title}</h1><div class="stats">${stats.join('<i></i>')}</div></div>
      ${overviewHeader(map, available)}</div>`
    if (map) release = mountMap(main, model)
    else main.insertAdjacentHTML('beforeend', moduleList(model))
  } else if (type === 'gaps') {
    title = 'Проверки без автотеста'
    main.innerHTML = gapsView(model)
  } else if (picked) {
    title = picked.title || picked.id
    if (type === 'module') main.innerHTML = moduleView(model, picked, sub)
    else {
      const test = type === 'test' ? picked : null
      main.innerHTML = routeView(model, test ? model.data.scenarios[picked.scenario] : picked, test)
    }
  } else {
    title = 'Страница не найдена'
    main.innerHTML = `<div class="page"><h1>${title}</h1><a class="tag-link" href="#/">Карта продукта</a></div>`
  }
  main.scrollTop = 0
  if (type === 'module' && sub) document.getElementById('edge-' + sub)?.scrollIntoView({ block: 'center' })
  if (type === 'scenario' && sub) reveal(sub)
  document.title = title + ' · ' + model.data.product.title + ' · Atlas'
  main.dataset.route = hash()
}

function reveal(id) {
  const dest = document.getElementById('step-' + id)
  if (!dest) return
  dest.open = true
  dest.scrollIntoView({ block: 'center' })
  dest.querySelector('summary').focus({ preventScroll: true })
}

function menu(open) {
  const toggle = $('[data-action=menu]')
  toggle.innerHTML = icon(open ? 'x' : 'menu', 22)
  toggle.setAttribute('aria-label', open ? 'Закрыть навигацию' : 'Открыть навигацию')
  document.body.classList.toggle('drawer', open)
  if (narrow.matches) side.inert = !open
  main.inert = narrow.matches && open
  $('[data-action=menu]')?.setAttribute('aria-expanded', open)
}
function show(html) {
  modal.innerHTML = html
  modal.showModal()
}
function dialog(title, content) {
  show(`<div class="dialog-head"><h2>${title}</h2>${button('dismiss', 'x', 'Закрыть')}</div>${content}`)
}
function alertUser(text) {
  const n = $('#toast')
  clearTimeout(toastTimer)
  n.textContent = text
  n.classList.add('visible')
  toastTimer = setTimeout(() => n.classList.remove('visible'), 2200)
}
async function copy(value, success) {
  try {
    await navigator.clipboard.writeText(value)
    alertUser(success)
  } catch {
    dialog('Скопируйте текст', `<input autofocus readonly class="copy-field" value="${esc(value)}">`)
    $('.copy-field').select()
  }
}
const actions = {
  menu: () => menu(!document.body.classList.contains('drawer')),
  close: () => menu(false),
  dismiss: () => modal.close(),
  collapse: () => {
    const collapsed = document.body.classList.toggle('collapsed')
    const b = $('[data-action=collapse]')
    b.title = collapsed ? 'Развернуть навигацию' : 'Свернуть навигацию'
    b.setAttribute('aria-label', b.title)
    b.setAttribute('aria-expanded', !collapsed)
  },
  source: () =>
    dialog(
      'Источник модели',
      `<p>Проект <b>${esc(model.data.product.title)}</b> · ${esc(model.data.product.id)}</p>
    <p>Ветка <code>${esc(source.branch)}</code></p>
    ${source.revision ? `<p>Коммит модели <code>${esc(source.revision)}</code></p>` : ''}
    <p>Открыт локальный снимок файлов Atlas DSL. Это режим просмотра без синхронизации с GitHub.</p>`,
    ),
  share: () => copy(location.href, 'Ссылка на текущий экран скопирована'),
  'copy-target': () => copy($('#target').textContent, 'Путь к тесту скопирован'),
  help: () =>
    dialog(
      'Как пользоваться Atlas',
      `<h3>Карта продукта</h3>
    <p>Нажмите на модуль, чтобы увидеть его переходы и обработчики. Подпись на стрелке открывает связанные сценарии.</p>
    <p>Перетаскивайте фон для перемещения. Масштаб меняется колесом или кнопками «+» и «−». Кнопка с рамкой возвращает всю карту.</p>
    <h3>Сценарии и автотесты</h3>
    <p>Откройте «Автотесты» в меню и выберите тест. Все шаги сценария показаны по порядку. Нажмите на шаг, чтобы узнать его причину и реализацию.</p>
    <p>Связь теста с проверкой заявлена в модели. Результатов запусков нет.</p>
    <h3>Поиск</h3><p>Клавиша <kbd>/</kbd> открывает поиск по проекту. Ищите по названию, идентификатору, пути теста, обработчику или номеру задачи.</p>`,
    ),
}

function events() {
  document.addEventListener('click', (e) => {
    if (e.target === modal && e.target.getBoundingClientRect().width) {
      const r = modal.getBoundingClientRect()
      if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom)
        modal.close()
    }
    const el = e.target.closest('button,a')
    if (!el) return
    const { action, group, wire, via } = el.dataset
    if (el.tagName === 'A' && el.hash === hash()) {
      modal.close()
      menu(false)
      if ($('#query').value) {
        $('#query').value = ''
        navigation()
      }
    }
    if (group) {
      const wasOpen = expanded.has(group)
      expanded.clear()
      if (!wasOpen) expanded.add(group)
      navigation()
      const current = $('[data-group=' + group + ']')
      current.focus({ preventScroll: true })
      if (expanded.has(group)) current.scrollIntoView({ block: 'nearest' })
    }
    if (wire) show(wireView(model, wire))
    if (via) reveal(via)
    if (action && Object.hasOwn(actions, action)) actions[action]()
  })
  document.addEventListener('keydown', (e) => {
    if (modal.open || e.altKey || e.ctrlKey || e.metaKey) return
    if (e.key === 'Escape') {
      if ($('#query').value) {
        $('#query').value = ''
        navigation()
      } else {
        menu(false)
        $('#query').blur()
      }
    }
    if (e.key === '/' && e.target.tagName !== 'INPUT') {
      e.preventDefault()
      if (narrow.matches) menu(true)
      else if (document.body.classList.contains('collapsed')) actions.collapse()
      $('#query').focus()
    }
  })
  window.addEventListener('hashchange', render)
  narrow.onchange = () => {
    side.inert = false
    menu(false)
  }
}

try {
  const [project, info] = await Promise.all(
    ['/api/model', '/api/source'].map(async (url) => (await fetch(url)).json()),
  )
  if (project.error) throw new Error(project.error)
  model = indexModel(project)
  source = info
  header()
  sidebar()
  render()
  events()
} catch (error) {
  main.innerHTML = `<div class="page"><h1>Не удалось открыть проект</h1><p>${esc(error.message)}</p><a class="tag-link" href="">Попробовать ещё раз</a></div>`
  console.error(error)
}
