import { settings } from './settings.js'
import { layers, publishUrl } from './pipeline.js'
import { icon, button, esc } from './model.js'

const query = new URLSearchParams(location.search)
let layout = '',
  session,
  current = {}
const $ = (s) => document.querySelector(s)
const short = (sha) => sha.slice(0, 8)
export const pinned = !!query.get('revision')
function link(params = {}, hash = location.hash) {
  const parts = new URLSearchParams({ ...current, ...params })
  if (!parts.get('revision')) parts.delete('revision')
  return '?' + parts + hash
}
export async function request(action, payload, params = {}) {
  const options = { headers: {} }
  if (payload !== undefined) {
    options.method = 'POST'
    options.body = JSON.stringify(layout ? { ...payload, layout } : payload)
    options.headers = {
      'Content-Type': 'application/json',
      'X-Atlas': '1',
      'X-Atlas-CSRF': session?.csrf || '',
    }
    options.keepalive = action === 'draft' && new Blob([options.body]).size < 60000
  }
  const resp = await fetch('/api/' + action + '?' + new URLSearchParams({ ...current, ...params }), options)
  const data = await resp.json().catch(() => ({ error: 'Сервер не вернул данные проекта' }))
  if (!resp.ok || data.error) {
    const err = new Error(data.error || 'Ошибка соединения')
    err.status = resp.status
    throw err
  }
  return data
}

function gate(content) {
  document.body.className = 'gate'
  $('main').innerHTML =
    `<section class="signin"><div class="wordmark"><img src="assets/atlas.svg" width="42" alt="">Atlas</div>${content}</section>`
}
async function logout() {
  await request('logout', {})
  location.replace(location.pathname)
}
export function problem(err) {
  gate(`<h1>Не удалось открыть проект</h1><p>${esc(err.message)}</p>
    <a class="primary" href="/">Вернуться в Atlas</a>${session?.administrator ? '<p><a class="config-back" href="?manage=projects">Управление проектами</a></p>' : ''}${session?.user ? '<button id="leave">Выйти</button>' : ''}`)
  if ($('#leave')) $('#leave').onclick = logout
}

function login() {
  gate(`<h1>Вход в Atlas</h1>
    <form><label>Имя пользователя<input name="name" autocomplete="username" required autofocus maxlength="127"></label>
    <label>Пароль<input name="password" type="password" autocomplete="current-password" maxlength="256" required></label>
    <div role="alert"></div><button class="primary">Войти ${icon('arrow-right', 17)}</button></form>
    <p>Доступ к проектам выдаёт администратор вашей команды.</p>`)
  $('form').onsubmit = async (e) => {
    e.preventDefault()
    const form = e.target
    const btn = form.querySelector('button')
    btn.disabled = true
    try {
      await request('login', Object.fromEntries(new FormData(form)))
      await request('session')
      location.reload()
    } catch (err) {
      $('[role=alert]').textContent =
        err.message === 'Войдите в Atlas'
          ? 'Браузер не сохранил сеанс. Откройте Atlas в отдельной вкладке по HTTPS.'
          : err.message
      btn.disabled = false
    }
  }
}

