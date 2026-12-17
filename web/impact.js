import { esc, icon } from './model.js'
import { uiText } from './i18n.js'
import { compareImpact, exportPlan, impactIndex, regressionPlan, traceImpact } from './impact-model.js'

const kinds = {
  method: [uiText('Метод'), 'square-code'],
  requirement: [uiText('Требование'), 'files'],
  scenario: [uiText('Сценарий'), 'route'],
  test: [uiText('Автотест'), 'flask-conical'],
  table: [uiText('Таблица'), 'database'],
  transition: [uiText('Переход'), 'waypoints'],
  event: [uiText('Событие'), 'git-fork'],
  component: [uiText('Компонент'), 'box'],
  file: [uiText('Файл'), 'file-code-2'],
  connection: [uiText('Связь'), 'link-2'],
  check: [uiText('Ожидание'), 'check-check'],
}
const degrees = {
  direct: uiText('Прямые'),
  indirect: uiText('Косвенные'),
  possible: uiText('Предположительные'),
}
const status = { planned: uiText('В плане'), doing: uiText('В работе'), none: uiText('Нет привязки к коду') }
const rowName = (item) => `${icon(kinds[item.kind][1], 15)}<span>${esc(item.id)}</span>
  <small>${kinds[item.kind][0]}</small>`

function lookup(index, value) {
  const query = value.toLowerCase().trim()
  const items = [...index.items.values()]
  const score = (item) => item.id.toLowerCase() === query ? 0 : item.id.toLowerCase().startsWith(query) ? 1 : 2
  const suggestions = query
    ? items.filter((item) => [item.id, item.title, kinds[item.kind][0]].some((s) => s.toLowerCase().includes(query)))
      .sort((a, b) => score(a) - score(b))
    : Object.keys(kinds).map((kind) => items.find((item) => item.kind === kind)).filter(Boolean)
  const buttons = suggestions.slice(0, 20).map((item) =>
    `<button type="button" class="im-name" data-impact-pick="${esc(item.key)}">${rowName(item)}</button>`)
  return suggestions.length
    ? `<h3>${query ? uiText('Найдено') + ' · ' + suggestions.length : uiText('Выберите объект')}</h3>
      ${buttons.join('')}${suggestions.length > buttons.length ? `<p>${uiText('Уточните запрос, чтобы увидеть остальные объекты.')}</p>` : ''}`
    : `<p class="im-note">${uiText('Ничего не найдено')}</p>`
}

function explanation(item) {
  const origin = item.origin === 'left' ? uiText('По предыдущей версии') : uiText('Объект изменения')
  const reasons = item.reasons.length ? item.reasons : [origin + ' · ' + item.id]
  return `<div data-impact-reason>
    ${item.title && item.kind !== 'requirement' ? `<b>${esc(item.title)}</b>` : ''}
    ${item.handler ? `<code>${esc(item.handler)}</code>` : ''}
    ${reasons.map((reason) => `<div>${esc(reason)}</div>`).join('')}</div>`
}

function relation(item) {
  const warning = item.gap ? uiText('Без теста') : status[item.status]
  return `<details data-impact-kind="${item.kind}" data-impact-id="${esc(item.id)}"
      data-impact-origin="${item.origin}" data-impact-degree="${item.degree}">
    <summary><span class="im-name">${rowName(item)}${icon('chevron-right', 13)}</span>
      ${item.kind === 'requirement' ? `<span class="im-rule">${esc(item.title)}</span>` : ''}
      ${item.origin === 'left' ? `<span class="im-old">${uiText('По предыдущей версии')}</span>` : ''}
      ${warning ? `<span class="im-gap">${warning}</span>` : ''}
    </summary>${explanation(item)}</details>`
}

