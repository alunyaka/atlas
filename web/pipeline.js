import { uiText, locale } from './i18n.js'
import { esc, icon } from './model.js'

export const layers = {
  analysis: [uiText('Аналитика'), 'files', 'blue', 'docs/rules.atlas'],
  code: [uiText('Код'), 'square-code', 'green', 'src/implementation.atlas'],
  tests: [uiText('Тесты'), 'flask-conical', 'violet', 'tests/tests.atlas'],
}
export const tile = (name, tone = 'blue') => `<span class="tile ${tone}">${icon(name, 19)}</span>`
export const layerName = (k) => Object.hasOwn(layers, k) ? layers[k][0] : k
function heading(k) {
  const [, symbol, color] = layers[k.split('.')[0]]
  return `<div class="layer-name">${tile(symbol, color)}<b>${esc(layerName(k))}</b></div>`
}
export const publishUrl = (id) => '?manage=publish&id=' + encodeURIComponent(id)
const statusText = (info) =>
  info?.sha
    ? `<span class="layer-state received">${icon('circle-check', 15)}${uiText('Опубликован')}</span><span class="layer-time">${new Date(info.created * 1000).toLocaleString(locale, { dateStyle: 'short', timeStyle: 'short' })} · <code>${esc(info.sha.slice(0, 8))}</code></span>`
    : `<span class="layer-state waiting">${icon('clock-3', 15)}${uiText('Ожидает публикации')}</span>`

export function sourceForm(k, project, layout, allowed) {
  const [base, namespace] = k.split('.')
  const part = layout?.[k]
  const paths = part?.paths || []
  const api = part ? part.source === 'api' : !allowed.length
  const switchOption = (value, title, glyph, checked) => `<label>
    <input type="radio" name="${k}-source" value="${value}" ${checked ? 'checked' : ''}>
    <span>${icon(glyph, 15)}${title}</span></label>`
  const notFound = part && !api && !allowed.some((r) => r.id === part.repository)
  const info = project?.publications?.[k]
  const repo = allowed.find((r) => r.id === part?.repository)
  const url = api ? part?.web : repo?.web
  const provider = api ? part?.provider : repo?.provider
  return `<section class="config-layer" data-layer-name="${k}">
    <div class="layer-head">${heading(k)}
      <div class="source-switch" role="radiogroup" aria-label="${uiText('Источник слоя «')}${esc(layerName(k))}»">
        ${switchOption('git', 'Git', 'git-branch', !api)}
        ${switchOption('api', uiText('API пайплайна'), 'workflow', api)}
      </div>
    </div>
    ${namespace ? `<div class="extra-caption"><span>${uiText('Доступ как у слоя')} «${layerName(base)}»<span> · API · ${uiText('Только чтение')}</span></span>
      <button type="button" data-layer-remove="${esc(k)}">${uiText('Удалить слой')}</button></div>` : ''}
    <div class="layer-fields">
      <fieldset data-source="git">
        <label>${uiText('Репозиторий')}<select required name="${k}-repo">
          ${notFound || !allowed.length ? `<option value="" selected>${uiText('Выберите доступный')}</option>` : ''}
          ${allowed.map((r) => `<option value="${esc(r.id)}" ${part?.repository === r.id ? 'selected' : ''}>${esc(r.id)}</option>`).join('')}
        </select></label>
        ${!allowed.length ? `<small><a class="config-back" href="?manage=repositories">${uiText('Подключить репозиторий')}</a></small>` : ''}
      </fieldset>
      <fieldset data-source="api" class="api-pair">
        <label>${uiText('ID репозитория')}<input name="${k}-id" required maxlength="63" pattern="[a-zA-Z0-9][a-zA-Z0-9_\\-]*" placeholder="shop-${namespace || base}" value="${esc(part?.repository || '')}" title="${uiText('Латинские буквы, цифры, дефис или подчёркивание')}"></label>
        <label>${uiText('Ветка')}<input name="${k}-base" required maxlength="200" value="${esc(part?.base || repo?.base || 'main')}"></label>
      </fieldset>
      <label>${uiText('Путь к .atlas')}<textarea name="${k}-paths" rows="${Math.max(1, paths.length)}" placeholder="${namespace ? esc(namespace) + '.atlas' : layers[base][3]}" required>${esc(paths.join('\n'))}</textarea></label>
    </div>
    <fieldset data-source="api" class="api-extras">
      <div class="api-caption">${uiText('Файлы отправляет пайплайн. Доступ Atlas к Git не требуется.')}</div>
      ${
        k === 'tests'
          ? `<details class="source-options" ${url && api ? 'open' : ''}>
        <summary>${uiText('Ссылки на исходный код')} ${icon('chevron-down', 16)}</summary>
        <div class="config-pair">
          <label>${uiText('Сайт репозитория · необязательно')}<input name="${k}-web" type="url" value="${esc(url || '')}" placeholder="https://github.com/team/shop-qa"></label>
          <label>${uiText('Формат ссылок')}<select name="${k}-provider"><option value="github">GitHub</option><option value="gitlab" ${provider === 'gitlab' ? 'selected' : ''}>GitLab</option></select></label>
        </div>
      </details>`
          : ''
      }
      ${info ? `<div class="api-current">${statusText(info)}<a href="${publishUrl(project.id)}#${k}">${uiText('Настроить публикацию')} ${icon('arrow-right', 14)}</a></div>` : ''}
    </fieldset>
  </section>`
}

