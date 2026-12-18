import { uiText, languageControl } from './i18n.js'
import { mountReconcile } from './reconcile.js'
import { mountComparison } from './comparison.js'
import { codeFilterButton, mountCodeFilter } from './code-filter.js'
import { overviewLink, summaryView } from './summary.js'
import { mountCoverageTable } from './coverage-table.js'
import { renderTestCatalog } from './test-catalog.js'
import { metadataSearch, mountMetadataSearch, metadataMatch, metadataHint } from './metadata.js'
import { quickScenarios } from './studio-route.js'
import { mountTechnical, mountDirectory } from './technical.js'
import { start, problem, workspaceActions, teamHeader, request, pinned, directoryAccess } from './workspace.js'
import { mountGraph } from './graph.js'
import { mountEditor } from './editor.js'
import { requirementView } from './views.js'
import { indexModel, icon, button, esc, tile, count, edgesLabel, casesLabel } from './model.js'
import { mountMap, overviewHeader } from './map.js'
import { mountArchitecture } from './architecture.js'
import { moduleView, moduleList, gapsView, routeView, wireView } from './views.js'

const $ = (selector) => document.querySelector(selector)
const main = $('main'),
  side = $('#sidebar'),
  modal = $('#modal')
const narrow = matchMedia('(max-width: 930px)')
const expanded = new Set()
const catalog = { view: 'groups', level: 'all', scope: 'all', filter: {} }
let catalogDestination
let mapSelection
let model, source, release, toastTimer
const hash = () => location.hash.split('?')[0] || '#/'
const hasArchitecture = () => !!Object.keys(model.data.components || {}).length
const groups = {
  requirements: [uiText('Требования'), 'files', 'requirement'],
  modules: [uiText('Модули'), 'boxes', 'module'],
  scenarios: [uiText('Сценарии'), 'route', 'scenario'],
  handlers: [uiText('Реализация'), 'square-code', 'implementation'],
  tests: [uiText('Автотесты'), 'flask-conical', 'test'],
}
const sections = {
  ...groups,
  transitions: [uiText('Переходы'), 'code-xml'],
  components: [uiText('Компоненты'), 'layers-3'],
  connections: [uiText('Связи'), 'network'],
}

function header() {
  $('#top').innerHTML = `<div class="brand">
      ${button('menu', 'menu', uiText('Открыть навигацию'), 22)}
      <a href="#/" aria-label="${uiText('Atlas, главная')}"><img src="assets/atlas.svg" alt="" width="34"><b>Atlas</b></a>
      ${button('collapse', 'panel-left', uiText('Свернуть навигацию'), 19)}
    </div>
    ${
      source.user
        ? teamHeader(source, model.data.product.title)
        : `<div class="project">${icon('store', 18)}<strong>${esc(model.data.product.title)}</strong></div>
    ${source.branch ? `<button class="branch" data-action="source">${icon('git-branch', 15)}${esc(source.branch)}</button>` : ''}
    <div class="header-end">
      ${button('preferences', 'settings-2', uiText('Настройки Atlas'), 19)}
      ${button('help', 'circle-help', uiText('Как пользоваться Atlas'), 20)}
      <button class="primary" data-action="share" aria-label="${uiText('Поделиться')}">${icon('share-2', 16)}<span>${uiText('Поделиться')}</span></button>
    </div>`
    }`
}

