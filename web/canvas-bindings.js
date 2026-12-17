import { levelLabels, levelSelect } from './test-levels.js'
import { uiText } from './i18n.js'
import { esc, icon } from './model.js'

const input = (name, label, value, extra = '') =>
  `<label>${esc(label)}<input name="${esc(name)}" value="${esc(value ?? '')}" ${extra}></label>`
const option = (id, text, selected) =>
  `<option value="${esc(id)}" ${id === selected ? 'selected' : ''}>${esc(text)}</option>`
const status = { planned: uiText('В плане'), doing: uiText('В работе'), done: uiText('Готово') }

function implementationDialog(ctx, ref, binding) {
  const [module, id] = ref.split('.')
  const edge = ctx.data.modules[module].transitions[id]
  const calls = [...new Set(edge.path || [])]
  const nodes = new Set(calls.flatMap((key) => {
    const link = ctx.data.connections[key]
    return [link.from, link.to]
  }))
  const components = Object.values(ctx.data.components).filter((node) => !nodes.size || nodes.has(node.id))
  const body = `<div class="ec-fields"><code>${esc(ref)}</code>
    <div class="ed-pair">
      <label>${uiText('Статус')}<select name="status">
        ${Object.entries(status).map(([key, label]) => option(key, label, binding?.status)).join('')}</select></label>
      <label>${uiText('Компонент')}<select name="at"><option value="">${uiText('Не указан')}</option>
        ${components.map((node) => option(node.id, node.title + ' · ' + node.id, binding?.at)).join('')}</select></label>
    </div>
    ${input('handler', uiText('Обработчик'), binding?.handler, 'placeholder="Cart.add"')}
    ${input('source', uiText('Файл исходного кода'), binding?.source, 'placeholder="src/cart.py"')}
    ${calls.map((key) => input('call:' + key,
      uiText('Вызов ·') + ' ' + ctx.data.connections[key].title + ' · ' + key, binding?.calls?.[key])).join('')}
  </div>`
  ctx.dialog({
    title: uiText('Реализация'), body, submit: uiText('Применить'),
    onSubmit(form) {
      const fields = new FormData(form)
      const read = (name) => fields.get(name).trim()
      return ctx.apply([{
        op: 'implement', ref, status: read('status'), handler: read('handler'),
        at: read('at'), source: read('source'),
        calls: Object.fromEntries(calls.map((key) => [key, read('call:' + key)])),
      }])
    },
  })
}

function testDialog(ctx, scenario, test) {
  const marker = test?.marker
  const legacy = test && !marker
  const lines = 'inputmode="numeric" required pattern="[1-9][0-9]{0,8}"'
  const body = `<div class="ec-fields">
    ${input('id', uiText('ID теста'), test?.id, test ? 'readonly' : 'required pattern="[A-Za-z_][A-Za-z_0-9]*"')}
    ${levelSelect(test?.level)}
    ${legacy ? input('target', uiText('Маркер теста'), test.target, 'required') : `
    ${input('path', uiText('Файл от корня репозитория'), marker?.path, 'required placeholder="tests/test_cart.py"')}
    ${input('symbol', uiText('Функция или класс'), marker?.symbol, 'required placeholder="test_add"')}
    <div class="ed-pair">${input('start', uiText('Начальная строка'), marker?.start, lines)}
      ${input('end', uiText('Конечная строка'), marker?.end, lines)}</div>
    <div><code class="ec-marker"></code>
      <small class="ec-muted">${uiText('Здесь проверяется только формат маркера. Сверьте строки с исходным кодом.')}</small></div>
    `}
    <fieldset class="ec-checks"><legend>${uiText('Что проверяет тест')}</legend>
      ${Object.entries(scenario.expects).map(([id, label]) => `<label class="ec-row">
        <input type="checkbox" name="covers" value="${esc(id)}" ${test?.covers.includes(id) ? 'checked' : ''}>
        ${esc(label)}</label>`).join('')}
    </fieldset>
  </div>`
  const target = (fields) => legacy ? fields.get('target').trim() :
    fields.get('path').trim() + '::' + fields.get('symbol').trim() + ' - ' + fields.get('start') + ':' + fields.get('end')
  const form = ctx.dialog({
    title: uiText('Автотест'), body, submit: uiText('Применить'),
    onSubmit(form) {
      const fields = new FormData(form)
      return ctx.apply([{
        op: 'test', scenario: scenario.id, edit: !!test, id: fields.get('id').trim(),
        level: fields.get('level'), target: target(fields), covers: fields.getAll('covers'),
      }])
    },
  })
  const selected = document.createElement('output')
  selected.className = 'ec-count'
  form.querySelector('footer').prepend(selected)
  const preview = () => {
    const fields = new FormData(form)
    if (!legacy) form.querySelector('.ec-marker').textContent = target(fields)
    selected.textContent = uiText('Отмечено') + ' ' + fields.getAll('covers').length +
      ' ' + uiText('из') + ' ' + Object.keys(scenario.expects).length
  }
  form.addEventListener('input', preview)
  preview()
}