export function sourceControls(form) {
  for (const section of form.querySelectorAll('.config-layer')) {
    const update = () => {
      const mode = section.querySelector(':checked').value
      section.dataset.mode = mode
      section.querySelectorAll('fieldset').forEach((group) => {
        group.hidden = group.disabled = group.dataset.source !== mode
      })
    }
    section.querySelectorAll('input[type=radio]').forEach((r) => (r.onchange = update))
    update()
  }
}

export function sourceValues(f, k, old) {
  const paths = f[k + '-paths']
    .split(/\r?\n/)
    .map((x) => x.trim())
    .filter(Boolean)
  if (f[k + '-source'] === 'git') return { source: 'git', repository: f[k + '-repo'], paths }
  return {
    source: 'api',
    repository: f[k + '-id'].trim(),
    base: f[k + '-base'].trim(),
    paths,
    web: f[k + '-web']?.trim() ?? old?.web ?? '',
    provider: f[k + '-provider'] || old?.provider || 'github',
  }
}

async function copy(button, text) {
  const prev = button.innerHTML
  try {
    await navigator.clipboard.writeText(text)
    button.innerHTML = icon('check', 15) + uiText('Скопировано')
  } catch {
    button.textContent = uiText('Выделите и скопируйте вручную')
  }
  setTimeout(() => (button.innerHTML = prev), 2400)
}
const quote = (word) => "'" + word.replaceAll("'", "'\\''") + "'"
const copyBlock = (text, name) =>
  `<div class="copy-field"><code>${esc(text)}</code><button type="button" class="copy-value" aria-label="${uiText('Скопировать')} ${name}">${icon('copy', 16)}</button></div>`

function keyActions(card, request, project, k) {
  const output = card.querySelector('.key-controls')
  const info = project.publications[k]
  const render = (token = '') => {
    output.innerHTML = `<div class="key-row">${info.hasKey ? `<span class="key-present">${icon('check', 16)}${uiText('Ключ выпущен')}</span><button type="button" data-key="rotate">${uiText('Заменить')}</button><button type="button" data-key="revoke">${uiText('Отозвать')}</button>` : `<button type="button" class="primary" data-key="issue">${uiText('Выпустить ключ')}</button>`}</div>
    ${
      token
        ? `<div class="key-once">${uiText('Сохраните ключ сейчас. Повторно увидеть его нельзя.')}
      ${copyBlock(token, uiText('ключ'))}<button type="button" data-key="hide">${uiText('Скрыть ключ')}</button></div>`
        : ''
    }<div class="key-error" role="alert"></div>`
    output.querySelectorAll('[data-key]').forEach(
      (b) =>
        (b.onclick = async () => {
          const action = b.dataset.key
          if (action === 'hide') return render()
          if (
            action !== 'issue' &&
            !confirm(
              `${action === 'rotate' ? uiText('Заменить') : uiText('Отозвать')} ${uiText('ключ слоя «')}${layerName(k)}${uiText('»? Текущий ключ сразу перестанет работать.')}`,
            )
          )
            return
          output.inert = true
          try {
            const data = await request('layer-key', {
              project: project.id,
              layer: k,
              version: project.version,
              action,
            })
            info.hasKey = !!data.token
            render(data.token)
          } catch (e) {
            output.querySelector('.key-error').textContent = e.message
          } finally {
            output.inert = false
          }
        }),
    )
  }
  render()
  window.addEventListener('pagehide', () => render())
  card.querySelector('details').addEventListener('toggle', (e) => {
    if (!e.target.open && output.querySelector('.key-once')) render()
  })
}

