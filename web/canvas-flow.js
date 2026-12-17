import { esc, icon, stepsLabel } from './model.js'
import { flowIndex } from './scenario-paths.js'
import { uiText } from './i18n.js'

const stepSelection = ({ scenario, step, ref }) =>
  ({ kind: 'step', id: step.id, step: step.id, scenario: scenario.id, ref })

function selectRow(index, selection) {
  const rows = index.routes.get(selection?.scenario || selection?.id)
  const occurrences = index.uses.get(selection?.ref)
  if (rows) {
    const chosen = rows.find(row => row.step.id === selection.step)
    if (chosen) return chosen
    // An alternative includes a copy of the shared prefix and ends at the new branch.
    return rows.at(-1)
  }
  return occurrences?.[0] || index.routes.values().next().value?.[0]
}

function renderCatalog(ctx, index, current, writable) {
  const { palette, ui } = ctx
  palette.innerHTML = `<div class="cfw-catalog ec-stack">
    <h3 class="ec-heading">${icon('route', 16)}${uiText('Сценарии')} <span>${index.routes.size}</span></h3>
    ${writable && current ? `<button class="ec-primary" type="button" data-cfw-new>${icon('plus', 16)}${uiText('Новый сценарий')}</button>` : ''}
    ${current ? `<input type="search" aria-label="${uiText('Поиск сценария')}" placeholder="${uiText('Название или ID')}" value="${esc(ui.flowSearch || '')}">` : ''}
    <div class="cfw-list">${Array.from(index.routes, ([id, rows]) => `
      <button type="button" data-cfw-scenario="${esc(id)}" aria-current="${id === current?.scenario.id}">
        <span>${esc(rows[0].scenario.title)}</span><small>${stepsLabel(rows.length)}</small>
      </button>`).join('')}</div>
    <p class="ec-muted" data-cfw-none hidden>${uiText('Нет подходящих сценариев')}</p></div>`
  if (!current) return
  const search = palette.querySelector('input')
  const entries = palette.querySelectorAll('[data-cfw-scenario]')
  const filter = () => {
    const query = search.value.toLowerCase().trim()
    let visible = 0
    for (const entry of entries) {
      const id = entry.dataset.cfwScenario
      entry.hidden = !(ctx.data.scenarios[id].title + ' ' + id).toLowerCase().includes(query)
      if (!entry.hidden) visible++
    }
    palette.querySelector('[data-cfw-none]').hidden = visible > 0
  }
  search.oninput = () => { ui.flowSearch = search.value; filter() }
  filter()
  for (const entry of entries) {
    entry.onclick = () => {
      const first = index.routes.get(entry.dataset.cfwScenario)[0]
      ctx.select(stepSelection(first))
      ctx.panel('field')
    }
  }
}

function gotoRow(row, label, className) {
  return `<button type="button" class="${className}" data-cfw-open="${esc(row.scenario.id)}" data-cfw-index="${row.number - 1}">${label}</button>`
}

function outcomes(row, index) {
  if (row.options.size < 2) return ''
  return `<div class="cfw-options">${index.alternatives(row.step).map(target => {
    const { mod, edge, scenario, number } = target
    const heading = `<span class="cfw-branch">${icon('split', 14)}${uiText('Другой исход')}</span>`
    const desc = `<span>${esc(edge.when || uiText('Без условия'))}</span>
      <strong>${icon('arrow-right', 13)} ${esc(mod.states[edge.target].title)}</strong>`
    return gotoRow(target, `${heading}${desc}<small>${esc(scenario.title)} · ${uiText('Шаг')} ${number} ${icon('arrow-up-right', 12)}</small>`, 'cfw-option')
  }).join('')}</div>`
}

