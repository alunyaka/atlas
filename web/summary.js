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
        kind: 'Без автотеста',
        name: gap.title,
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
        kind: { failed: 'Тест не пройден', incomplete: 'Тест не завершён', skipped: 'Тест пропущен' }[status],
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
          kind: !impl ? 'Нет привязки к коду' : impl.status === 'doing' ? 'В работе' : 'В плане',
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
        kind: 'Нет сценария',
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
  return `<a class="overview-link" href="#/summary">Сводка и риски ${icon('arrow-up-right', 14)}
    ${n ? `<span>${count(n, ['критический риск', 'критических риска', 'критических рисков'])}</span>` : ''}</a>`
}

function metric(title, value, total, subtitle, href, kind) {
  return `<a href="#/${href}" class="panel metric ${kind}"><div>${title}${icon('arrow-up-right', 16)}</div><strong>${value === null ? '—' : value + ' <span>из ' + total + '</span>'}</strong><p>${subtitle}</p></a>`
}
const labels = {
  passed: 'Пройден',
  failed: 'Не пройден',
  skipped: 'Пропущен',
  incomplete: 'Не завершён',
  unknown: 'Нет результата',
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
  const sha = revision ? esc(revision.slice(0, 8)) : 'локальный снимок'
  const status =
    report && report.revision === revision
      ? 'Последний отчёт · ' +
        esc(report.environment) +
        ' · ' +
        esc(new Date(report.created).toLocaleString('ru-RU'))
      : report
        ? 'Отчёт другой версии не учтён'
        : 'Нет отчёта для этой версии'
  return `<div class="page health-view">${crumb('Сводка')}
    <h1>Сводка и риски</h1>
    <p class="intro">${esc(model.data.product.title)} · ${branch ? esc(branch) + ' · ' : ''}<code>${sha}</code></p>
    <div class="metrics">
      ${code ? metric('Реализовано переходов', done, total, 'По отметкам разработчиков', 'list', '') : ''}
      ${
        tests
          ? metric('Проверки с тестами', model.ready, model.total, 'По привязкам в модели', 'gaps', '') +
            (!report
              ? metric(
                  'Тесты с маркерами',
                  model.tests.filter((t) => t.marker).length,
                  model.tests.length,
                  'С указанными строками кода',
                  'runs',
                  '',
                )
              : metric(
                  'Пройдено тестов',
                  runs.size ? passed : null,
                  model.tests.length,
                  runs.size ? 'Ошибок · ' + failed + '　Без итога · ' + unknown : status,
                  'runs',
                  failed ? 'errors' : runs.size && !unknown ? 'reported' : '',
                ))
          : ''
      }
    </div>
    <h2>Требуют внимания · ${entries.length}</h2>
    <p class="intro">Здесь собраны пробелы в модели и незавершённые работы в доступных слоях.${tests ? ' Ошибки и пропуски из отчёта показаны отдельно от отсутствующих результатов.' : ''}</p>
    <div class="panel summary-list">${
      entries
        .map(
          (e) => `<a href="${e.href}"><div>
      <span>${esc(e.kind)}</span><b>${esc(e.name)}</b><small>${esc(e.note)}</small></div>
      ${e.priority ? priorityPill(e.priority) : ''}${icon('chevron-right', 17)}</a>`,
        )
        .join('') || '<p class="empty">В доступных слоях нет открытых замечаний по этим критериям.</p>'
    }</div>
    ${
      tests
        ? `<section id="runs"><h2>${report ? 'Результаты автотестов' : 'Автотесты'}</h2><p class="intro">${report ? status + ' · Без результата ' + missing + ' из ' + model.tests.length : 'Маркеры указывают на исходный код. Данных о запусках нет.'}</p>
      <div class="panel summary-list">${results.map((t) => `<a href="#/test/${t.id}"><div><b>${esc(model.data.scenarios[t.scenario].title)}</b><small>${esc(t.id)}</small></div>${report ? `<span class="pill ${colors[byStatus(t)]}">${labels[byStatus(t)]}</span>` : `<span class="pill none">${t.marker ? 'Строки ' + t.marker.start + '–' + t.marker.end : 'Без диапазона'}</span>`}${icon('chevron-right', 17)}</a>`).join('') || '<p class="empty">Автотесты пока не описаны.</p>'}</div></section>`
        : ''
    }
  </div>`
}
