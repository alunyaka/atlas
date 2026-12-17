import { icon, esc } from './model.js'
import {
  layers,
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
    'Идентификатор',
    obj?.id,
    `required placeholder="helpdesk" maxlength="63" pattern="[a-zA-Z0-9][a-zA-Z0-9_\\-]*" ${obj ? 'readonly' : ''}`,
  )
const feedback = () => `<div class="config-feedback" role="status"></div>`
const pageTitle = (href, back, title) =>
  `<a class="config-back" href="${href}">${icon('arrow-left', 16)}${back}</a><h1>${title}</h1>`

export async function settings(request, session, logout) {
  const data = await request('catalog')
  const { projects, repositories, hosts } = data
  const allowed = repositories.filter((r) => r.enabled)
  const id = query.get('id')
  const mode = query.get('manage') || 'projects'
  const connections = mode === 'repository' || mode === 'repositories'
  const tab = connections ? 'repositories' : 'projects'
  const label = connections ? 'Репозитории' : 'Проекты'
  const back = route(tab)
  document.title = label + ' · Настройки Atlas'
  document.body.className = 'config'
  $('#top').innerHTML =
    `<div class="brand"><a href="/"><img src="assets/atlas.svg" alt="" width="34"><b>Atlas</b></a></div>
    ${session.projects.length ? `<a class="config-back" href="/">${icon('arrow-left', 16)}К карте</a>` : ''}
    <div class="header-end"><span>${esc(session.user)}</span><button id="leave">Выйти</button></div>`
  $('#leave').onclick = logout
  const root = $('main')
  root.innerHTML = `<div class="config-content"><div class="config-heading">${icon('settings-2', 17)} Настройки Atlas</div><div id="config-body"></div></div>`
  const body = $('#config-body')
  if (mode === 'publish') {
    const project = projects.find((p) => p.id === id)
    if (!project || !Object.keys(project.publications).length) throw Error('У проекта нет слоёв API')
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
    const add = connections ? 'Добавить репозиторий' : 'Создать проект'
    const rows = list
      .map((o) => {
        const api = Object.values(o.publications || {})
        const note = connections
          ? o.web || 'Локальный Git'
          : o.id +
            (api.length
              ? ' · API · Опубликовано ' + api.filter((x) => x.sha).length + ' из ' + api.length
              : '')
        const names = o.layers
          ? [...new Set(Object.values(o.layers).map((l) => l.repository))].join(' · ')
          : o.id
        return `<a class="config-item" href="${route(connections ? 'repository' : 'project', o.id)}">
       ${tile(connections ? 'git-branch' : 'boxes')}<div><b>${esc(o.title || o.id)}</b><small>${esc(note)}</small></div>
       <span>${connections ? (o.enabled ? 'Доступен' : 'Скрыт') + ' · ' + esc(o.base) : icon('git-branch', 15) + esc(names)}</span>${icon('chevron-right', 17)}</a>`
      })
      .join('')
    body.innerHTML = `<div class="config-row"><h1>Управление проектами</h1><a class="primary" href="${action}">${icon('plus', 17)}${add}</a></div>
    <div class="config-tabs">${[
      ['projects', 'Проекты', projects.length],
      ['repositories', 'Репозитории', repositories.length],
    ]
      .map(
        ([k, t, n]) => `<a href="${route(k)}" class="${tab === k ? 'active' : ''}">${t}<span>${n}</span></a>`,
      )
      .join('')}</div>
    <p>${connections ? 'Общий каталог Git. Доступные репозитории можно выбирать для слоёв любого проекта.' : 'В каждом слое можно получать файлы из Git или принимать их от пайплайна по API.'}</p>
    <div class="panel">${rows || '<p class="empty">Список пока пуст</p>'}</div>`
    return
  }
  const obj = (connections ? repositories : projects).find((o) => o.id === id)
  if (id && !obj) throw Error('Запись не найдена')
  const heading = pageTitle(
    back,
    label,
    connections
      ? id
        ? 'Настройки репозитория'
        : 'Новый репозиторий'
      : id
        ? 'Настройки проекта'
        : 'Новый проект',
  )
  if (connections && !id && !hosts.length) {
    body.innerHTML =
      heading +
      `<div class="panel config-block"><h2>Подключение на сервере</h2><p>Администратор сервера может добавить репозиторий командой из каталога Atlas.</p>
    <pre>python -m tools.admin repository shop git@github.com:team/shop.git --base main</pre>
    <p>Чтобы добавлять репозитории в браузере, укажите разрешённые хосты в переменной сервера <code>ATLAS_GIT_HOSTS</code>. Например, <code>github.com,gitlab.company.org</code>.</p></div>`
    return
  }
  let layout = obj?.layers
  let warning = ''
  if (!connections && id && !layout) {
    try {
      layout = (await request('paths', undefined, { project: id })).layers
    } catch (e) {
      warning = 'Не удалось прочитать старый манифест. ' + e.message
    }
  }
  const header = `<div class="config-pair">${
    connections
      ? idField(obj) + input('base', 'Основная ветка', obj?.base || 'main', id ? 'readonly' : 'required')
      : input(
          'title',
          'Название проекта',
          obj?.title,
          'required maxlength="150" placeholder="Внутренняя поддержка"',
        ) + idField(obj)
  }</div>`
  const repoFields = connections
    ? `${input('remote', 'Git-адрес', obj?.remote, `${id ? 'readonly' : 'required'} placeholder="git@github.com:team/shop.git"`)}
    ${!id ? `<small>Разрешённые хосты · ${esc(hosts.join(', '))}</small>` : ''}
    <div class="config-pair">${input('web', 'Сайт репозитория', obj?.web, `type="url" placeholder="https://github.com/team/shop" ${id ? '' : 'required'}`)}
    <label>Формат ссылок<select name="provider"><option value="github">GitHub</option><option value="gitlab" ${obj?.provider === 'gitlab' ? 'selected' : ''}>GitLab</option></select></label></div>
    ${id ? `<label class="config-check"><input type="checkbox" name="enabled" ${obj.enabled ? 'checked' : ''}>Предлагать при выборе слоёв</label>` : ''}`
    : ''
  const fields = !connections
    ? `<div class="config-section"><h2>Файлы Atlas</h2><p>Укажите пути от корня репозитория, по одному файлу на строку.</p></div>
      ${Object.keys(layers)
        .map((k) => sourceForm(k, obj, layout, allowed))
        .join('')}
      <small id="source-note" hidden>После сохранения вы сможете выпустить ключ для каждого слоя API и скачать скрипт для пайплайна.</small>
      ${id ? '<small>Завершите черновики до смены источников или путей. Права участников сохранятся. Для изменённых слоёв API потребуется новый ключ и повторная публикация. При использовании отчётов CI перевыпустите ключ отчётов.</small>' : ''}`
    : ''
  const hasApi = Object.keys(obj?.publications || {}).length
  body.innerHTML =
    heading +
    (hasApi
      ? `<a class="config-back publish-link" href="${publishUrl(id)}">${icon('workflow', 16)}Публикации и ключи ${icon('arrow-right', 15)}</a>`
      : '') +
    `${warning ? `<p class="critical">${esc(warning)}</p>` : ''}
    <form><section class="panel config-block">${header}${repoFields}${fields}</section>
    ${feedback()}<footer><a class="config-cancel" href="${back}">Отмена</a>
      ${connections ? '' : '<button type="submit" class="config-check-paths" value="check">Проверить пути</button>'}
      <button type="submit" class="primary" value="save">${id ? 'Сохранить' : connections ? 'Подключить' : 'Создать проект'}</button>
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
      body.layers = Object.fromEntries(Object.keys(layers).map((k) => [k, sourceValues(f, k, layout?.[k])]))
    }
    clear()
    message.className = 'config-feedback'
    message.textContent = connections ? 'Проверяем подключение…' : 'Проверяем источники и модель…'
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
          'Настройки проверены. Ожидается публикация через API · ' +
          data.pending.map((k) => layers[k][0]).join(', ') +
          '. После получения файлов Atlas проверит общую модель.'
        return
      }
      message.classList.add('done')
      message.textContent = `Пути проверены · Модель «${data.product}» · Файлов ${data.files} · Модулей ${data.modules} · Тестов ${data.tests}`
    } catch (err) {
      const k = err.message.split(' ')[0]
      message.textContent = err.message.replace(
        /^(analysis|code|tests) — /,
        (_, key) => layers[key][0] + ' · ',
      )
      message.classList.add('critical')
      if (Object.hasOwn(layers, k)) $('[data-layer-name=' + k + ']').dataset.status = 'error'
    } finally {
      form.inert = false
      message.scrollIntoView({ block: 'nearest' })
    }
  }
}
