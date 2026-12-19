import { uiText, apiError, languageControl, language, locale, historyTitle } from './i18n.js'
import { settings } from './settings.js'
import { layerName, publishUrl } from './pipeline.js'
import { icon, button, esc } from './model.js'
import { testSymbol } from './test-catalog.js'

const query = new URLSearchParams(location.search)
let layout = '',
  session,
  current = {}
const $ = (s) => document.querySelector(s)
const short = (sha) => sha.slice(0, 8)
export const pinned = !!query.get('revision') || query.has('tag')
function link(params = {}, hash = location.hash) {
  const parts = new URLSearchParams({ ...current, ...params })
  if (!parts.get('revision')) parts.delete('revision')
  return '?' + parts + hash
}
export async function request(action, payload, params = {}) {
  return fetchJSON('/api/' + action + '?' + new URLSearchParams({ ...current, ...params }), payload)
}

// Directory filters are a company-wide query. Never implicitly narrow them
// to the project, branch or version selected in the project toolbar.
export function directoryAccess() {
  return {
    projects: session.projects,
    request: (path) => fetchJSON('/api/' + path),
    openProject({ project, branch, revision, layer }) {
      if (!session.projects.some((item) => item.id === project)) return
      const params = new URLSearchParams({ project })
      if (branch) params.set('branch', branch)
      if (revision) params.set('revision', revision)
      const route = layer ? '#/technical?' + new URLSearchParams({ repo: layer }) : '#/'
      location.assign('?' + params + route)
    },
  }
}

async function fetchJSON(url, payload) {
  const options = { headers: {} }
  if (payload !== undefined) {
    options.method = 'POST'
    options.body = JSON.stringify(layout ? { ...payload, layout } : payload)
    options.headers = {
      'Content-Type': 'application/json',
      'X-Atlas': '1',
      'X-Atlas-CSRF': session?.csrf || '',
    }
    options.keepalive = url.startsWith('/api/draft?') && new Blob([options.body]).size < 60000
  }
  const resp = await fetch(url, options)
  const data = await resp.json().catch(() => ({ error: uiText('Сервер не вернул данные проекта') }))
  if (!resp.ok || data.error) {
    const err = new Error(apiError(data.error || uiText('Ошибка соединения')))
    err.status = resp.status
    throw err
  }
  return data
}

function gate(content) {
  document.body.className = 'gate'
  $('main').innerHTML =
    `<section class="signin"><div class="wordmark"><img src="assets/atlas.svg" width="42" alt="">Atlas</div>${content}${languageControl()}</section>`
}
async function logout() {
  await request('logout', {})
  location.replace(location.pathname)
}
export function problem(err) {
  gate(`<h1>${uiText('Не удалось открыть проект')}</h1><p>${esc(err.message)}</p>
    <a class="primary" href="/">${uiText('Вернуться в Atlas')}</a>${session?.administrator ? `<p><a class="config-back" href="?manage=projects">${uiText('Управление проектами')}</a></p>` : ''}${session?.user ? `<button id="leave">${uiText('Выйти')}</button>` : ''}`)
  if ($('#leave')) $('#leave').onclick = logout
}

async function pluginLogin() {
  const options = document.getElementById('login-options')
  const alert = options.querySelector('[aria-live]')
  const failed = uiText('Не удалось войти через внешний сервис. Попробуйте ещё раз или войдите по паролю.')
  if (query.get('auth_error') === '1') alert.textContent = failed
  let providers
  try {
    providers = (await request('auth-providers')).providers
  } catch {
    // The password form stays usable if discovery is unavailable.
    return
  }
  if (!providers.length) return
  const divider = document.createElement('div')
  divider.className = 'login-divider'
  divider.textContent = uiText('или')
  options.prepend(divider)
  for (const provider of providers) {
    const control = document.createElement('button')
    control.type = 'button'
    const label = language === 'ru' && /[а-яё]/i.test(provider.label) ? `«${provider.label}»` : provider.label
    control.textContent = uiText('Войти через') + ' ' + label
    control.onclick = async () => {
      const buttons = options.querySelectorAll('button')
      buttons.forEach((item) => (item.disabled = true))
      alert.textContent = ''
      const params = new URLSearchParams(location.search)
      params.delete('auth_error')
      const return_to = '/' + (params.size ? '?' + params : '') + location.hash
      try {
        const { url } = await request('auth-start', { provider: provider.id, return_to })
        location.assign(url)
      } catch {
        alert.textContent = failed
        buttons.forEach((item) => (item.disabled = false))
      }
    }
    options.insertBefore(control, alert)
  }
}