function sidebar() {
  const { ready, total, gaps } = model
  side.innerHTML = `<div class="side-search"><label>${icon('search', 17)}
    <input id="query" type="search" autocomplete="off" placeholder="${uiText('Поиск по проекту')}" aria-label="${uiText('Поиск по проекту')}"><kbd>/</kbd></label>${metadataSearch(model)}</div>
    <div class="studio-tree"><nav></nav>${quickAccess()}</div>
    <a class="coverage" href="${gaps.length ? '#/gaps' : '#/summary'}"><div><strong>${uiText('Проверки с тестами')}</strong><span>${ready}<em> / ${total}</em></span></div>
      <div class="meter" aria-hidden="true">${Array.from({ length: Math.min(total, 50) }, (_, i) => `<i class="${i < Math.round((ready / Math.max(1, total)) * Math.min(total, 50)) ? 'filled' : ''}"></i>`).join('')}</div>
      <span class="gap-count">${gaps.length ? gaps.length + ` ${uiText('без теста')}` : total ? uiText('Все проверки с тестами') : uiText('Проверки не заданы')}${icon('arrow-up-right', 14)}</span></a>`
  if (source.access.tests === 'none') $('.coverage').remove()
  $('#query').oninput = () => {
    navigation()
    side.querySelector('.studio-tree').scrollTop = 0
  }
  mountMetadataSearch(side, catalog.filter, $('#query').oninput)
  if (!hasArchitecture()) expanded.add('modules')
  else if (model.scenarios.length <= 3) expanded.add('scenarios')
  $('#query').onkeydown = (e) => {
    if (e.key === 'Enter') $('nav a')?.click()
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      $('nav a')?.focus()
    }
  }
  navigation()
}

function mappedScenario(scenario) {
  return hasArchitecture() && scenario.steps.some((step) => step.edge.path)
}

function quickAccess() {
  const scenarios = quickScenarios(model)
  const tests = source.access.tests === 'none' ? [] : model.tests
  const shortcuts = scenarios.map((scenario) => ['scenario', scenario, scenario])
  const preferred = tests.length ? scenarios.flatMap((scenario) => scenario.tests) : []
  for (const test of [...new Set([...preferred, ...tests])].slice(0, 2))
    shortcuts.push(['test', test, model.data.scenarios[test.scenario]])
  if (!shortcuts.length) return ''
  const links = shortcuts.map(([kind, item, scenario]) => {
    const mapped = mappedScenario(scenario)
    const id = esc(item.id)
    const route = mapped ? `architecture?${kind}=${id}&amp;zoom=3` : `${kind}/${id}`
    const attrs = mapped ? `data-map-entry="${kind}" data-id="${id}"` : ''
    const label = kind === 'test' ? id : esc(scenario.title)
    return `<a href="#/${route}" class="studio-shortcut" data-quick="${kind}" data-ref="${id}" ${attrs} title="${label}">
      ${icon(kind === 'test' ? 'flask-conical' : 'route', 16)}<span>${label}</span>
      ${kind === 'scenario' ? `<small>${scenario.steps.length}</small>` : ''}</a>`
  })
  return `<section class="studio-quick"><h2>${uiText('Быстрый доступ')}</h2>${links.join('')}</section>`
}

function highlightRoute(selection) {
  mapSelection = selection
  for (const el of side.querySelectorAll('[data-map-entry]')) {
    const active = selection?.[el.dataset.mapEntry] === el.dataset.id
    if (active) {
      el.setAttribute('aria-current', 'true')
      for (let folder = el.closest('.tc-folder'); folder; folder = folder.parentElement.closest('.tc-folder'))
        folder.open = true
    }
    else el.removeAttribute('aria-current')
  }
}

