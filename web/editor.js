import { levelLabels, levelSelect } from './test-levels.js'
import { declarations, isV1, metadataTargets, metadataStart, patchFields, applyCanvasCommands, canvasChanges, findDeclaration } from './canvas-source.js'
import { mountEditorCanvas } from './editor-canvas.js'
import { metadataCard } from './metadata.js'
import { layerName } from './pipeline.js'
import { uiText } from './i18n.js'
import { markerLink } from './trace.js'
import { icon, esc, count, tile, statesLabel, edgesLabel, stepsLabel } from './model.js'
import { annotationButton } from './annotations.js'

const kinds = {
  extend: uiText('Расширение'),
  component: uiText('Компонент'),
  placement: uiText('Расположение'),
  connection: uiText('Связь'),
  artifact: uiText('Технологии и файлы'),
  module: uiText('Модуль'),
  requirement: uiText('Требование'),
  scenario: uiText('Сценарий'),
  product: uiText('Продукт'),
  input: uiText('Внешний сигнал'),
  event: uiText('Событие'),
  implement: uiText('Реализация'),
  test: uiText('Автотест'),
  transition: uiText('Переход'),
  state: uiText('Состояние'),
  expect: uiText('Ожидание'),
}
const priorities = { critical: uiText('Критический'), high: uiText('Высокий'), normal: uiText('Обычный') }
const statuses = { planned: uiText('В плане'), doing: uiText('В работе'), done: uiText('Готово') }
const componentKinds = {
  actor: uiText('Участник'),
  system: uiText('Система'),
  service: uiText('Сервис'),
  database: uiText('База данных'),
  table: uiText('Таблица'),
}
const components = (data) => named(Object.values(data.components || {}))
const newline = (text) => (text.includes('\r\n') ? '\r\n' : '\n')
const filesLabel = (n) => count(n, [uiText('файл'), uiText('файла'), uiText('файлов')])
const closeButton =
  `<button type="button" class="icon-btn" data-ed="dismiss" aria-label="${uiText('Закрыть')}">` +
  icon('x') +
  '</button>'
const btn = (action, label, symbol, cls = 'ed-btn') =>
  `<button type="button" class="${cls}" data-ed="${action}">${symbol ? icon(symbol, 16) : ''}${label}</button>`
const options = (values, selected) =>
  Object.entries(values)
    .map(
      ([v, label]) => `<option value="${esc(v)}" ${v === selected ? 'selected' : ''}>${esc(label)}</option>`,
    )
    .join('')
const named = (items) => Object.fromEntries(items.map((m) => [m.id, m.title ? m.title + ' · ' + m.id : m.id]))
const sourceStates = (mod) => named(Object.values(mod.states).filter((s) => s.kind !== 'final'))
const events = (data) => Object.values(data.triggers || {})
const modules = (data) => Object.values(data.modules || {})
const edges = (data) => modules(data).flatMap((m) => Object.keys(m.transitions).map((id) => m.id + '.' + id))
const scenarios = (data) => Object.values(data.scenarios || {})

function choice(name, label, values, selected) {
  return `<label>${label}<select name="${name}" required>${options(values, selected)}</select></label>`
}

function markerFields(value, index) {
  const match = value.match(/^(.+?)::(.+) - (\d+):(\d+)$/)
  const input = (key, title, i, hint) =>
    `<label>${title}<input data-part="${key}" name="marker-${key}" required placeholder="${hint}" ${i > 2 ? 'inputmode="numeric" pattern="[1-9][0-9]{0,8}"' : ''} value="${esc(match?.[i] || '')}"></label>`
  return `<div class="marker-fields" data-marker="${index}">
 ${input('file', uiText('Файл от корня репозитория'), 1, 'tests/orders.py')}
 ${input('symbol', uiText('Функция или класс'), 2, 'TestOrders')}
 <div class="ed-pair">${input('first', uiText('Начальная строка'), 3, '42')}${input('last', uiText('Конечная строка'), 4, '68')}</div>
 <code>${esc(value || uiText('путь::функция - начало:конец'))}</code></div>`
}
function asMarker(f) {
  return (
    f['marker-file'].trim() +
    '::' +
    f['marker-symbol'].trim() +
    ' - ' +
    f['marker-first'].trim() +
    ':' +
    f['marker-last'].trim()
  )
}

const propertyHelp = () => `<p class="muted">${uiText('Значение в формате JSON')} · <code>"team", 0, false, ["a", "b"]</code></p>`
const propertyInputs = () => `<label>${uiText('Ключ свойства')}<input name="property" required pattern="[A-Za-z_][A-Za-z_0-9]*" placeholder="owner"></label>
  <label>${uiText('Значение')}<textarea name="value" rows="2" required placeholder='&quot;team&quot;'></textarea></label>${propertyHelp()}`

function propertyFields(item, fields, layer) {
  if (!item.v1 || !metadataTargets.includes(item.target)) return ''
  const rows = (item.meta?.fields || []).map(token => {
    const key = esc(token.keyword.raw)
    const index = fields.push({ token, value: token.value }) - 1
    return `<label><span>${key}<button type="button" data-ed-meta-remove="${key}"
      title="${uiText('Удалить свойство')}" aria-label="${uiText('Удалить свойство')} · ${key}">${icon('x', 15)}</button></span>
      <textarea data-ed-meta-key="${key}" data-field="${index}" rows="1" spellcheck="false">${esc(token.value)}</textarea></label>`
  })
  const owner = item.type === 'extend' ? `<p class="ed-meta-origin">${esc(item.target)} · ${esc(item.id)}
    <br>${uiText('Пространство имён')} · <code>${esc(item.namespace || layer.split('.')[1] || 'default')}</code>
    <br>${uiText('Слой')} · ${esc(layerName(layer))}</p>` : ''
  return `${owner}<details data-ed-meta class="ed-annotation" ${rows.length ? 'open' : ''}>
    <summary>${uiText('Свойства')}${icon('chevron-down', 16)}</summary>
    <div class="ed-fields">${rows.join('')}${propertyHelp()}
      <button type="button" class="ed-link" data-ed-meta-add>${icon('plus', 16)}${uiText('Добавить свойство')}</button>
    </div></details>`
}

function propertyLiteral(value) {
  // Validate the field as one JSON literal. Preserve number spellings and let
  // the server enforce type, precision and homogeneity of lists.
  try {
    JSON.parse(value)
    return value.trim()
  } catch {
    throw Error(uiText('Введите значение JSON. Строки заключайте в двойные кавычки.'))
  }
}

function extensionForm(data, layer) {
  const [role, namespace] = layer.split('.')
  const targets = metadataTargets.flatMap(kind => {
    if ((kind === 'artifact' || kind === 'implement') && role !== 'code') return []
    if (kind === 'test' && role !== 'tests') return []
    return Object.keys(data[kind + 's'] || {}).map(id => [kind + ' ' + id, kinds[kind] + ' · ' + id])
  })
  return choice('target', uiText('Объект'), Object.fromEntries(targets)) +
    (namespace ? `<p>${uiText('Пространство имён')} · <code>${esc(namespace)}</code></p>`
      : `<label>${uiText('Пространство имён')}<input name="namespace" pattern="[A-Za-z_][A-Za-z_0-9]*" placeholder="default"></label>`) +
    propertyInputs()
}

