import { uiText, languageControl } from './i18n.js'
import { icon, esc } from './model.js'
import {
  layers,
  layerName,
  tile,
  publishUrl,
  sourceForm,
  sourceControls,
  sourceValues,
  publications,
} from './pipeline.js'

const $ = (s) => document.querySelector(s)
const query = new URLSearchParams(location.search)
const route = (tab, id) => '?manage=' + tab + (id ? '&id=' + encodeURIComponent(id) : '')
const input = (name, label, value = '', attrs = '') =>
  `<label>${label}<input name="${name}" value="${esc(value)}" ${attrs}></label>`
const idField = (obj) =>
  input(
    'id',
    uiText('Идентификатор'),
    obj?.id,
    `required placeholder="helpdesk" maxlength="63" pattern="[a-zA-Z0-9][a-zA-Z0-9_\\-]*" ${obj ? 'readonly' : ''}`,
  )
const feedback = () => `<div class="config-feedback" role="status"></div>`
const pageTitle = (href, back, title) =>
  `<a class="config-back" href="${href}">${icon('arrow-left', 16)}${back}</a><h1>${title}</h1>`

// Each extra source inherits a role, but has its own repository, transport and key.
function extraLayers(form, project, layout, allowed, changed) {
  const block = form.querySelector('.extra-layers')
  const toggle = block.querySelector('[data-layer-new]')
  const panel = block.querySelector('fieldset')
  const base = block.querySelector('[data-layer-base]')
  const name = block.querySelector('[data-layer-namespace]')
  const confirmAdd = block.querySelector('[data-layer-add]')
  const error = block.querySelector('[role=alert]')
  const key = () => base.value + '.' + name.value.trim()
  const preview = () => {
    error.textContent = ''
    block.querySelector('output').textContent = key()
  }
  function open(show) {
    panel.hidden = panel.disabled = !show
    toggle.setAttribute('aria-expanded', String(show))
    name.value = ''
    preview()
    if (show) name.focus()
  }
  toggle.onclick = () => open(panel.hidden)
  panel.oninput = preview
  panel.onkeydown = (event) => {
    if (event.key === 'Enter') {
      event.preventDefault()
      confirmAdd.click()
    }
    if (event.key === 'Escape') {
      open(false)
      toggle.focus()
    }
  }
  confirmAdd.onclick = () => {
    const ns = name.value.trim()
    const k = key()
    if (!/^[a-zA-Z_]\w*$/.test(ns) || ['__proto__', 'constructor', 'prototype', 'default'].includes(ns) || k.length > 63) {
      error.textContent = uiText('Проверьте имя слоя. Начните с буквы или подчёркивания. Допустимы латинские буквы, цифры и подчёркивания. Длина вместе с префиксом до 63 символов.')
      name.focus()
      return
    }
    if (form.querySelector(`[data-layer-name="${k}"]`)) {
      error.textContent = uiText('Такой слой уже есть.')
      name.focus()
      return
    }
    block.insertAdjacentHTML('beforebegin', sourceForm(k, project, layout, allowed))
    open(false)
    sourceControls(form)
    changed()
    const section = block.previousElementSibling
    section.querySelector('fieldset:not([disabled]) :is(input,select)')?.focus()
    section.scrollIntoView({ block: 'nearest' })
  }
  form.addEventListener('click', (event) => {
    const button = event.target.closest('[data-layer-remove]')
    if (!button) return
    const k = button.dataset.layerRemove
    if (layout?.[k] && !confirm(uiText('Удалить слой из настроек проекта после сохранения?') + ' ' + k)) return
    button.closest('.config-layer').remove()
    changed()
    toggle.focus()
  })
}

