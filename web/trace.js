import { button, esc, icon, tile } from './model.js'

const priority = { critical: 'Критический', high: 'Высокий', normal: 'Обычный' }
const status = { done: 'Готово', doing: 'В работе', planned: 'В плане', none: 'Нет привязки' }
const outcomes = {
  passed: ['done', 'Пройден'],
  failed: ['critical', 'Не пройден'],
  incomplete: ['doing', 'Не завершён'],
  skipped: ['none', 'Пропущен'],
}

export const prose = (s) => esc(s).replace(/\d[ \d]* ₽/g, (n) => n.replaceAll(' ', '\u00a0'))
export const visible = (model, layer) => model.source?.access?.[layer] !== 'none'
export const priorityPill = (key) =>
  `<span class="priority ${esc(key)}">${esc(priority[key])} приоритет</span>`

export function statusPill(model, ref, doneLabel = status.done) {
  if (!visible(model, 'code')) return ''
  const k = model.data.implements[ref]?.status || 'none'
  return `<span class="pill ${esc(k)}"><i></i>${esc(k === 'done' ? doneLabel : status[k])}</span>`
}

function openSource(model, layer, id, compact = false) {
  const key = layer + ':' + id
  const path = model.source?.sources?.[key]
  if (!path || !visible(model, layer)) return ''
  const label = layer === 'code' ? 'Код обработчика' : 'Код теста'
  const cls = compact ? 'icon-btn' : 'tag-link'
  return `<button type="button" class="${cls} open-source" data-open-source="${esc(key)}" title="${label} · ${esc(path)}" aria-label="${label} · ${esc(id)}">${icon('code-xml', 16)}${compact ? '' : label}</button>`
}

export function implementation(model, ref) {
  if (!visible(model, 'code')) return ''
  const b = model.data.implements[ref]
  return `<div class="code-row">${icon('square-code', 17)}<span>Реализация</span>
      ${statusPill(model, ref)}${b?.handler ? `<code>${esc(b.handler)}</code>` : ''}${b?.ticket ? `<code>${esc(b.ticket)}</code>` : ''}
      ${openSource(model, 'code', ref)}
    </div>`
}

export function relatedRules(model, matches) {
  const rules = (model.requirements || []).filter(matches)
  if (!rules.length) return ''
  return `<div class="related-rules"><b>${rules.length === 1 ? 'Требование' : 'Требования'}</b>
    ${rules.map((r) => `<a class="tag-link" href="#/requirement/${esc(r.id)}">${prose(r.title)}${icon('arrow-up-right', 14)}</a>`).join('')}
  </div>`
}

export function checkLink(s, check) {
  return `#/scenario/${esc(s.id)}/check/${esc(check.id)}`
}

export function testLink(model, t) {
  return `<span class="test-link"><a class="tag-link" href="#/test/${esc(t.id)}">${esc(t.id)} ${icon('arrow-up-right', 14)}</a>${openSource(model, 'tests', t.id, true)}</span>`
}

function transitionRow(model, ref) {
  const [moduleId, transitionId] = ref.split('.')
  const mod = model.data.modules[moduleId]
  const edge = mod.transitions[transitionId]
  const from = mod.states[edge.source].title
  const to = mod.states[edge.target].title
  return `<div class="rule-edge"><a class="item-link" href="#/module/${esc(moduleId)}/${esc(transitionId)}">
    ${tile(mod.id, 17)}
    <div class="stack">
      <strong>${esc(mod.title)}</strong> <code>${esc(ref)}</code>
      <span class="step-route">${esc(from)} ${icon(edge.source === edge.target ? 'rotate-ccw' : 'arrow-right', 13)} ${esc(to)}</span>
      ${edge.when ? `<span class="rule-condition">${prose(edge.when)}</span>` : ''}
    </div>
    ${statusPill(model, ref)}${icon('chevron-right', 16)}
  </a>${openSource(model, 'code', ref, true)}</div>`
}

function scenarioCard(model, s) {
  const tests = visible(model, 'tests')
  return `<article class="panel rule-scenario">
    <a class="item-link" href="#/scenario/${esc(s.id)}">${icon('route', 17)}<h3>${prose(s.title)}</h3>${icon('chevron-right', 16)}</a>
    ${s.checks
      .map(
        (check) => `<div class="rule-check">
      <a href="${checkLink(s, check)}">${prose(check.title)} ${icon('arrow-up-right', 13)}</a>
      ${
        tests
          ? check.bound.length
            ? `<div class="rule-tests">${icon('flask-conical', 15)}${check.bound.map((t) => testLink(model, t)).join('')}</div>`
            : `<div class="unbound">${icon('circle-dashed', 15)}Без теста</div>`
          : ''
      }
    </div>`,
      )
      .join('')}
  </article>`
}