function buildFields(item, data, fields, layer) {
  const { tokens: t, id, type, title } = item
  const end = metadataStart(t)
  function field(label, token, { select, multi, after, key, list, hint = '' } = {}) {
    const value = token?.value ?? ''
    const index = fields.push({ token, after, key, list, value }) - 1
    const attrs = `data-field="${index}" ${key === 'subtype' ? 'data-ed-subtype' : ''} placeholder="${esc(hint)}"`
    let input = `<input ${attrs} value="${esc(value)}">`
    if (multi || String(value).includes('\n'))
      input = `<textarea ${attrs} aria-label="${label}" rows="3">\n${esc(value)}</textarea>`
    if (select)
      input = `<select data-field="${index}">${options({ ...select, ...(!Object.hasOwn(select, value) ? { [value]: value } : {}) }, value)}</select>`
    return `<label>${label}${input}</label>`
  }

  // Optional clauses share the anchor of the preceding token when absent.
  // Patches with identical anchors are applied in declaration order.
  function clauses(cursor) {
    return (key, label, settings = {}) => {
      const after = t[cursor - 1]
      let token
      if (t[cursor]?.raw === key) {
        const keyword = t[cursor++]
        token = { ...t[cursor++], keyword }
        if (settings.list) {
          while ([',', '.'].includes(t[cursor]?.raw)) {
            token.value += t[cursor].raw === ',' ? ', ' : '.'
            token.value += t[cursor + 1].raw
            token.end = t[cursor + 1].end
            cursor += 2
          }
        }
      }
      return field(label, token, { ...settings, after, key })
    }
  }

  let out = title ? field(uiText('Название'), title) : ''
  if (type === 'component') {
    const parents = components(data)
    delete parents[id]
    out += field(uiText('Тип компонента'), t[5], { select: componentKinds })
    const next = clauses(6)
    out += next('parent', uiText('Родитель'), {
      list: true,
      select: { '': uiText('Корневой компонент'), ...parents },
    })
    if (item.v1) out += next('subtype', uiText('Подтип'), { hint: 'kafka.topic' })
  }
  if (type === 'connection') {
    const next = clauses(8)
    out +=
      field(uiText('Откуда'), t[5], { select: components(data) }) +
      field(uiText('Куда'), t[7], { select: components(data) }) +
      next('protocol', uiText('Протокол'))
    if (item.v1) out += next('subtype', uiText('Подтип'), { hint: 'local.call' })
  }
  if (type === 'placement') {
    out += field('X', t[4]) + field('Y', t[6]) +
      field(uiText('Ширина'), t[8]) + field(uiText('Высота'), t[10])
  }
  if (type === 'artifact') {
    const next = clauses(3)
    out += next('technology', uiText('Технология'))
    for (let i = 3; i < t.length; i += 2) if (t[i].raw === 'file') out += next('file', uiText('Файл'))
    out += next('file', uiText('Добавить файл'), { hint: 'frontend/goods.ts' })
  }
  const priority = ['scenario', 'requirement'].includes(type) ? 4 : -1
  if (priority >= 0) out += field(uiText('Приоритет'), t[priority + 1], { select: priorities })
  if (type === 'scenario') {
    out += field(uiText('Предусловия'), t[priority + 3], { multi: true })
    out += `<h3>${uiText('Ожидаемые результаты')}</h3>`
    t.forEach((v, i) => {
      if (v.raw === 'expect') out += field(esc(t[i + 1].raw), t[i + 2], { multi: true })
    })
    out += btn('expect', uiText('Добавить ожидание'), 'plus', 'ed-link')
    out += `<p class="muted">${uiText('Шаги маршрута можно изменить во вкладке DSL.')}</p>`
  }
  if (type === 'requirement') {
    out += field(uiText('Описание'), t[priority + 3], { multi: true })
    const link = clauses(priority + 4)
    out += link('transitions', uiText('Переходы'), {
      list: true,
      hint: uiText('Модуль.переход через запятую'),
    })
    out += link('scenarios', uiText('Сценарии'), { list: true, hint: uiText('Идентификаторы через запятую') })
  }
  if (type === 'implement') {
    const start = t.findIndex((a) => a.raw === 'status') + 1
    const bind = clauses(start + 1)
    out +=
      field(uiText('Статус'), t[start], { select: statuses }) +
      bind('handler', uiText('Обработчик'), { hint: 'orders.cancel' }) +
      bind('source', uiText('Файл исходного кода'), { hint: 'pkg/orders.py' }) +
      bind('ticket', uiText('Задача'), { hint: 'ORD-42' })
    if (Object.keys(data.components || {}).length) {
      out += bind('at', uiText('Компонент'), {
        list: true,
        select: { '': uiText('Не указан'), ...components(data) },
      })
      const path = data.modules?.[t[1].raw]?.transitions[t[3].raw]?.path || []
      const existing = new Set()
      for (let i = start + 1; i < end;) {
        if (t[i].raw === 'call') {
          const connection = t[i + 1].raw
          existing.add(connection)
          out += field(
            `${uiText('Вызов ·')} ` + esc(connection),
            { ...t[i + 2], keyword: t[i] },
            { key: 'call' },
          )
          i += 3
        } else i += 2
      }
      const last = t[end - 1]
      for (const connection of path) {
        if (!existing.has(connection))
          out += field(`${uiText('Вызов ·')} ` + esc(connection), null, {
            key: 'call ' + connection,
            after: last,
          })
      }
    }
  }
  if (type === 'test') {
    out += field(uiText('Сценарий'), t[3], { select: named(scenarios(data)) })
    const cursor = t[5].raw === 'runner' ? 7 : 5
    out += clauses(cursor)('level', uiText('Уровень теста'), { list: true, select: levelLabels })
    const pos = t.findIndex((a) => a.raw === 'target') + 1
    if (cursor === 5 || t[pos].value.match(/^(.+?)::(.+) - (\d+):(\d+)$/)) {
      const index = fields.push({ token: t[pos], value: t[pos].value }) - 1
      out += markerFields(t[pos].value, index)
    } else {
      out += field(uiText('Маркер теста'), t[pos], { hint: 'tests/orders.py::TestOrders - 42:68' })
      out += `<p class="muted">${uiText('Для ссылки на строки добавьте к имени « - начало:конец».')}</p>`
    }
    out += clauses(pos + 1)('covers', uiText('Проверки'), {
      list: true,
      hint: uiText('Идентификаторы через запятую'),
    })
    const expects = data.scenarios?.[t[3].value]?.expects
    if (expects) out += `<dl data-expectations class="ed-expects">${Object.entries(expects)
      .map(([key, text]) => `<dt>${esc(key)}</dt><dd>${esc(text)}</dd>`).join('')}</dl>`
  }
  if (type === 'module') {
    const mod = data.modules?.[id]
    const states = mod?.states || {}
    const transitions = []
    const stateFields = []
    t.forEach((v, i) => {
      if (['initial', 'state', 'final'].includes(v.raw)) {
        const kind = { initial: ` ${uiText('· Начальное')}`, state: '', final: ` ${uiText('· Конечное')}` }[
          v.raw
        ]
        stateFields.push(field(esc(t[i + 1].raw) + kind, t[i + 2]))
      }
      if (v.raw !== 'transition') return
      const from = t[i + 2].raw,
        to = t[i + 4].raw
      const rules = clauses(i + 7)
      const name = t[i + 1].raw
      transitions.push(`<details data-edge="${esc(name)}">
        <summary><span><b>${esc(name)}</b><span>${esc(states[from]?.title || from)} → ${esc(states[to]?.title || to)}</span></span>${icon('chevron-down', 16)}</summary>
        <div class="ed-fields"><div class="ed-pair">
        ${field(uiText('Из состояния'), t[i + 2], { select: mod ? sourceStates(mod) : {} })}
        ${field(uiText('В состояние'), t[i + 4], { select: named(Object.values(states)) })}</div>
        ${field(uiText('Событие'), t[i + 6], { select: named(events(data)) })}
        ${rules('when', uiText('Условие'), { multi: true, hint: uiText('Без условия') })}
        ${rules('emit', uiText('Публикует'), { list: true, hint: uiText('ID событий через запятую') })}
        ${rules('path', uiText('Путь на карте'), { list: true, hint: uiText('ID связей через запятую') })}</div></details>`)
    })
    out += `<div class="ed-row"><h3>${uiText('Переходы ·')} ${transitions.length}</h3>${btn('transition', uiText('Добавить переход'), 'plus', 'ed-link')}</div>
      ${transitions.length ? `<div class="ed-list">${transitions.join('')}</div>` : ''}
      <div class="ed-row"><h3>${uiText('Состояния ·')} ${stateFields.length}</h3>${btn('state', uiText('Добавить состояние'), 'plus', 'ed-link')}</div>
      <div class="ed-pair">${stateFields.join('')}</div>`
  }
  const metadata = clauses(end)
  const grouped = ['implement', 'test', 'requirement', 'scenario'].includes(type)
  if (grouped) out += metadata('group', uiText('Группа'), { hint: uiText('Покупка / Корзина') })
  if (grouped || ['module', 'component', 'connection'].includes(type)) {
    const annotated = end + (t[end]?.raw === 'group' ? 2 : 0) < t.length - 1
    out += `<details class="ed-annotation" ${annotated ? 'open' : ''}>
      <summary>${uiText('Аннотация')}${icon('chevron-down', 16)}</summary>
      <div class="ed-fields">
      ${metadata('annotation', uiText('Текст аннотации'), { multi: true })}
      ${metadata('link', uiText('Ссылка (HTTP или HTTPS)'), { hint: 'https://…' })}
      </div></details>`
  }
  return out + propertyFields(item, fields, layer)
}