export async function settings(request, session, logout) {
  const data = await request('catalog')
  const { projects, repositories, hosts } = data
  const allowed = repositories.filter((r) => r.enabled)
  const id = query.get('id')
  const mode = query.get('manage') || 'projects'
  const connections = mode === 'repository' || mode === 'repositories'
  const tab = connections ? 'repositories' : 'projects'
  const label = connections ? uiText('Репозитории') : uiText('Проекты')
  const back = route(tab)
  document.title = label + ` ${uiText('· Настройки Atlas')}`
  document.body.className = 'config'
  $('#top').innerHTML =
    `<div class="brand"><a href="/"><img src="assets/atlas.svg" alt="" width="34"><b>Atlas</b></a></div>
    ${session.projects.length ? `<a class="config-back" href="/">${icon('arrow-left', 16)}${uiText('К карте')}</a>` : ''}
    <div class="header-end"><span>${esc(session.user)}</span><button id="leave">${uiText('Выйти')}</button></div>`
  $('#leave').onclick = logout
  const root = $('main')
  root.innerHTML = `<div class="config-content"><div class="config-heading">${icon('settings-2', 17)} ${uiText('Настройки Atlas')} ${languageControl()}</div><div id="config-body"></div></div>`
  const body = $('#config-body')
  if (mode === 'publish') {
    const project = projects.find((p) => p.id === id)
    if (!project || !Object.keys(project.publications).length) throw Error(uiText('У проекта нет слоёв API'))
    return publications(
      body,
      project,
      request,
      session.projects.some((p) => p.id === id),
    )
  }
  if (!['repository', 'project'].includes(mode)) {
    const list = connections ? repositories : projects
    const action = connections ? route('repository') : route('project')
    const add = connections ? uiText('Добавить репозиторий') : uiText('Создать проект')
    const rows = list
      .map((o) => {
        const api = Object.values(o.publications || {})
        const note = connections
          ? o.web || uiText('Локальный Git')
          : o.id +
            (api.length
              ? ` ${uiText('· API · Опубликовано')} ` +
                api.filter((x) => x.sha).length +
                ` ${uiText('из')} ` +
                api.length
              : '')
        const names = o.layers
          ? [...new Set(Object.values(o.layers).map((l) => l.repository))].join(' · ')
          : o.id
        return `<a class="config-item" href="${route(connections ? 'repository' : 'project', o.id)}">
       ${tile(connections ? 'git-branch' : 'boxes')}<div><b>${esc(o.title || o.id)}</b><small>${esc(note)}</small></div>
       <span>${connections ? (o.enabled ? uiText('Доступен') : uiText('Скрыт')) + ' · ' + esc(o.base) : icon('git-branch', 15) + esc(names)}</span>${icon('chevron-right', 17)}</a>`
      })
      .join('')
    body.innerHTML = `<div class="config-row"><h1>${uiText('Управление проектами')}</h1><a class="primary" href="${action}">${icon('plus', 17)}${add}</a></div>
    <div class="config-tabs">${[
      ['projects', uiText('Проекты'), projects.length],
      ['repositories', uiText('Репозитории'), repositories.length],
    ]
      .map(
        ([k, t, n]) => `<a href="${route(k)}" class="${tab === k ? 'active' : ''}">${t}<span>${n}</span></a>`,
      )
      .join('')}</div>
    <p>${connections ? uiText('Общий каталог Git. Доступные репозитории можно выбирать для слоёв любого проекта.') : uiText('В каждом слое можно получать файлы из Git или принимать их от пайплайна по API.')}</p>
    <div class="panel">${rows || `<p class="empty">${uiText('Список пока пуст')}</p>`}</div>`
    return
  }
  const obj = (connections ? repositories : projects).find((o) => o.id === id)
  if (id && !obj) throw Error(uiText('Запись не найдена'))
  const heading = pageTitle(
    back,
    label,
    connections
      ? id
        ? uiText('Настройки репозитория')
        : uiText('Новый репозиторий')
      : id
        ? uiText('Настройки проекта')
        : uiText('Новый проект'),
  )
  if (connections && !id && !hosts.length) {
    body.innerHTML =
      heading +
      `<div class="panel config-block"><h2>${uiText('Подключение на сервере')}</h2><p>${uiText('Администратор сервера может добавить репозиторий командой из каталога Atlas.')}</p>
    <pre>python -m tools.admin repository shop git@github.com:team/shop.git --base main</pre>
    <p>${uiText('Чтобы добавлять репозитории в браузере, укажите разрешённые хосты в переменной сервера')} <code>ATLAS_GIT_HOSTS</code>${uiText('. Например,')} <code>github.com,gitlab.company.org</code>.</p></div>`
    return
  }
  let layout = obj?.layers
  let warning = ''
  if (!connections && id && !layout) {
    try {
      layout = (await request('paths', undefined, { project: id })).layers
    } catch (e) {
      warning = `${uiText('Не удалось прочитать старый манифест.')} ` + e.message
    }
  }
  const header = `<div class="config-pair">${
    connections
      ? idField(obj) +
        input('base', uiText('Основная ветка'), obj?.base || 'main', id ? 'readonly' : 'required')
      : input(
          'title',
          uiText('Название проекта'),
          obj?.title,
          `required maxlength="150" placeholder="${uiText('Внутренняя поддержка')}"`,
        ) + idField(obj)
  }</div>`
  const repoFields = connections
    ? `${input('remote', uiText('Git-адрес'), obj?.remote, `${id ? 'readonly' : 'required'} placeholder="git@github.com:team/shop.git"`)}
    ${!id ? `<small>${uiText('Разрешённые хосты ·')} ${esc(hosts.join(', '))}</small>` : ''}
    <div class="config-pair">${input('web', uiText('Сайт репозитория'), obj?.web, `type="url" placeholder="https://github.com/team/shop" ${id ? '' : 'required'}`)}
    <label>${uiText('Формат ссылок')}<select name="provider"><option value="github">GitHub</option><option value="gitlab" ${obj?.provider === 'gitlab' ? 'selected' : ''}>GitLab</option></select></label></div>
    ${id ? `<label class="config-check"><input type="checkbox" name="enabled" ${obj.enabled ? 'checked' : ''}>${uiText('Предлагать при выборе слоёв')}</label>` : ''}`
    : ''
  const fields = !connections
    ? `<div class="config-section"><h2>${uiText('Файлы Atlas')}</h2><p>${uiText('Укажите пути от корня репозитория, по одному файлу на строку.')}</p></div>
      ${Object.keys({ ...layers, ...layout })
        .map((k) => sourceForm(k, obj, layout, allowed))
        .join('')}
      <div class="extra-layers">
        <button type="button" data-layer-new aria-expanded="false">${icon('plus', 16)}${uiText('Добавить слой')}</button>
        <fieldset hidden disabled>
          <p>${uiText('Добавьте свойства к существующим объектам. В этом слое разрешены только расширения extend.')}</p>
          <div class="extra-fields">
            <label>${uiText('Доступ как у слоя')}<select data-layer-base>
              ${Object.keys(layers).map(k => `<option value="${k}">${layerName(k)}</option>`).join('')}
            </select></label>
            <label>${uiText('Идентификатор')}<input data-layer-namespace placeholder="security" maxlength="63" autocomplete="off"></label>
            <button type="button" data-layer-add>${uiText('Добавить')}</button>
          </div>
          <output></output><small role="alert"></small>
        </fieldset>
      </div>
      <small id="source-note" hidden>${uiText('После сохранения вы сможете выпустить ключ для каждого слоя API и скачать скрипт для пайплайна.')}</small>
      ${id ? `<small>${uiText('Завершите черновики до смены источников или путей. Права участников сохранятся. Для изменённых слоёв API потребуется новый ключ и повторная публикация. При использовании отчётов CI перевыпустите ключ отчётов.')}</small>` : ''}`
    : ''
  const hasApi = Object.keys(obj?.publications || {}).length
  body.innerHTML =
    heading +
    (hasApi
      ? `<a class="config-back publish-link" href="${publishUrl(id)}">${icon('workflow', 16)}${uiText('Публикации и ключи')} ${icon('arrow-right', 15)}</a>`
      : '') +
    `${warning ? `<p class="critical">${esc(warning)}</p>` : ''}
    <form><section class="panel config-block">${header}${repoFields}${fields}</section>
    ${feedback()}<footer><a class="config-cancel" href="${back}">${uiText('Отмена')}</a>
      ${connections ? '' : `<button type="submit" class="config-check-paths" value="check">${uiText('Проверить пути')}</button>`}
      <button type="submit" class="primary" value="save">${id ? uiText('Сохранить') : connections ? uiText('Подключить') : uiText('Создать проект')}</button>
    </footer></form>`
  const form = $('form')
  const message = $('.config-feedback')
  sourceControls(form)
  const updateNote = () => {
    if (!connections) $('#source-note').hidden = !form.querySelector('input[value="api"]:checked')
  }
  updateNote()
  const clear = () => {
    message.textContent = ''
    form.querySelectorAll('.config-layer').forEach((l) => l.removeAttribute('data-status'))
  }
  // Match the visible height to the paths, including wrapped lines on a phone.
  for (const field of form.querySelectorAll('textarea')) {
    const fit = () => {
      field.style.height = 'auto'
      field.style.height = Math.min(262, field.scrollHeight + 2) + 'px'
      if (field.scrollHeight <= 262) field.scrollTop = 0
    }
    fit()
    field.addEventListener('input', fit)
    window.addEventListener('resize', fit)
    document.fonts.ready.then(fit)
  }
  form.oninput = () => {
    clear()
    updateNote()
  }
  if (!connections) extraLayers(form, obj, layout, allowed, form.oninput)
  if (connections && !id)
    form.elements.remote.onchange = () => {
      const match = form.elements.remote.value.match(
        /^(?:https:\/\/|ssh:\/\/git@|git@)([\w.-]+)[:/](.+?)(?:\.git)?$/,
      )
      if (match && !form.elements.web.value) {
        form.elements.web.value = 'https://' + match[1] + '/' + match[2]
        form.elements.provider.value = match[1].toLowerCase().includes('gitlab') ? 'gitlab' : 'github'
      }
    }
  form.onsubmit = async (e) => {
    e.preventDefault()
    const verify = e.submitter?.value === 'check'
    const f = Object.fromEntries(new FormData(form))
    let body = { id: f.id, edit: !!id, version: obj?.version || null }
    if (connections) body = { ...body, ...f, enabled: !!f.enabled }
    else {
      body.title = f.title
      const keys = [...form.querySelectorAll('[data-layer-name]')].map((el) => el.dataset.layerName)
      body.layers = Object.fromEntries(keys.map((k) => [k, sourceValues(f, k, layout?.[k])]))
    }
    clear()
    message.className = 'config-feedback'
    message.textContent = connections
      ? uiText('Проверяем подключение…')
      : uiText('Проверяем источники и модель…')
    form.inert = true
    try {
      const data = await request(connections ? 'repository' : verify ? 'check-project' : 'save-project', body)
      if (!verify) {
        if (data.api?.length) {
          location.assign(publishUrl(f.id))
          return
        }
        location.assign(
          connections || (id && !session.projects.some((p) => p.id === id))
            ? back
            : '/?project=' + encodeURIComponent(f.id) + '#/',
        )
        return
      }
      form
        .querySelectorAll('.config-layer')
        .forEach((l) => (l.dataset.status = data.pending.includes(l.dataset.layerName) ? 'waiting' : 'ok'))
      if (data.pending.length) {
        message.classList.add('waiting')
        message.textContent =
          `${uiText('Настройки проверены. Ожидается публикация через API ·')} ` +
          data.pending.map(layerName).join(', ') +
          uiText('. После получения файлов Atlas проверит общую модель.')
        return
      }
      message.classList.add('done')
      message.textContent = `${uiText('Пути проверены · Модель «')}${data.product}${uiText('» · Файлов')} ${data.files} ${uiText('· Модулей')} ${data.modules} ${uiText('· Тестов')} ${data.tests}`
    } catch (err) {
      const k = err.message.split(' ')[0]
      message.textContent = err.message.replace(
        /^((?:analysis|code|tests)(?:\.\w+)?) — /,
        (_, key) => layerName(key) + ' · ',
      )
      message.classList.add('critical')
      const section = [...form.querySelectorAll('[data-layer-name]')].find((el) => el.dataset.layerName === k)
      if (section) section.dataset.status = 'error'
    } finally {
      form.inert = false
      message.scrollIntoView({ block: 'nearest' })
    }
  }
}
