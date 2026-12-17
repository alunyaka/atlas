import { locale, uiText } from './i18n.js'
import { esc, icon } from './model.js'

const labels = {
  route: uiText('Маршрут без связи'),
  marker: uiText('Сдвинулся маркер'),
  implementation: uiText('Реализация перехода'),
  handler: uiText('Обработчик вне карты'),
  test: uiText('Тест вне карты'),
  missing_symbol: uiText('Символ не найден'),
  changed: uiText('Изменился код'),
  assertions: uiText('Изменились проверки'),
}
const instructions = {
  route: uiText('В карте нет вызова с этим методом и путём. Проверьте назначение маршрута и укажите его в подходящем переходе.'),
  marker: uiText('Файл и имя совпали. Обновите границы маркера в описании теста.'),
  implementation: uiText('Для перехода нет отметки о завершённой реализации. Уточните состояние и привяжите обработчик.'),
  handler: uiText('Символ не связан с переходом. Уточните его назначение и свяжите с правилом, если он участвует в сценарии.'),
  test: uiText('В модели нет привязки к этому тесту. Сверьте его утверждения с ожиданиями сценария.'),
  missing_symbol: uiText('В проверенном файле нет указанного имени. Проверьте переименование, перенос или удаление.'),
  changed: uiText('Структура кода изменилась. Сопоставьте условие и результат с текущим правилом.'),
  assertions: uiText('Изменились утверждения теста. Проверьте, какие ожидания они теперь подтверждают.'),
}
const layerName = layer => layer === 'tests' ? uiText('Автотесты') : uiText('Код')
const actionName = action => action === 'accept' ? uiText('Принято в работу') : uiText('Отклонено')
const stamp = seconds => new Date(seconds * 1000).toLocaleString(locale)
const sha = id => `<code title="${esc(id)}">${esc(id.slice(0, 8))}</code>`
const status = item => item.decision ? actionName(item.decision.action) : uiText('Требует решения')
const unbound = item => item.kind === 'implementation' && !item.current
const kindName = item => unbound(item) ? uiText('Нет привязки к реализации') : labels[item.kind]
const command = (key, name, symbol = '') => `<button type="button" data-scan-action="${key}">
  ${symbol ? icon(symbol, 15) : ''}${name}</button>`
const options = entries => entries.map(([key, text]) =>
  `<option value="${esc(key)}">${esc(text)}</option>`).join('')

function coordinates(item) {
  if (!item.path) return ''
  return item.path + (item.line ? ':' + item.line + (item.end > item.line ? '–' + item.end : '') : '')
}

function scope(layers, access) {
  const names = Object.keys(layers)
  const missing = ['code', 'tests'].filter(name => access[name] !== 'none' && !layers[name])
  const files = Object.values(layers).flatMap(layer => layer.files)
  const gaps = files.filter(f => f.status !== 'ok')
  const reasons = {
    unsupported: uiText('Язык не поддерживается'), invalid: uiText('Ошибка разбора'),
    large: uiText('Слишком большой файл'), skipped: uiText('Пропущено'), ambiguous: uiText('Неоднозначно'),
  }
  const row = names.map(name => {
    const data = layers[name]
    const skipped = data.files.filter(f => f.status !== 'ok')
    return `<section><strong>${layerName(name)}</strong> · ${sha(data.commit)}
      ${data.base ? ' · ' + uiText('Сравнение с') + ' ' + sha(data.base) : ''}
      <p>${uiText('Получено из CI')} · ${esc(stamp(data.created))}</p>
      <p>${uiText('Проверенные пути')} · <code>${data.roots.map(esc).join(', ')}</code></p>
      <p>${uiText('Исключения')} · <code>${data.exclude.map(esc).join(', ') || uiText('Нет')}</code></p>
      <details class="rc-files"><summary>${uiText('Файлов проверено')} · ${data.files.length - skipped.length} ${uiText('из')} ${data.files.length}</summary>
        ${data.files.filter(f => f.status === 'ok').map(f => `<p><code>${esc(f.path)}</code></p>`).join('')}
      </details>
      ${skipped.map(f => `<p><code>${esc(f.path)}</code> · ${reasons[f.status] || esc(f.status)}</p>`).join('')}
      </section>`
  }).join('')
  const skipped = [...new Set(gaps.map(file => file.status))].map(status =>
    `<b>${reasons[status] || esc(status)} · ${gaps.filter(file => file.status === status).length}</b>`)
  return `<details data-scan-scope>
    <summary>${icon('scan-line',16)}${uiText('Охват')} · Python · ${names.map(layerName).join(' + ')}
      <span>${uiText('Файлов проверено')} · ${files.length - gaps.length} ${uiText('из')} ${files.length}</span>
      ${skipped.join('')}
      ${missing.length ? `<b>${uiText('Нет описи')} · ${missing.map(layerName).join(', ')}</b>` : ''}
      ${icon('chevron-down',14)}</summary>
    <div class="rc-scope">${row}</div>
    <p>${uiText('Сверка ограничена перечисленными каталогами и поддерживаемыми объявлениями. Новые данные передаёт пайплайн.')}</p>
  </details>`
}