function catalogMatches(query, active, link) {
  const { filter } = catalog
  const has = (...parts) => !query || parts.join(' ').toLowerCase().includes(query)
  const rank = (item) => {
    const names = [item.id, item.title, item.handler].filter(Boolean).map((text) => text.toLowerCase())
    if (names.includes(query)) return 0
    if (names.some((name) => name.startsWith(query))) return 1
    return names.some((name) => name.includes(query)) ? 2 : 3
  }
  const code = source.access.code !== 'none'
  const { data } = model
  const matches = []
  for (const [key, [title, symbol, section]] of Object.entries(sections)) {
    let entries, catalogView
    if (key === 'tests') {
      if (source.access.tests === 'none') continue
      catalogView = renderTestCatalog(model.tests, {
        ...catalog, query, link,
        active: mapSelection?.test || (active.startsWith('test/') ? active.slice(5) : null),
        mapped: (test) => mappedScenario(data.scenarios[test.scenario]),
      })
      if (!catalogView) continue
      entries = model.tests
    } else if (key === 'transitions') {
      if (filter.key) continue
      entries = model.modules.flatMap((mod) => mod.edges.flatMap((edge) => {
        const ref = mod.id + '.' + edge.id
        const binding = code && data.implements[ref]
        if (!has(ref, edge.on, edge.when, data.triggers[edge.on].title,
          binding?.handler, binding?.ticket, binding?.source, ...Object.values(binding?.calls || {}))) return []
        return [{ id: ref, title: ref, handler: binding?.handler, group: [mod.title] }]
      }))
    } else if (key === 'components') {
      entries = []
      for (const node of Object.values(data.components || {})) {
        const artifact = code && data.artifacts?.[node.id]
        const parent = data.components[node.parent]
        const a = metadataMatch(node, query, filter)
        const b = metadataMatch(artifact, query, filter)
        if (a === null && b === null) continue
        if (a || b || has(node.id, node.title, parent?.title, artifact?.technology, ...(artifact?.files || [])))
          entries.push({ id: node.id, title: node.title, group: parent ? [parent.title] : [], hit: a || b })
      }
    } else if (key === 'connections') {
      if (!query && !filter.key) continue
      entries = Object.values(data.connections || {}).flatMap(item => {
        const hit = metadataMatch(item, query, filter)
        return hit || (filter.key && hit !== null && has(item.id, item.title)) ? [{ ...item, hit }] : []
      })
    } else {
      if (key === 'handlers' && !code) continue
      entries = model[key].flatMap((item) => {
        const hit = metadataMatch(key === 'handlers' ? data.implements[item.id] : item, query, filter)
        if (hit === null) return []
        if (!hit && !has(item.id, ...(item.group || []), item.title, item.text, item.given,
          ...Object.values(item.expects || {}))) return []
        return [hit ? { ...item, hit } : item]
      })
    }
    // Search labels before matching text in prerequisites and expected results.
    // Code and test hits keep their group, file and class context.
    const flat = (query || filter.key) && !catalogView && key !== 'handlers'
    if (query && !catalogView)
      entries.sort((a, b) => rank(a) - rank(b) || a.title.length - b.title.length)
    if (entries.length) matches.push({
      key, title, symbol, section, entries, catalogView, flat,
      count: catalogView?.count ?? entries.length,
    })
  }
  return matches
}

function searchScopes(matches) {
  const total = matches.reduce((sum, row) => sum + row.count, 0)
  const choices = [{ key: 'all', title: uiText('Все'), count: total }, ...matches]
  const count = choices.find(({ key }) => key === catalog.scope)?.count ?? 0
  if (!choices.some(({ key }) => key === catalog.scope))
    choices.push({ key: catalog.scope, title: sections[catalog.scope][0], count: 0 })
  return `<div class="studio-scopes" role="group" aria-label="${uiText('Область поиска')}">
    ${choices.map(({ key, title, count }) => `<button type="button" data-search-scope="${key}"
      aria-pressed="${catalog.scope === key}">${title} <b>${count}</b></button>`).join('')}
    </div><div role="status" class="studio-count">${uiText('Найдено')} · <b data-search-total>${count}</b></div>`
}

