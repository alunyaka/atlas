import { uiText } from './i18n.js'
import { esc, icon } from './model.js'
import { createRiskIndex, riskMetric, compareRisks } from './risk-model.js'
import { mountImpact } from './impact.js'

const kinds = {
  coverage: uiText('Покрытие тестами'),
  done: uiText('Реализация'),
  inventory: uiText('Описание требований'),
  runs: uiText('Запуски'),
  defects: uiText('Открытые дефекты'),
  churn: uiText('Изменчивость'),
  freshness: uiText('Актуальность'),
}
const statuses = {
  done: uiText('Готово'), doing: uiText('В работе'), planned: uiText('В плане'),
  missing: uiText('Нет привязки'), passed: uiText('Пройден'), failed: uiText('Ошибка'),
  incomplete: uiText('Не завершён'), skipped: uiText('Пропущен'), unknown: uiText('Нет результата'),
  critical: uiText('Критический'), high: uiText('Высокий'), medium: uiText('Средний'), low: uiText('Низкий'),
}
const tones = {
  bad: ['!', uiText('Требует внимания')], warn: ['△', uiText('Есть пробелы')],
  good: ['✓', uiText('По этому показателю замечаний нет')],
  neutral: ['•', uiText('Измерение')], unknown: ['?', uiText('Нет данных')],
}
const label = {
  coverage: uiText('Ожидания с тестами'), done: uiText('Готовые переходы'),
  inventory: uiText('Функции с требованиями'), runs: uiText('Пройдено тестов'),
  defects: uiText('Открытые дефекты'), churn: uiText('Изменения файлов'),
  freshness: uiText('Требуют сверки'),
}
const modelSource = {
  coverage: uiText('Связи covers в модели'), done: uiText('Статусы переходов в модели'),
  runs: uiText('Отчёт CI'),
}
function tone(metric) {
  if (metric.reason) return 'unknown'
  if ((metric.kind === 'coverage' && metric.critical.length) || metric.statuses?.failed || metric.severity?.critical)
    return 'bad'
  if (metric.kind === 'churn') return 'neutral'
  if (metric.kind === 'defects' || metric.kind === 'freshness') return metric.n ? 'warn' :
    metric.unmeasured ? 'neutral' : 'good'
  return metric.n === metric.total ? 'good' : 'warn'
}
function smallValue(result) {
  return result.reason ? '—' : ['churn', 'defects'].includes(result.kind)
    ? String(result.n) : result.n + '/' + result.total
}
function noMeasure(metric) {
  if (metric.reason === 'hidden') return uiText('Нет доступа к слою')
  if (metric.reason === 'disabled') return uiText('Слой выключен')
  if (metric.reason === 'empty') {
    if (['done', 'defects'].includes(metric.kind)) return uiText('Переходов нет')
    if (['churn', 'freshness'].includes(metric.kind)) return uiText('Нет связанных файлов')
    return uiText('Проверок не задано')
  }
  if (metric.reason === 'unlocated') return uiText('Для области в перечне нет привязок')
  if (metric.kind === 'runs') return uiText('Нет отчёта для этой версии')
  if (metric.unmeasured) return uiText('Для связанных файлов нет измерений')
  return uiText('Нет данных')
}

function badge(metric) {
  const color = tone(metric)
  const title = kinds[metric.kind] + ' · ' + (metric.reason ? noMeasure(metric) : smallValue(metric))
  return `<span class="rs-badge" data-risk-badge="${color}" title="${esc(title)}">
    ${metric.critical.length ? `<b title="${uiText('Критическая проверка без теста')}">!</b>` : ''}
    ${metric.critical.length && color === 'bad' ? '' : `<span>${tones[color][0]}</span>`}${smallValue(metric)}</span>`
}
function gapLink(gap, prefix = '') {
  return `<a class="rs-critical" data-risk-gap="${esc(gap.id)}"
    href="${esc(prefix)}#/scenario/${esc(gap.scenario)}/check/${esc(gap.check)}">
    <b>${icon('circle-alert', 15)}${uiText('Критическая проверка без теста')}</b>
    <code>${esc(gap.id)}</code><span><strong>${uiText('Ожидается')}</strong> · ${esc(gap.text)}</span>
    <span class="rs-next">${uiText('К ожиданию')}${icon('arrow-up-right', 14)}</span></a>`
}
const groupTotals = counts => Object.entries(counts)
  .map(([key, n]) => `<span>${statuses[key]} <b>${n}</b></span>`).join('')