function renderRoute(ctx, index, current) {
  const { field, data } = ctx
  const { scenario } = current
  const rows = index.routes.get(scenario.id)
  field.innerHTML = `<div class="cfw-flow">
    <header><div><h3>${esc(scenario.title)}</h3><small>${stepsLabel(rows.length)}</small></div>
      <p>${esc(scenario.given)}</p></header>
    <ol>${rows.map(row => {
      const { step, mod, edge, number } = row
      const from = mod.states[edge.source]
      const to = mod.states[edge.target]
      const trigger = data.triggers[edge.on]
      return `<li>
        <button type="button" class="cfw-node" data-cfw-step="${esc(step.id)}" aria-current="${current === row ? 'step' : 'false'}">
          <span class="cfw-order">${number}</span>
          <span class="cfw-caption">${esc(mod.title)}${row.previous ? ` · ${uiText('Повтор действия из шага')} ${row.previous}` : ''}${step.via ? ` · ${uiText('Событие из шага')} ${esc(step.via)}` : ''}</span>
          <strong>${esc(trigger.title)}</strong>
          ${edge.when ? `<span class="cfw-when">${esc(edge.when)}</span>` : ''}
          <span class="cfw-states"><span>${esc(from.title)}</span>
            ${icon(from.id === to.id ? 'rotate-ccw' : 'arrow-right', 15)}<span>${esc(to.title)}</span></span>
        </button>
        ${outcomes(row, index)}
      </li>`
    }).join('')}</ol></div>`
  const buttons = field.querySelectorAll('[data-cfw-step]')
  buttons.forEach((button, i) => { button.onclick = () => ctx.select(stepSelection(rows[i])) })
}

// Each new segment must start where the previous one ended.
function routePicker(container, data, initial = []) {
  const all = Object.values(data.connections)
  let path = [...initial]
  const choices = i => i === 0 ? all : all.filter(c => c.from === data.connections[path[i - 1]].to)
  const draw = () => {
    container.innerHTML = `<div class="cfw-path">
      ${path.map((id, i) => `<div class="ec-row">
        <select required name="path" aria-label="${uiText('Связь')} ${i + 1}">${choices(i).map(c => {
          const label = `${data.components[c.from].title} → ${data.components[c.to].title} · ${c.title} · ${c.id}`
          return `<option value="${esc(c.id)}" ${c.id === id ? 'selected' : ''}>${esc(label)}</option>`
        }).join('')}</select>
        <button type="button" class="icon-btn" aria-label="${uiText('Убрать связь')} ${i + 1}">${icon('x', 15)}</button>
      </div>`).join('')}
      ${choices(path.length).length
        ? `<button type="button" class="ec-link" data-cfw-add-path>${icon('plus', 15)}${uiText('Добавить связь')}</button>`
        : `<span class="ec-muted">${path.length ? uiText('Нет исходящих связей') : uiText('Сначала соедините компоненты на схеме')}</span>`}
      </div>`
    function update(i, selected) {
      path.splice(i, 1, ...(selected ? [selected] : []))
      for (let j = i; j < path.length; j++) {
        if (!choices(j).some(c => c.id === path[j])) {
          path.length = j
          break
        }
      }
      draw()
      container.querySelectorAll('select')[i]?.focus()
    }
    container.querySelectorAll('select').forEach((select, i) => {
      select.onchange = () => update(i, select.value)
      select.nextElementSibling.onclick = () => update(i, null)
    })
    const add = container.querySelector('[data-cfw-add-path]')
    if (add) add.onclick = () => update(path.length, choices(path.length)[0].id)
  }
  draw()
  return { read: () => path, reset(next) { path = [...next]; draw() } }
}

const identifier = (label, name = 'id') =>
  `<label>${label}<input name="${name}" required pattern="[A-Za-z_][A-Za-z_0-9]*" placeholder="${name === 'module' ? 'Cart' : 'add_item'}"
     title="${uiText('Латинские буквы, цифры и подчёркивания. Первая буква или подчёркивание.')}"></label>`
const input = (name, label, placeholder = '', optional = false) =>
  `<label>${label}<input name="${name}" ${optional ? '' : 'required'} placeholder="${esc(placeholder)}"></label>`
