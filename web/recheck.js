import { uiText } from './i18n.js'
import { icon, esc } from './model.js'

const title = uiText('Перепроверить после изменения')
const kinds = { requirement: uiText('Требование'), transition: uiText('Переход'), check: uiText('Ожидание') }
const operations = { added: uiText('Добавлено'), removed: uiText('Удалено'), changed: uiText('Изменено') }
const labels = {
  title: uiText('Название'), text: uiText('Формулировка'), scenarios: uiText('Сценарии'),
  transitions: uiText('Переходы'), when: uiText('Условие'), source: uiText('Начальное состояние'),
  target: uiText('Следующее состояние'), on: uiText('Событие'), emit: uiText('События на выходе'),
  path: uiText('Путь на карте'),
}

export function recheckEntry(rows) {
  const unknown = rows === null
  return `<button type="button" class="rc-entry" data-review="recheck">
    ${icon(unknown ? 'circle-help' : 'refresh-ccw', 15)}
    <span>${title}${unknown ? `<small>${uiText('Недостаточно данных')}</small>` : ''}</span>
    ${unknown ? '' : `<b data-rc-count>${rows.length}</b>`}${icon('chevron-right', 14)}</button>`
}

function difference({ key, before, after }) {
  const tokens = value => {
    const text = Array.isArray(value) ? value.join(key === 'path' ? ' → ' : ', ') : value
    return text?.split(/(\s+|\d+)/) || []
  }
  const a = tokens(before), b = tokens(after)
  // Simple substitutions are common in thresholds. Avoid a misleading word
  // alignment when the sentence structure changes.
  const text = (words, other) => words.map((word, i) =>
    word.trim() && words.length === other.length && word !== other[i]
      ? `<mark>${esc(word)}</mark>` : esc(word)).join('') || '—'
  return `<div class="rc-diff" data-rc-field="${key}">
    <b>${labels[key]}</b>
    <div><small>${uiText('Было')}</small><span>${text(a, b)}</span></div>
    <div><small>${uiText('Стало')}</small><span>${text(b, a)}</span></div>
  </div>`
}

function targets(data, row) {
  const groups = new Map()
  for (const link of row.links) {
    const key = link.side + '/' + link.scenario
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key).push(link)
  }
  return Array.from(groups.values(), (links) => {
    const { side, scenario, via } = links[0]
    const { project, branch, revision } = data[side].source
    const base = '?' + esc(new URLSearchParams({ project, branch, revision }))
    const context = row.kind === 'check' ? uiText('Ожидание сценария')
      : via ? uiText('Сценарий с переходом') + ' ' + esc(via) : uiText('Сценарий требования')
    return `<div class="rc-links" data-rc-side="${side}">
      ${side === 'left' ? `<b class="rc-old">${uiText('Только в версии «Было»')}</b>` : ''}
      <p>${context}</p>
      <strong>${esc(data[side].model.scenarios[scenario].title)}</strong>
      ${links.map(({ check, tests }) => `<div class="rc-target">
        <a data-rc-check="${esc(check)}" href="${base}#/scenario/${esc(scenario)}/check/${esc(check)}"
          target="_blank" rel="noopener">${icon('check-check', 14)}${esc(scenario)}.${esc(check)}</a>
        ${tests.map((id) => `<a data-rc-test="${esc(id)}" href="${base}#/test/${esc(id)}"
          target="_blank" rel="noopener">${icon('flask-conical', 14)}${esc(id)}</a>`).join('')
          || `<small>${uiText('Без теста')}</small>`}
      </div>`).join('')}
    </div>`
  }).join('')
}

function reason(data, row, i) {
  return `<details data-rc-kind="${row.kind}" data-rc-reason="${esc(row.ref)}"${i === 0 ? ' open' : ''}>
    <summary>
      <span>${kinds[row.kind]} · ${operations[row.op]}</span>
      <code>${esc(row.ref)}</code>${icon('chevron-right', 15)}
    </summary>
    <div class="rc-reason">
      ${row.differences.map(difference).join('')}
      <button type="button" data-rc-source="${row.row}">${uiText('К изменению')}${icon('arrow-right', 14)}</button>
      <b class="rc-label">${icon('refresh-ccw', 13)}${uiText('Перепроверить')}</b>
      ${targets(data, row)}
    </div>
  </details>`
}

export function recheckPanel(data) {
  const rows = data.rechecks
  const sha = side => `<code>${esc(side.source.revision.slice(0, 8))}</code>`
  const note = rows === null
    ? uiText('Недостаточно данных. Оценить влияние можно, когда доступны аналитика и тесты обеих версий.')
    : rows.length ? uiText('Сверьте проверки с изменениями. Рекомендация не меняет покрытие и результат запуска.')
    : uiText('Нет проверок для перепроверки')
  return `<button type="button" class="cm-back" data-rc-close>${icon('arrow-left', 15)}${uiText('К сводке')}</button>
    <div class="rc-head">
      <h2>${title}</h2>
      <div>${sha(data.left)}${icon('arrow-right', 14)}${sha(data.right)}</div>
      <p>${note}</p>
    </div>
    ${rows?.map((row, i) => reason(data, row, i)).join('') || ''}`
}