const dateRange = period => esc(period.from) + ' — ' + esc(period.to)
const fileLink = (source, path) => {
  const key = Object.keys(source.sources || {}).find(key =>
    (key.startsWith('artifact:') || key.startsWith('code:')) && source.sources[key] === path)
  return key ? `<button type="button" data-open-source="${esc(key)}">${esc(path)}${icon('arrow-up-right', 14)}</button>`
    : `<code>${esc(path)}</code>`
}
function rowHTML(kind, row, source) {
  const ref = row.transition || row.ref
  const moduleLink = ref && '#/module/' + esc(ref.replace('.', '/'))
  if (kind === 'coverage') return `<a href="#/scenario/${esc(row.scenario)}/check/${esc(row.check)}">
    <strong>${row.covered ? uiText('Есть тест') : uiText('Без автотеста')}</strong>
    <code>${esc(row.id)}</code><span>${esc(row.text)}</span></a>`
  if (kind === 'done') return `<a href="${moduleLink}"><code>${esc(ref)}</code><b>${statuses[row.status]}</b></a>`
  if (kind === 'runs') return `<a href="#/test/${esc(row.id)}"><code>${esc(row.id)}</code><b>${statuses[row.status]}</b></a>`
  if (kind === 'inventory') return `<div><strong>${esc(row.title)}</strong>
    ${row.gap ? `<span>${esc(row.gap)}</span>` : row.requirements.map(id =>
      `<a href="#/requirement/${esc(id)}">${esc(id)}</a>`).join(' ')}</div>`
  if (kind === 'defects') return `<a href="${moduleLink}"><strong>${esc(row.id)} · ${statuses[row.severity]}</strong>
      <code>${esc(ref)}</code></a>`
  return `<div>${fileLink(source, row.path)}<span>${kind === 'churn' ? uiText('Изменений') + ' · ' + row.changes :
    (row.changed ? uiText('Требует сверки') : uiText('Без изменений')) + ' · ' + esc(row.reviewed)}</span></div>`
}
function detailList(metric, source) {
  const {kind, critical} = metric
  const rows = kind === 'coverage' ? metric.rows.filter(row => row.covered || !row.critical) : metric.rows
  if (!rows.length) return ''
  const render = row => rowHTML(kind, row, source)
  return `<div class="rs-rows">${rows.slice(0, 6).map(render).join('')}
    ${rows.length > 6 ? `<details><summary>${uiText('Показать остальные')} · ${rows.length - 6}</summary>
      ${rows.slice(6).map(render).join('')}</details>` : ''}</div>`
}

function riskValue(metric) {
  const { kind, n, total, statuses, severity, missing, unmeasured } = metric
  if (metric.reason) return `<div class="rs-unknown" data-risk-value data-reason="${metric.reason}">
    ${icon('circle-help', 16)}${noMeasure(metric)}</div>
    ${metric.reason === 'disabled' ? `<button type="button" class="rs-enable" data-risk-enable="${metric.layer}">
      ${uiText('Включить слой')} · ${metric.layer === 'code' ? uiText('Код') : uiText('Автотесты')}</button>` : ''}
    ${metric.tests ? `<span>${uiText('Без результата')} · ${metric.tests}</span>` : ''}`
  const count = kind === 'defects' ? uiText('Затронуто переходов') + ' · ' + total :
    kind === 'churn' ? uiText('Измерено файлов') + ' · ' + total : ''
  return `<div class="rs-total" data-risk-value data-n="${n}" data-total="${total}" data-tone="${tone(metric)}">
    <span>${label[kind]}</span><strong>${n} <small>${count || uiText('из') + ' ' + total}</small></strong>
    ${count ? '' : `<div class="rs-bar" style="--fraction:${100*n/total}%"></div>`}</div>
    ${statuses || severity ? `<div class="rs-split">${groupTotals(statuses || severity)}</div>` : ''}
    ${missing ? `<span>${uiText('Нет привязки к коду')} · ${missing}</span>` : ''}
    ${unmeasured ? `<span>${uiText('Файлов без данных')} · ${unmeasured}</span>` : ''}`
}