const pathBlock = `<section class="cfw-path-box"><strong>${uiText('Путь по схеме')}</strong><div data-cfw-path></div></section>`

function stepDialog(ctx, op, row) {
  const fresh = op === 'workflow'
  const branch = op === 'alternative'
  const again = op === 'next'
  const event = row && ctx.data.triggers[row.edge.on].kind === 'event'
  const repeat = again && !event
  const title = fresh ? uiText('Новый сценарий') : branch ? uiText('Добавить исход') : uiText('Следующая попытка')
  const intro = fresh ? '' : `<div class="cfw-context">
    <strong>${esc(row.mod.states[branch ? row.edge.source : row.edge.target].title)}</strong>
    ${branch || repeat ? ` · ${esc(ctx.data.triggers[row.edge.on].title)}` : ''}
    <p>${branch ? uiText('Новый сценарий повторит шаги до развилки. Условие и результат будут своими.')
      : uiText('Ещё один шаг в конце этого сценария.')}</p></div>`
  const body = `<div class="cfw-dialog">
    ${intro}
    ${again ? identifier(uiText('ID шага')) : `<div class="ed-pair">${identifier(uiText('ID сценария'))}${input('title', uiText('Название сценария'))}</div>`}
    ${fresh ? `${input('given', uiText('Предусловие'))}
      <div class="ed-pair">${identifier(uiText('ID модуля'), 'module')}${input('moduleTitle', uiText('Название модуля'))}</div>
      ${input('initial', uiText('Начальное состояние'))}` : ''}
    ${branch ? '' : input('action', uiText('Действие'), repeat ? uiText('Оставьте пустым, чтобы повторить действие') : '', repeat)}
    ${input('when', uiText('Условие'), branch ? '' : uiText('Без условия'), !branch)}
    <label class="cfw-toggle"><input type="checkbox" name="retryable">${uiText('Остаться в том же состоянии')}</label>
    ${input('outcome', uiText('Новое состояние'))}
    ${input('expect', uiText('Ожидаемый результат'))}
    ${branch ? '' : pathBlock}</div>`
  let picker
  const form = ctx.dialog({
    title, body, submit: fresh || branch ? uiText('Создать сценарий') : uiText('Добавить шаг'),
    onSubmit(form) {
      const values = Object.fromEntries(new FormData(form))
      const { id, module } = values
      const change = { op, ...values, retryable: !!values.retryable }
      if (!fresh) Object.assign(change, { scenario: row.scenario.id, step: row.step.id })
      if (picker) change.path = picker.read()
      const selection = branch ? { kind: 'scenario', id, scenario: id }
        : fresh ? { kind: 'step', id: 'first', scenario: id, step: 'first', ref: module + '.start' }
        : { kind: 'step', id, scenario: row.scenario.id, step: id, ref: row.mod.id + '.' + id }
      return ctx.apply([change], selection)
    },
  })
  const toggle = form.elements.namedItem('retryable')
  const outcome = form.elements.namedItem('outcome')
  toggle.onchange = () => {
    outcome.disabled = toggle.checked
    outcome.closest('label').hidden = toggle.checked
  }
  if (branch) return
  const original = repeat ? row.edge.path || [] : []
  picker = routePicker(form.querySelector('[data-cfw-path]'), ctx.data, original)
  if (repeat) {
    const action = form.elements.namedItem('action')
    let repeating = true
    action.oninput = () => {
      const same = !action.value.trim()
      if (repeating === same) return
      if (repeating && picker.read().join() === original.join()) picker.reset([])
      else if (same && !picker.read().length) picker.reset(original)
      repeating = same
    }
  }
}