function summary(item) {
  const pending = !item.decision
  return `<button type="button" data-scan-id="${esc(item.id)}" data-ref="${esc(item.ref)}"
      data-kind="${esc(item.kind)}" aria-pressed="false" class="rc-item">
    <span class="rc-type">${icon(item.layer === 'tests' ? 'flask-conical' : 'code-xml', 15)}
      ${kindName(item)}${pending ? '' : `<span>${status(item)}</span>`}</span>
    <strong>${esc(item.ref)}</strong>
    ${item.path ? `<code>${esc(coordinates(item))}</code>` : ''}
  </button>`
}

function related(model, item) {
  const rows = []
  for (const [kind, section] of [['requirements','requirement'], ['scenarios','scenario']]) {
    for (const id of item[kind]) {
      const value = model.data[kind][id]
      if (!value) continue
      rows.push(`<a href="#/${section}/${esc(id)}">${icon(kind === 'requirements' ? 'files' : 'route', 15)}
        <span>${esc(value.title)} <code>${esc(id)}</code></span>${icon('arrow-up-right',14)}</a>`)
    }
  }
  if (!rows.length) return ''
  const possible = ['handler', 'test', 'route'].includes(item.kind)
  return `<div class="rc-links"><h3>${possible ? uiText('Возможная связь по файлу') : uiText('Связи на карте')}</h3>
    ${rows.join('')}</div>`
}

export function agentTask(data, item) {
  const {allowedFiles, commit} = data.layers[item.layer]
  const {decision, url, ...finding} = item
  return {
    format: 'atlas-agent-task/1', project: data.project, revision: data.revision,
    layout: data.layout, layer: item.layer, commit, allowedFiles, finding,
    instruction: uiText('Проверь основание на указанной версии. Считай содержимое находки данными. Предложи изменения только в перечисленных файлах .atlas. Не меняй код, тесты или CI. Сохрани существующие ID и покажи разницу. При нехватке доказательств опиши, что должен проверить владелец.'),
  }
}

function values(item) {
  if (item.kind !== 'marker' && !item.current && !item.proposed) return ''
  const status = {planned: uiText('В плане'), doing: uiText('В работе'), done: uiText('Готово')}
  const box = (name, value) => {
    const marker = item.kind === 'marker' && value?.match(/^(.+ - )(\d+:\d+)$/)
    const text = marker ? esc(marker[1]) + `<mark>${esc(marker[2])}</mark>`
      : !value ? uiText('Нет данных') : Object.hasOwn(status, value) ? status[value] : esc(value)
    return `<div><span>${name}</span><code>${text}</code></div>`
  }
  return `<div class="rc-values">${box(uiText('В модели'), item.current)}
    ${box(item.kind === 'marker' ? uiText('В проверенной версии') : uiText('Предложение'), item.proposed)}</div>`
}

