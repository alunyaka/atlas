import { uiText, locale } from './i18n.js'
import { languageSummary } from './code-filter.js'
import { renderTestSummary } from './test-catalog.js'
import { coverageTable } from './coverage-table.js'
import { icon, esc, count } from './model.js'
import { visible, priorityPill, checkLink } from './trace.js'
import { crumb } from './views.js'

const rank = { critical: 0, high: 1, normal: 2 }
function risks(model) {
  const entries = []
  const runs = new Map()
  const { revision, report } = model.source
  if (report?.revision && revision === report.revision) {
    for (const result of report.results) runs.set(result.test, result.status)
  }
  if (visible(model, 'tests')) {
    for (const gap of model.gaps) {
      entries.push({
        href: checkLink(gap.scenario, gap),
        kind: uiText('Без автотеста') + ' · ' + gap.scenario.id + '.' + gap.id,
        name: uiText('Ожидается') + ' · ' + gap.title,
        note: gap.scenario.title,
        priority: gap.scenario.priority,
      })
    }
    for (const t of model.tests) {
      const status = runs.get(t.id)
      if (!['failed', 'incomplete', 'skipped'].includes(status)) continue
      const scenario = model.data.scenarios[t.scenario]
      entries.push({
        href: '#/test/' + t.id,
        kind: {
          failed: uiText('Тест не пройден'),
          incomplete: uiText('Тест не завершён'),
          skipped: uiText('Тест пропущен'),
        }[status],
        name: t.id,
        note: scenario.title,
        priority: scenario.priority,
      })
    }
  }
  if (visible(model, 'code')) {
    const priorities = new Map()
    const consider = (ref, p) => {
      if (!priorities.has(ref) || rank[p] < rank[priorities.get(ref)]) priorities.set(ref, p)
    }
    for (const s of model.scenarios) for (const step of s.steps) consider(step.ref, s.priority)
    for (const r of model.requirements) for (const ref of r.transitions) consider(ref, r.priority)
    for (const mod of model.modules)
      for (const e of mod.edges) {
        const ref = mod.id + '.' + e.id
        const impl = model.data.implements[ref]
        if (impl?.status === 'done') continue
        entries.push({
          href: '#/module/' + mod.id + '/' + e.id,
          kind: !impl
            ? uiText('Нет привязки к коду')
            : impl.status === 'doing'
              ? uiText('В работе')
              : uiText('В плане'),
          name: mod.title + ' · ' + mod.states[e.source].title + ' → ' + mod.states[e.target].title,
          note: [ref, impl?.handler, impl?.ticket].filter(Boolean).join(' · '),
          priority: priorities.get(ref),
        })
      }
  }
  for (const r of model.requirements) {
    if (!r.scenarios.length)
      entries.push({
        href: '#/requirement/' + r.id,
        kind: uiText('Нет сценария'),
        name: r.title,
        note: r.id,
        priority: r.priority,
      })
  }
  entries.sort((a, b) => (rank[a.priority] ?? 3) - (rank[b.priority] ?? 3))
  return { runs, entries }
}

export function overviewLink(model) {
  const n = risks(model).entries.filter((e) => e.priority === 'critical').length
  return `<a class="overview-link" href="#/summary">${uiText('Сводка и риски')} ${icon('arrow-up-right', 14)}
    ${n ? `<span>${count(n, [uiText('критический риск'), uiText('критических риска'), uiText('критических рисков')])}</span>` : ''}</a>`
}