export function riskPanel(metric, node, source) {
  const { kind, evidence, period, report, critical } = metric
  const legend = ['unknown', ...(kind === 'churn' ? ['neutral'] : ['good','warn', 'bad'])]
  const origin = evidence?.source || modelSource[kind]
  return `<div class="rs-head">
    <h2>${icon('layers-3', 17)}${uiText('Показатели')}</h2>
    <button data-review-close type="button" class="icon-btn" aria-label="${uiText('Закрыть')}">${icon('x', 17)}</button>
  </div>
  <div class="rs-controls">
    <div class="rs-area">${node ? `<button type="button" data-risk-all>${icon('arrow-left', 14)}${uiText('Вся карта')}</button>
        <strong>${esc(node.title)}</strong>` : `<strong>${uiText('Вся карта')}</strong>`}</div>
    <select data-metric aria-label="${uiText('Показатель')}">
      <option value="">${uiText('Без раскраски')}</option>
      ${Object.entries(kinds).map(([key, title]) => `<option value="${key}" ${key === kind ? 'selected' : ''}>${title}</option>`).join('')}
    </select>
    ${period ? `<select data-risk-period aria-label="${uiText('Период')}">
      ${evidence.periods.map((p,i) => `<option value="${i}" ${p === period ? 'selected' : ''}>${dateRange(p)}</option>`).join('')}</select>
      <span>${period.partial ? uiText('Неполная история') : uiText('История за весь период')}</span>` : ''}
    ${riskValue(metric)}
    ${critical.length ? gapLink(critical[0]) : ''}
    ${critical.length > 1 ? `<details><summary>${uiText('Другие критические пробелы')} · ${critical.length-1}</summary>
       ${critical.slice(1).map(row => gapLink(row)).join('')}</details>` : ''}
    ${critical.length ? `<p class="rs-context">${uiText('Один пробел отмечается на всех узлах сценария. В общем итоге он учтён один раз.')}</p>` : ''}
    <div class="rs-source"><span>${uiText('Версия модели')} · <code data-risk-revision title="${esc(source.revision || '')}">${esc(source.revision?.slice(0,8) || uiText('локальный снимок'))}</code></span>
      ${origin ? `<span>${uiText('Источник')} · ${esc(origin)}</span>` : ''}
      ${report ? `<span>${esc(report.environment)} · ${esc(report.created)}</span>` : ''}
      ${evidence?.scope ? `<details><summary>${uiText('Границы перечня')} · ${esc(evidence.revision.slice(0,8))}</summary>${esc(evidence.scope)}</details>` : ''}
    </div>
    ${kind === 'inventory' && evidence ? `<p class="rs-context">${uiText('Для узлов учитываются только связанные функции. Функции без требования видны только на всей карте.')}</p>` : ''}
    ${kind === 'coverage' && !critical.length && !metric.reason ? `<p>${uiText('Каждое ожидание сценария учитывается один раз. Результаты запуска показаны отдельно.')}</p>` : ''}
    <div class="rs-legend">${legend.map(t => `<span data-tone="${t}"><b>${tones[t][0]}</b>${tones[t][1]}</span>`).join('')}</div>
  </div>${detailList(metric, source)}`
}

function coverageGains({ gains, after }, query) {
  if (!gains.length) return ''
  const runs = new Map((after.report?.results || []).map(result => [result.test, result]))
  const row = item => `<div class="rs-gain" data-coverage-gain="${esc(item.id)}">
    <a href="${esc(query)}#/scenario/${esc(item.scenario)}/check/${esc(item.check)}">
      + <code>${esc(item.id)}</code></a>
    ${item.tests.map(id => {
      const run = runs.get(id)
      const status = run && statuses[run.status]
      return `<a href="${esc(query)}#/test/${esc(id)}" data-gain-test="${esc(id)}">
        ${icon('flask-conical', 14)}<code>${esc(id)}</code>
        ${status ? `<span>${status}</span>` : ''}${icon('arrow-up-right', 14)}</a>`
    }).join('')}</div>`
  return `<div class="rs-gains"><b>${uiText('Впервые с тестами')} · ${gains.length}</b>
    ${row(gains[0])}
    ${gains.length > 1 ? `<details><summary>${uiText('Показать остальные')} · ${gains.length - 1}</summary>
      ${gains.slice(1).map(row).join('')}</details>` : ''}</div>`
}