export async function start() {
  try {
    session = await request('session')
  } catch (e) {
    if (e.status === 401) return login()
    if (e.status === 404) session = { local: true }
    else throw e
  }
  if (session.local) {
    const [model, source] = await Promise.all([request('model'), request('source')])
    return { model, source: { ...source, access: { analysis: 'read', code: 'read', tests: 'read' } } }
  }
  if (session.administrator && (query.has('manage') || !session.projects.length))
    return settings(request, session, logout)
  if (!session.projects.length)
    return problem(new Error('У вас пока нет проектов. Попросите администратора назначить роль.'))
  const project = session.projects.find((p) => p.id === (query.get('project') || session.projects[0].id))
  if (!project) return problem(new Error('Нет доступа к проекту.'))
  current = { project: project.id, branch: query.get('branch') || project.base }
  if (pinned) current.revision = query.get('revision')
  const result = await request('workspace')
  if (result.pending) {
    const waiting = result.missing.map((k) => layers[k][0]).join(' · ')
    gate(`<h1>${esc(project.title)}</h1>
      <p class="waiting-label">${icon('clock-3', 17)}Ожидается публикация через API</p>
      ${waiting ? `<b>${esc(waiting)}</b>` : ''}
      <p>Карта откроется автоматически, когда пайплайн передаст все файлы.</p>
      ${session.administrator ? `<a class="primary" href="${publishUrl(project.id)}">Настроить публикации</a>` : ''}
      ${session.projects
        .filter((p) => p.id !== project.id)
        .map(
          (p) =>
            `<p><a class="config-back" href="?project=${encodeURIComponent(p.id)}">${icon('boxes', 15)}${esc(p.title)}</a></p>`,
        )
        .join('')}
      <button id="leave">Выйти</button>`)
    $('#leave').onclick = logout
    const refresh = async () => {
      try {
        if ((await request('head')).revision) location.reload()
      } catch (e) {
        if ([401, 403, 404].includes(e.status)) location.reload()
      }
    }
    setInterval(refresh, 10000)
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) refresh()
    })
    return
  }
  result.source.projectTitle = project.title
  layout = result.source.layout || ''
  history.replaceState(null, '', link())
  return result
}

export function teamHeader(source, productTitle) {
  const title = source.projectTitle || productTitle
  const { branch, user, revision, access } = source
  const editing = location.hash === '#/edit'
  const edit = Object.values(access).includes('edit')
  return `<button class="project" data-action="projects" aria-label="Сменить проект" title="${esc(title)}">${icon('boxes', 18)}<strong>${esc(title)}</strong>${icon('chevron-down', 15)}</button>
    <button class="branch" data-action="branches" title="${esc(branch)} · Версия модели ${revision}" aria-label="Ветки и версии">
    ${icon('git-branch', 15)}<span>${esc(branch)}</span><code>${short(revision)}</code>${icon('chevron-down', 13)}</button>
    <div class="header-end">
    ${button('history', 'clock-3', 'История изменений', 19)}
    ${button('share', 'share-2', 'Поделиться', 18)}
    ${
      pinned
        ? `<a class="primary" href="${link({ revision: '' })}" aria-label="К последней версии">${icon('refresh-ccw', 16)}<span>К последней версии</span></a>`
        : edit && !editing
          ? `<button class="primary" data-action="edit" aria-label="Редактировать">${icon('square-code', 17)}<span>Редактировать</span></button>`
          : ''
    }
    <button data-action="account" class="user" aria-label="Профиль и настройки" title="${esc(user)}">${esc(user[0].toUpperCase())}</button></div>`
}

const row = (url, title, summary, active, mark) =>
  `<a class="picker-row" href="${url}">${icon(mark, 18)}<div><b>${esc(title)}</b><small>${esc(summary)}</small></div>${icon(active ? 'check' : 'chevron-right', 16)}</a>`
const task = (action, title, mark) =>
  `<button class="picker-row" data-action="${action}">${icon(mark, 18)}${title}</button>`
const when = (date) => new Date(date).toLocaleString('ru-RU', { dateStyle: 'medium', timeStyle: 'short' })
const types = {
  modules: 'Модуль',
  requirements: 'Требование',
  components: 'Компонент',
  connections: 'Связь',
  artifacts: 'Файлы компонента',
  triggers: 'Событие',
  tests: 'Тест',
  implements: 'Код',
  scenarios: 'Сценарий',
  product: 'Продукт',
}
const labels = { changed: 'Изменено', added: 'Добавлено', removed: 'Удалено' }
function change(c) {
  const block = (value, name) =>
    value ? `<h3>${name}</h3><pre>${esc(JSON.stringify(value, null, 2))}</pre>` : ''
  return `<details class="change"><summary><span class="${c.op}">${labels[c.op]}</span> ${types[c.kind]} · ${esc(c.id)}</summary>${block(c.before, 'Было')}${block(c.after, 'Стало')}</details>`
}

