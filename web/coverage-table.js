import { uiText } from './i18n.js'
import { esc, icon } from './model.js'
import { checkLink, visible } from './trace.js'

const title = uiText('Покрытие требований и ожиданий')
const noTest = uiText('Без теста')
const statuses = {
  passed: uiText('Пройден'),
  failed: uiText('Не пройден'),
  skipped: uiText('Пропущен'),
  incomplete: uiText('Не завершён'),
  unknown: uiText('Нет результата'),
  absent: uiText('Нет отчёта'),
}

export function coverageTable(model) {
  if (!visible(model, 'tests')) return ''
  const count = model.gaps.length
  return `<details class="cv-table" data-coverage>
    <summary>${icon('rows-3', 18)}<span>${title}</span>
      <span class="cv-count${count ? ' cv-missing' : ''}">${noTest} · ${count}</span>
      ${icon('chevron-down', 16)}
    </summary>
    <div class="cv-filters">
      <label><input type="checkbox" data-cv-gap>${noTest}</label>
      <label><input type="checkbox" data-cv-critical>${uiText('Только критические')}</label>
      <output data-cv-count></output>
      <code>${model.source.revision ? esc(model.source.revision.slice(0, 8)) : uiText('локальный снимок')}</code>
    </div>
    <p class="cv-note">${uiText('Критичность задаёт сценарий. Результат относится ко всему тесту в выбранной версии.')}</p>
    <table aria-label="${title}">
      <colgroup><col><col><col><col><col></colgroup>
      <thead><tr>
        <th class="cv-combined" colspan="2" scope="colgroup">${uiText('Требование и сценарий')}</th>
        <th scope="col">${uiText('Требование')}</th><th scope="col">${uiText('Сценарий')}</th>
        <th scope="col">${uiText('Ожидание')}</th><th scope="col">${uiText('Автотесты')}</th>
        <th scope="col">${uiText('Результат теста')}</th>
      </tr></thead>
      <tbody></tbody>
    </table>
    <div class="cv-empty" hidden>${uiText('Нет ожиданий по выбранным фильтрам.')}
      <button type="button" data-cv-reset>${uiText('Сбросить фильтры')}</button>
    </div>
  </details>`
}

// A scenario may implement many requirements and each check may have many tests.
// Neither multiplicity increases the number of obligations to review.
export function coverageRows(model) {
  const links = new Map(model.scenarios.map(s => [s.id, []]))
  for (const rule of model.requirements) {
    for (const id of rule.scenarios) links.get(id).push(rule)
  }
  const { revision, report } = model.source
  const runs = revision && revision === report?.revision
    ? new Map(report.results.map(result => [result.test, result.status]))
    : null
  return model.scenarios.flatMap(scenario => scenario.checks.map(check => ({
    scenario, check, rules: links.get(scenario.id),
    tests: check.bound.map(t => ({id: t.id, status: runs ? runs.get(t.id) || 'unknown' : 'absent'})),
  })))
}

function coverageTests(tests) {
  if (!tests.length) {
    return `<div class="cv-pair"><span class="cv-missing">${noTest}</span><span class="cv-dash">—</span></div>`
  }
  return tests.map(({id, status}) => `<div class="cv-pair">
    <a data-cv-test="${esc(id)}" href="#/test/${esc(id)}">${esc(id)}</a>
    <span class="cv-status" data-cv-status="${esc(status)}">${statuses[status]}</span>
  </div>`).join('')
}

function coverageRow({ scenario, check, rules, tests }) {
  const context = rules.map(rule =>
    `<a href="#/requirement/${esc(rule.id)}">${esc(rule.title)}</a>`).join('')
  const map = new URLSearchParams({ view: 'tests', scenario: scenario.id, check: check.id })
  return `<tr data-cv-row="${esc(scenario.id)}.${esc(check.id)}">
    <td colspan="2"><div class="cv-context">
      <div><small>${uiText('Требование')}</small>${context || uiText('Нет связи с требованием')}</div>
      <div><small>${uiText('Сценарий')}</small>
        <a href="#/scenario/${esc(scenario.id)}">${esc(scenario.title)}</a>
        ${scenario.priority === 'critical' ? `<span class="cv-priority">${uiText('Критический')}</span>` : ''}
      </div>
    </div></td>
    <td class="cv-check">
      <a href="${checkLink(scenario, check)}">${esc(check.title)}</a>
      <div><code>${esc(check.id)}</code>
        <a data-cv-map href="#/architecture?${esc(map.toString())}">${icon('map', 13)}${uiText('На карте')}</a>
      </div>
    </td>
    <td colspan="2">${coverageTests(tests)}</td>
  </tr>`
}

export function mountCoverageTable(main, model) {
  const table = main.querySelector('[data-coverage]')
  if (!table) return
  const gap = table.querySelector('[data-cv-gap]')
  const critical = table.querySelector('[data-cv-critical]')
  const reset = table.querySelector('[data-cv-reset]')
  let rows

  function update() {
    rows ??= coverageRows(model)
    const shown = rows.filter(row => (!gap.checked || !row.tests.length) &&
      (!critical.checked || row.scenario.priority === 'critical'))
    table.querySelector('[data-cv-count]').textContent =
      `${uiText('Показано')} ${shown.length} ${uiText('из')} ${rows.length}`
    table.querySelector('tbody').innerHTML = shown.map(coverageRow).join('')
    table.querySelector('table').hidden = !shown.length
    table.querySelector('.cv-empty').hidden = !!shown.length
  }

  table.addEventListener('toggle', () => {
    if (table.open && !rows) update()
  })
  table.addEventListener('change', update)
  reset.addEventListener('click', () => {
    gap.checked = critical.checked = false
    update()
    gap.focus({preventScroll: true})
  })

  // Keep the filters and scroll position on this history entry only.
  table.addEventListener('click', event => {
    if (!event.target.closest('a')) return
    const coverage = { gap: gap.checked, critical: critical.checked, top: main.scrollTop }
    history.replaceState({ ...history.state, coverage }, '')
  })
  const saved = history.state?.coverage
  if (saved) {
    gap.checked = saved.gap
    critical.checked = saved.critical
    table.open = true
    update()
    main.scrollTop = saved.top
  }
}

// Move only the test projection, without opening the inspector or assuming a step.
export function revealCoverageCheck(page, check) {
  if (!check) return
  const view = page.querySelector('.am-projection')
  const target = view.querySelector(`[data-p-check="${CSS.escape(check.id)}"]`)
  if (!target) return
  target.classList.add('cv-located')
  target.setAttribute('tabindex', '-1')
  target.focus({preventScroll: true})
  const box = target.getBoundingClientRect()
  view.scrollTop += box.top - view.getBoundingClientRect().top - Math.max(12, (view.clientHeight - box.height) / 2)
}