export function comparisonReadiness(comparison) {
  const result = compareRisks(comparison)
  const action = `<button class="rs-impact" type="button" data-review="impact">
    ${icon('git-fork', 16)}${uiText('Влияние')}${icon('chevron-right', 14)}</button>`
  if (!result) return action
  const { before, after, added, removed, delta, gaps } = result
  const { project, branch, revision } = comparison.right.source
  const query = '?' + new URLSearchParams({ project, branch, revision })
  const testList = (ids, op) => ids.length ? `<div class="rs-tests">
      <strong>${op}${ids.length}</strong>
      ${ids.slice(0,3).map(id => `<code data-risk-${op === '+' ? 'added' : 'removed'}="${esc(id)}">${esc(id)}</code>`).join('')}
      ${ids.length > 3 ? '…' : ''}</div>` : ''
  return `<section class="rs-release" data-risk-delta>
    ${testList(added, '+') + testList(removed, '−')}
    <div>${uiText('Изменение покрытия')} <b data-risk-count data-delta="${delta}">${delta > 0 ? '+' : ''}${delta}</b>
    <span>${before.covered}/${before.total} → ${after.covered}/${after.total}</span></div>
    ${coverageGains(result, query)}
    ${gaps.length ? gapLink(gaps[0], query) : ''}
    ${gaps.length > 1 ? `<details><summary>${uiText('Другие критические пробелы')} · ${gaps.length-1}</summary>
       ${gaps.slice(1).map(g => gapLink(g, query)).join('')}</details>` : ''}
    <span>${after.report ? uiText('Отчёт CI') + ' · ' + esc(after.report.environment) : uiText('Нет отчёта для этой версии')} · <code>${esc(revision.slice(0, 8))}</code></span>
  </section>${action}`
}

export function reviewBar(tabs) {
  return `<div class="rs-bar-row">${tabs}
    <div class="rs-launch">
      <button type="button" data-review-menu aria-expanded="false">${uiText('Анализ')}${icon('chevron-down',14)}</button>
      <div class="rs-buttons">
        <button type="button" data-review="risk" aria-pressed="false">${icon('layers-3',16)}${uiText('Показатели')}</button>
        <button type="button" data-review="impact" aria-pressed="false">${icon('git-fork',16)}${uiText('Влияние')}</button>
      </div></div></div>`
}