function catalogTree({ key, section, entries, flat }, link, depth = 0) {
  const folders = new Map()
  let leaves = ''
  for (const item of entries) {
    const name = !flat && item.group?.[depth]
    if (name) {
      if (!folders.has(name)) folders.set(name, [])
      folders.get(name).push(item)
      continue
    }
    const id = esc(item.id)
    if (key === 'transitions' || key === 'handlers') {
      const code = key === 'transitions' ? icon('square-code', 15) : '<i class="case-dot"></i>'
      leaves += link('module/' + id.replace('.', '/'), `${code}<span>${esc(item.title)}${metadataHint(item.hit)}</span>`, key)
      continue
    }
    const label = esc(item.title) + (item.hit ? metadataHint(item.hit) : flat ? `<small class="studio-id">${id}</small>` : '')
    if (key === 'components' || key === 'connections') {
      leaves += link('architecture?' + (key === 'components' ? 'node' : 'connection') + '=' + id + '&amp;zoom=3',
        `${icon(sections[key][1], 15)}<span>${label}</span>`, key)
      continue
    }
    const missing = key === 'scenarios' && source.access.tests !== 'none'
      ? item.checks.filter((c) => !c.bound.length).length : 0
    const badge = missing ? `<small class="nav-risk">${missing} ${uiText('без теста')}</small>` : ''
    const body = key === 'modules'
      ? `${tile(item.id, 16)}<span>${label}</span>`
      : `<i class="case-dot"></i><span>${label}${badge}</span>`
    if (key === 'scenarios' && mappedScenario(item))
      leaves += link('architecture?scenario=' + id + '&amp;zoom=3', body, key,
        `data-map-entry="scenario" data-id="${id}"`)
    else leaves += link(section + '/' + id, body, key)
  }
  return [...folders].map(([name, children]) =>
    `<details class="nav-folder" open><summary>${esc(name)}</summary>${catalogTree({
      key, section, entries: children,
    }, link, depth + 1)}</details>`).join('') + leaves
}

function navigation() {
  const query = $('#query').value.toLowerCase().trim()
  const q = !!(query || catalog.filter.key)
  if (!q) catalog.scope = 'all'
  const coverage = side.querySelector('.coverage strong')
  if (coverage) coverage.textContent = ['#/technical', '#/company'].includes(hash()) ?
    uiText('Проверки проекта с тестами') : uiText('Проверки с тестами')
  const active = hash() === '#/architecture' ? '' : hash().slice(2).split('/').slice(0, 2).join('/')
  const link = (to, body, cls = '', attrs = '') =>
    `<a href="#/${to}" class="nav-link ${cls}" ${attrs} ${(active === 'list' ? (hasArchitecture() ? 'modules' : '') : active) === to ? 'aria-current="page"' : ''}>${body}</a>`
  const matches = catalogMatches(query, active, link)
  let html = q ? searchScopes(matches) : link('', icon('workflow', 18) + uiText('Карта продукта'), 'home')
  if (!q && hasArchitecture()) html += link('modules', icon('network', 18) + uiText('Связи модулей'))
  if (!q && source.user) html += link('technical', icon('map', 18) + uiText('Техническая карта'))
  if (!q && source.user) html += link('compare', icon('split', 18) + uiText('Сравнить версии'))
  if (!q && source.user && (source.access.code !== 'none' || source.access.tests !== 'none'))
    html += link('reconcile', icon('scan-line', 18) + uiText('Сверка с репозиторием'))
  if (!q && source.user) html += link('company', icon('server', 18) + uiText('Каталог компании'))
  const visible = matches.filter(({ key }) => catalog.scope === 'all' || key === catalog.scope)
  if (!q && visible.length) html += `<h2>${source.user ? uiText('Модель проекта') : uiText('Каталог')}</h2>`
  if (q && !visible.length) html += `<p class="empty">${uiText('Ничего не найдено')}</p>`
  for (const row of visible) {
    const { key, title, symbol, entries, catalogView } = row
    const open = q || expanded.has(key)
    const total = q && catalogView
      ? `${catalogView.count} ${uiText('из')} ${entries.length}`
      : entries.length
    html += `<button class="group" data-group="${key}" aria-expanded="${!!open}" ${q ? 'disabled' : ''}>
      ${icon(symbol, 16)}${title}<span>${total}</span>${!q ? icon('chevron-right', 14) : ''}
    </button><div class="subnav${catalogView ? ' tc-subnav' : ''}" ${open ? '' : 'hidden'}>
      ${catalogView ? catalogView.html : catalogTree(row, link)}</div>`
  }
  const quick = side.querySelector('.studio-quick')
  if (quick) quick.hidden = !!q
  side.querySelector('nav').innerHTML = html
  highlightRoute(mapSelection)
  $('.coverage')?.classList.toggle('current', hash() === '#/gaps')
}