export async function publications(body, project, request, allowed) {
  const id = project.id
  const items = Object.entries(project.publications)
  const git = Object.entries(project.layers).filter(([, p]) => p.source !== 'api')
  let checked, failure
  if (git.length) {
    body.innerHTML = `<div class="loading">${uiText('Проверяем файлы в Git…')}</div>`
    try {
      checked = await request('layer-status', undefined, { project: id })
      if (checked.version !== project.version) throw Error(uiText('Настройки изменились. Обновите страницу.'))
    } catch (error) {
      failure = error.message
    }
  }
  const direct = git
    .map(([k, part]) => {
      const ref = checked?.git?.[k]
      return `<section class="panel publish-card git-status"><div class="layer-head">${heading(k)}
      <div class="status-pair"><span class="layer-state ${failure ? 'waiting' : 'received'}">${icon('git-branch', 15)}${uiText('Из Git ·')} ${failure ? uiText('проверьте источник') : uiText('проверено')}</span>
      <span class="layer-time">${esc(part.repository)}${ref ? ` / ${esc(ref.branch)} · <code>${esc(ref.sha.slice(0, 8))}</code>` : ''}</span></div></div></section>`
    })
    .join('')
  const ready = !failure && items.every(([, info]) => info.sha)
  const local = ['localhost', '127.0.0.1', '[::1]', '0.0.0.0'].includes(location.hostname)
  const privatePreview =
    location.hostname.endsWith('.preview.chatgpt.site') ||
    location.hostname.endsWith('--preview.chatgpt.site')
  const note =
    local || privatePreview
      ? `<div class="pipeline-warning">${icon('info', 16)}<span>${local ? uiText('Этот адрес доступен только на текущем компьютере.') : uiText('Это персональное демо с авторизацией ChatGPT.')} ${uiText('Для удалённого CI укажите в команде доступный пайплайну HTTPS-адрес вашего сервера Atlas.')}</span></div>`
      : ''
  const sections = items
    .map(([k, info]) => {
      const part = project.layers[k]
      const endpoint = location.origin + '/api/publish?project=' + encodeURIComponent(id) + '&layer=' + k
      const cmd = [
        'python3 publish.py',
        '--url ' + quote(endpoint),
        '--repository ' + quote(part.repository),
        '-- ' + part.paths.map(quote).join(' '),
      ].join(' \\\n  ')
      return `<section class="panel publish-card api-card" id="${k}">
      <div class="layer-head">${heading(k)}<div class="status-pair">${statusText(info)}</div></div>
      <div class="source-details">${icon('git-branch', 15)}${esc(part.repository)} · ${esc(part.base)}
         <span>${part.paths.map(esc).join(' · ')}</span></div>
      <details class="publish-detail" ${location.hash === '#' + k ? 'open' : ''}>
       <summary>${uiText('Настроить публикацию')} ${icon('chevron-down', 16)}</summary>
       <div class="publish-step">
        ${k === 'tests' ? `<p>${uiText('Этот шаг передаёт описания и привязки автотестов. Результаты запусков загружаются отдельно.')}</p>` : ''}
        <h3>${uiText('1. Сохраните ключ в секрете пайплайна')}</h3>
        <p>${uiText('Передайте его в переменной')} <code>ATLAS_LAYER_TOKEN</code> ${uiText('только в задании этого слоя. Не записывайте ключ в Git.')}</p>
        <div class="key-controls"></div>
       </div>
       <div class="publish-step">
        <h3>${uiText('2. Отправьте файлы из корня репозитория')}</h3>
        <p><button class="download-publisher">${uiText('Скачать publish.py')} ${icon('arrow-down', 14)}</button> ${uiText('· Нужен Python 3. Скрипт берёт ветку, SHA и номер запуска из GitLab CI или GitHub Actions.')}</p>
        ${note}
        ${copyBlock(cmd, uiText('команду'))}
        <p>${uiText('Запускайте шаг для ветки')} <b>${esc(part.base)}</b>${uiText('. Для другой системы CI задайте')} <code>--branch</code>, <code>--commit</code> ${uiText('и возрастающий')} <code>--sequence</code> ${uiText('перед')} <code>--</code>.</p>
        <h3>${uiText('Адрес API для POST')}</h3>${copyBlock(endpoint, uiText('адрес'))}
       </div>
      </details>
    </section>`
    })
    .join('')
  body.innerHTML = `<a class="config-back" href="?manage=project&id=${encodeURIComponent(id)}">${icon('arrow-left', 16)}${uiText('Настройки проекта')}</a>
    <div class="config-row"><h1>${uiText('Публикации слоёв')}</h1>
      ${ready && allowed ? `<a class="primary" href="/?project=${encodeURIComponent(id)}#/">${uiText('Открыть карту')} ${icon('arrow-right', 16)}</a>` : ''}</div>
    <div class="publish-intro"><p><b>${esc(project.title)}</b> · ${failure ? uiText('Не удалось проверить общую модель.') : ready ? uiText('Все слои получены.') : uiText('Карта появится после первой публикации каждого слоя API.')}</p>
      <button class="refresh-status">${icon('refresh-ccw', 15)}${uiText('Обновить')}</button></div>
    ${failure ? `<div class="config-feedback critical">${esc(failure)}</div>` : ''}
    ${direct}${sections}`
  body.querySelector('.refresh-status').onclick = () => location.reload()
  for (const [k] of items) {
    const card = document.getElementById(k)
    keyActions(card, request, project, k)
    card.querySelector('.download-publisher').onclick = async (e) => {
      const btn = e.currentTarget
      try {
        const result = await request('publisher')
        const file = document.createElement('a')
        file.href = URL.createObjectURL(new Blob([result.text], { type: 'text/plain;charset=utf-8' }))
        file.download = 'publish.py'
        file.click()
        setTimeout(() => URL.revokeObjectURL(file.href), 3000)
      } catch (e) {
        btn.textContent = e.message
      }
    }
    if (location.hash === '#' + k) card.scrollIntoView({ block: 'start' })
  }
  body.addEventListener('click', (e) => {
    const button = e.target.closest('.copy-value')
    if (button) copy(button, button.previousElementSibling.textContent)
  })
}
