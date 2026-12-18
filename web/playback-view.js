import { esc } from './model.js'
import { uiText } from './i18n.js'

// Inline transport controls keep playback independent of the icon sprite.
const shapes = {
  play: 'M6 4v16l13-8z',
  pause: 'M6 5h4v14H6z M14 5h4v14h-4z',
  previous: 'M5 5v14 M19 5L9 12l10 7z',
  next: 'M19 5v14 M5 5l10 7-10 7z',
  close: 'M6 6l12 12M18 6L6 18',
  restart: 'M3 11a9 9 0 1 1 2.5 7 M3 4v7h7',
  down: 'M6 9l6 6 6-6',
  arrow: 'M4 12h16M14 6l6 6-6 6',
  back: 'M20 12H4M10 6l-6 6 6 6',
  alert: 'M12 8v5m0 3v.2M12 3a9 9 0 1 0 .1 0Z',
  branch: 'M6 4v16m0-4c0-6 12 0 12-10M15 7l3-3 3 3',
}
function glyph(key, size = 16) {
  const fill = ['play', 'pause', 'next', 'previous'].includes(key) ? 'currentColor' : 'none'
  return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="${fill}" aria-hidden="true"
    stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="${shapes[key]}"/></svg>`
}

export function playIcon(size = 14) {
  return glyph('play', size)
}

const statusText = {
  passed: uiText('Пройден'),
  failed: uiText('Ошибка'),
  incomplete: uiText('Неполный результат'),
  skipped: uiText('Пропущен'),
}
const checkText = {
  selected: uiText('Этот тест'),
  other: uiText('Другой тест'),
  missing: uiText('Без теста'),
  bound: uiText('Есть тест'),
}
const ratio = (count, total) => count + ' ' + uiText('из') + ' ' + total
const label = (title) => `aria-label="${title}" title="${title}"`
const html = new WeakMap()

// Controls, an open disclosure and the focused button must stay put during
// each tick. Each slot is replaced only if its actual contents have changed.
function update(slot, next) {
  if (html.get(slot) === next) return
  const disclosures = [...slot.querySelectorAll('details[open]')].map((node) => node.dataset.pbFold)
  const focused = document.activeElement
  const token = slot.contains(focused) && focused.dataset.pbFocus
  slot.innerHTML = next
  html.set(slot, next)
  for (const details of slot.querySelectorAll('details'))
    if (disclosures.includes(details.dataset.pbFold)) details.open = true
  if (token) [...slot.querySelectorAll('[data-pb-focus]')].find((item) =>
    item.dataset.pbFocus === token)?.focus({ preventScroll: true })
}

function setup(controls, body) {
  controls.innerHTML = `<div class="pb-source"></div>
    <div class="pb-counter" aria-live="polite" aria-atomic="true"></div>
    <select data-pb-speed ${label(uiText('Скорость показа'))}>
      <option value="0.5">0.5×</option><option value="1">1×</option><option value="2">2×</option>
    </select>
    <button type="button" data-pb="close" ${label(uiText('Завершить показ'))}>${glyph('close', 18)}</button>
    <div class="pb-motion">
      <button type="button" data-pb="previous" ${label(uiText('Предыдущий шаг'))}>${glyph('previous')}</button>
      <button type="button" class="pb-toggle"></button>
      <button type="button" data-pb="next" ${label(uiText('Следующий шаг'))}>${glyph('next')}</button>
    </div>
    <input type="range" min="1" step="1" data-pb-position ${label(uiText('Шаг сценария'))}>
    <div class="pb-map-tools">
      <div class="pb-emphasis" role="group" aria-label="${uiText('Подсветка маршрута')}">
        <button type="button" data-pb="whole">${uiText('Весь путь')}</button>
        <button type="button" data-pb="focus">${uiText('Фокус на шаге')}</button>
      </div>
      <button type="button" data-pb="show-map" title="${uiText('Показать на карте')}">${uiText('К шагу')}${glyph('arrow', 14)}</button>
    </div>
    <div class="pb-coverage"></div><div class="pb-gap"></div>`
  body.innerHTML = `<div class="pb-evidence"></div><div class="pb-current"></div>
    <div class="pb-extras"></div><div class="pb-checks"></div><div class="pb-route"></div>`
}

function controlsView(controls, data, cursor, frame, total, run) {
  const find = (selector) => controls.querySelector(selector)
  controls.dataset.pbStatus = cursor.ended ? 'ended' : cursor.playing ? 'playing' : 'paused'
  controls.dataset.pbSource = run ? 'run' : 'model'
  update(find('.pb-source'), data.report
    ? `<select data-pb-mode ${label(uiText('Источник показа'))}>
        <option value="model">${uiText('Модель')}</option>
        <option value="run">${uiText('Отчёт')}</option></select>`
    : `<span>${uiText('Модель')}</span>`)
  const mode = find('[data-pb-mode]')
  if (mode) mode.value = run ? 'run' : 'model'
  const step = frame ? uiText('Шаг') + ' ' + ratio(frame.num, total) : ''
  update(find('.pb-counter'), frame ? `${step}<span> · ${esc(frame.action)}</span>` : '')
  const speed = find('[data-pb-speed]')
  speed.value = String(cursor.speed)
  speed.hidden = find('.pb-motion').hidden = !frame
  const toggle = find('.pb-toggle')
  const state = cursor.ended ? 'restart' : cursor.playing ? 'pause' : 'play'
  const name = cursor.ended ? uiText('Сначала') : cursor.playing ? uiText('Пауза') : uiText('Продолжить')
  toggle.dataset.pb = cursor.ended ? 'restart' : 'toggle'
  toggle.title = name
  toggle.setAttribute('aria-label', name)
  update(toggle, glyph(state))
  find('[data-pb=previous]').disabled = cursor.position <= 0
  find('[data-pb=next]').disabled = cursor.position >= total - 1
  const range = find('[data-pb-position]')
  find('.pb-map-tools').hidden = !frame
  find('[data-pb=show-map]').hidden = !frame?.hasPath
  find('[data-pb=whole]').setAttribute('aria-pressed', String(!cursor.focus))
  find('[data-pb=focus]').setAttribute('aria-pressed', String(cursor.focus))
  range.hidden = !frame
  range.disabled = total < 2
  range.max = String(Math.max(total, 1))
  range.value = String(frame?.num || 1)
  range.setAttribute('aria-valuetext', frame ? step + ' · ' + frame.action : '')
  range.style.setProperty('--pb-index', String(total > 1 ? cursor.position / (total - 1) : 0))
  range.style.setProperty('--pb-steps', String(Math.max(1, total - 1)))
  const { test, coverage } = data
  const count = coverage?.total ? ratio(test ? coverage.selected : coverage.covered, coverage.total)
    : uiText('Нет проверок')
  update(find('.pb-coverage'), coverage && frame
    ? `<button type="button" data-pb="jump-details" data-pb-coverage>
        <span>${test ? esc(test.id) : uiText('Проверки')}</span><b>${coverage.total ? uiText('Связано') + ' ' : ''}${count}</b>${glyph('down', 13)}</button>` : '')
  const missing = data.checks.filter(({ kind }) => kind === 'missing')
  update(find('.pb-gap'), missing.length && frame
    ? `<button type="button" data-pb="jump-details" data-pb-gap="${esc(missing[0].id)}">
      ${glyph('alert', 15)}<span>${uiText('Без теста')} · ${esc(missing[0].id)}</span>
      ${missing.length > 1 ? `<b>+${missing.length - 1}</b>` : ''}</button>` : '')
}

function renderEvidence(data, cursor, run) {
  const report = data.report
  if (!run) return report?.partial && cursor.position >= report.steps.length
    ? `<div class="pb-limit">${uiText('Этот шаг есть только в модели. Отчёт завершился раньше.')}</div>` : ''
  const recorded = report.steps.length
  const boundary = !recorded ? uiText('В отчёте нет записанных шагов.')
    : report.partial && cursor.ended ? uiText('Подтверждённые шаги закончились.') : ''
  return `<div data-pb-report="${esc(report.status)}" data-pb-count="${recorded}" data-pb-partial="${report.partial}">
    <h3>${uiText('Отчёт запуска')}<strong>${statusText[report.status]}</strong></h3>
    <p>${esc(report.environment)} · <code title="${esc(report.revision)}">${esc(report.revision.slice(0, 8))}</code></p>
    <p>${uiText('Подтверждено проверок')} · ${ratio(report.checks.length, data.checks.length)}</p>
    <p>${uiText('Записано шагов')} · ${ratio(recorded, data.frames.length)}</p>
    <a class="pb-run-link" href="#/test/${esc(data.test.id)}/observations">${uiText('К результатам теста')}${glyph('arrow',14)}</a>
    ${boundary ? `<p class="pb-limit">${boundary}</p>` : ''}
    ${recorded && report.partial && cursor.ended
      ? `<button type="button" data-pb="continue">${uiText('Продолжить по модели')}${glyph('arrow')}</button>` : ''}
  </div>`
}

function renderBranches(frame, back) {
  const choices = frame.alternatives.map((item) => `<button type="button"
    data-pb-branch="${esc(item.scenario)}" data-pb-focus="branch-${esc(item.scenario)}">
    <strong>${esc(item.when || item.title)}</strong>
    <span>${esc(item.title)} → ${esc(item.after.title)}</span></button>`)
  return `${choices.length ? `<details data-pb-fold="branches-${esc(frame.id)}" class="pb-branches">
    <summary data-pb="branches" data-pb-focus="branches">${glyph('branch')}${uiText('Ветки')} · ${choices.length}
      ${glyph('down')}</summary>${choices.join('')}</details>` : ''}
    ${back ? `<button type="button" data-pb="return" data-pb-focus="return">${glyph('back')}
      ${uiText('Вернуться к')} ${esc(back)}</button>` : ''}`
}

function renderFrame(data, frame, run, back) {
  const callsLabel = !run ? uiText('Вызовы по модели') : data.report.hasTrace
    ? uiText('Вызовы по модели. Сопоставление с трассой доступно в результатах теста.') : uiText('Вызовы по модели. В отчёте не подтверждены.')
  const { before, after, via, previous, actor } = frame
  const calls = frame.calls.map((call, index) => {
    const row = `<b>${esc(call.number)}</b><span>${esc(call.label)}</span>`
    const endpoints = `${esc(call.from.title)} → ${esc(call.to.title)}`
    return run ? `<div class="pb-call" title="${endpoints}">${row}</div>`
      : `<button type="button" class="pb-call" data-pb-call="${index}" data-pb-focus="call-${index}"
        data-pb-number="${esc(call.number)}" title="${endpoints}">${row}</button>`
  })
  const cause = via
    ? `<span data-pb-via="${via}">${uiText('Из шага')} ${via}</span>`
    : actor ? esc(actor.title) : uiText('Участник не указан')
  return `<section data-pb-frame="${esc(frame.id)}" data-pb-ref="${esc(frame.ref)}">
    <h3><span class="pb-num">${frame.num}</span>${esc(frame.action)}</h3>
    <p class="pb-actor">${cause} · ${esc(frame.instance)}</p>
    ${frame.when ? `<p data-pb-when>${esc(frame.when)}</p>` : ''}
    ${previous ? `<p data-pb-previous="${previous}">${uiText('Предыдущая попытка')} · ${uiText('Шаг')} ${previous}</p>` : ''}
    <div class="pb-state">
      <small>${uiText('По модели')} · ${esc(frame.ref)}</small>
      <div><span data-pb-before="${esc(before.id)}">${esc(before.title)}</span>${glyph('arrow')}
        <span data-pb-after="${esc(after.id)}">${esc(after.title)}</span></div>
      ${before.id === after.id ? `<small>${uiText('Состояние не изменилось')}</small>` : ''}
    </div>
    ${frame.emit.length ? `<p class="pb-emitted">${uiText('События по итогам шага')} · ${frame.emit.map((item) => esc(item.title)).join(', ')}</p>` : ''}
    ${calls.length ? `<div class="pb-calls"><small>${callsLabel}</small>
      ${calls.join('')}</div>` : ''}
    ${!frame.hasPath ? `<p>${uiText('Путь не задан')}</p>`
      : data.codeVisible && !calls.length ? `<p>${uiText('Нет именованных вызовов')}</p>` : ''}
    ${run ? '' : renderBranches(frame, back)}
    <button type="button" data-pb="show-map" data-pb-focus="map">${uiText('Показать на карте')}${glyph('arrow', 14)}</button>
  </section>`
}

function renderStates(frame) {
  const rows = frame.states.map(({ instance, module, state }) => `<div class="pb-instance"
    data-pb-instance="${esc(instance)}" data-pb-state="${esc(state.id)}">
    <code title="${esc(module.title)}">${esc(instance)}</code><span>${esc(state.title)}</span></div>`)
  return `<details data-pb-states data-pb-fold="states"><summary data-pb-focus="states">
    ${uiText('Состояния после шага')}${glyph('down')}</summary>${rows.join('')}</details>`
}

function renderChecks(data, run) {
  const rows = data.checks.map((item) => {
    const recorded = run && data.report.checks.includes(item.id)
    const outcome = run && data.report.outcomes.find(row => row.id === item.id)
    const result = outcome ? statusText[outcome.status] :
      recorded ? uiText('Записано в отчёте') : uiText('Нет подтверждения в отчёте')
    return `<div data-pb-check="${esc(item.id)}" data-pb-kind="${item.kind}"${run ? ` data-pb-recorded="${recorded}"` : ''}>
      <div>${item.kind === 'hidden' ? '' : `<b>${checkText[item.kind]}</b>`}<code>${esc(item.id)}</code></div>
      <p>${esc(item.title)}</p>
      ${run ? `<small>${result}</small>` : ''}
    </div>`
  })
  const count = run ? `<p class="pb-check-count">${uiText('Подтверждено проверок')} · ${ratio(data.report.checks.length, data.checks.length)}
    · ${statusText[data.report.status]}</p>` : ''
  return `<details data-pb-checks data-pb-fold="checks"><summary data-pb-focus="checks">
    ${uiText('Проверки сценария')}${glyph('down')}</summary>
    ${count}${rows.join('') || `<p>${uiText('Нет проверок')}</p>`}</details>
    ${data.test && !data.report ? `<p class="pb-no-report">${uiText('Для этого теста и версии нет отчёта.')}</p>` : ''}`
}

function renderRoute(data, total) {
  function detail(step) {
    const multiple = step.states.some(item => item.module.id === step.module.id && item.instance !== step.instance)
    return [multiple && step.instance, step.via && uiText('Из шага') + ' ' + step.via].filter(Boolean).join(' · ')
  }
  const rows = data.frames.slice(0, total).map((step) => `<button type="button"
      data-pb-step="${esc(step.id)}" data-pb-focus="step-${esc(step.id)}">
      <span class="pb-num">${step.num}</span><span>${esc(step.action)}${detail(step) ? `<small>${esc(detail(step))}</small>` : ''}</span></button>`)
  return `<h3>${esc(data.scenario.title)}</h3>${rows.join('')}`
}

export function renderPlayback(controls, body, data, cursor) {
  if (!controls.firstElementChild || !body.firstElementChild) setup(controls, body)
  const run = !!data.report && cursor.mode === 'run'
  const total = run ? data.report.steps.length : data.frames.length
  const frame = cursor.position < total ? data.frames[cursor.position] : null
  controlsView(controls, data, cursor, frame, total, run)
  const slot = (selector) => body.querySelector(selector)
  update(slot('.pb-evidence'), renderEvidence(data, cursor, run))
  update(slot('.pb-current'), frame ? renderFrame(data, frame, run, cursor.back) : '')
  update(slot('.pb-extras'), frame ? renderStates(frame) : '')
  update(slot('.pb-checks'), frame ? renderChecks(data, run) : '')
  update(slot('.pb-route'), frame ? renderRoute(data, total) : '')
  for (const button of body.querySelectorAll('[data-pb-step]')) {
    if (button.dataset.pbStep === frame.id) button.setAttribute('aria-current', 'step')
    else button.removeAttribute('aria-current')
  }
  for (const button of body.querySelectorAll('[data-pb-call]'))
    button.setAttribute('aria-pressed', Number(button.dataset.pbCall) === cursor.call)
}