function render() {
  const [type, id, sub, check] = hash().slice(2).split('/')
  release?.()
  mapSelection = null
  release = null
  modal.close()
  const editing = type === 'edit' && source.writable && !pinned
  document.body.classList.toggle('editing', !!editing)
  if (source.user) header()
  menu(false)
  const group = Object.keys(groups).find((k) => groups[k][2] === type)
  if (group) {
    if (!hasArchitecture()) expanded.clear()
    expanded.add(group)
  } else if ((!type || type === 'list') && !hasArchitecture()) {
    expanded.clear()
    expanded.add('modules')
  }
  // A test link may open a new route (summary → map) or be handled on the
  // current map. Preserve the same search and selection in either case.
  const fromCatalog = catalogDestination === location.hash
  catalogDestination = null
  if (!fromCatalog) $('#query').value = ''
  navigation()
  if (!fromCatalog) $('nav [aria-current]')?.scrollIntoView({ block: 'nearest' })
  main.className = ''
  const picked = group && (group !== 'tests' || source.access.tests !== 'none') &&
    model[group].find((item) => item.id === id)
  const available =
    [...model.links.keys()].every((k) =>
      [
        'Payment/Order',
        'Order/Seller',
        'Seller/Shipment',
        'Shipment/Order',
        'Order/Refund',
        'Refund/Order',
      ].includes(k),
    ) &&
    model.modules.length === 5 &&
    ['Order', 'Refund', 'Shipment', 'Seller', 'Payment'].every((id) => Object.hasOwn(model.data.modules, id))
  let title = uiText('Карта продукта')
  if (editing) {
    title = uiText('Редактор')
    release = mountEditor(main, {
      model,
      source,
      request,
      close: () => {
        history.replaceState(null, '', location.search + '#/')
        location.reload()
      },
      committed: () => {
        history.replaceState(null, '', location.search + '#/')
        location.reload()
      },
    })
  } else if (type === 'architecture' || (type === '' && hasArchitecture())) {
    title = uiText('Карта продукта')
    // On a laptop, give a wide architecture the space reclaimed from the
    // catalogue. A manual toggle or the search shortcut takes precedence.
    let folded = false
    release = mountArchitecture(main, model, side, highlightRoute, (inspecting) => {
      const compact = matchMedia('(min-width: 931px) and (max-width: 1300px)').matches
      const collapsed = document.body.classList.contains('collapsed')
      if (inspecting && compact && !collapsed) {
        actions.collapse()
        folded = true
      } else if (!inspecting && folded) {
        if (collapsed) actions.collapse()
        folded = false
      }
    })
  } else if (type === '' || type === 'list' || type === 'modules') {
    const map = type !== 'list'
    const stats = [
      count(model.modules.length, [uiText('модуль'), uiText('модуля'), uiText('модулей')]),
      edgesLabel(model.modules.reduce((n, m) => n + m.edges.length, 0)),
      casesLabel(model.scenarios.length),
    ]
    main.className = map ? 'map-view' : 'list-view'
    main.innerHTML = `<div class="map-title"><div><h1>${title}</h1><div class="stats">${stats.join('<i></i>')}</div>${overviewLink(model)}
      ${!hasArchitecture() ? `<a class="rs-entry" data-review-entry href="#/architecture?view=functions">${icon('layers-3',15)}${uiText('Анализ')}</a>` : ''}</div>
      ${overviewHeader(map, true, hasArchitecture() ? '#/modules' : '#/')}</div>`
    if (map && available) release = mountMap(main, model)
    else if (map) {
      $('.layer-settings').remove()
      main.insertAdjacentHTML('beforeend', '<div class="graph-container"></div>')
      release = mountGraph($('.graph-container'), model)
    } else main.insertAdjacentHTML('beforeend', moduleList(model))
    if (map && codeFilterButton(model)) {
      $('.view-tools').insertAdjacentHTML('afterbegin', codeFilterButton(model))
      const cleanMap = release,
        cleanFilter = mountCodeFilter(main, model)
      release = () => {
        cleanFilter?.()
        cleanMap?.()
      }
    }
  } else if (type === 'technical' && source.user) {
    title = uiText('Техническая карта')
    release = mountTechnical(main, model, request)
  } else if (type === 'company' && source.user) {
    title = uiText('Каталог компании')
    release = mountDirectory(main, directoryAccess())
  } else if (type === 'reconcile' && source.user) {
    title = uiText('Сверка с репозиторием')
    release = mountReconcile(main, model, request)
  } else if (type === 'compare' && source.user) {
    title = uiText('Сравнить версии')
    release = mountComparison(main, model, request, actions.openFile)
  } else if (type === 'summary' || type === 'runs') {
    title = uiText('Сводка и риски')
    main.innerHTML = summaryView(model)
    main.querySelector('[data-summary-critical]')?.addEventListener('click', () => {
      const entry = main.querySelector('[data-risk-priority="critical"]')
      entry?.scrollIntoView({block:'center'})
      entry?.focus({ preventScroll:true })
    })
  } else if (type === 'gaps' && source.access.tests !== 'none') {
    title = uiText('Проверки без автотеста')
    main.innerHTML = gapsView(model)
  } else if (picked && type !== 'implementation') {
    title = picked.title || picked.id
    if (type === 'requirement') main.innerHTML = requirementView(model, picked)
    else if (type === 'module') {
      main.innerHTML = moduleView(model, picked, sub)
      const graph = $('#state-graph')
      const details = graph.closest('details')
      details.ontoggle = () => {
        if (details.open && !release && graph.isConnected) release = mountGraph(graph, model, picked)
      }
    } else {
      const test = type === 'test' ? picked : null
      main.innerHTML = routeView(model, test ? model.data.scenarios[picked.scenario] : picked, test)
    }
  } else {
    title = uiText('Страница не найдена')
    main.innerHTML = `<div class="page"><h1>${title}</h1><a class="tag-link" href="#/">${uiText('Карта продукта')}</a></div>`
  }
  main.scrollTop = 0
  if (type === 'summary' || type === 'runs') mountCoverageTable(main, model)
  if (fromCatalog) $('nav [data-tc-test][aria-current]')?.scrollIntoView({ block: 'nearest' })
  if (type === 'test' && sub === 'observations') {
    const control = main.querySelector('[data-obs-open]')
    if (control) control.closest('details').open = true
    main.querySelector('[data-observations]')?.scrollIntoView({block:'start'})
  }
  if (type === 'runs') $('#runs')?.scrollIntoView()
  if (type === 'module' && sub) document.getElementById('edge-' + sub)?.scrollIntoView({ block: 'center' })
  if (type === 'scenario' && sub === 'check' && check) {
    const dest = document.getElementById('check-' + check)
    dest?.classList.add('selected-check')
    dest?.scrollIntoView({ block: 'center' })
  } else if (type === 'scenario' && sub) reveal(sub)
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
  toggle.setAttribute('aria-label', open ? uiText('Закрыть навигацию') : uiText('Открыть навигацию'))
  document.body.classList.toggle('drawer', open)
  if (narrow.matches) side.inert = !open
  main.inert = narrow.matches && open
  $('[data-action=menu]')?.setAttribute('aria-expanded', open)
}
function show(html) {
  modal.classList.remove('wide')
  modal.innerHTML = html
  modal.showModal()
}
function dialog(title, content) {
  show(
    `<div class="dialog-head"><h2>${title}</h2>${button('dismiss', 'x', uiText('Закрыть'))}</div>${content}`,
  )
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
    dialog(uiText('Скопируйте текст'), `<input autofocus readonly class="copy-field" value="${esc(value)}">`)
    $('.copy-field').select()
  }
}
const actions = {
  reload: () => location.reload(),
  menu: () => menu(!document.body.classList.contains('drawer')),
  close: () => menu(false),
  dismiss: () => modal.close(),
  collapse: () => {
    const collapsed = document.body.classList.toggle('collapsed')
    const b = $('[data-action=collapse]')
    b.title = collapsed ? uiText('Развернуть навигацию') : uiText('Свернуть навигацию')
    b.setAttribute('aria-label', b.title)
    b.setAttribute('aria-expanded', !collapsed)
  },
  source: () =>
    dialog(
      uiText('Источник модели'),
      `<p>${uiText('Проект')} <b>${esc(model.data.product.title)}</b> · ${esc(model.data.product.id)}</p>
    <p>${uiText('Ветка')} <code>${esc(source.branch)}</code></p>
    ${source.revision ? `<p>${uiText('Коммит модели')} <code>${esc(source.revision)}</code></p>` : ''}
    <p>${uiText('Открыт локальный снимок файлов Atlas DSL. Это режим просмотра без синхронизации с GitHub.')}</p>`,
    ),
  share: () => {
    if (main.hasAttribute('data-local-snapshot')) return alertUser(uiText('Локальный снимок доступен только на этом устройстве.'))
    const url = new URL(location.href)
    if (hash() === '#/technical' && source.user) url.searchParams.set('revision', source.revision)
    return copy(url.href, uiText('Ссылка на текущий экран скопирована'))
  },
  'copy-target': () => copy($('#target').textContent, uiText('Маркер теста скопирован')),
  preferences: () => dialog(uiText('Настройки Atlas'), languageControl()),
  help: () =>
    dialog(
      uiText('Как пользоваться Atlas'),
      `<h3>${uiText('Карта продукта')}</h3>
    ${hasArchitecture() ? `<p>${uiText('Включайте слои независимо. Щелчок по узлу открывает сведения справа, двойной щелчок приближает. Выберите тест в панели сценария, чтобы увидеть весь путь. Клавиша F вписывает схему, Esc снимает выделение.')}</p>` : ''}
    <p>${uiText('Нажмите на модуль, чтобы увидеть его переходы и обработчики. Подпись на стрелке открывает связанные сценарии.')}</p>
    <p>${uiText('Перетаскивайте фон для перемещения. Масштаб меняется колесом или кнопками «+» и «−». Кнопка с рамкой возвращает всю карту.')}</p>
    <h3>${uiText('Сценарии и автотесты')}</h3>
    <p>${uiText('Откройте «Автотесты» в меню и выберите тест. Все шаги сценария показаны по порядку. Нажмите на шаг, чтобы узнать его причину и реализацию.')}</p>
    <p>${uiText('Связь с тестом описывает план проверки. Маркер теста ведёт к строкам исходного файла в репозитории. Данные запуска появляются только при наличии отдельного отчёта.')}</p>
    <h3>${uiText('Поиск')}</h3><p>${uiText('Клавиша')} <kbd>/</kbd> ${uiText('открывает поиск по проекту. Ищите по названию, идентификатору, пути теста, обработчику или номеру задачи.')}</p>`,
    ),
}

