import { locale, uiText } from './i18n.js'
import { count, esc, icon } from './model.js'

const tabs = {
  services: uiText('Сервисы'),
  packages: uiText('Пакеты'),
  contracts: uiText('Контракты'),
}
const fields = {
  project: uiText('Проект'),
  package: uiText('Пакет'),
  version: uiText('Версия'),
  uses: uiText('Технология'),
  language: uiText('Язык'),
  owner: uiText('Владелец'),
  service: uiText('ID сервиса'),
  profile: uiText('Профиль'),
  environment: uiText('Окружение'),
  scope: uiText('Область поиска'),
  evidence: uiText('Подтверждение'),
  mode: uiText('Где искать язык'),
}
const proof = {
  candidate: uiText('Кандидат'),
  path: uiText('Связь в коде'),
  observed: uiText('Наблюдение'),
}
const choices = {
  scope: { all: uiText('Код и тесты'), runtime: uiText('Основной код'), tests: uiText('Только тесты') },
  mode: { service: uiText('В том же сервисе'), project: uiText('В том же проекте') },
  evidence: { '': uiText('Любое'), ...proof },
}
const date = new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeStyle: 'short' })
const unknown = uiText('Не определена')
const dash = '—'
const serviceFields = ['project', 'package', 'version', 'uses', 'language']
const moreFields = ['scope', 'evidence', 'environment', 'owner', 'profile', 'service', 'mode']
const contractFields = ['owner', 'version']

function readFilters(params, tab) {
  const values = {}
  for (const key of tab === 'contracts' ? contractFields : [...serviceFields, ...moreFields]) {
    const value = params.get(key)?.trim()
    if (choices[key]) {
      const selected = Object.hasOwn(choices[key], value) ? value : Object.keys(choices[key])[0]
      if (selected) values[key] = selected
    } else if (value) values[key] = value.slice(0, 180)
  }
  return values
}

function projectOptions(projects, project) {
  return `<option value="">${uiText('Все доступные проекты')}</option>` +
    projects.map(p => `<option value="${esc(p.id)}" ${p.id === project ? 'selected' : ''}>${esc(p.title || p.id)}</option>`).join('')
}

function filters(tab, values, projects) {
  const input = key => {
    const attrs = `name="${key}" data-cc-field="${key}"`
    let control
    if (key === 'project') control = `<select ${attrs}>${projectOptions(projects, values.project)}</select>`
    else if (choices[key]) {
      control = `<select ${attrs}>${Object.entries(choices[key]).map(([val, text]) =>
        `<option value="${val}" ${val === values[key] ? 'selected' : ''}>${text}</option>`).join('')}</select>`
    } else {
      const hints = { package: 'gunicorn', version: tab === 'contracts' ? 'v2' : 'unknown', uses: 'MySQL', language: 'Python', profile: 'default' }
      control = `<input ${attrs} type="search" maxlength="180" value="${esc(values[key] || '')}" placeholder="${hints[key] || ''}">`
    }
    return `<label>${key === 'version' && tab !== 'contracts' ? uiText('Выбранная версия') : fields[key]}${control}</label>`
  }
  const contracts = tab === 'contracts'
  const advanced = moreFields.some(k => values[k] && values[k] !== (k === 'scope' ? 'all' : k === 'mode' ? 'service' : ''))
  return `<form class="cc-filters" autocomplete="off">
    <div class="cc-direct">${(contracts ? contractFields : serviceFields).map(input).join('')}
      <button type="submit" class="primary" data-cc-search>${icon('search', 16)}${uiText('Найти')}</button>
    </div>
    <div class="cc-tools">
      ${contracts ? '' : `<button type="button" data-cc-more aria-expanded="${advanced}" aria-controls="cc-more">
        ${icon('sliders-horizontal', 15)}${uiText('Фильтры')}${icon('chevron-down', 13)}
      </button><span class="cc-scope">${choices.scope[values.scope]}</span>`}
      <span class="cc-hint">${uiText('Точное совпадение без учёта регистра')}</span>
      <button type="button" data-cc-reset>${icon('rotate-ccw', 14)}${uiText('Сбросить')}</button>
    </div>
    ${contracts ? '' : `<div id="cc-more" ${advanced ? '' : 'hidden'}>${moreFields.map(input).join('')}</div>`}
  </form>`
}