// Reuse the existing inspector. Its original nodes, selection and scroll survive
// a round trip, including when the selection was an individual call or test.
export function mountReview(page, {model, index, state, panel, enableLayer, sizeMap, save}) {
  const inspector = page.querySelector('.am-inspector')
  const menu = page.querySelector('[data-review-menu]')
  const bar = menu.parentElement
  const host = document.createElement('section')
  host.className = 'review-panel'
  host.hidden = true
  inspector.append(host)
  const mobile = () => matchMedia('(max-width:760px)').matches
  let risks, node, cleanup, prior, active, period = 0
  let kind = Object.hasOwn(kinds,state.metric) ? state.metric : 'coverage'
  const current = () => node === undefined ? index.nodes.get(state.local?.id) : node
  const measure = id => riskMetric(risks, kind, id, {show:state.show, period})
  let marked = new Map()
  function getBadge(id) {
    if (active !== 'risk') return ''
    if (!marked.has(id)) marked.set(id, badge(measure(id)))
    return marked.get(id)
  }
  function paint() {
    marked.clear()
    state.riskBadge = active === 'risk' ? getBadge : null
    for (const el of page.querySelectorAll('[data-risk-badge]')) el.remove()
    for (const el of page.querySelectorAll('.rs-selected')) el.classList.remove('rs-selected')
    if (active === 'risk') {
      for (const el of page.querySelectorAll('.am-roots [data-node],[data-local-node]')) {
        const id = el.dataset.node || el.dataset.localNode
        el.insertAdjacentHTML('beforeend', getBadge(id))
        el.classList.toggle('rs-selected', current()?.id === id)
      }
    }
    sizeMap()
  }
  function toggleMenu(open) {
    menu.setAttribute('aria-expanded',open)
  }
  function press() {
    for (const b of bar.querySelectorAll('[data-review]'))
      b.setAttribute('aria-pressed', b.dataset.review === active)
    toggleMenu(false)
    inspector.classList.toggle('reviewing',!!active)
    host.hidden = !active
    state.metric = active === 'risk' ? kind : null
  }
  function close() {
    if (!active) return false
    cleanup?.()
    cleanup = null
    active = null
    node = undefined
    press()
    host.replaceChildren()
    panel(prior.open)
    inspector.scrollTop = prior.offset
    paint()
    save(state)
    prior.trigger?.focus({ preventScroll: true })
    if (mobile()) prior.scroll.scrollTop = prior.top
    return true
  }
  function display({focus = false} = {}) {
    if (!active) return
    cleanup?.()
    cleanup = null
    host.replaceChildren()
    panel(true)
    press()
    if (active === 'risk') {
      risks ||= createRiskIndex(model, index)
      host.innerHTML = riskPanel(measure(current()?.id), current(), model.source)
    } else {
      cleanup = mountImpact(host, {model, state, node: current(), close})
    }
    if (mobile()) host.insertAdjacentHTML('beforeend',
      `<button type="button" data-risk-back>${icon('arrow-left',14)}${uiText('К карте')}</button>`)
    paint()
    inspector.scrollTop = 0
    if (focus) {
      const destination = host.querySelector('[data-metric],[data-impact-search]') || host.querySelector('[data-review-close]')
      destination?.focus({preventScroll:true})
      if (mobile()) host.scrollIntoView({block:'start'})
    }
  }
  function open(mode) {
    if (active === mode) return close()
    if (!active) {
      const scroll = page.closest('main')
      const trigger = menu.offsetWidth ? menu : bar.querySelector('[data-review="' + mode + '"]')
      prior = {scroll, top:scroll.scrollTop, open:!inspector.hidden, offset:inspector.scrollTop, trigger}
      const selected = page.querySelector('.am-roots [data-node].selected')
      if (selected && !state.local) node = index.nodes.get(selected.dataset.node)
    }
    active = mode
    display({focus:true})
    save(state)
  }
  function select(part) {
    if (!active) return false
    node = part
    display()
    if (mobile()) host.scrollIntoView({block:'start'})
    return true
  }
  function escape(event) {
    if (event.key !== 'Escape' || document.querySelector('dialog[open]')) return
    if (menu.getAttribute('aria-expanded') === 'true') {
      toggleMenu(false)
      menu.focus()
    } else if (!close()) return
    event.preventDefault()
    event.stopImmediatePropagation()
  }
  function collapse(event) {
    if (!bar.contains(event.target)) toggleMenu(false)
  }
  bar.onclick = event => {
    const button = event.target.closest('button')
    if (button === menu) toggleMenu(menu.getAttribute('aria-expanded') !== 'true')
    if (button?.dataset.review) open(button.dataset.review)
  }
  host.addEventListener('change', event => {
    const d = event.target.dataset
    if ('metric' in d) {
      if (!event.target.value) return close()
      kind = event.target.value
    } else if ('riskPeriod' in d) period = Number(event.target.value)
    else return
    display()
    host.querySelector('metric' in d ? '[data-metric]' : '[data-risk-period]').focus({preventScroll:true})
    save(state)
  })
  host.addEventListener('click', event => {
    const button = event.target.closest('button')
    if (!button) return
    const d = button.dataset
    if ('reviewClose' in d && active === 'risk') close()
    else if (d.riskEnable) enableLayer(d.riskEnable)
    else if ('riskAll' in d) {
      node = null
      display()
    } else if ('riskBack' in d) page.scrollIntoView({block:'start'})
  })
  document.addEventListener('keydown',escape,true)
  document.addEventListener('pointerdown',collapse)
  return {
    start() {
      if (Object.hasOwn(kinds,state.metric)) open('risk')
      else state.metric = null
    },
    refresh() { node = undefined; display() },
    select, close,
    cleanup() {
      document.removeEventListener('keydown',escape,true)
      document.removeEventListener('pointerdown',collapse)
      cleanup?.()
    },
  }
}