function showLinks(result) {
  const items = [...result.rows.values()].filter((item) => item.key !== result.key)
  const order = Object.keys(kinds)
  const groups = Object.entries(degrees).map(([key, title]) => {
    const rows = items.filter((item) => item.degree === key)
      .sort((a, b) => order.indexOf(a.kind) - order.indexOf(b.kind))
    return !rows.length ? '' : `<div class="im-group" data-im-group="${key}">
      <h3>${title}<b>${rows.length}</b></h3>${rows.map(relation).join('')}</div>`
  })
  const note = result.previous ? uiText('Нет функциональных изменений в доступных слоях.')
    : uiText('В доступных слоях нет связей с этим объектом.')
  return groups.join('') || `<p class="im-note">${note}</p>`
}

function showPlan(result, plan, selected) {
  const { tests, manual } = plan
  const { project, revision, layers } = result.index.source
  const hasChecks = [...result.index.items.values()].some((item) =>
    item.kind === 'check' && result.rows.has('scenario:' + item.scenario))
  const noManual = hasChecks ? uiText('Среди затронутых ожиданий нет пробелов.')
    : uiText('В целевой версии нет затронутых ожиданий.')
  const sha = layers?.tests?.sha
  const download = project && revision
    ? `<button type="button" data-impact-export>${icon('arrow-down', 16)}${uiText('Скачать JSON')}</button>
      <p>${uiText('Выгрузка не запускает тесты.')}</p>`
    : `<p>${uiText('Для выгрузки нужна версия проекта.')}</p>`
  const options = tests.map(({ test, item }) => `<div class="im-option">
    <label><input type="checkbox" data-impact-test="${esc(test.id)}" ${selected.has(test.id) ? 'checked' : ''}>
      <span>${esc(test.id)}</span></label>
    <details><summary>${uiText('Почему в плане')}</summary>${explanation(item)}
      <code>${esc(test.target)}</code></details></div>`)
  const remaining = manual.map((item) => `<div class="im-manual" data-impact-manual="${esc(item.id)}">
    <b>${esc(item.id)}</b><p>${esc(item.title)}</p></div>`)
  return `<div class="im-plan">
    ${tests.length || manual.length ? `<div class="im-download">
      <div class="im-counts" aria-live="polite">
        <span>${uiText('Автотесты')} · <b data-im-selected></b></span>
        <span>${uiText('Вручную')} · <b>${manual.length}</b></span>
      </div>${download}
      ${sha && sha !== revision ? `<code>${uiText('Тесты')} · ${esc(sha.slice(0, 8))}</code>` : ''}</div>` : ''}
    <div class="im-group"><h3>${uiText('Автотесты')}<b data-im-selected></b>
      ${tests.length > 1 ? '<button type="button" data-im-all></button>' : ''}</h3>
      ${options.join('') || `<p class="im-note">${uiText('В целевой версии нет подходящих тестов.')}</p>`}</div>
    <div class="im-group"><h3>${uiText('Проверить вручную')}<b>${manual.length}</b></h3>
      ${remaining.join('') || `<p class="im-note">${noManual}</p>`}</div></div>`
}

function downloadPlan(plan) {
  const file = new Blob([JSON.stringify(plan, null, 2) + '\n'], { type: 'application/json' })
  const link = document.createElement('a')
  link.download = 'atlas-regression.json'
  link.href = URL.createObjectURL(file)
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 1000)
}