function notices(row) {
  const previous = row.origin === 'live' && row.stale
  return [
    previous && `<span class="cc-previous" data-cc-stale>${uiText('Предыдущая версия')}</span>`,
    row.stale && !previous && `<span class="cc-warning">${uiText('Публикация CI устарела')}</span>`,
    row.partial && `<span class="cc-warning">${uiText('Анализ неполный')}</span>`,
    row.adjacent && `<span class="cc-warning">${uiText('Язык в соседнем сервисе')}</span>`,
  ].filter(Boolean).join('')
}

function openButton(item) {
  const live = item.origin === 'live'
  const label = live ? uiText('Техническая карта') : uiText('Открыть проект')
  const hint = live ? uiText('Открыть ревизию из каталога') : uiText('Открыть текущий проект. Версия публикации может отличаться.')
  return `<button data-cc-open="${esc(item.service)}" title="${hint}">${label}${icon('arrow-up-right', 15)}</button>`
}

function address(item) {
  return `<code>${esc(item.path)}:${esc(item.line)}</code>`
}

function packageName(pkg) {
  return `<span><strong>${esc(pkg.name)}</strong>
    <small>${[pkg.ecosystem, pkg.group, pkg.classifier, pkg.scalaBinary].filter(Boolean).map(esc).join(' · ')}</small></span>`
}

function packageProof(pkg) {
  const details = [
    [fields.uses, pkg.technology],
    [fields.environment, pkg.environment],
    [uiText('Развёртывание'), pkg.deployment],
    [uiText('Трасса'), pkg.trace],
  ].filter(([, value]) => value).map(([label, value]) => `<span>${label} · ${esc(value)}</span>`)
  for (const [label, file] of [[uiText('Объявление'), pkg.declaration], [uiText('Импорт'), pkg.import], [uiText('Использование'), pkg.source]]) {
    if (file) details.push(`<span>${label} · ${address(file)}</span>`)
  }
  return `<div class="cc-proof" data-cc-proof="${esc(pkg.evidence)}">
    <span>${packageName(pkg)}<small>${esc(pkg.scope || '')}</small></span>
    <span>${uiText('Выбранная версия')} · ${esc(pkg.version || unknown)}
      ${pkg.requested ? `<span>${uiText('Запрошено')} · ${esc(pkg.requested)}</span>` : ''}</span>
    <span><b>${proof[pkg.evidence]}</b>${details.join('')}</span>
  </div>`
}

// These examples describe the service. They do not prove coverage of a package.
function examples(row) {
  if (!row.files?.length && !row.tests?.length) return ''
  return `<button data-cc-examples aria-expanded="false">${icon('chevron-right', 14)}${uiText('Файлы и тесты сервиса')}</button>
    <div hidden>
      ${row.files?.length ? `<p class="cc-examples">${uiText('Примеры файлов')}
        ${row.files.map(file => address(file)).join('')}</p>` : ''}
      ${row.tests?.length ? `<p class="cc-examples">${uiText('Примеры тестов сервиса')}
        ${row.tests.map(test => address(test)).join('')}</p>` : ''}
      ${row.moreTests || row.moreFiles ? `<p>${uiText('Показана часть данных. Уточните фильтры.')}</p>` : ''}
    </div>`
}

function serviceInfo(row, contracts) {
  const facts = [
    [uiText('Ревизия'), row.revision],
    [uiText('Ветка'), row.branch],
    [fields.profile, row.profile],
    [uiText('Сборка'), row.build],
    [uiText('Контакт'), row.contact],
  ].filter(([, value]) => value)
  const links = contracts.filter(link => [link.consumer, link.provider].includes(row.service))
  return `<div class="cc-detail">
    <dl>${facts.map(([label, value]) => `<div><dt>${label}</dt><dd>${esc(value)}</dd></div>`).join('')}</dl>
    ${row.origin === 'publication' ? `<p>${uiText('Открыть текущий проект. Версия публикации может отличаться.')}</p>` : ''}
    ${links.map(link => `<p class="cc-contract">${icon('link-2', 15)}
      ${esc(link.consumer)} → ${esc(link.provider)} · ${esc(link.name)} ${esc(link.version)}</p>`).join('')}
    ${row.packages.length ? `<div class="cc-proofs">${row.packages.map(packageProof).join('')}</div>` :
      `<p>${uiText('В этой выборке нет пакетов сервиса.')}</p>`}
    ${row.morePackages ? `<p>${uiText('Показана часть данных. Уточните фильтры.')}</p>` : ''}
    ${examples(row)}
  </div>`
}

