import { esc, icon } from './model.js'
import { uiText, locale } from './i18n.js'
import { levelLabels } from './test-levels.js'
import { metadataMatch, metadataHint } from './metadata.js'

// The runner and the scope of a check are independent. Legacy tests may declare neither.
const levels = {
  unit: uiText('Модульные'),
  integration: uiText('Интеграционные'),
  e2e: uiText('Сквозные'),
  unknown: uiText('Уровень не указан'),
}
const scope = (test) => Object.hasOwn(levels, test.level) ? test.level : 'unknown'
const runnerName = (runner) => runner === 'playwright' ? 'Playwright' : runner || uiText('Не указан')

function counts(tests) {
  const sums = { unit: 0, integration: 0, e2e: 0, unknown: 0 }
  for (const test of tests) sums[scope(test)]++
  return sums
}

function locationOf(test) {
  const marker = test.marker
  const legacy = test.target.split('::')
  const file = marker?.path || (legacy.length > 1 ? legacy.shift() : '')
  const symbol = marker?.symbol || legacy.join('::')
  // A legacy parameter ID can itself contain "::".
  const suffix = symbol.indexOf('[')
  const split = symbol.lastIndexOf('::', suffix < 0 ? symbol.length : suffix)
  const owner = split < 0 ? '' : symbol.slice(0, split)
  const method = split < 0 ? symbol : symbol.slice(split + 2)
  return { file, symbol, owner, method }
}

// Keep a method on one line when it fits by itself. <wbr> preserves the raw
// identifier on copy and gives longer names natural line breaks.
export function testSymbol(name) {
  const parts = esc(name).replaceAll('_', '_<wbr>').split('::')
  const method = parts.pop()
  return parts.length
    ? parts.join('::<wbr>') + '::<wbr><span class="tc-method">' + method + '</span>'
    : method
}

export function testIdentity(test) {
  const { symbol } = locationOf(test)
  const level = scope(test)
  return `<div class="tc-identity" data-tc-card="${esc(test.id)}">
    <div><span class="tc-badge" data-tc-badge="${level}">${esc(levelLabels[test.level || ''] || levels.unknown)}</span>
      ${test.runner ? `<span>${esc(runnerName(test.runner))}</span>` : ''}</div>
    ${symbol ? `<code data-tc-symbol>${testSymbol(symbol)}</code>` : ''}</div>`
}

function testTree(items, options, depth = 0) {
  const { files, active, expand, link, mapped } = options
  const folders = new Map(), leaves = []
  for (const row of items) {
    const { test, path, method } = row
    if (depth < path.length) {
      const key = path[depth]
      if (!folders.has(key)) folders.set(key, [])
      folders.get(key).push(row)
      continue
    }
    const route = mapped(test)
    const target = route ? 'architecture?test=' + esc(test.id) + '&amp;zoom=3' : 'test/' + esc(test.id)
    const attrs = `data-tc-test="${esc(test.id)}" title="${esc(test.id + ' · ' + test.target)}"` +
      (route ? ` data-map-entry="test" data-id="${esc(test.id)}"` : '')
    const name = files ? method || test.id : test.id
    leaves.push(link(target, icon('flask-conical', 14) + `<span>${testSymbol(name)}${metadataHint(row.hit)}</span>`, 'tests', attrs))
  }
  const kind = files ? depth ? 'class' : 'file' : 'group'
  const sorted = [...folders].sort(([a], [b]) => a.localeCompare(b, locale))
  const tree = sorted.map(([name, children]) => {
    const open = expand || children.some(({ test }) => active === test.id)
    return `<details class="tc-folder" ${open ? 'open' : ''}>
      <summary data-tc-${kind}="${esc(name)}" title="${esc(name)}">${icon('chevron-right', 13)}
        <span>${testSymbol(name)}</span><small>${children.length}</small></summary>
      ${testTree(children, options, depth + 1)}
    </details>`
  })
  return tree.join('') + leaves.join('')
}

export function renderTestCatalog(tests, { query, filter, view, level, active, mapped, link }) {
  const files = view === 'files'
  const matches = []
  for (const test of tests) {
    const { file, symbol, owner, method } = locationOf(test)
    const group = test.group || []
    const fields = [test.id, test.target, test.scenario, test.runner, file, symbol,
      symbol.replaceAll('::', '.'), group.join(' / ')]
    const hit = metadataMatch(test, query, filter)
    if (hit === null || (query && !hit && !fields.join(' ').toLowerCase().includes(query))) continue
    const path = files ? [file || uiText('Без файла'), ...(owner ? [owner] : [])] : group
    matches.push({ test, path, method, hit })
  }
  if (!matches.length) return null
  const totals = counts(matches.map(({ test }) => test))
  const filtered = level === 'all' ? matches : matches.filter(({ test }) => scope(test) === level)
  const modes = { groups: uiText('Группы'), files: uiText('Файлы') }
  const tabs = Object.entries(modes).map(([key, title]) =>
    `<button type="button" data-tc-view="${key}" aria-pressed="${view === key}">${title}</button>`)
  const filters = Object.entries({ all: uiText('Все уровни'), ...levels }).map(([key, title]) => {
    const n = key === 'all' ? matches.length : totals[key]
    return `<button type="button" data-tc-level="${key}" aria-pressed="${key === level}">
      <span>${title}</span><b>${n}</b></button>`
  })
  const expand = !!query || !!filter?.key || filtered.length === 1
  const tree = testTree(filtered, { files, active, expand, link, mapped })
  const html = `<div class="tc-catalog">
    <div class="tc-modes" role="group" aria-label="${uiText('Группировка тестов')}">${tabs.join('')}</div>
    <div class="tc-levels" role="group" aria-label="${uiText('Уровень теста')}">${filters.join('')}</div>
    <div class="tc-tree">${tree || `<p>${uiText('На этом уровне тестов нет')}</p>`}</div>
  </div>`
  return { html, count: filtered.length }
}

export function renderTestSummary(tests) {
  if (!tests.length) return ''
  const totals = counts(tests)
  const runners = new Map()
  for (const { runner } of tests) runners.set(runner, (runners.get(runner) || 0) + 1)
  const byRunner = [...runners].sort((a, b) => b[1] - a[1]).map(([runner, n]) =>
    `<li>${esc(runnerName(runner))}<b data-tc-runner="${esc(runner || 'unknown')}">${n}</b></li>`)
  const byScope = Object.entries(levels).map(([key, name]) =>
    `<li>${name}<b data-tc-total="${key}">${totals[key]}</b></li>`)
  return `<section class="panel tc-summary" data-tc-summary>
    <div><h3>${icon('flask-conical', 17)}${uiText('Автотесты в модели')}<b>${tests.length}</b></h3>
      <p>${uiText('Указано число привязок. У одного метода их может быть несколько. Запуски учитываются отдельно.')}</p></div>
    <div><h3>${uiText('Инструменты запуска')}</h3><ul>${byRunner.join('')}</ul></div>
    <div><h3>${uiText('Уровни проверок')}</h3><ul>${byScope.join('')}</ul></div>
  </section>`
}
