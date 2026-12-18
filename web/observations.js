import { locale, uiText } from './i18n.js'
import { esc, icon } from './model.js'
import { visible } from './trace.js'
import { renderDeviation, routeEvidence } from './deviation.js'

const operationNames = {
  login: 'POST /api/login', create: 'POST /api/create', files: 'GET /api/files',
  commit: 'POST /api/commit', sessions: 'INSERT', push: 'git push',
}
const results = {
  passed: uiText('Пройден'), failed: uiText('Не пройден'),
  skipped: uiText('Пропущен'), incomplete: uiText('Не завершён'),
}
const outcomes = {
  passed: uiText('Подтверждено'), failed: uiText('Ошибка проверки'),
  skipped: uiText('Пропущено'), unknown: uiText('Нет данных'),
}
const ratio = (count, total) => count + ' ' + uiText('из') + ' ' + total

function renderOutcomes(scenario, test, result) {
  const count = scenario.checks.length
  const rows = scenario.checks.map(check => {
    const linked = test.covers.includes(check.id)
    const binding = linked ? uiText('Этот тест') : check.bound.length ? uiText('Другой тест') : uiText('Без привязки')
    const explicit = Object.hasOwn(result.outcomes || {}, check.id) ? result.outcomes[check.id] : null
    const status = explicit || (result.checks.includes(check.id) ? 'passed' : 'unknown')
    return `<div class="ob-expect" data-obs-check="${esc(check.id)}" data-obs-outcome="${esc(status)}" data-obs-bound="${linked}">
      <div><code>${esc(check.id)}</code> ${esc(check.title)}</div>
      <span class="ob-binding">${binding}</span>
      <span class="ob-result">${outcomes[status]}</span>
    </div>`
  })
  return `<div class="ob-checks">
    <div class="ob-heading"><h3>${uiText('Проверки сценария')}</h3>
      <span>${uiText('Связано')} ${ratio(test.covers.length, count)}</span>
      <span>${uiText('Подтверждено отчётом')} ${ratio(result.checks.length, count)}</span>
    </div>
    <div class="ob-expect ob-columns">
      <span>${uiText('Ожидание')}</span><span>${uiText('Связь с тестом')}</span><span>${uiText('По отчёту')}</span>
    </div>${rows.join('')}
  </div>`
}

function observation(row) {
  if (row.kind === 'unknown') return `<div data-obs-kind="unknown">${icon('circle-help', 15)}
    <span>${uiText('Нет наблюдения')}</span></div>`
  const kind = row.kind === 'repeat' ? uiText('Повтор')
    : row.kind === 'extra' ? uiText('Дополнительно') : uiText('Наблюдалось')
  const status = row.status === 'error' ? uiText('Ошибка операции')
    : row.status === 'unset' ? uiText('Статус не указан') : ''
  const symbol = row.status === 'error' ? 'circle-alert'
    : row.kind === 'repeat' ? 'rotate-ccw' : row.kind === 'extra' ? 'plus' : 'circle-check'
  return `<div data-obs-kind="${esc(row.kind)}" data-obs-status="${esc(row.status)}">
    <span>${icon(symbol, 15)} ${row.kind === 'matched' && status ? status : kind}</span>
    ${row.kind === 'extra' ? `<code>${esc(operationNames[row.operation])} · ${esc(row.component)}</code>` : ''}
    ${row.kind !== 'matched' && status ? `<b>${status}</b>` : ''}
    <time>${esc(row.durationMs)} ${uiText('мс')}</time>
  </div>`
}

function pair(number, expected, observed) {
  // A missing span provides no evidence of divergence. Keep it separate from
  // explicit errors, retries and additional operations in the difference filter.
  const different = observed.some(row => row.status === 'error' || ['repeat', 'extra'].includes(row.kind))
  return `<div class="ob-pair"${number ? ` data-obs-call="${esc(number)}"` : ''}
      ${different ? 'data-obs-difference tabindex="-1"' : ''}>
    <div class="ob-expected">${expected}</div>
    <div class="ob-observed">${observed.map(observation).join('')}</div>
  </div>`
}

function stepComparison(model, step, rows, confirmed) {
  const calls = model.data.implements[step.ref]?.calls
  const named = (step.edge.path || []).filter(id => calls?.[id])
  const pairs = named.map((link, index) => {
    const number = step.num + '.' + (index + 1)
    const observations = rows.filter(row => row.number === number)
    const target = model.data.connections[link]?.to
    const expected = `<span>${number}</span> <code>${esc(calls[link])}</code><small>${esc(target)}</small>`
    return pair(number, expected, observations.length ? observations : [{kind: 'unknown'}])
  })
  for (const extra of rows.filter(row => row.kind === 'extra'))
    pairs.push(pair(null, uiText('Нет в шаге модели'), [extra]))
  if (!pairs.length) return ''
  // For the controlled save_tests trace, only the test report can confirm
  // an expected refusal. An error span alone carries no HTTP status.
  const check = step.id === 'denied' ? 'denied' : step.id === 'retry' ? 'conflict' : null
  const corroborated = check && confirmed.includes(check)
  return `<section data-obs-step="${esc(step.id)}">
    <h4><span>${uiText('Шаг')} ${step.num}</span> ${esc(model.data.triggers[step.edge.on].title)}
      ${step.edge.when ? `<small>${uiText('По модели')} · ${esc(step.edge.when)}
        ${corroborated ? `<b class="ob-confirmed">${uiText('Подтверждено отчётом')}</b>` : ''}</small>` : ''}
    </h4>
    ${pairs.join('')}
  </section>`
}

