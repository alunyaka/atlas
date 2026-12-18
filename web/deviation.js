import { uiText } from './i18n.js'
import { esc, icon } from './model.js'
import { visible } from './trace.js'

// A step is identified by its position, instance and action. Separate instances
// of the same module can take the same transition at different points.
function difference(model, scenario, result) {
  const value = result.deviation
  const step = scenario.steps[result.steps.length]
  if (!step || value?.step !== step.id || !['failed', 'incomplete'].includes(result.status)) return null
  const {kind, observed} = value
  const ref = step.instance + '.' + step.transition
  const expected = {id: ref, title: model.data.triggers[step.edge.on].title}
  if (kind === 'missing' && !Object.hasOwn(value, 'observed'))
    return {step, kind, expected, actual: {title: uiText('Шаг не наблюдался')}}
  if (kind === 'transition' && typeof observed === 'string' && observed !== ref) {
    const parts = observed.split('.')
    if (parts.length !== 2 || !Object.hasOwn(scenario.use, parts[0])) return null
    const mod = model.data.modules[scenario.use[parts[0]]]
    if (!Object.hasOwn(mod.transitions, parts[1])) return null
    const title = model.data.triggers[mod.transitions[parts[1]].on].title
    return {step, kind, expected, actual: {id: observed, title}}
  }
  if (kind === 'via' && observed !== step.via && (observed === null || result.steps.includes(observed))) {
    const via = id => id ? uiText('Событие из шага') + ' ' + id : uiText('Внешнее событие')
    return {step, kind, expected: {...expected, via: via(step.via)}, actual: {...expected, via: via(observed)}}
  }
  return null
}

export function routeEvidence(model, test) {
  const {revision, report} = model.source || {}
  if (!test || !visible(model, 'tests') || !revision || report?.revision !== revision ||
      !Array.isArray(report.results)) return null
  const rows = report.results.filter(row => row?.test === test.id)
  if (rows.length !== 1) return null
  const scenario = model.data.scenarios[test.scenario]
  const result = rows[0]
  const {steps} = result
  if (!Array.isArray(steps) || steps.length > scenario.steps.length ||
      !steps.every((id, i) => id === scenario.steps[i].id)) return {result, count: null}
  return {result, count: steps.length, difference: difference(model, scenario, result)}
}

function description(label, item) {
  return `<div><span>${label}</span>
    <b>${esc(item.title)}</b>${item.id ? `<code>${esc(item.id)}</code>` : ''}
    ${item.via ? `<strong>${esc(item.via)}</strong>` : ''}</div>`
}

export function renderDeviation(evidence, total) {
  const {result, count, difference} = evidence
  if (!difference) {
    if (count === total && result.status === 'passed') return ''
    const recorded = count === 1 ? uiText('Записан шаг 1.') : count > 1
      ? uiText('Записаны шаги') + ' 1–' + count + '.' : uiText('Нет подтверждённых шагов.')
    const reason = count === total ? uiText('Все шаги совпали. Расхождений в маршруте не зафиксировано.')
      : recorded + ' ' + uiText('Данных для определения расхождения недостаточно.')
    return `<div class="ob-note" data-deviation="unknown">${icon('info', 15)} ${reason}</div>`
  }
  const {step, kind, expected, actual} = difference
  const prefix = count === 1 ? uiText('Совпал шаг 1') : uiText('Совпали шаги') + ' 1–' + count
  return `<section class="ob-difference" data-deviation="${kind}" data-deviation-step="${esc(step.id)}">
    <div class="ob-diff-head">
      <h3>${count ? uiText('Первое расхождение') + ' · ' + uiText('Шаг') + ' ' + step.num : uiText('Расхождение с первого шага')}</h3>
      ${count ? `<span>${prefix}</span>` : ''}
      <button type="button" data-via="${esc(step.id)}">${uiText('К шагу')} ${step.num} ${icon('arrow-down', 14)}</button>
    </div>
    <div class="ob-diff-pair">
      ${description(uiText('Ожидалось по модели'), expected)}
      ${description(uiText('Записано в отчёте'), actual)}
    </div>
  </section>`
}