function login() {
  gate(`<h1>${uiText('Вход в Atlas')}</h1>
    <form><label>${uiText('Имя пользователя')}<input name="name" autocomplete="username" required autofocus maxlength="127"></label>
    <label>${uiText('Пароль')}<input name="password" type="password" autocomplete="current-password" maxlength="256" required></label>
    <div role="alert"></div><button class="primary">${uiText('Войти')} ${icon('arrow-right', 17)}</button></form>
    <div id="login-options"><div aria-live="assertive"></div></div>
    <p>${uiText('Доступ к проектам выдаёт администратор вашей команды.')}</p>`)
  pluginLogin()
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
      form.querySelector('[role=alert]').textContent =
        err.message === uiText('Войдите в Atlas')
          ? uiText('Браузер не сохранил сеанс. Откройте Atlas в отдельной вкладке по HTTPS.')
          : err.message
      btn.disabled = false
    }
  }
}

// A local demo has different commit IDs on each installation. Resolve named
// snapshots through the authenticated history, then keep the exact SHA in the URL.
async function resolveTags() {
  const compare = query.has('fromTag') || query.has('toTag')
  if (!compare && !query.has('tag')) return location.hash
  const unavailable = () => new Error(uiText('Тег недоступен. Проверьте проект, ветку и права на просмотр версии.'))
  if (query.has('revision') || (compare && (query.has('tag') || location.hash !== '#/compare')))
    throw unavailable()
  const { tags } = await request('history')
  function resolve(key) {
    const tag = tags.find(item => item.name === query.get(key))
    if (!tag) throw unavailable()
    return tag.sha
  }
  if (compare) {
    return '#/compare?' + new URLSearchParams({
      leftBranch: current.branch, leftRevision: resolve('fromTag'),
      rightBranch: current.branch, rightRevision: resolve('toTag'),
    })
  }
  current.revision = resolve('tag')
  return location.hash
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
    return problem(new Error(uiText('У вас пока нет проектов. Попросите администратора назначить роль.')))
  const project = session.projects.find((p) => p.id === (query.get('project') || session.projects[0].id))
  if (!project) return problem(new Error(uiText('Нет доступа к проекту.')))
  current = { project: project.id, branch: query.get('branch') || project.base }
  if (query.get('revision')) current.revision = query.get('revision')
  const route = await resolveTags()
  const result = await request('workspace')
  if (result.pending) {
    const company = () => location.hash.split('?')[0] === '#/company'
    const directory = company()
    window.addEventListener('hashchange', () => {
      if (directory !== company()) location.reload()
    })
    if (directory) return { pending: true, project, logout }
    const waiting = result.missing.map(layerName).join(' · ')
    gate(`<h1>${esc(project.title)}</h1>
      <p class="waiting-label">${icon('clock-3', 17)}${uiText('Ожидается публикация через API')}</p>
      ${waiting ? `<b>${esc(waiting)}</b>` : ''}
      <p>${uiText('Карта откроется автоматически, когда пайплайн передаст все файлы.')}</p>
      ${session.administrator ? `<a class="primary" href="${publishUrl(project.id)}">${uiText('Настроить публикации')}</a>` : ''}
      <p><a class="config-back" href="#/company">${icon('server', 15)}${uiText('Каталог компании')}</a></p>
      ${session.projects
        .filter((p) => p.id !== project.id)
        .map(
          (p) =>
            `<p><a class="config-back" href="?project=${encodeURIComponent(p.id)}">${icon('boxes', 15)}${esc(p.title)}</a></p>`,
        )
        .join('')}
      <button id="leave">${uiText('Выйти')}</button>`)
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
  history.replaceState(null, '', link({}, route))
  return result
}

export function teamHeader(source, productTitle) {
  const title = source.projectTitle || productTitle
  const { branch, user, revision, access } = source
  const editing = location.hash === '#/edit'
  const edit = Object.values(access).includes('edit')
  return `<button class="project" data-action="projects" aria-label="${uiText('Сменить проект')}" title="${esc(title)}">${icon('boxes', 18)}<strong>${esc(title)}</strong>${icon('chevron-down', 15)}</button>
    <button class="branch" data-action="branches" title="${esc(branch)} ${uiText('· Версия модели')} ${revision}" aria-label="${uiText('Ветки и версии')}">
    ${icon('git-branch', 15)}<span>${esc(branch)}</span><code>${short(revision)}</code>${icon('chevron-down', 13)}</button>
    <div class="header-end">
    ${button('history', 'clock-3', uiText('История изменений'), 19)}
    ${button('share', 'share-2', uiText('Поделиться'), 18)}
    ${
      pinned
        ? `<a class="primary" href="${link({ revision: '' })}" aria-label="${uiText('К последней версии')}">${icon('refresh-ccw', 16)}<span>${uiText('К последней версии')}</span></a>`
        : edit && !editing
          ? `<button class="primary" data-action="edit" aria-label="${uiText('Редактировать')}">${icon('square-code', 17)}<span>${uiText('Редактировать')}</span></button>`
          : ''
    }
    <button data-action="account" class="user" aria-label="${uiText('Профиль и настройки')}" title="${esc(user)}">${esc(user[0].toUpperCase())}</button></div>`
}

const row = (url, title, summary, active, mark) =>
  `<a class="picker-row" href="${url}">${icon(mark, 18)}<div><b>${esc(title)}</b><small>${esc(summary)}</small></div>${icon(active ? 'check' : 'chevron-right', 16)}</a>`
const task = (action, title, mark) =>
  `<button class="picker-row" data-action="${action}">${icon(mark, 18)}${title}</button>`
const when = (date) => new Date(date).toLocaleString(locale, { dateStyle: 'medium', timeStyle: 'short' })
const types = {
  modules: uiText('Модуль'),
  requirements: uiText('Требование'),
  components: uiText('Компонент'),
  connections: uiText('Связь'),
  artifacts: uiText('Файлы компонента'),
  triggers: uiText('Событие'),
  tests: uiText('Тест'),
  implements: uiText('Код'),
  scenarios: uiText('Сценарий'),
  product: uiText('Продукт'),
}
const labels = { changed: uiText('Изменено'), added: uiText('Добавлено'), removed: uiText('Удалено') }
function change(c) {
  const block = (value, name) =>
    value ? `<h3>${name}</h3><pre>${esc(JSON.stringify(value, null, 2))}</pre>` : ''
  return `<details class="change"><summary><span class="${c.op}">${labels[c.op]}</span> ${types[c.kind]} · ${esc(c.id)}</summary>${block(c.before, uiText('Было'))}${block(c.after, uiText('Стало'))}</details>`
}

export function workspaceActions(model, dialog, copy, toast) {
  const { source } = model
  const { project, branch, revision, base, user, access } = source
  const rights = { none: uiText('Скрыто'), read: uiText('Просмотр'), edit: uiText('Редактирование') }
  const section = location.hash.split('?')[0]
  const nextProject = (id) => section === '#/technical' ? section :
    section === '#/company' ? section + '?' + new URLSearchParams({ project: id }) : '#/'
  const version = (sha) => link({ revision: sha }, location.hash === '#/edit' ? '#/' : location.hash)
  const wide = () => $('#modal').classList.add('wide')
  const management = session.administrator
    ? `<a class="picker-row" href="?manage=projects">${icon('settings-2', 18)}${uiText('Управление проектами')}</a>` +
      (Object.values(source.layers || {}).some((p) => p.source === 'api')
        ? `<a class="picker-row" href="${publishUrl(project)}">${icon('workflow', 18)}${uiText('Публикации и ключи')}</a>`
        : '')
    : ''
  const details = source.layers
    ? Object.entries(source.layers)
        .map(
          ([k, l]) =>
            `<p>${esc(layerName(k))} · ${l.source === 'api' ? 'API · ' : 'Git · '}${esc(l.repository)}${l.branch ? ' / ' + esc(l.branch) : ''} · <code>${short(l.sha)}</code></p>`,
        )
        .join('')
    : ''
  const actions = {
    logout,
    projects: () =>
      dialog(
        uiText('Проекты'),
        session.projects
          .map((p) =>
            row(
              link({ project: p.id, branch: p.base, revision: '' }, nextProject(p.id)),
              p.title,
              p.id,
              project === p.id,
              'boxes',
            ),
          )
          .join('') +
          task('branches', uiText('Ветки проекта'), 'git-branch') +
          management,
      ),
    branches: () =>
      dialog(
        uiText('Ветки проекта'),
        `<p>${uiText('Версия модели')} <code>${short(revision)}</code></p>` +
          details +
          source.branches
            .map((b) =>
              row(
                link({ branch: b, revision: '' }, section === '#/technical' ? section :
                  section === '#/edit' ? '#/' : location.hash),
                b,
                b === base ? uiText('Основная ветка') : uiText('Рабочая ветка'),
                b === branch && !pinned,
                'git-branch',
              ),
            )
            .join('') +
          task('copybranch', uiText('Скопировать имя текущей ветки'), 'copy') +
          task('history', uiText('История изменений'), 'clock-3'),
      ),
    copybranch: () => copy(branch, uiText('Имя ветки скопировано')),
    account: () =>
      dialog(
        esc(user),
        `${languageControl()}<p>${uiText('Доступ к проекту «')}${esc(source.projectTitle || model.data.product.title)}»</p>
      <dl class="rights">${Object.entries(access).filter(([k, v]) => v !== 'none' || !k.includes('.'))
        .map(([k, v]) => `<dt>${esc(layerName(k))}</dt><dd>${rights[v]}</dd>`).join('')}</dl>` +
          task('branches', uiText('Ветки проекта'), 'git-branch') +
          task('history', uiText('История изменений'), 'clock-3') +
          task('share', uiText('Поделиться ссылкой'), 'share-2') +
          management +
          task('help', uiText('Как пользоваться Atlas'), 'circle-help') +
          task('logout', uiText('Выйти'), 'arrow-right'),
      ),
    edit: () => {
      if (source.writable) location.hash = '/edit'
      else
        dialog(
          uiText('Создать рабочую ветку?'),
          `<p>${uiText('Atlas создаст ветку от')} <b>${esc(branch)}</b> · <code>${short(revision)}</code>${uiText('. Передайте её имя агенту, чтобы работать вместе.')}</p><p>${uiText('Черновик виден только вам. После коммита изменения появятся в Git.')}</p>${source.multiple ? `<p>${uiText('Ветка появится в первом доступном для записи репозитории Git. В остальных она создаётся с первым коммитом. Фиксируйте изменения каждого репозитория отдельно.')}</p>${Object.values(source.layers).some((p) => p.source === 'api') ? `<p>${uiText('Слои API доступны для чтения. Во всех ветках используется последняя публикация из настроенной ветки пайплайна.')}</p>` : ''}${details}` : ''}<button class="primary confirm" data-action="create">${icon('git-branch', 16)}${uiText('Создать ветку')}</button>`,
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
        uiText('История изменений'),
        `<p>${uiText('Ветка')} <b>${esc(branch)}</b> ${uiText('· до 60 последних')} ${source.multiple ? uiText('снимков Atlas') : uiText('коммитов')}</p>` +
          (branch !== base ? task('diff', `${uiText('Сравнить с')} ` + esc(base), 'split') : '') +
          commits
            .map(
              (
                c,
              ) => `<article class="commit">${row(version(c.sha), historyTitle(c) || uiText('Без описания'), short(c.sha) + ' · ' + c.author + ' · ' + when(c.date), c.sha === revision, 'git-branch')}
          ${c.sha === revision ? '' : `<button class="compare" data-compare="${c.sha}">${uiText('Сравнить с открытой версией')}</button>`}</article>`,
            )
            .join(''),
      )
      wide()
    },
    diff: async (from) => {
      const d = await request('diff', undefined, { revision, ...(from ? { from } : {}) })
      dialog(
        uiText('Изменения модели'),
        `<p><code>${short(d.from)}</code> → <code>${short(d.to)}</code></p>` +
          (d.changes.length
            ? d.changes.map(change).join('')
            : `<p>${uiText('В доступных слоях модели изменений нет.')}</p>`) +
          task('history', uiText('Вернуться к истории'), 'clock-3'),
      )
      wide()
    },
    openFile: async (ref, snapshot = model) => {
      const { source: view, data } = snapshot
      const file = await request('file', undefined, { ref, branch: view.branch, revision: view.revision })
      const [layer, id] = ref.split(':')
      const marker = layer === 'tests' ? data.tests[id].marker : null
      const target =
        layer === 'code'
          ? data.implements[id].handler?.split('.').pop()
          : layer === 'tests'
            ? data.tests[id].target.split('::').pop()?.split('[')[0]
            : null
      const lines = file.text.split('\n')
      const match = marker
        ? marker.start - 1
        : lines.findIndex((line) => target && (line.includes('def ' + target + '(') || line.includes('function ' + target + '(')))
      const label =
        layer === 'code'
          ? data.implements[id].handler
          : layer === 'tests'
            ? marker?.symbol || data.tests[id].target.split('::').slice(1).join('::')
            : data.components[id].title
      const format = layer === 'tests' ? testSymbol : esc
      const title = format(id) + (label ? ' → ' + format(label) : '')
      dialog(
        title,
        `<p><code>${esc(file.path)}</code>${marker ? ` ${uiText('· строки')} ` + marker.start + '–' + marker.end : match >= 0 ? ` ${uiText('· строка')} ` + (match + 1) : ''} · ${short(view.layers?.[layer === 'artifact' ? 'code' : layer]?.sha || view.revision)}</p>
       ${marker && marker.end > lines.length - Number(!lines.at(-1)) ? `<p class="critical">${uiText('Указанный диапазон выходит за пределы файла')}</p>` : ''}<pre class="source-code">${lines.map((l, i) => `<span ${(marker ? i >= match && i < marker.end : i === match) ? 'class="highlight"' : ''}><i>${i + 1}</i>${esc(l)}</span>`).join('\n')}</pre>`,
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
      offline = false,
      lastRevision = revision
    const poll = async () => {
      if (busy || document.hidden || $('dialog[open], .am-page.is-playing') || location.hash === '#/edit') return
      busy = true
      try {
        const head = await request('head')
        if (offline) toast(uiText('Соединение восстановлено'))
        offline = false
        // A project update must not discard a company-wide search or close
        // its map. Refresh only the results for the last submitted filters.
        if (location.hash.split('?')[0] === '#/company') {
          if (head.revision !== lastRevision) $('[data-company-catalog]')?.dispatchEvent(new Event('atlas-head'))
          lastRevision = head.revision
          return
        }
        if (
          location.hash !== '#/edit' &&
          !$('dialog[open], .am-page.is-playing') &&
          (head.revision !== revision || head.run !== source.run || head.layout !== source.layout)
        )
          location.reload()
      } catch (e) {
        if (e.status === 401 || e.status === 403) location.reload()
        else if (!offline) toast(uiText('Синхронизация недоступна. Показана последняя загруженная версия.'))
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