export function workspaceActions(model, dialog, copy, toast) {
  const { source } = model
  const { project, branch, revision, base, user, access } = source
  const rights = { none: 'Скрыто', read: 'Просмотр', edit: 'Редактирование' }
  const version = (sha) => link({ revision: sha }, location.hash === '#/edit' ? '#/' : location.hash)
  const wide = () => $('#modal').classList.add('wide')
  const management = session.administrator
    ? `<a class="picker-row" href="?manage=projects">${icon('settings-2', 18)}Управление проектами</a>` +
      (Object.values(source.layers || {}).some((p) => p.source === 'api')
        ? `<a class="picker-row" href="${publishUrl(project)}">${icon('workflow', 18)}Публикации и ключи</a>`
        : '')
    : ''
  const details = source.layers
    ? Object.entries(source.layers)
        .map(
          ([k, l]) =>
            `<p>${{ analysis: 'Аналитика', code: 'Код', tests: 'Тесты' }[k]} · ${l.source === 'api' ? 'API · ' : 'Git · '}${esc(l.repository)}${l.branch ? ' / ' + esc(l.branch) : ''} · <code>${short(l.sha)}</code></p>`,
        )
        .join('')
    : ''
  const actions = {
    logout,
    projects: () =>
      dialog(
        'Проекты',
        session.projects
          .map((p) =>
            row(
              link({ project: p.id, branch: p.base, revision: '' }, '#/'),
              p.title,
              p.id,
              project === p.id,
              'boxes',
            ),
          )
          .join('') +
          task('branches', 'Ветки проекта', 'git-branch') +
          management,
      ),
    branches: () =>
      dialog(
        'Ветки проекта',
        `<p>Версия модели <code>${short(revision)}</code></p>` +
          details +
          source.branches
            .map((b) =>
              row(
                link({ branch: b, revision: '' }, location.hash === '#/edit' ? '#/' : location.hash),
                b,
                b === base ? 'Основная ветка' : 'Рабочая ветка',
                b === branch && !pinned,
                'git-branch',
              ),
            )
            .join('') +
          task('copybranch', 'Скопировать имя текущей ветки', 'copy') +
          task('history', 'История изменений', 'clock-3'),
      ),
    copybranch: () => copy(branch, 'Имя ветки скопировано'),
    account: () =>
      dialog(
        esc(user),
        `<p>Доступ к проекту «${esc(source.projectTitle || model.data.product.title)}»</p>
      <dl class="rights"><dt>Аналитика</dt><dd>${rights[access.analysis]}</dd><dt>Код</dt><dd>${rights[access.code]}</dd><dt>Тесты</dt><dd>${rights[access.tests]}</dd></dl>` +
          task('branches', 'Ветки проекта', 'git-branch') +
          task('history', 'История изменений', 'clock-3') +
          task('share', 'Поделиться ссылкой', 'share-2') +
          management +
          task('help', 'Как пользоваться Atlas', 'circle-help') +
          task('logout', 'Выйти', 'arrow-right'),
      ),
    edit: () => {
      if (source.writable) location.hash = '/edit'
      else
        dialog(
          'Создать рабочую ветку?',
          `<p>Atlas создаст ветку от <b>${esc(branch)}</b> · <code>${short(revision)}</code>. Передайте её имя агенту, чтобы работать вместе.</p><p>Черновик виден только вам. После коммита изменения появятся в Git.</p>${source.multiple ? `<p>Ветка появится в первом доступном для записи репозитории Git. В остальных она создаётся с первым коммитом. Фиксируйте изменения каждого репозитория отдельно.</p>${Object.values(source.layers).some((p) => p.source === 'api') ? '<p>Слои API доступны для чтения. Во всех ветках используется последняя публикация из настроенной ветки пайплайна.</p>' : ''}${details}` : ''}<button class="primary confirm" data-action="create">${icon('git-branch', 16)}Создать ветку</button>`,
        )
    },
    create: async () => {
      const btn = $('[data-action=create]')
      btn.disabled = true
      const next = await request('create', { revision })
      location.assign(link({ branch: next.branch }, '#/edit'))
    },
    history: async () => {
      const { commits } = await request('history')
      dialog(
        'История изменений',
        `<p>Ветка <b>${esc(branch)}</b> · до 60 последних ${source.multiple ? 'снимков Atlas' : 'коммитов'}</p>` +
          (branch !== base ? task('diff', 'Сравнить с ' + esc(base), 'split') : '') +
          commits
            .map(
              (
                c,
              ) => `<article class="commit">${row(version(c.sha), c.subject || 'Без описания', short(c.sha) + ' · ' + c.author + ' · ' + when(c.date), c.sha === revision, 'git-branch')}
          ${c.sha === revision ? '' : `<button class="compare" data-compare="${c.sha}">Сравнить с открытой версией</button>`}</article>`,
            )
            .join(''),
      )
      wide()
    },
    diff: async (from) => {
      const d = await request('diff', undefined, { revision, ...(from ? { from } : {}) })
      dialog(
        'Изменения модели',
        `<p><code>${short(d.from)}</code> → <code>${short(d.to)}</code></p>` +
          (d.changes.length
            ? d.changes.map(change).join('')
            : '<p>В доступных слоях модели изменений нет.</p>') +
          task('history', 'Вернуться к истории', 'clock-3'),
      )
      wide()
    },
    openFile: async (ref) => {
      const file = await request('file', undefined, { ref, revision })
      const [layer, id] = ref.split(':')
      const marker = layer === 'tests' ? model.data.tests[id].marker : null
      const target =
        layer === 'code'
          ? model.data.implements[id].handler?.split('.').pop()
          : model.data.tests[id].target.split('::').pop()?.split('[')[0]
      const lines = file.text.split('\n')
      const match = marker
        ? marker.start - 1
        : lines.findIndex((line) => target && line.includes('def ' + target + '('))
      const label =
        layer === 'code'
          ? model.data.implements[id].handler
          : marker?.symbol || model.data.tests[id].target.split('::').slice(1).join('::')
      const title = esc(id) + (label ? ' → ' + esc(label) : '')
      dialog(
        title,
        `<p><code>${esc(file.path)}</code>${marker ? ' · строки ' + marker.start + '–' + marker.end : match >= 0 ? ' · строка ' + (match + 1) : ''} · ${short(source.layers?.[layer]?.sha || revision)}</p>
       ${marker && marker.end > lines.length - Number(!lines.at(-1)) ? '<p class="critical">Указанный диапазон выходит за пределы файла</p>' : ''}<pre class="source-code">${lines.map((l, i) => `<span ${(marker ? i >= match && i < marker.end : i === match) ? 'class="highlight"' : ''}><i>${i + 1}</i>${esc(l)}</span>`).join('\n')}</pre>`,
      )
      wide()
      const code = $('.source-code')
      const line = $('.source-code .highlight')
      if (line)
        code.scrollTop = Math.max(0, line.getBoundingClientRect().top - code.getBoundingClientRect().top - 50)
    },
  }
  if (!pinned) {
    let busy = false,
      offline = false
    const poll = async () => {
      if (busy || document.hidden || $('dialog[open]') || location.hash === '#/edit') return
      busy = true
      try {
        const head = await request('head')
        if (offline) toast('Соединение восстановлено')
        offline = false
        if (
          location.hash !== '#/edit' &&
          !$('dialog[open]') &&
          (head.revision !== revision || head.run !== source.run || head.layout !== source.layout)
        )
          location.reload()
      } catch (e) {
        if (e.status === 401 || e.status === 403) location.reload()
        else if (!offline) toast('Синхронизация недоступна. Показана последняя загруженная версия.')
        offline = true
      } finally {
        busy = false
      }
    }
    setInterval(poll, 10000)
    document.addEventListener('visibilitychange', poll)
  }
  return actions
}