function appendStep(ctx, row, available) {
  const { mod, scenario, step } = row
  ctx.dialog({
    title: uiText('Выбрать переход'),
    body: identifier(uiText('ID шага')) + `<label>${uiText('Переход')}<select name="ref" required>
      ${available.map(edge => {
        const label = [ctx.data.triggers[edge.on].title, edge.when, mod.states[edge.target].title, edge.id]
        return `<option value="${esc(mod.id + '.' + edge.id)}">${esc(label.filter(Boolean).join(' · '))}</option>`
      }).join('')}</select></label>` + input('expect', uiText('Ожидаемый результат')),
    submit: uiText('Добавить шаг'),
    onSubmit(form) {
      const { id, ref, expect } = Object.fromEntries(new FormData(form))
      return ctx.apply([{ op: 'append', scenario: scenario.id, step: step.id, id, ref, expect }],
        { kind: 'step', id, scenario: scenario.id, step: id, ref })
    },
  })
}

function addExpectation(ctx, row) {
  ctx.dialog({
    title: uiText('Добавить ожидание'),
    body: identifier(uiText('ID ожидания')) + input('title', uiText('Ожидаемый результат')),
    submit: uiText('Добавить'),
    onSubmit(form) {
      const { id, title } = Object.fromEntries(new FormData(form))
      return ctx.apply([{ op: 'expect', scenario: row.scenario.id, id, title }], stepSelection(row))
    },
  })
}

function conditionEditor(ctx, row, writable) {
  const { edge, ref } = row
  const path = edge.path || []
  const summary = `<div class="cfw-connections">${path.map(id =>
    `<span>${icon('link-2', 14)}${esc(ctx.data.connections[id].title)}</span>`).join('')}</div>`
  if (!writable) return `<p class="cfw-read">${esc(edge.when || uiText('Без условия'))}</p>${summary}`
  return `<div class="ec-fields">
      <label>${uiText('Условие')}<textarea name="when" rows="2" placeholder="${uiText('Без условия')}">
${esc(edge.when || '')}</textarea></label>
      <details class="cfw-edit-path">
        <summary>${icon('chevron-right', 14)}${uiText('Путь по схеме')} · ${path.length}</summary>
        <div data-cfw-path></div>
      </details>
      <button type="button" class="ec-primary" data-cfw-apply="${esc(ref)}">${icon('check', 15)}${uiText('Применить')}</button>
    </div>`
}

function bindCondition(ctx, row) {
  const { inspector } = ctx
  const path = row.edge.path || []
  const picker = routePicker(inspector.querySelector('[data-cfw-path]'), ctx.data, path)
  const apply = inspector.querySelector('[data-cfw-apply]')
  apply.onclick = async () => {
    const when = inspector.querySelector('[name=when]').value
    const change = { op: 'condition', ref: row.ref, when }
    if (picker.read().join() !== path.join()) change.path = picker.read()
    apply.disabled = true
    try {
      await ctx.apply([change], stepSelection(row))
    } catch (error) {
      ctx.notice(error.message)
    } finally {
      apply.disabled = false
    }
  }
}