function headings(labels) {
  return `<div class="cc-columns cc-labels">${labels.map(text => `<span>${text}</span>`).join('')}</div>`
}

function renderServices(data) {
  return headings([uiText('Сервис и проект'), fields.language, tabs.packages, fields.owner, uiText('Источник')]) +
    data.items.map(row => {
      const live = row.origin === 'live'
      const published = !live && row.published ? date.format(new Date(row.published)) : ''
      return `<div class="cc-row" data-cc-service="${esc(row.service)}">
        <details><summary class="cc-columns">
          <span class="cc-key">${icon('chevron-right', 15)}
            <span><strong>${esc(live ? row.title : row.service)}</strong>
            <small>${esc(live ? row.service : row.title)}</small>${notices(row)}</span></span>
          <span class="cc-languages">${row.languages.map(esc).join(', ') || dash}</span>
          <span class="cc-count"><small>${tabs.packages} · </small>${row.packageCount}</span>
          <span class="cc-owner"><small>${fields.owner} · </small>${esc(row.owner || dash)}</span>
          <span class="cc-origin">${live ? icon('git-branch', 14) + ' Git' : uiText('Публикация CI')}
            <small>${esc(published || row.revision.slice(0, 8))}</small></span>
        </summary>${serviceInfo(row, data.contracts)}</details>
        ${openButton(row)}
      </div>`
    }).join('')
}

function renderPackages(data) {
  return headings([fields.package, uiText('Выбранная версия'), tabs.services, uiText('Владельцы')]) +
    data.items.map((pkg, index) => {
      const owners = [...new Set(pkg.services.map(row => row.owner).filter(Boolean))]
      const key = [pkg.ecosystem, pkg.name, pkg.version, pkg.group, pkg.classifier, pkg.scalaBinary]
      return `<div class="cc-row" data-cc-package="${esc(pkg.name)}" data-cc-key="${esc(JSON.stringify(key))}">
        <details><summary class="cc-columns">
          <span class="cc-key">${icon('chevron-right', 15)}${packageName(pkg)}</span>
          <span class="cc-selection"><small>${uiText('Выбранная версия')} · </small>${esc(pkg.version || unknown)}</span>
          <span class="cc-count"><small>${tabs.services} · </small>${pkg.count}</span>
          <span class="cc-owner"><small>${uiText('Владельцы')} · </small>${owners.map(esc).join(', ') || dash}</span>
        </summary>
        <div class="cc-detail">${pkg.services.map(row => `<div class="cc-consumer">
          <span><strong>${esc(row.title)}</strong> · ${esc(row.service)}
            ${row.origin === 'live' && row.stale ? `<code>${esc(row.revision.slice(0, 8))}</code>` : ''} ${notices(row)}</span>
          <span class="cc-owner"><small>${fields.owner} · </small>${esc(row.owner || dash)}</span>${openButton(row)}
        </div>`).join('')}
        ${pkg.moreServices ? `<p>${uiText('Показана часть данных. Уточните фильтры.')}</p>` : ''}</div>
        </details>
        <button data-cc-consumers="${esc(pkg.name)}" data-index="${index}" title="${uiText('Показать сервисы по имени и версии пакета')}">
          ${uiText('К сервисам')}${icon('arrow-right', 15)}
        </button>
      </div>`
    }).join('')
}

function renderContracts(data) {
  return headings([uiText('Название контракта'), fields.version, fields.owner]) +
    data.items.map(row => `<div class="cc-columns cc-row">
      <span class="cc-key">${icon('link-2', 16)}<strong>${esc(row.name)}</strong></span>
      <span>${esc(row.version)}</span><span>${esc(row.owner)}</span>
    </div>`).join('')
}