export function renderBindings(ctx, container, { scenario, ref }) {
  const s = ctx.data.scenarios[scenario]
  const binding = ctx.data.implements?.[ref]
  const tests = Object.values(ctx.data.tests || {}).filter((t) => t.scenario === scenario)
  const code = ctx.visible('code') && ref ? `<section class="ec-bind ec-code">
    <h3 class="ec-heading">${icon('code-xml', 16)}${uiText('Реализация')}</h3>
    ${binding ? `<b>${esc(status[binding.status])}</b>
        ${binding.handler ? `<code>${esc(binding.handler)}</code>` : ''}
        ${binding.source ? `<code>${esc(binding.source)}</code>` : ''}`
      : `<span class="ec-muted">${uiText('Нет привязки')}</span>`}
    ${ctx.writable('code') ? `<button type="button" class="ec-link" data-ec-bind-code>
      ${binding ? uiText('Изменить реализацию') : uiText('Связать с кодом')}</button>` : ''}
  </section>` : ''
  let checks = ''
  if (s && ctx.visible('tests')) {
    const covered = new Set(tests.flatMap((t) => t.covers))
    const outcomes = Object.entries(s.expects).map(([key, title]) =>
      covered.has(key)
        ? `<div class="ec-covered">${icon('link-2', 13)}${esc(title)}</div>`
        : `<div class="ec-warn" data-ec-gap="${esc(key)}">${uiText('Без теста')} · ${esc(title)}</div>`).join('')
    checks = `<section class="ec-bind ec-check">
      <h3 class="ec-heading">${icon('flask-conical', 16)}${uiText('Проверки сценария')}</h3>
      <span>${uiText('С тестами по модели')} · ${covered.size} ${uiText('из')} ${Object.keys(s.expects).length}</span>
      ${ctx.writable('tests') ? `<button type="button" class="ec-link" data-ec-bind-test>
        ${icon('plus', 14)}${uiText('Добавить тест')}</button>` : ''}
      <small class="ec-muted">${ctx.source.report?.revision === ctx.revision && ctx.revision
        ? uiText('Отчёт относится к сохранённой версии. В черновике тесты не запускались.')
        : uiText('Нет отчёта о запуске для текущей версии.')}</small>
      ${tests.map((t) => `<div><b>${esc(t.id)}</b> · ${levelLabels[t.level || '']}<code>${esc(t.target)}</code>
        ${ctx.writable('tests') ? `<button type="button" class="ec-link" data-ec-edit-test="${esc(t.id)}">${uiText('Изменить привязку')}</button>` : ''}</div>`).join('')}
      ${outcomes}
    </section>`
  }
  if (s && !ctx.visible('tests')) {
    checks = `<section class="ec-bind"><h3 class="ec-heading">${uiText('Ожидаемые результаты')}</h3>
      ${Object.values(s.expects).map((text) => `<p>${esc(text)}</p>`).join('')}</section>`
  }
  container.innerHTML = ctx.writable('tests') && !ctx.writable('code') ? checks + code : code + checks
  container.onclick = (event) => {
    const button = event.target.closest('button')
    if (!button) return
    if (button.hasAttribute('data-ec-bind-code')) implementationDialog(ctx, ref, binding)
    if (button.hasAttribute('data-ec-bind-test')) testDialog(ctx, s)
    if (button.dataset.ecEditTest) testDialog(ctx, s, ctx.data.tests[button.dataset.ecEditTest])
  }
}