function renderInspector(ctx, index, row, writable) {
  const { inspector, data } = ctx
  const { scenario, mod, edge, ref, number } = row
  const related = index.uses.get(ref)
  const last = number === scenario.steps.length
  const next = last && mod.states[edge.target].kind !== 'final'
  const available = next ? Object.values(mod.transitions).filter(entry =>
    entry.source === edge.target && data.triggers[entry.on].kind === 'input') : []
  const actions = `<div class="cfw-actions ec-stack">
    <button type="button" data-cfw-alternative class="ec-btn">${icon('split', 15)}${uiText('Добавить исход')}</button>
    ${next ? `<button type="button" data-cfw-next class="ec-btn">${icon('plus', 15)}${uiText('Следующая попытка')}</button>` : ''}
    ${available.length ? `<button type="button" data-cfw-append class="ec-link">${icon('route', 15)}${uiText('Выбрать переход')}</button>` : ''}
    ${!last ? gotoRow(index.routes.get(scenario.id).at(-1), uiText('Перейти к последнему шагу'), 'ec-link') : ''}
  </div>`
  inspector.innerHTML = `<div class="cfw-inspector ec-stack">
    <div>
      <small>${uiText('Шаг')} ${number} / ${scenario.steps.length}</small>
      <h3 class="ec-heading">${esc(data.triggers[edge.on].title)}</h3>
      <code>${esc(ref)}</code>
    </div>
    <div class="cfw-related">
      <span>${writable ? uiText('Изменение затронет') : uiText('Связанные шаги')}</span>
      ${related.map(use => {
        const label = `${esc(use.scenario.title)} · ${uiText('Шаг')} ${use.number}`
        return use === row ? `<span>${label}</span>` : gotoRow(use, label, 'ec-link')
      }).join('')}
    </div>
    ${conditionEditor(ctx, row, writable)}
    ${writable ? actions : ''}
    <div class="cfw-bindings" data-cfw-bindings></div>
    ${writable ? `<button type="button" class="ec-link" data-cfw-expect>${icon('plus', 15)}${uiText('Добавить ожидание')}</button>
      <div class="cfw-more ec-stack">
        <button type="button" class="ec-link" data-cfw-transition-form>${icon('settings-2', 15)}${uiText('Свойства перехода')}</button>
        <button type="button" class="ec-link" data-cfw-scenario-form>${icon('settings-2', 15)}${uiText('Свойства сценария')}</button>
      </div>` : ''}
    </div>`
  const bindings = inspector.querySelector('[data-cfw-bindings]')
  ctx.bindings(bindings, { scenario: scenario.id, ref })
  if (!writable) inspector.querySelector('.cfw-related').before(bindings)
  if (!writable) return
  bindCondition(ctx, row)
  inspector.querySelector('[data-cfw-alternative]').onclick = () => stepDialog(ctx, 'alternative', row)
  if (next) inspector.querySelector('[data-cfw-next]').onclick = () => stepDialog(ctx, 'next', row)
  if (available.length) inspector.querySelector('[data-cfw-append]').onclick = () => appendStep(ctx, row, available)
  inspector.querySelector('[data-cfw-expect]').onclick = () => addExpectation(ctx, row)
  inspector.querySelector('[data-cfw-transition-form]').onclick = () => ctx.form('module', mod.id, edge.id)
  inspector.querySelector('[data-cfw-scenario-form]').onclick = () => ctx.form('scenario', scenario.id)
}

export function renderFlowCanvas(ctx) {
  const { palette, field, inspector, ui } = ctx
  const writable = ctx.writable('analysis')
  const index = flowIndex(ctx.data)
  const choice = ['step', 'scenario', 'transition'].includes(ctx.selection?.kind) ? ctx.selection : ui.flowSelection
  const current = selectRow(index, choice)
  renderCatalog(ctx, index, current, writable)
  if (!current) {
    field.innerHTML = `<div class="cfw-empty"><div>
      ${icon('workflow', 28)}<h3>${uiText('Пока нет сценариев')}</h3>
      ${writable ? `<p>${uiText('Опишите первое действие, его условие и ожидаемый результат.')}</p>
        <button type="button" data-cfw-new class="ec-primary">${icon('plus', 16)}${uiText('Новый сценарий')}</button>` : ''}
      </div></div>`
    inspector.innerHTML = ''
  } else {
    ui.flowSelection = stepSelection(current)
    renderRoute(ctx, index, current)
    renderInspector(ctx, index, current, writable)
    for (const root of [field, inspector]) {
      for (const link of root.querySelectorAll('[data-cfw-open]')) {
        link.onclick = () => {
          const target = index.routes.get(link.dataset.cfwOpen)[Number(link.dataset.cfwIndex)]
          ctx.select(stepSelection(target))
        }
      }
    }
    requestAnimationFrame(() => {
      if (ctx.signal.aborted) return
      palette.querySelector('[aria-current=true]')?.scrollIntoView({ block: 'nearest' })
      const selected = field.querySelector('[aria-current=step]')
      if (current.number === 1) field.scrollTop = 0
      else selected?.scrollIntoView({ block: 'center' })
    })
  }
  if (writable) (current ? palette : field).querySelector('[data-cfw-new]').onclick = () => stepDialog(ctx, 'workflow')
}
