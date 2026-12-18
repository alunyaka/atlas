import { locale, uiText, historyTitle } from './i18n.js'
import { icon, esc } from './model.js'
import { mountCompanyCatalog } from './company-catalog.js'

const fragment = () => new URLSearchParams(location.hash.split('?')[1])
const options = { t: uiText, locale }

function mapElement() {
  const panel = document.createElement('div')
  panel.dataset.lensMap = ''
  return panel
}

// Catalog and imported maps receive no file reader and no project URL writer.
export function openCatalogMap(host, snapshot, mountLens) {
  const panel = mapElement()
  host.replaceChildren(panel)
  const destroy = mountLens(panel, snapshot, options)
  return () => {
    destroy()
    panel.remove()
  }
}

export function mountDirectory(host, access) {
  host.className = 'company-page'
  host.innerHTML = `<div class="loading">${uiText('Загрузка…')}</div>`
  let active = true, destroy
  import('/view.js').then(({ mountLens }) => {
    if (!active) return
    destroy = mountCompanyCatalog(host, {
      ...access,
      initialProject: fragment().get('project'),
      openMap: (panel, data) => openCatalogMap(panel, data, mountLens),
    })
  }).catch((err) => {
    if (active) host.textContent = err.message
  })
  return () => {
    active = false
    destroy?.()
    host.replaceChildren()
  }
}

function projectLink(kind, id) {
  const link = document.createElement('a')
  link.className = 'action'
  link.href = '#/' + kind + '/' + encodeURIComponent(id)
  link.textContent = uiText('В модель')
  return link
}

function controls() {
  const bar = document.createElement('div')
  bar.className = 'technical-controls'
  bar.innerHTML = `
    <select hidden id="repo-layer" aria-label="${uiText('Репозиторий')}"></select>
    <select hidden id="compare-base" aria-label="${uiText('Основа сравнения')}"></select>
    <button hidden type="button" class="back-to-project">${icon('chevron-left', 15)}${uiText('К проекту')}</button>
    <label title="${uiText('Открыть снимок')}" class="technical-file">
      ${icon('files', 17)}<span>${uiText('Открыть снимок')}</span>
      <input id="open-snapshot" type="file" accept=".json,application/json" aria-label="${uiText('Открыть снимок')}">
    </label>`
  return bar
}

async function readSnapshot(file) {
  if (file.size > 32 * 1024 * 1024) throw Error(uiText('Откройте снимок размером до 32 МБ.'))
  const doc = JSON.parse(await file.text())
  const valid = doc?.schema === 'atlas-scan/1' && typeof doc.revision === 'string' &&
    typeof doc.repo === 'string' && Array.isArray(doc.issues) &&
    Array.isArray(doc.nodes) && doc.nodes.every(n => ['name', 'id', 'kind', 'path'].every(key => typeof n?.[key] === 'string')) &&
    Array.isArray(doc.edges) && doc.edges.every(e => ['source', 'target', 'kind'].every(key => typeof e?.[key] === 'string'))
  if (!valid) throw Error(uiText('Нужен снимок atlas-scan/1.'))
  return doc
}