// The index can be current even when the analyzer skipped files or a CI
// publication is stale. Those conditions alone never start another search.
function refreshDelay(index) {
  if (index?.building || index?.updating) return 2000
  if (index?.failed || index?.waiting) return 15000
  return 0
}

function indexStatus({ index, analysisPartial, stalePublications, partial }) {
  const states = [
    ['building', 'clock-3', uiText('Готовим каталог')],
    ['updating', 'refresh-ccw', uiText('Обновляем каталог')],
    ['waiting', 'clock-3', uiText('Ожидаем публикацию')],
    ['failed', 'circle-alert', uiText('Обновление не удалось')],
  ]
  const pending = states.filter(([key]) => index?.[key])
  const oldest = index?.oldest && new Date(index.oldest)
  const projectForms = [uiText('проект'), uiText('проекта'), uiText('проектов')]
  const status = pending.map(([key, mark, title]) =>
    `<span data-cc-state="${key}">${icon(mark, 14)}${title}${index.total > 1 ? ' · ' + count(index[key], projectForms) : ''}</span>`).join('')
  const time = oldest && Number.isFinite(oldest.getTime()) ?
    `<time data-cc-oldest datetime="${esc(index.oldest)}">${uiText('Самый ранний снимок')} · ${date.format(oldest)}</time>` : ''
  const analysis = analysisPartial ? `<span class="cc-warning" data-cc-analysis>${icon('circle-alert', 14)}${uiText('Анализ неполный')}</span>` : ''
  const stale = stalePublications ? `<span class="cc-warning" data-cc-publication>${uiText('Публикация CI устарела')}</span>` : ''
  const flags = status + time + analysis + stale
  if (flags) return `<div class="cc-index"${pending.length ? ' data-cc-index' : ''}>${flags}</div>`
  return partial && !index ? `<span class="cc-warning">${uiText('Неполные данные')}</span>` : ''
}

function renderPage(data, tab) {
  const { offset, total, next_offset: next } = data
  const body = { services: renderServices, packages: renderPackages, contracts: renderContracts }
  const empty = tab === 'contracts'
    ? uiText('Нет доступных публичных контрактов. Подтверждённые связи между сервисами видны в их карточках.')
    : uiText('Попробуйте другие фильтры. Для поиска нужны доступные исходники или публикации CI.')
  const pending = refreshDelay(data.index) > 0
  const heading = data.partial ? uiText('В доступных данных совпадений нет') : uiText('Ничего не найдено')
  const noItems = pending ?
    `<p class="cc-empty">${uiText('Результаты обновятся автоматически.')}</p>` :
    `<div class="cc-empty">${icon('search', 25)}<h2>${heading}</h2><p>${empty}</p></div>`
  return `<div class="cc-meter" aria-live="polite">
    <strong>${tabs[tab]}${pending && !total ? '' : ' · ' + total}</strong>
    ${indexStatus(data)}
    ${offset || next != null ? `<div class="cc-pager">
      <button data-cc-page="${Math.max(0, offset - 25)}" aria-label="${uiText('Предыдущая страница')}" ${offset ? '' : 'disabled'}>${icon('chevron-left', 15)}</button>
      ${data.items.length ? `${offset + 1}–${offset + data.items.length}` : dash}
      <button data-cc-page="${next}" aria-label="${uiText('Следующая страница')}" ${next == null ? 'disabled' : ''}>${icon('chevron-right', 15)}</button>
    </div>` : ''}
  </div>
  ${data.items.length ? `<div class="cc-table" data-kind="${tab}">${body[tab](data)}</div>`
    : noItems}`
}