export function mountImpact(host, { model, state, node, comparison, close }) {
  let result = comparison ? compareImpact(comparison) : null
  const index = result?.index || impactIndex({ model: model.data, source: model.source }, state)
  const { source, access } = index
  const revision = (sha) => sha ? `<code title="${esc(sha)}">${esc(sha.slice(0, 8))}</code>` : uiText('Локальный снимок')
  host.innerHTML = `<div class="rs-head im-head">
    <h2>${icon('git-fork', 17)}${uiText('Влияние')}</h2>
    <button data-review-close type="button" class="icon-btn" aria-label="${uiText('Закрыть')}">${icon('x', 17)}</button>
    </div><div class="im-body">
    <div class="im-source">${comparison
      ? uiText('Было') + revision(result.previous) + icon('arrow-right', 14) + uiText('Стало')
      : uiText('Версия модели')}${revision(source.revision)}</div>
    ${comparison ? '' : `<label class="im-search">${icon('search', 16)}
      <input type="search" data-impact-search autocomplete="off" placeholder="${uiText('Имя или ID объекта')}"
        aria-label="${uiText('Найти объект для анализа')}"></label>`}
    <div class="im-content"></div></div>`
  const find = (selector) => host.querySelector(selector)
  const input = find('[data-impact-search]')
  const content = find('.im-content')
  const controller = new AbortController()
  const on = (el, name, fn) => el?.addEventListener(name, fn, { signal: controller.signal })
  let plan, selected

  function updateSelection() {
    const counts = content.querySelectorAll('[data-im-selected]')
    if (!counts.length) return
    const total = plan.tests.length
    for (const count of counts) count.textContent = selected.size + ' ' + uiText('из') + ' ' + total
    const all = find('[data-im-all]')
    if (all) all.textContent = selected.size === total ? uiText('Снять все') : uiText('Выбрать все')
    const button = find('[data-impact-export]')
    if (button) button.disabled = !selected.size && !plan.manual.length
  }
  function selectTab(tab) {
    for (const button of content.querySelectorAll('[data-impact-tab]'))
      button.setAttribute('aria-pressed', button.dataset.impactTab === tab)
    find('.im-result').innerHTML = tab === 'links' ? showLinks(result) : showPlan(result, plan, selected)
    updateSelection()
  }
  function display() {
    plan = regressionPlan(result)
    selected = new Set(plan.tests.map(({ test }) => test.id))
    const subject = index.items.get(result.key)
    const details = subject?.files?.size > 1
      ? uiText('Одно имя встречается в нескольких файлах. Для точного выбора найдите переход.')
      : subject?.kind === 'file' ? uiText('Влияние файла на конкретные методы требует проверки.') : ''
    content.innerHTML = `${subject ? `<div class="im-subject">${kinds[subject.kind][0]} · <b>${esc(subject.id)}</b></div>` : ''}
      ${details ? `<p class="im-note">${details}</p>` : ''}
      <div class="im-tabs">
        <button type="button" data-impact-tab="links">${uiText('Связи')}</button>
        ${access.tests ? `<button type="button" data-impact-tab="regression">${uiText('Регрессия')}
          <b>${plan.tests.length}</b></button>` : ''}
      </div><div class="im-result"></div>`
    selectTab('links')
  }
  function choose(key) {
    if (!index.items.has(key)) return
    result = traceImpact(index, key)
    input.value = ''
    display()
    host.parentElement.scrollTop = 0
    find('[data-impact-tab=links]').focus({ preventScroll: true })
    if (matchMedia('(max-width:760px)').matches) host.scrollIntoView({ block: 'start', inline: 'nearest' })
  }
  function search() {
    content.innerHTML = `<div class="im-options">${lookup(index, input.value)}</div>`
  }
  on(input, 'input', search)
  on(input, 'keydown', (event) => {
    if (event.key === 'Enter') find('[data-impact-pick]')?.click()
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      find('[data-impact-pick]')?.focus()
    }
  })
  on(host, 'click', (event) => {
    const d = event.target.closest('button')?.dataset
    if (!d) return
    if ('reviewClose' in d) return close()
    if (d.impactPick) choose(d.impactPick)
    if (d.impactTab) selectTab(d.impactTab)
    if ('imAll' in d) {
      const check = selected.size !== plan.tests.length
      selected.clear()
      for (const input of content.querySelectorAll('[data-impact-test]')) {
        input.checked = check
        if (check) selected.add(input.dataset.impactTest)
      }
      updateSelection()
    }
    if ('impactExport' in d) {
      const data = exportPlan(result, selected)
      if (data) downloadPlan(data)
    }
  })
  on(host, 'change', (event) => {
    const id = event.target.dataset.impactTest
    if (!id) return
    if (event.target.checked) selected.add(id)
    else selected.delete(id)
    updateSelection()
  })
  if (comparison) display()
  else if (node) choose(index.component(node.id)?.key)
  else search()
  return () => controller.abort()
}