// One instance belongs to one project revision. A route change discards the
// reader, keyboard handlers and pending results before loading the next one.
export function mountTechnical(host, model, request) {
  const { access, revision, branch } = model.source
  const allowed = access.code !== 'none' || access.tests !== 'none'
  const route = fragment()
  const layer = route.get('repo')
  const base = route.get('base')
  const bar = controls()
  const compare = bar.querySelector('#compare-base')
  const repo = bar.querySelector('#repo-layer')
  const back = bar.querySelector('.back-to-project')
  const picker = bar.querySelector('#open-snapshot')
  const message = document.createElement('div')
  message.id = 'technical-message'
  message.setAttribute('role', 'status')
  const view = import('/view.js')
  let destroy, serial = 0

  host.className = 'technical-page'
  host.replaceChildren(bar, message)
  message.textContent = uiText('Читаем снимок…')

  function clear() {
    destroy?.()
    destroy = null
    delete host.dataset.localSnapshot
    host.replaceChildren(bar, message)
    message.replaceChildren()
    compare.hidden = repo.hidden = back.hidden = true
  }
  function showMessage(title, text) {
    clear()
    message.className = 'technical-empty'
    message.innerHTML = `<h1>${esc(title)}</h1><p>${esc(text)}</p>`
    if (layer || base) {
      const reset = document.createElement('a')
      reset.href = '#/technical'
      reset.textContent = uiText('Открыть текущую версию')
      message.append(reset)
    }
  }
  function draw(mountLens, snapshot, settings, notice) {
    const panel = mapElement()
    panel.id = 'technical-map'
    panel.append(bar)
    message.className = 'technical-note'
    message.textContent = notice || ''
    host.replaceChildren(message, panel)
    destroy = mountLens(panel, snapshot, { ...options, ...settings })
  }
  function navigate(query) {
    const params = new URLSearchParams(query)
    if (layer) params.set('repo', layer)
    if (base) params.set('base', base)
    history.replaceState(null, '', '#/technical?' + params)
  }
  function setupSelectors(data) {
    for (const id of data.layers) {
      repo.add(new Option(id === 'code' ? uiText('Код') : uiText('Тесты'), id))
    }
    repo.value = data.layer
    repo.hidden = data.layers.length < 2
    repo.onchange = () => {
      location.hash = '/technical?' + new URLSearchParams({ repo: repo.value })
    }
    if (!data.layer) return
    compare.add(new Option(uiText('Сравнить'), ''))
    compare.title = uiText('Сравнить с версией из истории этой ветки')
    if (base) compare.add(new Option(base.slice(0, 8), base, true, true))
    compare.onchange = () => {
      const params = fragment()
      if (compare.value) {
        params.set('base', compare.value)
        params.set('layer', 'changes')
        params.delete('q')
      } else {
        params.delete('base')
        params.delete('layer')
      }
      location.hash = '/technical?' + params
    }
    const token = serial
    request('history').then(({ commits }) => {
      if (serial !== token) return
      for (const commit of commits) {
        if (commit.sha !== revision && commit.sha !== base) {
          compare.add(new Option(commit.sha.slice(0, 8) + ' · ' + historyTitle(commit), commit.sha))
        }
      }
      compare.disabled = compare.length < 2
      if (compare.disabled) compare.title = uiText('В истории этой ветки пока одна версия')
    }).catch(() => {
      if (serial === token) compare.title = uiText('История недоступна')
    })
    compare.hidden = false
  }
  async function loadProject() {
    const token = ++serial
    if (!allowed) {
      showMessage(uiText('Техническая карта'), uiText('Для чтения файлов нужны права на код или тесты. Можно открыть локальный снимок без исходников.'))
      return
    }
    try {
      const query = { revision, ...(layer && { layer }), ...(base && { base }) }
      const [data, { mountLens }] = await Promise.all([request('lens', undefined, query), view])
      if (token !== serial) return
      if (!data.snapshot) {
        showMessage(uiText('Техническая карта'), uiText(data.message || 'Нет доступных файлов Git.'))
        setupSelectors(data)
        return
      }
      clear()
      setupSelectors(data)
      const canRead = (n, side) => Object.hasOwn(data.sources[side], n.path)
      const source = (n, side) => {
        if (serial !== token || !canRead(n, side)) throw Error()
        return request('file', undefined, {
          branch, revision: side === 'base' ? data.base : data.revision, ref: data.sources[side][n.path],
        })
      }
      draw(mountLens, data.snapshot, {
        project: true, source, canRead, navigate, modelLink: projectLink, fragment: route.toString(),
      }, data.message && uiText(data.message))
    } catch (err) {
      if (token === serial) showMessage(uiText('Не удалось открыть карту'), err.message)
    }
  }
  picker.onchange = async () => {
    const file = picker.files[0]
    if (!file) return
    const token = ++serial
    picker.value = ''
    clear()
    try {
      const [doc, { mountLens }] = await Promise.all([readSnapshot(file), view])
      if (token !== serial) return
      draw(mountLens, doc, {}, uiText('Локальный снимок без исходников') + ' · ' + file.name + ' · ' + doc.revision.slice(0, 8))
    } catch (err) {
      if (token !== serial) return
      showMessage(uiText('Не удалось открыть снимок'), err instanceof SyntaxError || err instanceof TypeError ?
        uiText('Нужен снимок atlas-scan/1.') : err.message)
    }
    host.dataset.localSnapshot = ''
    back.hidden = false
    back.onclick = () => location.reload()
  }
  loadProject()
  return () => {
    serial++
    clear()
    host.replaceChildren()
  }
}