function preview(data, item, references) {
  if (!item || !data)
    return `<p class="muted">${uiText('Выберите объект модели в форме или поставьте курсор на его объявление.')}</p>`
  const { id, type, target } = item
  const object = data[target + 's']?.[id]
  const heading = (label, symbol) =>
    `<div class="ed-object">${symbol || '<span class="tile blue">' + icon('layers', 18) + '</span>'}<div><h3>${esc(label)}</h3><code>${esc(id)}</code></div>${annotationButton(object)}</div>${metadataCard(object, { id })}`
  if (type === 'extend') return heading(object?.title || kinds[target])
  const list = (rows) => '<ol>' + rows.map((r) => '<li>' + r + '</li>').join('') + '</ol>'
  const paragraph = (value) => (value ? '<p>' + esc(value) + '</p>' : '')
  if (type === 'component') {
    const node = data.components?.[id]
    return node
      ? heading(node.title) +
          paragraph(componentKinds[node.kind]) +
          paragraph(data.components[node.parent]?.title)
      : ''
  }
  if (type === 'connection') {
    const edge = data.connections?.[id]
    return edge
      ? heading(edge.title) +
          paragraph(data.components[edge.from].title + ' → ' + data.components[edge.to].title) +
          paragraph(edge.protocol)
      : ''
  }
  if (type === 'artifact') {
    const entry = data.artifacts?.[id]
    return entry
      ? heading(data.components[id].title) + paragraph(entry.technology) + list(entry.files.map(esc))
      : ''
  }
  if (type === 'module') {
    const m = data.modules?.[id]
    if (!m) return ''
    const rows = Object.values(m.transitions)
    return (
      heading(m.title, tile(id)) +
      paragraph(statesLabel(Object.keys(m.states).length) + ' · ' + edgesLabel(rows.length)) +
      list(
        rows.map(
          (r) => `<strong>${esc(m.states[r.source].title)} → ${esc(m.states[r.target].title)}</strong>
      <small>${esc(data.triggers?.[r.on]?.title || r.on)}</small>${paragraph(r.when)}`,
        ),
      )
    )
  }
  if (type === 'scenario') {
    const s = data.scenarios?.[id]
    if (!s) return ''
    return (
      heading(s.title) +
      paragraph(s.given) +
      `<h3>${stepsLabel(s.steps.length)}</h3>` +
      list(
        s.steps.map((step) => {
          const mod = data.modules?.[s.use[step.instance]]
          const edge = mod?.transitions[step.transition]
          return (
            esc(mod?.title || step.instance) +
            ' → ' +
            esc(mod?.states[edge?.target]?.title || step.transition)
          )
        }),
      ) +
      `<h3>${uiText('Проверки')}</h3>` +
      Object.values(s.expects).map(paragraph).join('')
    )
  }
  if (type === 'placement') {
    const box = data.placements?.[id]
    return box ? heading(data.components[id].title) + paragraph([box.x, box.y, box.width, box.height].join(' · ')) : ''
  }
  if (type === 'requirement') {
    const r = data.requirements?.[id]
    if (!r) return ''
    return heading(r.title) + paragraph(r.text) + list([...r.transitions, ...r.scenarios].map(esc))
  }
  if (type === 'test') {
    const test = data.tests?.[id]
    if (!test) return ''
    const s = data.scenarios?.[test.scenario]
    return (
      heading(uiText('Исходный код')) +
      paragraph(levelLabels[test.level || '']) +
      paragraph(test.target) +
      markerLink(test, references?.[test.id]) +
      paragraph(s?.title || test.scenario) +
      list(test.covers.map((k) => esc(s?.expects[k] || k)))
    )
  }
  if (type === 'implement') {
    const imp = data.implements?.[id]
    if (!imp) return ''
    return (
      heading(statuses[imp.status]) +
      [imp.handler, imp.source, imp.ticket, imp.at, ...Object.values(imp.calls || {})].map(paragraph).join('')
    )
  }
  return (
    heading(type === 'product' ? data.product?.title : data.triggers?.[id]?.title || id) +
    paragraph(kinds[type])
  )
}

function compare(path, base, result) {
  const a = base.split('\n'),
    b = result.split('\n')
  let start = 0,
    end = 0
  while (start < a.length && start < b.length && a[start] === b[start]) start++
  while (end < Math.min(a.length, b.length) - start && a[a.length - 1 - end] === b[b.length - 1 - end]) end++
  const lines = (arr, sign) =>
    arr
      .slice(start, arr.length - end)
      .map((s) => sign + ' ' + esc(s))
      .join('\n')
  return `<details open><summary>${esc(path)} ${icon('chevron-down', 16)}</summary><pre><del>${lines(a, '−')}</del><ins>${lines(b, '+')}</ins></pre></details>`
}

// Keep text snapshots inside one editor revision only. An operation touching
// several declarations or layers is one undo entry; unchanged strings are shared.
export function editHistory(files) {
  let previous = { ...files }
  const undo = [], redo = []
  let typing = null, time = 0
  return {
    record(next, field) {
      if (!Object.keys(next).some((file) => previous[file] !== next[file])) return
      const now = performance.now()
      if (!field || typing !== field || now - time > 750) undo.push(previous)
      if (undo.length > 80) undo.shift()
      typing = field
      time = now
      previous = { ...next }
      redo.length = 0
    },
    can(action) { return (action === 'undo' ? undo : redo).length > 0 },
    go(action) {
      const [from, to] = action === 'undo' ? [undo, redo] : [redo, undo]
      if (!from.length) return
      typing = null
      to.push(previous)
      previous = from.pop()
      return { ...previous }
    },
  }
}

function changeSummary(base, diff, data) {
  let rows
  try {
    rows = canvasChanges(base, diff)
  } catch {
    // The server remains authoritative if a newer DSL construct is present.
    return `<p data-model-changes>${uiText('Сверьте изменения в файлах.')}</p>`
  }
  function change({ op, key, condition }) {
    const code = `<code>${op} ${esc(key)}</code>`
    if (!condition) return code
    const affected = []
    for (const scenario of Object.values(data?.scenarios || {})) {
      scenario.steps.forEach((step, i) => {
        if (scenario.use[step.instance] + '.' + step.transition === key)
          affected.push(esc(scenario.title) + ' · ' + uiText('Шаг') + ' ' + (i + 1))
      })
    }
    const [before, after] = condition.map((v) => esc(v || uiText('Без условия')))
    return `${code}<div class="ec-condition-change">
      ${affected.length ? `<small>${affected.join('<br>')}</small><br>` : ''}
      <del>${before}</del> → <ins>${after}</ins></div>`
  }
  const section = (title, entries) => entries.length ? `<div><strong>${title}</strong>
    ${entries.map(change).join('')}</div>` : ''
  return `<div data-model-changes class="ec-summary">
    ${section(uiText('Изменения модели'), rows.filter((row) => !row.layout))}
    ${section(uiText('Расположение компонентов'), rows.filter((row) => row.layout))}
    ${rows.length ? '' : uiText('Изменился только текст файлов.')}
  </div>`
}