function renderTrace(model, scenario, trace, confirmed) {
  const {rows} = trace
  const missing = rows.filter(item => item.kind === 'unknown').length
  const observed = rows.filter(item => item.kind === 'matched').length
  const differences = rows.some(item => item.status === 'error' || ['repeat', 'extra'].includes(item.kind))
  return `<div class="ob-trace" data-obs-trace>
    <div class="ob-heading">
      <h3>${uiText('Вызовы')} · OpenTelemetry</h3>
      <span>${uiText('Вызовов модели в трассе')} · ${ratio(observed, observed + missing)}</span>
      ${missing ? `<span>${uiText('Нет наблюдения')} · ${missing}</span>` : ''}
    </div>
    <div class="ob-guide">
      <p>${uiText('Ошибка операции сама по себе не означает сбой теста.')}
        ${missing ? uiText('Трасса неполная. Для вызовов без наблюдения исход неизвестен.') : ''}</p>
      ${differences ? `<div class="ob-tools">
        <label><input type="checkbox" data-obs-filter> ${uiText('Ошибки операций, повторы и дополнительные вызовы')}</label>
        <button type="button" data-obs-first>${uiText('К первому событию')} ${icon('arrow-down', 14)}</button>
      </div>` : ''}
    </div>
    <div class="ob-pair ob-columns"><span>${uiText('Ожидается по модели')}</span><span>${uiText('Наблюдалось в трассе')}</span></div>
    ${scenario.steps.map(step => stepComparison(model, step, rows.filter(row => row.step === step.id), confirmed)).join('')}
  </div>`
}

function ciLink(href) {
  // Only surface a validated HTTPS target, including when reading older snapshots.
  if (!/^https:\/\/[a-zA-Z0-9.-]+(?::[0-9]{1,5})?(?:\/[a-zA-Z0-9_./-]*)?$/.test(href)) return ''
  try {
    const url = new URL(href)
    return `<a data-obs-ci href="${esc(href)}" rel="noopener noreferrer" target="_blank">
      ${uiText('Запуск CI')} · ${esc(url.host)} ${icon('external-link', 14)}</a>`
  } catch {
    return ''
  }
}

export function renderObservations(model, test, evidence = routeEvidence(model, test)) {
  if (!test || !visible(model, 'tests')) return ''
  const {report, revision} = model.source || {}
  const result = evidence?.result
  if (!result) return `<div class="ob-empty" data-observations data-obs-report="unknown">
    ${icon('clock-3', 15)} ${uiText('Для этой версии нет данных о запуске')}</div>`

  const scenario = model.data.scenarios[test.scenario]
  const trace = visible(model, 'code') && result.trace?.scenario === scenario.id ? result.trace : null
  const date = new Date(report.created)
  const created = Number.isFinite(date.getTime())
    ? date.toLocaleString(locale, {dateStyle: 'medium', timeStyle: 'short', timeZone: 'UTC'}) + ' UTC'
    : report.created
  return `<section class="panel ob-card" data-observations data-obs-report="${esc(result.status)}">
    <div class="ob-meta">
      <strong>${uiText('Результат запуска')}</strong>
      <b class="ob-badge">${results[result.status]}</b>
      <code title="${esc(revision)}">${esc(revision.slice(0, 8))}</code>
      <span>${esc(report.environment)}</span>
      <time datetime="${esc(report.created)}">${esc(created)}</time>
      ${ciLink(report.ciUrl)}
    </div>
    ${renderDeviation(evidence, scenario.steps.length)}
    <details>
      <summary data-obs-open>
        <b>${trace ? uiText('Сопоставить с трассой') : uiText('Проверки сценария')}</b>
        ${evidence.count === null ? '' : `<span>${uiText('Шаги запуска')} · ${ratio(evidence.count, scenario.steps.length)}</span>`}
        ${visible(model, 'code') ? `<span>${trace ? 'OpenTelemetry' : uiText('Без трассы')}</span>` : ''}
        ${icon('chevron-down', 16)}
      </summary>
      ${renderOutcomes(scenario, test, result)}
      ${trace ? renderTrace(model, scenario, trace, result.checks) : ''}
    </details>
  </section>`
}

// The test page is replaced during navigation. Keep this delegation independent
// of the lifetime of a particular card and do not change the map URL.
globalThis.document?.addEventListener('click', event => {
  const button = event.target.closest('[data-obs-first]')
  if (!button) return
  const row = button.closest('[data-obs-trace]').querySelector('[data-obs-difference]')
  row?.focus({preventScroll: true})
  row?.scrollIntoView({block: 'center'})
})