function metric(title, value, total, subtitle, href, kind) {
  return `<a href="#/${href}" class="panel metric ${kind}"><div>${title}${icon('arrow-up-right', 16)}</div><strong>${value === null ? '—' : value + ` <span>${uiText('из')} ` + total + '</span>'}</strong><p>${subtitle}</p></a>`
}
const labels = {
  passed: uiText('Пройден'),
  failed: uiText('Не пройден'),
  skipped: uiText('Пропущен'),
  incomplete: uiText('Не завершён'),
  unknown: uiText('Нет результата'),
}
const colors = { passed: 'done', failed: 'critical', skipped: 'none', incomplete: 'doing', unknown: 'none' }
export function summaryView(model) {
  const { entries, runs } = risks(model)
  const { branch, revision, report } = model.source
  const tests = visible(model, 'tests')
  const code = visible(model, 'code')
  const done = model.modules.reduce((n, m) => n + m.ready, 0)
  const total = model.modules.reduce((n, m) => n + m.edges.length, 0)
  const passed = [...runs.values()].filter((st) => st === 'passed').length
  const failed = [...runs.values()].filter((st) => st === 'failed').length
  const missing = model.tests.length - runs.size
  const unknown = model.tests.length - passed - failed
  const byStatus = (t) => runs.get(t.id) || 'unknown'
  const results = [...model.tests].sort(
    (a, b) => Number(byStatus(a) === 'passed') - Number(byStatus(b) === 'passed'),
  )
  const sha = revision ? esc(revision.slice(0, 8)) : uiText('локальный снимок')
  const status =
    report && report.revision === revision
      ? `${uiText('Последний отчёт ·')} ` +
        esc(report.environment) +
        ' · ' +
        esc(new Date(report.created).toLocaleString(locale))
      : report
        ? uiText('Отчёт другой версии не учтён')
        : uiText('Нет отчёта для этой версии')
  return `<div class="page health-view">${crumb(uiText('Сводка'))}
    <h1>${uiText('Сводка и риски')}</h1>
    <a class="rs-entry" data-risk-map href="#/architecture?metric=${tests ? 'coverage' : code ? 'done' : 'inventory'}">
      ${icon('layers-3', 16)}${uiText('Риски на карте')}${icon('arrow-up-right', 14)}</a>
    ${model.source.user && (code || tests) ? `<a class="rs-entry" href="#/reconcile">${icon('scan-line',16)}
      ${uiText('Сверка с репозиторием')}${icon('arrow-up-right',14)}</a>` : ''}
    <p class="intro">${esc(model.data.product.title)} · ${branch ? esc(branch) + ' · ' : ''}<code>${sha}</code></p>
    ${entries.some(e => e.priority === 'critical') ?
      `<button type="button" data-summary-critical class="rs-alert">${icon('circle-alert',16)}
        ${uiText('Критические риски')} · ${entries.filter(e => e.priority === 'critical').length}
        ${icon('arrow-down',14)}</button>` : ''}
    <div class="metrics">
      ${code ? metric(uiText('Реализовано переходов'), done, total, uiText('По отметкам разработчиков'), 'list', '') : ''}
      ${
        tests
          ? metric(
              uiText('Проверки с тестами'),
              model.ready,
              model.total,
              uiText('По привязкам в модели'),
              'gaps',
              '',
            ) +
            (!report
              ? metric(
                  uiText('Тесты с маркерами'),
                  model.tests.filter((t) => t.marker).length,
                  model.tests.length,
                  uiText('Нет отчёта для этой версии'),
                  'runs',
                  '',
                )
              : metric(
                  uiText('Пройдено тестов'),
                  runs.size ? passed : null,
                  model.tests.length,
                  runs.size
                    ? `${uiText('Ошибок ·')} ` + failed + `　${uiText('Без итога ·')} ` + unknown
                    : status,
                  'runs',
                  failed ? 'errors' : runs.size && !unknown ? 'reported' : '',
                ))
          : ''
      }
    </div>
    ${coverageTable(model)}
    <h2>${uiText('Требуют внимания ·')} ${entries.length}</h2>
    ${!tests || !code ? `<p class="rs-access">${icon('info',16)}${uiText('Сводка ограничена вашими правами. Закрытые слои не проверялись.')}</p>` : ''}
    <p class="intro">${uiText('Здесь собраны пробелы в модели и незавершённые работы в доступных слоях.')}${tests ? ` ${uiText('Ошибки и пропуски из отчёта показаны отдельно от отсутствующих результатов.')}` : ''}</p>
    <div class="panel summary-list rs-risks">${
      entries
        .map(
          (e) => `<a href="${e.href}" data-risk-priority="${esc(e.priority || '')}"><div>
      <span>${esc(e.kind)}</span><b>${esc(e.name)}</b><small>${esc(e.note)}</small></div>
      ${e.priority ? priorityPill(e.priority) : ''}${icon('chevron-right', 17)}</a>`,
        )
        .join('') ||
      `<p class="empty">${uiText('В доступных слоях нет открытых замечаний по этим критериям.')}</p>`
    }</div>
    ${tests ? renderTestSummary(model.tests) : ''}
    ${code ? languageSummary(model) : ''}
    ${
      tests
        ? `<section id="runs"><h2>${report ? uiText('Результаты автотестов') : uiText('Автотесты')}</h2><p class="intro">${report ? status + ` ${uiText('· Без результата')} ` + missing + ` ${uiText('из')} ` + model.tests.length : uiText('Маркеры указывают на исходный код. Данных о запусках нет.')}</p>
      <div class="panel summary-list">${results.map((t) => `<a href="#/test/${t.id}"><div><b>${esc(model.data.scenarios[t.scenario].title)}</b><small>${esc(t.id)}</small></div>${report ? `<span class="pill ${colors[byStatus(t)]}">${labels[byStatus(t)]}</span>` : `<span class="pill none">${t.marker ? `${uiText('Строки')} ` + t.marker.start + '–' + t.marker.end : uiText('Без диапазона')}</span>`}${icon('chevron-right', 17)}</a>`).join('') || `<p class="empty">${uiText('Автотесты пока не описаны.')}</p>`}</div></section>`
        : ''
    }
  </div>`
}