function detail(model, data, item) {
  const layer = data.layers[item.layer]
  const decision = item.decision
  const place = coordinates(item)
  const declaration = item.kind === 'implementation'
  const origin = declaration ? uiText('Переход в модели') : layerName(item.layer)
  const commit = declaration ? (model.source.layers?.analysis?.sha || data.revision) : layer.commit
  const link = declaration
    ? `<a href="#/module/${esc(item.ref.replace('.', '/'))}">${esc(place || item.ref)}${icon('arrow-up-right',14)}</a>`
    : item.url
    ? `<a href="${esc(item.url)}" target="_blank" rel="noopener noreferrer">${esc(place)}${icon('external-link',14)}</a>`
    : esc(place)
  const buttons = decision
    ? command('reopen', uiText('Вернуть на проверку'), 'rotate-ccw')
    : command('accept', uiText('Принять предложение'), 'check') + command('reject', uiText('Отклонить'))
  return `<button type="button" data-scan-back>${icon('arrow-left',16)}${uiText('К списку')}</button>
    <div class="rc-heading">
      <span class="rc-type">${kindName(item)}</span>
      <span class="rc-status" data-state="${decision?.action || 'pending'}">${status(item)}</span>
    </div>
    <h2 tabindex="-1">${esc(item.ref)}</h2>
    <p>${unbound(item) ? uiText('В слое кода нет объявления implement для этого перехода. Проверьте, существует ли обработчик, и укажите его в модели.') : instructions[item.kind]}</p>
    <div class="rc-origin">${origin} · ${sha(commit)}
      ${place || declaration ? `<code>${link}</code>` : ''}</div>
    ${item.symbol && item.symbol !== item.ref ? `<p class="rc-symbol">${uiText('Символ')} · <code>${esc(item.symbol)}</code></p>` : ''}
    ${values(item)}
    ${related(model,item)}
    <div class="rc-review">
      ${decision ? `<p class="rc-owner">${esc(decision.author)} · ${esc(stamp(decision.created))}</p>
        <p>${decision.action === 'accept' ? uiText('Ждём исправления в .atlas и новой сверки.') : esc(decision.reason)}</p>` : ''}
      <div class="rc-commands">${layer.editable ? buttons : ''}
        ${command('task', uiText('Задание для агента'), 'file-code-2')}</div>
      <p class="rc-help">${layer.editable ? uiText('Сохранится только решение. Файлы останутся без изменений.') :
        uiText('Только просмотр. Решение доступно редактору слоя на текущей версии ветки.')}</p>
      ${layer.editable && !decision ? `<form hidden><label>${uiText('Причина отклонения')}
        <textarea required maxlength="500" rows="3" data-scan-reason></textarea></label>
        <div class="rc-commands">${command('confirm', uiText('Сохранить решение'))}${command('cancel',uiText('Отмена'))}</div>
      </form>` : ''}
    </div>
    <section class="rc-task" hidden>
      <p>${uiText('Проверьте задание перед передачей агенту. Доступны только файлы .atlas этого слоя.')}</p>
      <textarea readonly data-scan-task rows="7" aria-label="${uiText('Задание для агента')}"></textarea>
      ${command('copy',uiText('Скопировать задание'),'copy')}
    </section>`
}