function events() {
  document.addEventListener('click', async (e) => {
    if (e.target === modal && e.target.getBoundingClientRect().width) {
      const r = modal.getBoundingClientRect()
      if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom)
        modal.close()
    }
    const el = e.target.closest('button,a')
    if (!el) return
    const { action, group, wire, via } = el.dataset
    if (el.dataset.searchScope) {
      catalog.scope = el.dataset.searchScope
      navigation()
      side.querySelector('[data-search-scope][aria-pressed=true]').focus({ preventScroll: true })
      return
    }
    if (el.dataset.tcView || el.dataset.tcLevel) {
      const { tcView, tcLevel } = el.dataset
      if (tcView) catalog.view = tcView
      if (tcLevel) catalog.level = tcLevel
      navigation()
      $(tcView ? '[data-tc-view][aria-pressed=true]' : '[data-tc-level][aria-pressed=true]')?.focus()
      return
    }
    if (el.dataset.tcTest) {
      expanded.add('tests')
      if (!e.defaultPrevented && !e.ctrlKey && !e.shiftKey && !e.altKey && !e.metaKey && location.hash !== el.hash)
        catalogDestination = el.hash
    }
    if (el.tagName === 'A' && (el.hash === hash() || el.dataset.mapEntry)) {
      modal.close()
      menu(false)
      if ($('#query').value && !el.dataset.tcTest) {
        $('#query').value = ''
        navigation()
      }
    }
    if (group) {
      const wasOpen = expanded.has(group)
      if (wasOpen) expanded.delete(group)
      else expanded.add(group)
      el.setAttribute('aria-expanded', !wasOpen)
      el.nextElementSibling.hidden = wasOpen
      const current = $('[data-group=' + group + ']')
      current.focus({ preventScroll: true })
      if (expanded.has(group)) current.scrollIntoView({ block: group === 'tests' ? 'start' : 'nearest' })
    }
    if (wire) show(wireView(model, wire))
    if (via) reveal(via)
    try {
      if (el.dataset.openSource) await actions.openFile(el.dataset.openSource)
      if (el.dataset.compare) await actions.diff(el.dataset.compare)
      if (action && Object.hasOwn(actions, action)) await actions[action]()
    } catch (err) {
      dialog(
        uiText('Действие не выполнено'),
        '<p>' +
          esc(err.message) +
          '</p><p><a class="tag-link" href="' +
          esc(location.href) +
          `" data-action="reload">${uiText('Обновить страницу')}</a></p>`,
      )
    }
  })
  document.addEventListener('keydown', (e) => {
    if (modal.open || document.body.classList.contains('editing') || e.altKey || e.ctrlKey || e.metaKey)
      return
    if (main.querySelector('[data-lens-map]') && !main.inert && !side.contains(e.target)) return
    if (main.classList.contains('company-page') && main.contains(e.target)) return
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
  const result = await start()
  // A restored tab must re-authorize the current context and the company query.
  if (result?.source?.user || result?.pending) {
    window.addEventListener('pageshow', (e) => { if (e.persisted) location.reload() })
    window.addEventListener('pagehide', () => {
      if (main.matches('.technical-page, .company-page')) release?.()
    })
  }
  if (result?.pending) {
    document.title = uiText('Каталог компании') + ' · Atlas'
    document.body.classList.add('directory-only')
    $('#top').innerHTML = `<div class="brand"><a href="#/"><img src="assets/atlas.svg" alt="" width="31"><b>Atlas</b></a></div>
      <a class="project" href="#/">${icon('chevron-left', 16)}${esc(result.project.title)}</a>
      <div class="header-end"><button class="branch" id="leave">${uiText('Выйти')}</button></div>`
    $('#leave').onclick = result.logout
    release = mountDirectory(main, directoryAccess())
  } else if (result) {
    model = indexModel(result.model)
    model.source = source = result.source
    if (source.user) {
      document.body.classList.add('team')
      Object.assign(actions, workspaceActions(model, dialog, copy, alertUser))
    } else header()
    sidebar()
    render()
    events()
  }
} catch (err) {
  problem(err)
  console.error(err)
}