export function mountEditor(main, { model, source, request, close, committed }) {
  main.innerHTML = `<section class="editor"><div class="loading">${uiText('Загрузка файлов…')}</div></section>`
  const root = main.querySelector('.editor')
  const $ = (selector) => root.querySelector(selector)
  const key =
    'atlas.pending.' + JSON.stringify([source.user, source.project, source.branch, source.layout || ''])
  let revision, base, layers, files, path, remote, pendingWrite
  let history, canvas
  let references = source.references
  let data = model?.data,
    mode = 'form',
    active,
    items = [],
    fields = [],
    original
  let stopped = false,
    saving = false,
    dirty = false,
    checking = false,
    valid = false,
    locked = false
  let error = '',
    saveError = '',
    notice = '',
    timer,
    poll,
    version = 0,
    refreshing = false
  const changes = () => Object.fromEntries(Object.entries(files).filter(([p, v]) => v !== base[p]))
  function snapshot() {
    const changed = changes()
    return {
      revision,
      changes: changed,
      base: Object.fromEntries(Object.keys(changed).map((p) => [p, base[p]])),
    }
  }
  function cache(action, value) {
    try {
      return sessionStorage[action](key, value)
    } catch {
      return null
    }
  }
  function status() {
    if (stopped || !$('.ed-status')) return
    const n = Object.keys(changes()).length
    const pending = dirty || saving
    $('.ed-status').innerHTML = saveError
      ? btn('retry', uiText('Повторить запись'), 'refresh-ccw', 'ed-link ed-error')
      : pending
        ? icon('clock-3', 16) + uiText('Сохранение…')
        : n
          ? icon('circle-check', 16) + uiText('Черновик сохранён')
          : icon('check', 16) + uiText('Нет изменений')
    $('.ed-status').title = n ? `${uiText('Личный черновик ·')} ` + filesLabel(n) : ''
    for (const action of ['undo', 'redo'])
      $(`[data-ed="${action}"]`).disabled = locked || !!remote || !history.can(action)
    $('[data-ed="canvas"]').disabled = locked || !valid || !!remote
    $('.ed-commit').disabled = locked || !n || !!remote || !valid || pending || !!saveError
    $('.ed-commit').title = !n
      ? uiText('Измените файл')
      : remote
        ? uiText('Сначала сравните версии')
        : !valid
          ? uiText('Проверьте модель')
          : uiText('Проверить изменения и создать коммит')
    $('.ed-sha').textContent = revision.slice(0, 8)
    const headerRevision = document.querySelector('#top .branch code')
    if (headerRevision) headerRevision.textContent = revision.slice(0, 8)
    const banner = $('.ed-banner')
    const warning =
      saveError ||
      (remote
        ? `${uiText('Ветка обновлена до')} ${remote.revision.slice(0, 8)}.${n ? ` ${uiText('Правки остались в черновике.')}` : ''}`
        : notice)
    banner.hidden = !warning
    banner.innerHTML = warning
      ? icon('circle-alert', 17) +
        '<span>' +
        esc(warning) +
        '</span>' +
        (remote
          ? btn('merge', uiText('Сравнить версии'), null, 'ed-link')
          : saveError
            ? ''
            : btn('hide', '', 'x', 'icon-btn'))
      : ''
    root.querySelectorAll('[data-file]').forEach((button) => {
      const p = button.dataset.file
      button.classList.toggle('ed-modified', files[p] !== base[p])
    })
    $('.ed-total').textContent = n ? filesLabel(n) + ` ${uiText('с изменениями')}` : ''
  }

  // Serialize draft writes. A response for a previous keystroke must never
  // clear the recovery copy of a newer edit, even while leaving the editor.
  function save() {
    if (saving) return pendingWrite
    if (!dirty) return
    pendingWrite = writeDraft()
    return pendingWrite
  }
  async function writeDraft() {
    saving = true
    saveError = ''
    try {
      while (dirty) {
        dirty = false
        const payload = snapshot()
        status()
        const ack = await request('draft', payload)
        if (ack?.revision && ack.revision !== revision && payload.revision === revision) refresh()
        if (!dirty && cache('getItem') === JSON.stringify(payload)) cache('removeItem')
      }
    } catch (e) {
      dirty = true
      saveError = `${uiText('Не удалось сохранить черновик.')} ` + e.message
    } finally {
      saving = false
      status()
    }
  }
  function changed(field, approved) {
    history.record(files, field)
    dirty = true
    cache('setItem', JSON.stringify(snapshot()))
    if (approved) {
      data = approved.model
      references = approved.references
      checking = false
      valid = true
      error = notice = ''
      feedback()
    } else checkSoon()
    save()
  }
  function feedback() {
    if (stopped) return
    const panel = $('.ed-diagnostics')
    const match = error.match(/^(.*?\.atlas):(\d+):\s*([\s\S]*)$/)
    const target = match && Object.keys(files).find((p) => p === match[1] || match[1].endsWith('/' + p))
    const jump = target
      ? `<button class="ed-link" data-ed="jump" data-path="${esc(target)}" data-line="${Number(match[2])}">${esc(target)} ${uiText('· Строка')} ${Number(match[2])} ${icon('arrow-up-right', 14)}</button>`
      : ''
    panel.innerHTML = `<div class="ed-row"><h3>${uiText('Диагностика')}</h3>${btn('validate', uiText('Проверить модель'), 'refresh-ccw', 'ed-link')}</div>
      ${
        error
          ? `<div class="ed-invalid">${jump}<p>${esc(target ? match[3] : error)}</p></div>`
          : checking
            ? `<p class="muted">${uiText('Проверяем модель…')}</p>`
            : valid
              ? `<p class="ed-valid">${icon('circle-check', 17)}${uiText('В модели нет ошибок')}</p>${active?.type === 'test' && data.tests[active.id]?.marker ? `<p class="muted">${uiText('Проверен формат маркера. Содержимое строк нужно сверить в исходном коде.')}</p>` : ''}`
              : `<p class="muted">${uiText('Сравните версии для проверки.')}</p>`
      }`
    $('.ed-tabs [data-ed="review"]').classList.toggle('ed-error', !!error)
    $('.ed-tabs [data-ed="review"]').textContent = error ? uiText('Ошибка') : uiText('Проверка')
    drawPreview()
    status()
  }
  function drawPreview() {
    $('.ed-preview').innerHTML = valid
      ? preview(data, active, references)
      : `<p class="muted">${checking ? uiText('Обновляем предпросмотр…') : uiText('Предпросмотр появится после успешной проверки.')}</p>`
  }
  function checkSoon(delay = 340) {
    clearTimeout(timer)
    const epoch = ++version
    checking = !remote
    valid = false
    error = ''
    feedback()
    if (!remote)
      timer = setTimeout(async () => {
        try {
          const result = await request('validate', { revision, changes: changes() })
          if (epoch !== version || stopped) return
          data = result.model
          references = result.references
          valid = true
          canvas?.draw()
        } catch (e) {
          if (epoch !== version || stopped) return
          if (e.status === 409) {
            error = e.message
            await refresh()
          } else error = e.message
        }
        if (epoch !== version || stopped) return
        checking = false
        feedback()
      }, delay)
  }

  function showPanel(name) {
    root.dataset.panel = name
    root
      .querySelectorAll('.ed-tabs button')
      .forEach((button) => button.setAttribute('aria-pressed', String(button.dataset.ed === name)))
  }
  function fileList() {
    $('.ed-files').innerHTML =
      `<h2>${icon('files', 17)}${uiText('Файлы проекта')}</h2>` +
      [...new Set(['analysis', 'code', 'tests', ...Object.values(layers), ...Object.keys(source.layers || {})])]
        .map((layer) => {
          if (source.access[layer] === 'none') return ''
          const label = esc(layerName(layer))
          const paths = Object.keys(files).filter((p) => layers[p] === layer)
          if (source.layers?.[layer]?.source === 'api')
            return `<h3>${label}</h3><div class="ed-api">${icon('eye', 15)}<span>${uiText('Обновляется через API')}</span></div>`
          if (!paths.length) return ''
          return (
            `<h3>${label}</h3>` +
            paths
              .map(
                (p) =>
                  `<button data-file="${esc(p)}" ${path === p ? 'aria-current="true"' : ''}>${icon('file-code-2', 16)}<span>${esc(p)}</span></button>`,
              )
              .join('')
          )
        })
        .join('') +
      '<p class="muted ed-total"></p>' +
      (source.multiple
        ? `<p class="muted">${uiText('Один коммит может менять файлы только одного репозитория.')}</p>`
        : '')
    status()
  }
  function chooseItem(text, key, position) {
    try {
      items = declarations(text)
    } catch {
      items = []
    }
    active =
      position !== undefined ? items.findLast((i) => i.start <= position) : items.find((i) => i.key === key)
    active ??= items.find((i) => i.type === 'module') || items[0]
  }
  function canOpen(p) {
    if (!source.multiple) return true
    const dirtyFile = Object.keys(changes())[0]
    if (!dirtyFile || source.layers[layers[dirtyFile]].repository === source.layers[layers[p]].repository)
      return true
    notice = `${uiText('Сначала сохраните коммит или отмените правки в репозитории «')}${source.layers[layers[dirtyFile]].repository}».`
    status()
    return false
  }
  function openFile(p, { key, position, edge } = {}) {
    path = p
    original = files[p]
    fields = []
    chooseItem(original, key, position)
    fileList()
    showPanel('write')
    $('.ed-path').textContent = path
    $('.ed-path').title = path
    root
      .querySelectorAll('.ed-switch button')
      .forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.ed === mode)))
    const body = $('.ed-body')
    if (mode === 'form') {
      if (!edge && active?.type === 'module' && canvas?.selection?.ref?.split('.')[0] === active.id)
        edge = canvas.selection.ref.split('.')[1]
      let html = ''
      try {
        if (active) {
          const values = Object.fromEntries(
            items.map((it) => [
              it.key,
              it.type === 'extend' ? kinds.extend + ' · ' + it.key.slice(7) :
                kinds[it.type] + ' · ' + (it.title?.value || it.id) + (it.title ? ' (' + it.id + ')' : ''),
            ]),
          )
          html = `<div class="ed-fields"><label>${uiText('Объект')}<select data-picker>${options(values, active.key)}</select></label>
            ${buildFields(active, data, fields, layers[path])}</div>`
        }
      } catch {
        html = ''
      }
      body.innerHTML = `<div class="ed-scroll">${html || `<div class="ed-empty">${uiText('Добавьте объект или откройте DSL для прямой правки файла.')}</div>`}</div>`
      if (edge) {
        const el = [...body.querySelectorAll('[data-edge]')].find((x) => x.dataset.edge === edge)
        if (el) {
          el.open = true
          const target = el.querySelector('textarea') || el
          target.scrollIntoView({ block: 'center' })
        }
      }
    } else {
      body.innerHTML = `<div class="ed-source"><pre aria-hidden="true"></pre><textarea aria-label="${uiText('Исходный текст DSL')}" spellcheck="false" autocapitalize="off" autocomplete="off" wrap="off"></textarea></div>`
      const area = $('.ed-source textarea')
      area.value = original
      const pre = $('.ed-source pre')
      function gutter() {
        pre.textContent = Array.from({ length: area.value.split('\n').length }, (_, i) => i + 1).join('\n')
        pre.scrollTop = area.scrollTop
      }
      area.onscroll = () => {
        pre.scrollTop = area.scrollTop
      }
      area.oninput = gutter
      area.onselect =
        area.onclick =
        area.onkeyup =
          () => {
            const next = items.findLast((i) => i.start <= area.selectionStart)
            if (next && next !== active) {
              active = next
              drawPreview()
            }
          }
      gutter()
      // Replacing the string moves a fresh textarea's caret to EOF. Restore
      // the declaration by its key if undo or redo changed the offsets.
      if (position === undefined && key && active) position = active.start
      if (position !== undefined) {
        area.focus({ preventScroll: true })
        const at = original.slice(0, position).replaceAll('\r\n', '\n').length
        area.setSelectionRange(at, at)
        area.scrollTop = Math.max(0, (area.value.slice(0, at).split('\n').length - 3) * 23)
      }
    }
    drawPreview()
  }
  function modal(title, content, submit, handler, wide = false) {
    const d = $('dialog')
    d.classList.toggle('ed-wide', wide)
    d.innerHTML = `<form><div class="dialog-head"><h2>${title}</h2>${closeButton}</div>${content}
    <p class="ed-error" role="alert"></p><footer>${btn('dismiss', uiText('Отмена'))}<button class="primary" type="submit">${submit}</button></footer></form>`
    $('dialog form').onsubmit = async (e) => {
      e.preventDefault()
      if (locked) return
      try {
        await handler(Object.fromEntries(new FormData(e.target)), e.target)
      } catch (err) {
        $('dialog [role=alert]').textContent = err.message
      }
    }
    if (!d.open) d.showModal()
  }
  function editProperty(remove) {
    // Earlier form edits may have shifted the offsets, so use the current draft.
    const text = files[path]
    const item = declarations(text).find(i => i.key === active?.key)
    if (!item) return
    const meta = item.meta
    const nl = newline(text)
    const replace = (from, to, patch) => {
      files[path] = text.slice(0, from) + patch + text.slice(to)
      changed()
      openFile(path, { key: item.key })
    }
    if (remove) {
      const field = meta.fields.find(t => t.keyword.raw === remove)
      if (meta.fields.length > 1) replace(field.keyword.start, field.end, '')
      else if (item.type === 'extend') {
        if (confirm(uiText('Удалить последнее свойство вместе с этим расширением?'))) replace(item.start, item.end, '')
      } else replace(meta.keyword.start, meta.close.end, '')
      return
    }
    modal(uiText('Добавить свойство'), `<div class="ed-fields">${propertyInputs()}</div>`, uiText('Добавить'),
      ({ property, value }) => {
        if (meta?.fields.some(t => t.keyword.raw === property))
          throw Error(uiText('Свойство с таким ключом уже есть.'))
        const entry = property + ' ' + propertyLiteral(value)
        const after = meta ? meta.fields.at(-1).end : item.tokens.at(-2).end
        const body = meta ? '    ' + entry : '  meta { ' + entry + ' }'
        $('dialog').close()
        replace(after, after, nl + body)
        $('.ed-body [data-ed-meta]')?.scrollIntoView({ block: 'nearest' })
      })
  }
  function add(preferred) {
    const list = {
      analysis: [
        'requirement',
        'component',
        'connection',
        'transition',
        'module',
        'state',
        'input',
        'event',
        'scenario',
        'expect',
      ],
      code: ['implement', 'artifact'],
      tests: ['test'],
    }[layers[path]] || []
    if (isV1(files[path])) list.push('extend')
    if (!list.length) return
    const type = preferred || list[0]
    const parent = type === 'expect' ? 'scenario' : ['transition', 'state'].includes(type) ? 'module' : null
    const owners = items.filter((i) => i.type === parent)
    const owner = owners.find((i) => i.key === active?.key) || owners[0]
    const available = edges(data).filter((ref) => !Object.hasOwn(data.implements || {}, ref))
    const select = choice(
      'kind',
      uiText('Тип объекта'),
      Object.fromEntries(list.map((k) => [k, kinds[k]])),
      type,
    )
    let html = select
    if (parent)
      html += choice(
        'owner',
        kinds[parent],
        Object.fromEntries(owners.map((i) => [i.id, i.title?.value || i.id])),
        owner?.id,
      )
    if (type === 'extend') html += extensionForm(data, layers[path])
    else if (type === 'implement')
      html += choice(
        'ref',
        uiText('Переход без реализации'),
        Object.fromEntries(available.map((r) => [r, r])),
      )
    else if (type === 'artifact')
      html +=
        choice(
          'ref',
          uiText('Компонент'),
          named(Object.values(data.components || {}).filter((c) => !Object.hasOwn(data.artifacts, c.id))),
        ) + `<label>${uiText('Технология')}<input name="technology" required></label>`
    else
      html += `<label>${uiText('Идентификатор')}<input required name="id" pattern="[A-Za-z_][A-Za-z_0-9]*" title="${uiText('Латинские буквы, цифры и подчёркивания. Первая буква или подчёркивание.')}" placeholder="${uiText('Например, confirm_order')}"></label>`
    if (!['transition', 'implement', 'test', 'artifact', 'extend'].includes(type))
      html += `<label>${type === 'expect' ? uiText('Ожидаемый результат') : uiText('Название')}<input name="title" required></label>`
    if (type === 'component')
      html +=
        choice('componentKind', uiText('Тип компонента'), componentKinds) +
        `<label>${uiText('Родитель')}<select name="parent">${options({ '': uiText('Корневой компонент'), ...components(data) })}</select></label>`
    if (type === 'connection')
      html +=
        choice('from', uiText('Откуда'), components(data)) + choice('to', uiText('Куда'), components(data))
    if (type === 'transition')
      html += `<div class="ed-pair" data-states></div>
      ${choice('on', uiText('Событие'), named(events(data)))}
      <label>${uiText('Условие')}<input name="when" placeholder="${uiText('Без условия')}"></label>
      <label>${uiText('Публикует')}<select name="emit">${options({ '': uiText('Без публикации'), ...named(events(data).filter((v) => v.kind === 'event')) })}</select></label>`
    if (type === 'requirement')
      html += `<label>${uiText('Описание')}<textarea name="text" required></textarea></label>`
    if (type === 'scenario') {
      const starts = {}
      for (const m of modules(data))
        for (const e of Object.values(m.transitions)) {
          if (e.source === m.initial && data.triggers?.[e.on]?.kind === 'input')
            starts[m.id + '.' + e.id] = m.title + ' · ' + e.id
        }
      html += choice('first', uiText('Первый шаг'), starts)
    }
    if (type === 'test')
      html += choice('scenario', uiText('Сценарий'), named(scenarios(data))) + levelSelect() + markerFields('', -1)
    if (type === 'module')
      html += `<p>${uiText('В модуле появится начальное состояние Start. Его название можно изменить в форме.')}</p>`
    const issue =
      parent && !owners.length
        ? uiText('Откройте файл с нужным объектом или создайте его здесь.')
        : type === 'implement' && !available.length
          ? uiText('Все переходы уже связаны с реализацией.')
          : type === 'scenario' && !modules(data).length
            ? uiText('Сначала добавьте модуль.')
            : ''
    modal(
      `${uiText('Добавить в')} ` + esc(path),
      `<div class="ed-fields">${issue ? select + '<p>' + issue + '</p>' : html}</div>`,
      uiText('Добавить'),
      (f) => {
        const id = f.id || f.ref
        const group = owners.find((i) => i.id === f.owner)
        if (!parent && items.some((i) => i.key === type + ' ' + id))
          throw Error(uiText('Этот идентификатор уже используется.'))
        const q = JSON.stringify
        let code = type + ' ' + id + ' ' + q(f.title)
        if (type === 'extend') code = 'extend ' + f.target + (f.namespace ? ' namespace ' + f.namespace : '') +
          ' {\n  meta { ' + f.property + ' ' + propertyLiteral(f.value) + ' }\n}'
        if (type === 'component')
          code += ' { kind ' + f.componentKind + (f.parent ? ' parent ' + f.parent : '') + ' }'
        if (type === 'connection') code += ' { from ' + f.from + ' to ' + f.to + ' }'
        if (type === 'artifact') code = 'artifact ' + id + ' { technology ' + q(f.technology) + ' }'
        if (type === 'module') code += ` {\n  initial Start "${uiText('Начало')}"\n}`
        if (type === 'requirement') code += ' {\n  priority normal\n  text ' + q(f.text) + '\n}'
        if (type === 'scenario') {
          const [mod, step] = f.first.split('.')
          code +=
            ` {\n  priority normal\n  given "${uiText('Начальные условия')}"\n  use item: ` +
            mod +
            '\n  step first: item.' +
            step +
            `\n  expect result "${uiText('Ожидаемый результат')}"\n}`
        }
        if (type === 'transition')
          code =
            'transition ' +
            id +
            ' ' +
            f.from +
            ' -> ' +
            f.to +
            ' on ' +
            f.on +
            (f.when ? ' when ' + q(f.when) : '') +
            (f.emit ? ' emit ' + f.emit : '')
        if (type === 'implement') code = 'implement ' + id + ' { status planned }'
        if (type === 'test')
          code =
            'test ' +
            id +
            ' for ' +
            f.scenario +
            ' {\n  ' +
            (f.level ? 'level ' + f.level + '\n  ' : '') +
            'target ' + q(asMarker(f)) +
            '\n  covers ' +
            Object.keys(data.scenarios[f.scenario].expects)[0] +
            '\n}'
        const text = files[path],
          nl = newline(text)
        const end = group && metadataStart(group.tokens)
        const grouped = group && (group.meta || end < group.tokens.length - 1)
        const at = group ? group.tokens[end].start : text.length
        const before = text.slice(0, at)
        files[path] =
          before +
          (before.endsWith('\n') ? '' : nl) +
          (group ? '  ' : nl) +
          code.replaceAll('\n', nl) +
          nl +
          (grouped ? '  ' : '') +
          text.slice(at)
        $('dialog').close()
        mode = 'form'
        changed()
        if (type === 'extend') openFile(path, { position: files[path].length })
        else openFile(path, { key: group?.key || type + ' ' + id, edge: type === 'transition' ? id : null })
        if (parent && type !== 'transition') $('.ed-scroll').scrollTop = $('.ed-scroll').scrollHeight
      },
    )
    $('dialog [name=kind]').onchange = (e) => add(e.target.value)
    if (type === 'transition' && !issue) {
      function states() {
        const m = data.modules?.[$('[name=owner]').value]
        $('[data-states]').innerHTML = m
          ? choice('from', uiText('Из состояния'), sourceStates(m)) +
            choice('to', uiText('В состояние'), named(Object.values(m.states)))
          : `<p>${uiText('Проверьте модель')}</p>`
      }
      $('[name=owner]').onchange = states
      states()
    }
    const empty = [...$('dialog').querySelectorAll('select[required]')].find((el) => !el.options.length)
    if (empty)
      $('dialog [role=alert]').textContent = uiText(
        'Нет доступных вариантов. Сначала добавьте связанные объекты и проверьте модель.',
      )
    $('dialog .primary').disabled = !!(issue || empty)
    $('[name=id]')?.focus()
  }

  function reviewCommit() {
    const { changes: diff, revision: expected } = snapshot()
    const rows = Object.keys(diff)
    modal(
      uiText('Создать коммит'),
      `<p>${icon('git-branch', 15)} ${esc(source.branch)} · ${esc(expected.slice(0, 8))} · ${filesLabel(rows.length)}</p>
      <label>${uiText('Сообщение коммита')}<input name="message" required maxlength="200" placeholder="${uiText('Что изменилось и почему?')}" autofocus></label>
      ${changeSummary(base, diff, data)}
      <div class="ed-diff">${rows.map((p) => compare(p, base[p], diff[p])).join('')}</div>`,
      uiText('Создать коммит'),
      async (f) => {
        if (!f.message.trim()) throw Error(uiText('Введите сообщение коммита.'))
        locked = true
        $('dialog form').inert = true
        try {
          await request('commit', { revision: expected, changes: diff, message: f.message.trim() })
        } catch (e) {
          locked = false
          if (stopped) return
          $('dialog form').inert = false
          if (e.status === 409) {
            $('dialog').close()
            await refresh()
            return
          }
          throw e
        }
        if (stopped) return
        $('dialog').close()
        committed()
      },
      true,
    )
  }

  function merge() {
    const incoming = remote
    const changedFiles = Object.keys(changes())
    const conflicts = changedFiles.filter(
      (p) => incoming.files[p] !== base[p] && incoming.files[p] !== files[p],
    )
    if (changedFiles.some((p) => !Object.hasOwn(incoming.files, p))) {
      notice = uiText('Доступ к файлам изменился. Черновик сохранён.')
      modal(
        uiText('Доступ изменился'),
        `<p>${uiText('Некоторые файлы больше нельзя редактировать. Скопируйте свои правки и обратитесь к администратору.')}</p>`,
        uiText('Закрыть'),
        () => $('dialog').close(),
      )
      return
    }
    const incomingChanges = Object.keys(base)
      .filter(
        (p) => Object.hasOwn(incoming.files, p) && base[p] !== incoming.files[p] && !conflicts.includes(p),
      )
      .map((p) => compare(p, base[p], incoming.files[p]))
      .join('')
    const conflictHtml = conflicts
      .map(
        (p, i) => `<h3>${esc(p)}</h3>
      <div class="ed-diff">${compare(uiText('Изменения в ветке'), base[p], incoming.files[p])}
        ${compare(uiText('Изменения в черновике'), base[p], files[p])}</div>
      <details><summary>${uiText('Исходная версия')} ${icon('chevron-down', 16)}</summary><pre>${esc(base[p])}</pre></details>
      <div class="ed-pair"><label>${uiText('В ветке')}<textarea readonly>\n${esc(incoming.files[p])}</textarea></label>
      <label>${uiText('Ваш черновик')}<textarea readonly>\n${esc(files[p])}</textarea></label></div>
      <label>${uiText('Итоговый текст')}<textarea name="merged${i}" spellcheck="false">\n${esc(files[p])}</textarea></label>
      <label class="ed-agree"><input type="checkbox" required>${uiText('Подтверждаю итоговую версию файла')}</label>`,
      )
      .join('')
    modal(
      uiText('Сравнить версии'),
      `<p>${uiText('Основа')} ${esc(revision.slice(0, 8))} ${uiText('→ ветка')} ${esc(incoming.revision.slice(0, 8))}</p>
      <div class="ed-merge">${conflictHtml ? `<p>${uiText('Сейчас итоговый текст совпадает с черновиком. Внесите в него нужные изменения из ветки.')}</p>` + conflictHtml : `<p>${uiText('Конфликтов нет. Ваши правки будут перенесены на новую версию ветки.')}</p>`}
      ${incomingChanges ? `<h3>${uiText('Другие изменения в ветке')}</h3><div class="ed-diff">` + incomingChanges + '</div>' : ''}
      ${changedFiles
        .filter((p) => !conflicts.includes(p))
        .map((p) => '<p>' + esc(p) + ` ${uiText('· без конфликта')}</p>`)
        .join('')}</div>`,
      uiText('Обновить черновик'),
      (f) => {
        const local = changes()
        conflicts.forEach((p, i) => {
          local[p] = f['merged' + i].replaceAll('\n', newline(files[p]))
        })
        $('dialog').close()
        loadHead(incoming, local)
        notice = uiText('Черновик обновлён. Проверьте изменения перед коммитом.')
        changed()
      },
      true,
    )
  }

  function loadHead(head, local = {}) {
    revision = head.revision
    base = head.files
    files = { ...base, ...local }
    layers = head.layers
    history = editHistory(files)
    remote = null
    openFile(
      (source.multiple && Object.keys(changes())[0]) ||
        (Object.hasOwn(files, path) ? path : Object.keys(files)[0]),
      { key: active?.key },
    )
    checkSoon(0)
  }
  async function refresh(pollOnly = false) {
    if (refreshing || locked || remote || stopped) return
    refreshing = true
    try {
      if (pollOnly && (await request('head')).revision === revision) return
      const head = await request('files')
      if (stopped || locked || head.revision === revision) return
      if (!Object.keys(changes()).length && !$('dialog').open) {
        notice = uiText('Ветка обновлена. Открыта актуальная версия.')
        loadHead(head)
      } else {
        remote = head
        checkSoon()
      }
    } catch (e) {
      notice = `${uiText('Не удалось обновить ветку.')} ` + e.message
      status()
    } finally {
      refreshing = false
    }
  }
  function retry() {
    save()
    checkSoon(0)
  }
  function jumpTo(button) {
    const p = button.dataset.path
    if (!canOpen(p)) return
    mode = 'dsl'
    const start = files[p]
      .split('\n')
      .slice(0, Number(button.dataset.line) - 1)
      .reduce((n, s) => n + s.length + 1, 0)
    openFile(p, { position: start })
    const area = $('.ed-source textarea'),
      pos = area.selectionStart
    area.setSelectionRange(
      pos,
      area.value.indexOf('\n', pos) < 0 ? area.value.length : area.value.indexOf('\n', pos),
    )
  }
  function input(e) {
    const el = e.target
    if (el.matches('[data-part]') && !locked) {
      const group = el.closest('[data-marker]')
      const text = asMarker(
        Object.fromEntries([...group.querySelectorAll('input')].map((n) => [n.name, n.value])),
      )
      group.querySelector('code').textContent = text
      if (el.closest('dialog')) return
      fields[Number(group.dataset.marker)].value = text
      files[path] = patchFields(original, fields)
      changed(el)
      return
    }
    if (el.closest('dialog') || locked) return
    if (el.matches('[data-field]')) {
      const field = fields[Number(el.dataset.field)]
      field.value = el.value
      if (field.token && field.token === active?.title) {
        $('[data-picker]').selectedOptions[0].textContent =
          kinds[active.type] + ' · ' + el.value + ' (' + active.id + ')'
      }
      files[path] = patchFields(original, fields)
      if (active?.type === 'test' && field.token === active.tokens[3]) {
        const panel = $('.ed-body [data-expectations]')
        if (panel) panel.innerHTML = Object.entries(data.scenarios?.[field.value]?.expects || {})
          .map(([key, text]) => `<dt>${esc(key)}</dt><dd>${esc(text)}</dd>`).join('')
      }
      if (el.closest('[data-edge]') && el.tagName === 'SELECT') {
        const row = el.closest('[data-edge]')
        row.querySelector('summary span span').textContent = [...row.querySelectorAll('select')]
          .slice(0, 2)
          .map((s) => s.selectedOptions[0].textContent.split(' · ')[0])
          .join(' → ')
      }
    } else if (el.matches('.ed-source textarea')) {
      files[path] = el.value.replaceAll('\n', newline(original))
      chooseItem(files[path], null, el.selectionStart)
    } else return
    changed(el)
  }

  function canvasTarget(value) {
    if (!value) return
    const key = value.ref ? 'module ' + value.ref.split('.')[0] : value.kind + ' ' + value.id
    const target = findDeclaration(files, key)
    if (target && canOpen(target.file)) return { ...target, edge: value.ref?.split('.')[1] }
  }
  function closeCanvas(target, next) {
    canvas.close()
    mode = next
    if (target) openFile(target.file, {
      key: target.key, edge: target.edge,
      position: mode === 'dsl' ? target.start : undefined,
    })
    else openFile(path, { key: active?.key })
  }
  function openCanvas() {
    if (!valid || remote || canvas.active) return
    const visible = ['component', 'connection', 'scenario']
    const initial = visible.includes(active?.type) ? { kind: active.type, id: active.id } : null
    showPanel('write')
    canvas.open(initial)
    for (const button of root.querySelectorAll('.ed-switch button'))
      button.setAttribute('aria-pressed', button.dataset.ed === 'canvas')
  }
  function canvasDialog({ title, body, submit, onSubmit }) {
    modal(esc(title), body, esc(submit), async (_, form) => {
      await onSubmit(form)
      if (!stopped) $('dialog').close()
    })
    return $('dialog form')
  }
  async function applyCanvas(operations) {
    if (locked || !valid || remote) throw Error(uiText('Сначала проверьте текущую версию.'))
    const next = applyCanvasCommands(files, layers, path, data, operations)
    const modified = Object.keys(next).filter((file) => next[file] !== files[file])
    if (!modified.length) return
    const diff = Object.fromEntries(Object.entries(next).filter(([p, v]) => v !== base[p]))
    if (source.multiple && new Set(Object.keys(diff).map((file) => source.layers[layers[file]].repository)).size > 1)
      throw Error(uiText('Один коммит может менять файлы только одного репозитория.'))
    locked = true
    status()
    const epoch = ++version
    clearTimeout(timer)
    try {
      const result = await request('validate', { revision, changes: diff })
      if (stopped || epoch !== version) return
      files = next
      path = modified[0]
      chooseItem(files[path], active?.key)
      changed(null, result)
    } catch (failure) {
      if (failure.status !== 409 || stopped) throw failure
      // The working branch moved after the user started editing. Preserve
      // the proposed text against its old base before fetching the new head.
      files = next
      changed()
      locked = false
      await refresh()
      if (!remote) throw failure
    } finally {
      locked = false
      status()
    }
  }
  function restore(action) {
    if (locked || remote) return
    const previous = history.go(action)
    if (!previous) return
    const changedFile = Object.keys(files).find((file) => files[file] !== previous[file])
    files = previous
    if (changedFile && !canvas.active && !canOpen(path)) path = changedFile
    changed()
    if (!canvas.active) openFile(path, { key: active?.key })
    else chooseItem(files[path], active?.key)
  }
  async function click(e) {
    const b = e.target.closest('button')
    if (!b || locked || b.disabled) return
    const action = b.dataset.ed
    if (b.hasAttribute('data-ed-meta-add') || b.hasAttribute('data-ed-meta-remove')) {
      try { editProperty(b.dataset.edMetaRemove) }
      catch { notice = uiText('Сначала исправьте ошибки в файле.'); status() }
      return
    }
    if (action === 'undo' || action === 'redo') return restore(action)
    if (action === 'canvas') return openCanvas()
    if (b.dataset.file) {
      if (canOpen(b.dataset.file)) openFile(b.dataset.file)
      return
    }
    if (['files', 'write', 'review'].includes(action)) {
      showPanel(action)
      return
    }
    if (action === 'dsl' || action === 'form') {
      if (canvas.active) return closeCanvas(canvasTarget(canvas.selection), action)
      if (mode === action) return
      mode = action
      const area = $('.ed-source textarea')
      const position = mode === 'dsl' ? active?.start :
        (area && area.value.slice(0, area.selectionStart).replaceAll('\n', newline(files[path])).length)
      openFile(path, { key: active?.key, position })
      return
    }
    if (['transition', 'state', 'expect'].includes(action)) {
      add(action)
      return
    }
    if (action === 'back') {
      await save()
      if (!stopped && !dirty && !saving) close()
    }
    if (action === 'hide') {
      notice = ''
      status()
    }
    if (action === 'dismiss') $('dialog').close()
    if (action === 'retry') retry()
    if (action === 'jump') jumpTo(b)
    if (action === 'validate') checkSoon(0)
    if (action === 'add') add()
    if (action === 'commit') reviewCommit()
    if (action === 'merge') merge()
  }
  function unload(e) {
    if (dirty || saving || locked) {
      e.preventDefault()
      e.returnValue = true
    }
  }
  async function init() {
    const head = await request('files')
    if (stopped) return
    const paths = Object.keys(head.files)
    if (!paths.length) throw Error(uiText('Нет доступных для редактирования файлов.'))
    let pending
    try {
      pending = JSON.parse(cache('getItem'))
    } catch {}
    const draft = pending || head.draft
    if (draft && Object.keys(draft.changes).some((p) => !Object.hasOwn(head.files, p)))
      throw Error(uiText('Доступ к файлам изменился. Черновик сохранён.'))
    revision = draft?.revision || head.revision
    base = { ...head.files, ...draft?.base }
    files = { ...base, ...draft?.changes }
    layers = head.layers
    history = editHistory(files)
    if (revision !== head.revision) remote = head
    path = Object.keys(draft?.changes || {})[0] || paths.find((p) => p.endsWith('domain.atlas')) || paths[0]
    root.innerHTML = `<div class="ed-head">
      ${btn('back', uiText('К карте'), 'arrow-left', 'ed-back')}
      <h1>${uiText('Редактор')}</h1>
      <div class="ed-branch"><button type="button" class="branch-copy" data-action="copybranch" title="${uiText('Скопировать имя ветки')}" aria-label="${uiText('Скопировать имя ветки')}">${icon('copy', 15)}<span>${esc(source.branch)}</span><b>${uiText('Скопировать имя ветки')}</b></button><code class="ed-sha"></code></div>
      <div class="ed-history">${['undo', 'redo'].map((action, i) => {
        const title = i ? uiText('Повторить действие') : uiText('Отменить действие')
        return `<button type="button" data-ed="${action}" aria-label="${title}" title="${title}">${icon('undo-2', 16)}</button>`
      }).join('')}</div>
      <div class="ed-status" role="status"></div>
      ${btn('commit', uiText('Создать коммит'), 'git-pull-request', 'primary ed-commit')}</div>
      <div class="ed-banner" hidden role="alert"></div>
      <div class="ed-tabs">${btn('files', uiText('Файлы'))}${btn('write', uiText('Редактор'))}${btn('review', uiText('Проверка'))}</div>
      <div class="ed-grid"><section class="ed-files"></section>
      <section class="ed-work">
        <div class="ed-bar"><strong class="ed-path"></strong><div class="ec-toolbar" hidden></div>
          <div class="ed-switch">${btn('canvas', uiText('Холст'), 'network')}${btn('form', uiText('Форма'), 'rows-3')}${btn('dsl', 'DSL', 'code-xml')}</div>
          ${btn('add', uiText('Добавить'), 'plus')}</div>
        <div class="ed-body"></div><section class="ed-canvas" hidden></section></section>
      <section class="ed-side"><div class="ed-diagnostics"></div><h2>${icon('eye', 17)}${uiText('Предпросмотр')}</h2><div class="ed-preview"></div></section></div><dialog></dialog>`
    canvas = mountEditorCanvas(root, {
      source, currentRevision: () => revision, read: () => data, dialog: canvasDialog, apply: applyCanvas,
      writable: (layer) => Object.values(layers).includes(layer) && source.layers?.[layer]?.source !== 'api',
      form(kind, id, edge) {
        const target = canvasTarget({ kind, id })
        if (target) closeCanvas({ ...target, edge }, 'form')
      },
      notice(message) {
        notice = message
        status()
      },
    })
    root.addEventListener('input', input)
    root.addEventListener('change', (e) => {
      if (e.target.matches('[data-picker]')) openFile(path, { key: e.target.value })
    })
    root.addEventListener('click', click)
    root.addEventListener('keydown', (e) => {
      if (e.key === '/' || e.key === 'Escape') e.stopPropagation()
      if ((e.ctrlKey || e.metaKey) && ['z', 'y'].includes(e.key.toLowerCase()) &&
        !e.target.closest('input, textarea, [contenteditable=true], dialog')) {
        e.preventDefault()
        restore(e.shiftKey || e.key.toLowerCase() === 'y' ? 'redo' : 'undo')
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
        e.preventDefault()
        retry()
      }
    })
    $('dialog').oncancel = (e) => {
      if (locked) e.preventDefault()
    }
    window.addEventListener('beforeunload', unload)
    openFile(path)
    checkSoon(0)
    if (pending) {
      dirty = true
      save()
    }
    poll = setInterval(() => {
      if (!document.hidden) refresh(true)
    }, 10000)
  }
  init().catch((e) => {
    if (stopped) return
    root.innerHTML =
      '<div class="loading">' + esc(e.message) + ' ' + btn('back', uiText('К карте'), 'arrow-left') + '</div>'
    $('button').onclick = close
  })
  return () => {
    stopped = true
    canvas?.close()
    clearTimeout(timer)
    clearInterval(poll)
    window.removeEventListener('beforeunload', unload)
    $('dialog')?.close()
    save()
  }
}