function downloadPage(tab, result) {
  // Project options can include unrelated workspaces outside the current query.
  const { projects, ...page } = result
  const url = URL.createObjectURL(new Blob([JSON.stringify(page, null, 2)], { type: 'application/json' }))
  const link = document.createElement('a')
  link.download = `atlas-${tab}.json`
  link.href = url
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

// Refresh only the results, preserving expanded items by service or package
// identity. Row positions can change after a new revision or a permission change.
function updateRows(output, html) {
  const rows = () => [...output.querySelectorAll('.cc-row')]
  const key = row => row.dataset.ccService || row.dataset.ccKey
  const old = new Map(rows().map(row => [key(row), row]))
  const focused = document.activeElement
  const scroll = output.parentElement.scrollTop
  output.innerHTML = html
  for (const row of rows()) {
    const previous = old.get(key(row))
    if (!previous) continue
    if (previous.querySelector('details[open]')) row.querySelector('details').open = true
    if (previous.querySelector('[data-cc-examples][aria-expanded=true]')) {
      const button = row.querySelector('[data-cc-examples]')
      if (button) {
        button.setAttribute('aria-expanded', 'true')
        button.nextElementSibling.hidden = false
      }
    }
    if (previous.contains(focused)) {
      const next = [...row.querySelectorAll('summary, button')].find(el =>
        el.tagName === focused.tagName && el.dataset.ccOpen === focused.dataset.ccOpen &&
        el.hasAttribute('data-cc-examples') === focused.hasAttribute('data-cc-examples'))
      next?.focus({ preventScroll: true })
    }
  }
  output.parentElement.scrollTop = scroll
}

export function mountCompanyCatalog(host, { request, openMap, openProject, projects = [], initialProject }) {
  const params = new URLSearchParams(location.hash.split('?')[1])
  let tab = Object.hasOwn(tabs, params.get('tab')) ? params.get('tab') : 'services'
  if (initialProject && !params.has('project')) params.set('project', initialProject)
  let values = readFilters(params, tab)
  let offset = /^\d{1,9}$/.test(params.get('offset')) ? Number(params.get('offset')) : 0
  let generation = 0, releaseMap, result, timer, rendered = ''
  const root = document.createElement('section')
  root.className = 'cc-catalog'
  root.setAttribute('data-company-catalog', '')
  root.innerHTML = `<div class="cc-content">
    <div class="cc-top">
      <h1>${uiText('Каталог компании')}</h1>
      <button data-cc-map title="${uiText('Показать сервисы текущей страницы на карте')}">${icon('network', 16)}${uiText('Карта выборки')}</button>
      <button data-cc-export title="${uiText('Выгрузить текущую страницу')}">${icon('arrow-down', 16)}${uiText('Выгрузить JSON')}</button>
    </div>
    <div class="cc-tabs">${Object.entries(tabs).map(([key, title]) =>
      `<button data-cc-tab="${key}">${title}</button>`).join('')}</div>
    <div class="cc-search"></div>
    <div class="cc-result"></div>
  </div>`
  host.replaceChildren(root)
  const content = root.querySelector('.cc-content')
  const search = root.querySelector('.cc-search')
  const output = root.querySelector('.cc-result')
  const map = root.querySelector('[data-cc-map]')
  const download = root.querySelector('[data-cc-export]')

  function updateForm() {
    for (const el of root.querySelectorAll('[data-cc-tab]'))
      el.setAttribute('aria-pressed', String(el.dataset.ccTab === tab))
    search.innerHTML = filters(tab, values, projects)
    map.hidden = tab !== 'services'
  }

  function closeMap() {
    releaseMap?.()
    releaseMap = null
    root.querySelector('.cc-map')?.remove()
    content.hidden = false
  }

  function checkFilters() {
    // Avoid exporting a previous, broader query while the user is narrowing it.
    const form = readFilters(new FormData(search.querySelector('form')), tab)
    const edited = Object.keys(fields).some(key => form[key] !== values[key])
    map.disabled = download.disabled = !result?.items.length || edited
  }

  function refresh() {
    if (!document.hidden && result && !releaseMap) load('refresh')
  }

  function visibility() {
    if (document.hidden) clearTimeout(timer)
    else if (refreshDelay(result?.index)) refresh()
  }

  async function load(action = 'list') {
    // All reads, including exports and maps, are re-authorized on the server.
    const id = ++generation
    clearTimeout(timer)
    const background = action === 'refresh'
    if (!background) {
      closeMap()
      result = null
      map.disabled = download.disabled = true
      output.innerHTML = `<p role="status" class="cc-empty">${uiText('Поиск по каталогу…')}</p>`
    }
    const query = new URLSearchParams(values)
    if (offset) query.set('offset', offset)
    const hash = new URLSearchParams(query)
    if (hash.get('scope') === 'all') hash.delete('scope')
    if (hash.get('mode') === 'service') hash.delete('mode')
    if (tab !== 'services') hash.set('tab', tab)
    if (!background) history.replaceState(history.state, '', '#/company' + (hash.size ? '?' + hash : ''))
    try {
      const data = await request(`catalog/v1/${action === 'map' ? 'map' : tab}?${query}`)
      if (id !== generation) return
      if (action === 'map') {
        content.hidden = true
        root.insertAdjacentHTML('beforeend', `<div class="cc-map">
          <div class="cc-top"><button data-cc-back>${icon('arrow-left', 15)}${uiText('К результатам')}</button>
            <strong>${uiText('Карта выборки')}</strong>${indexStatus(data)}</div><div class="cc-surface"></div></div>`)
        const cleanup = await openMap(root.querySelector('.cc-surface'), data)
        if (id === generation) releaseMap = cleanup
        else cleanup?.()
        return
      }
      if (data.projects && (!background || JSON.stringify(projects) !== JSON.stringify(data.projects))) {
        projects = data.projects
        const field = search.querySelector('[name="project"]')
        if (field) field.innerHTML = projectOptions(projects, field.value)
      }
      result = data
      const html = renderPage(data, tab)
      if (!background) output.innerHTML = html
      else if (rendered !== html) updateRows(output, html)
      rendered = html
      checkFilters()
      if (action === 'export') downloadPage(tab, data)
      const delay = refreshDelay(data.index)
      if (delay && !document.hidden) timer = setTimeout(refresh, delay)
    } catch (error) {
      if (id !== generation) return
      closeMap()
      result = null
      map.disabled = download.disabled = true
      if ([401, 403].includes(error.status)) {
        projects = []
        values = readFilters(new URLSearchParams(), tab)
        offset = 0
        updateForm()
        history.replaceState(history.state, '', '#/company')
      }
      output.innerHTML = `<p role="alert" class="cc-empty">${esc(error.message || uiText('Ошибка соединения'))}</p>`
    }
  }

  function show(nextTab, nextValues, nextOffset = 0) {
    tab = nextTab
    values = nextValues
    offset = nextOffset
    updateForm()
    load()
  }

  search.addEventListener('input', checkFilters)
  root.addEventListener('submit', event => {
    event.preventDefault()
    show(tab, readFilters(new FormData(event.target), tab))
  })
  root.addEventListener('click', event => {
    const button = event.target.closest('button')
    if (!button || button.disabled) return
    const d = button.dataset
    if (d.ccTab) {
      const keep = tab !== 'contracts' && d.ccTab !== 'contracts'
      show(d.ccTab, readFilters(keep ? new FormData(search.querySelector('form')) : new URLSearchParams(), d.ccTab))
    } else if ('ccMore' in d || 'ccExamples' in d) {
      const more = 'ccMore' in d ? search.querySelector('#cc-more') : button.nextElementSibling
      more.hidden = !more.hidden
      button.setAttribute('aria-expanded', String(!more.hidden))
    } else if ('ccReset' in d) show(tab, readFilters(new URLSearchParams(), tab))
    else if ('ccMap' in d) load('map')
    else if ('ccExport' in d) load('export')
    else if ('ccBack' in d) load()
    else if ('ccPage' in d) show(tab, values, Number(d.ccPage))
    else if ('ccConsumers' in d) {
      const pkg = result.items[Number(d.index)]
      show('services', { ...values, package: pkg.name, version: pkg.version || 'unknown' })
    } else if ('ccOpen' in d) {
      const rows = tab === 'packages' ? result.items.flatMap(pkg => pkg.services) : result.items
      const { project, branch, projectRevision, layer, origin } = rows.find(row => row.service === d.ccOpen)
      openProject(origin === 'live' ? { project, branch, revision: projectRevision, layer } : { project })
    }
  })
  document.addEventListener('visibilitychange', visibility)
  root.addEventListener('atlas-head', refresh)
  updateForm()
  load()
  return () => {
    generation++
    clearTimeout(timer)
    document.removeEventListener('visibilitychange', visibility)
    closeMap()
    root.remove()
  }
}