function requirementRuns(model, scenarios) {
  if (!visible(model, 'tests')) return ''
  const tests = new Set(scenarios.flatMap((s) => s.tests.map((test) => test.id)))
  const { report, revision } = model.source || {}
  const rows = report?.results.filter((r) => tests.has(r.test)) || []
  const summary = (label, tone = '', symbol = 'clock-3') =>
    `<p class="requirement-runs ${tone}">${icon(symbol, 16)}<span>${label}</span></p>`
  if (!tests.size) return summary('Нет связанных автотестов')
  const title = 'Запуски на этой версии · '
  if (!rows.length) return ''
  if (!revision || !report.revision) return summary('Версия запуска не подтверждена', '', 'circle-alert')
  if (report.revision !== revision) return summary('Запуск для другой версии', '', 'circle-alert')
  const count = (status) => rows.filter((r) => r.status === status).length
  const passed = count('passed')
  const failed = count('failed')
  const incomplete = count('incomplete')
  const skipped = count('skipped')
  const missing = tests.size - rows.length
  const parts = [`${passed} из ${tests.size} ${passed === 1 ? 'пройден' : 'пройдены'}`]
  if (failed) parts.push(`с ошибкой · ${failed}`)
  if (incomplete) parts.push(`не завершено · ${incomplete}`)
  if (skipped) parts.push(`пропущено · ${skipped}`)
  if (missing) parts.push(`нет результата · ${missing}`)
  const text = title + parts.join(', ')
  if (failed) return summary(text, 'run-failure', 'circle-alert')
  if (passed === tests.size) return summary(text, 'run-pass', 'circle-check')
  return summary(text)
}

export function requirementBody(model, req) {
  const scenarios = req.scenarios.map((id) => model.data.scenarios[id])
  const checks = scenarios.flatMap((s) => s.checks)
  const ready = req.transitions.filter((ref) => model.data.implements[ref]?.status === 'done').length
  const bound = checks.filter((c) => c.bound.length).length
  return `<div class="route-title"><h1>${prose(req.title)}</h1>${priorityPill(req.priority)}</div>
    <p class="intro rule-text">${prose(req.text)}</p>
    ${requirementRuns(model, scenarios)}
    <div class="columns rule-columns">
      <section>
        <div class="section-title"><h2>Переходы</h2>
          ${visible(model, 'code') && req.transitions.length ? `<span>Реализовано ${ready} из ${req.transitions.length}</span>` : ''}
        </div>
        <div class="panel link-list rule-edges">${req.transitions.map((ref) => transitionRow(model, ref)).join('') || '<p class="empty">Нет связанных переходов</p>'}</div>
      </section>
      <section>
        <div class="section-title"><h2>Сценарии и проверки</h2>
          ${visible(model, 'tests') && checks.length ? `<span>С тестами · ${bound} из ${checks.length}</span>` : ''}
        </div>
        ${scenarios.map((s) => scenarioCard(model, s)).join('') || '<p class="panel empty">Нет связанных сценариев</p>'}
      </section>
    </div>`
}

export function runSummary(model, test) {
  const { report, revision } = model.source || {}
  const result = report?.results.find((r) => r.test === test.id)
  if (!result) return '<div class="marker-hint">Для этой версии нет данных о запуске</div>'
  const [tone, label] = outcomes[result.status]
  const verified = report.revision && revision
  const current = verified && report.revision === revision
  const date = new Date(report.created)
  const created = Number.isFinite(date.getTime())
    ? date.toLocaleString('ru-RU', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'UTC' }) + ' UTC'
    : report.created
  return `<div class="run-summary">
    ${current ? '' : `<div class="run-warning">${icon('circle-alert', 16)}${verified ? 'Запуск для другой версии' : 'Версия запуска не подтверждена'}</div>`}
    <div class="section-title"><b>Результат запуска</b><strong class="pill ${current ? tone : 'none'}"><i></i>${label}</strong></div>
    <time datetime="${esc(report.created)}">${esc(created)}</time>
    ${report.environment ? `<span> · ${esc(report.environment)}</span>` : ''}
    ${
      report.revision
        ? `<details class="run-commit">
      <summary>${current ? 'Для текущего коммита' : 'SHA запуска'} <code>${esc(report.revision.slice(0, 8))}</code>${icon('chevron-down', 13)}</summary>
      <code>${esc(report.revision)}</code>
    </details>`
        : ''
    }
    ${
      result.steps.length
        ? `<div class="run-steps">Шаги в отчёте
      ${result.steps.map((id, i) => (current ? `<button data-via="${esc(id)}"><b>${i + 1}</b> <span>${esc(id)}</span></button>` : `<span>${i + 1} ${esc(id)}</span>`)).join('')}</div>`
        : ''
    }
    ${result.checks.length ? `<div>Пройдены проверки · ${result.checks.map(esc).join(', ')}</div>` : ''}
  </div>`
}

export function markerLink(test, ref) {
  if (!test.marker) return ''
  const { start, end } = test.marker
  const lines = start === end ? 'строку ' + start : 'строки ' + start + '–' + end
  if (!ref) return ''
  return `<a class="marker-link" target="_blank" rel="noopener noreferrer" href="${esc(ref.url)}" title="${esc(ref.url)}">Открыть ${lines} в ${ref.provider === 'gitlab' ? 'GitLab' : 'GitHub'} ${icon('external-link', 15)}</a>`
}

export function testSource(model, test) {
  if (!visible(model, 'tests')) return ''
  const ref = model.source?.references?.[test.id]
  return `<div class="panel source">
    <div class="section-title"><h3>${icon('file-code-2', 16)}Исходный код</h3>${openSource(model, 'tests', test.id)}${button('copy-target', 'copy', 'Скопировать привязку', 16)}</div>
    <code id="target">${esc(test.target)}</code>
    ${markerLink(test, ref)}
    ${ref?.sample ? '<div class="marker-hint">Образец на GitHub · файл совпадает с демо</div>' : test.marker && !ref ? '<div class="marker-hint">Сайт репозитория не настроен</div>' : ''}
    ${model.source?.multiple && ref && !ref.sample ? `<div class="marker-hint">${esc(model.source.layers.tests.repository)} · Коммит тестов ${esc(ref.sha.slice(0, 8))}</div>` : ''}
    ${runSummary(model, test)}
  </div>`
}