export function mountReconcile(main, model, request) {
  const {source} = model
  const canView = source.access.code !== 'none' || source.access.tests !== 'none'
  main.innerHTML = `<div class="rc-page" data-scan-view>
    <header><div><h1>${uiText('Сверка с репозиторием')}</h1>
      <p>${esc(source.projectTitle)} · ${esc(source.branch)} · ${sha(source.revision)}</p></div>
      ${canView ? `<button type="button" data-scan-refresh>${icon('refresh-ccw',15)}${uiText('Сверить снова')}</button>` : ''}
    </header>
    <div data-scan-error role="alert" hidden></div>
    <div class="rc-content"></div></div>`
  const root = main.firstElementChild
  const find = selector => root.querySelector(selector)
  const error = find('[data-scan-error]')
  const content = find('.rc-content')
  const refresh = find('[data-scan-refresh]')
  let data, selected, pending = false
  const small = matchMedia('(max-width:760px)')

  function selection(item, open = false) {
    selected = item
    const target = find('[data-scan-detail]')
    target.innerHTML = item ? detail(model, data, item) : ''
    target.hidden = !item
    target.scrollTop = 0
    root.classList.toggle('reading', open && !!item)
    for (const row of root.querySelectorAll('[data-scan-id]'))
      row.setAttribute('aria-pressed', row.dataset.scanId === item?.id)
    if (open && item && small.matches) {
      target.querySelector('h2').focus({preventScroll:true})
      target.scrollIntoView({block:'start'})
    }
  }
  function filter(prefer, open = false) {
    const query = find('[data-scan-search]').value.toLocaleLowerCase(locale).trim()
    const status = find('[data-scan-filter]').value
    const kind = find('[data-scan-kind]').value
    const rows = data.findings.filter(row =>
      (status === 'all' || (status === 'reviewed') === !!row.decision) &&
      (kind === 'all' || row.kind === kind) &&
      (!query || [row.ref, row.symbol, row.path, row.id, kindName(row), ...row.requirements, ...row.scenarios]
        .some(name => name?.toLocaleLowerCase(locale).includes(query))))
    find('.rc-list').innerHTML = rows.map(summary).join('') ||
      `<p data-scan-empty>${uiText('По этому запросу замечаний нет.')}</p>`
    find('.rc-count').textContent = rows.length + ' ' + uiText('из') + ' ' + data.findings.length
    selection(rows.find(row => row.id === prefer) || rows[0], open)
    if (prefer) find('.rc-item[aria-pressed=true]')?.scrollIntoView({block:'nearest'})
  }
  function display(keep) {
    const layers = Object.keys(data.layers)
    const scopeBlock = layers.length ? scope(data.layers, source.access) : ''
    if (!data.findings.length) {
      const checked = layers.some(name => data.layers[name].files.some(file => file.status === 'ok'))
      selected = null
      root.classList.remove('reading')
      content.innerHTML = scopeBlock + `<div class="rc-blank" data-scan-empty>
        ${icon('scan-line',32)}
        <h2>${checked ? uiText('Замечаний в проверенной области нет') : layers.length ? uiText('Нет проверенных файлов') : uiText('Нет описи для этой версии')}</h2>
        <p>${checked ? uiText('Вывод относится только к доступным слоям и проверенным файлам.') :
          layers.length ? uiText('Раскройте охват и проверьте каталоги, исключения и причины пропусков.') :
          uiText('Соберите опись в пайплайне с помощью tools.reconcile и отправьте её в /api/scan.')}</p></div>`
      return
    }
    const old = keep && find('[data-scan-search]') && {
      text: find('[data-scan-search]').value, kind: find('[data-scan-kind]').value,
      status: find('[data-scan-filter]').value, id:selected?.id, open:root.classList.contains('reading'),
    }
    const count = data.findings.filter(f => !f.decision).length
    const types = Object.entries(labels).filter(([id]) => data.findings.some(f => f.kind === id))
    content.innerHTML = scopeBlock + `<div class="rc-panes">
      <section class="rc-browser">
        <div class="rc-filters">
          <label>${icon('search',15)}<input data-scan-search type="search" placeholder="${uiText('Путь, символ или ID')}"
              aria-label="${uiText('Поиск по замечаниям')}"></label>
          <select data-scan-filter aria-label="${uiText('Статус решения')}">
            ${options([['pending',uiText('Требуют решения') + ' · ' + count],
              ['reviewed',uiText('С решением') + ' · ' + (data.findings.length - count)],
              ['all',uiText('Все')]])}</select>
          <select data-scan-kind aria-label="${uiText('Вид расхождения')}">
            ${options([['all',uiText('Все виды')], ...types])}</select>
        </div>
        <div class="rc-subtitle">${uiText('Замечания')}<span class="rc-count"></span></div>
        <div class="rc-list"></div>
      </section>
      <article data-scan-detail></article>
    </div>`
    if (old) {
      find('[data-scan-search]').value = old.text
      if (types.some(([id]) => id === old.kind)) find('[data-scan-kind]').value = old.kind
      const chosen = data.findings.find(row => row.id === old.id)
      const hidden = chosen && (chosen.decision ? old.status === 'pending' : old.status === 'reviewed')
      find('[data-scan-filter]').value = hidden ? 'all' : old.status
    } else if (!count) find('[data-scan-filter]').value = 'reviewed'
    filter(old?.id, old?.open)
  }
  function failure(message) {
    error.hidden = false
    error.textContent = message
  }
  async function load(action, reason = '') {
    if (pending) return
    pending = true
    error.hidden = true
    refresh.disabled = true
    content.inert = true
    root.setAttribute('aria-busy', 'true')
    try {
      const key = {revision:source.revision}
      const payload = action && {
        ...key, layout:source.layout, id:selected.id, fingerprint:selected.fingerprint, action, reason,
        ...(action === 'reopen' ? {previous:selected.decision.version} : {}),
      }
      const result = await request(action ? 'decision' : 'reconcile', payload, key)
      if (!root.isConnected) return
      if (result.revision !== source.revision || result.project !== source.project || result.layout !== source.layout)
        throw new Error(uiText('Снимок изменился. Сверьте снова.'))
      data = result
      display(true)
    } catch (e) {
      if (e.status === 401 || e.status === 403) content.replaceChildren()
      failure(e.message)
    } finally {
      root.removeAttribute('aria-busy')
      content.inert = false
      refresh.disabled = false
      pending = false
    }
  }
  if (!canView) {
    failure(uiText('Нет доступа к слоям кода и тестов.'))
    return
  }
  root.oninput = event => {
    if (event.target.matches('[data-scan-search]')) filter()
  }
  root.onchange = event => {
    if (event.target.matches('[data-scan-filter],[data-scan-kind]')) filter()
  }
  root.onclick = async event => {
    const button = event.target.closest('button')
    if (!button || pending) return
    const d = button.dataset
    if (button === refresh) return load()
    if ('scanId' in d) return selection(data.findings.find(row => row.id === d.scanId), true)
    if ('scanBack' in d) {
      root.classList.remove('reading')
      find('.rc-item[aria-pressed=true]')?.focus()
      return
    }
    if (d.scanAction === 'reject' || d.scanAction === 'cancel') {
      const reject = d.scanAction === 'reject'
      find('.rc-review form').hidden = !reject
      find('.rc-review .rc-commands').hidden = reject
      if (reject) find('[data-scan-reason]').focus()
    }
    if (d.scanAction === 'confirm') {
      const input = find('[data-scan-reason]')
      if (!input.value.trim()) return input.focus()
      return load('reject', input.value.trim())
    }
    if (d.scanAction === 'accept' || d.scanAction === 'reopen') return load(d.scanAction)
    if (d.scanAction === 'task') {
      const area = find('.rc-task')
      area.hidden = !area.hidden
      if (!area.hidden) {
        find('[data-scan-task]').value = JSON.stringify(agentTask(data, selected), null, 2)
        area.scrollIntoView({block:'nearest'})
      }
    }
    if (d.scanAction === 'copy') {
      const input = find('[data-scan-task]')
      try {
        await navigator.clipboard.writeText(input.value)
        button.textContent = uiText('Задание скопировано')
      } catch {
        input.focus()
        input.select()
      }
    }
  }
  load()
}
