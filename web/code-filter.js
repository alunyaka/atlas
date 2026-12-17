import { locale, uiText } from './i18n.js'
import { esc, icon } from './model.js'
import { visible } from './trace.js'

// Infer languages from declared paths only. Never fetch the contents to build the index.
const suffixes = {
  'C++': 'cpp cxx cc c++ hpp hxx hh h++ ipp tpp inl',
  'C#': 'cs csx',
  C: 'c',
  'C/C++': 'h',
  CSS: 'css',
  SCSS: 'scss',
  Sass: 'sass',
  Less: 'less',
  JavaScript: 'js jsx mjs cjs',
  TypeScript: 'ts tsx mts cts',
  HTML: 'html htm',
  Vue: 'vue',
  Svelte: 'svelte',
  Java: 'java',
  Kotlin: 'kt kts',
  Scala: 'scala sc',
  Swift: 'swift',
  'Objective-C': 'm mm',
  Dart: 'dart',
  Go: 'go',
  Rust: 'rs',
  Python: 'py pyi pyw',
  Ruby: 'rb',
  PHP: 'php phtml',
  SQL: 'sql',
  Shell: 'sh bash zsh',
  PowerShell: 'ps1 psm1',
  'F#': 'fs fsx fsi',
  Lua: 'lua',
  R: 'r',
  XML: 'xml',
  JSON: 'json jsonc',
  YAML: 'yml yaml',
}
const languages = new Map(
  Object.entries(suffixes).flatMap(([name, list]) => list.split(' ').map((ext) => ['.' + ext, name])),
)

function codeFiles(model) {
  const files = new Map()
  function add(path, node, ref, key) {
    if (!path) return
    const ext = path.match(/\.[^./]+$/)?.[0].toLowerCase() || ''
    if (!files.has(path)) {
      const language = languages.get(ext) || uiText('Не определён')
      files.set(path, { path, ext, language, nodes: new Set(), refs: new Set() })
    }
    const file = files.get(path)
    if (node) file.nodes.add(node)
    if (ref) file.refs.add(ref)
    if (model.source?.sources?.[key] === path) file.source ||= key
  }
  for (const [id, artifact] of Object.entries(model.data.artifacts || {})) {
    artifact.files?.forEach((path, i) => add(path, id, null, `artifact:${id}:${i}`))
  }
  for (const [ref, binding] of Object.entries(model.data.implements || {})) {
    add(binding.source, binding.at, ref, 'code:' + ref)
  }
  return [...files.values()].sort((a, b) => a.path.localeCompare(b.path))
}

function counts(files, field) {
  const totals = new Map()
  for (const file of files) totals.set(file[field], (totals.get(file[field]) || 0) + 1)
  return [...totals].sort(([a, x], [b, y]) => y - x || a.localeCompare(b))
}

export function languageSummary(model) {
  if (!visible(model, 'code')) return ''
  const files = codeFiles(model)
  if (!files.length) return ''
  const items = counts(files, 'language')
  const colors = ['#336ce8', '#008978', '#8a59ce', '#dc7426', '#d04986', '#40899d', '#758448']
  const color = (i) => colors[i % colors.length]
  const percent = new Intl.NumberFormat(locale, {
    style: 'percent',
    maximumFractionDigits: 1,
  })
  return `<section class="cf-summary panel">
    <div><h2>${uiText('Языки кода')}</h2><span>${uiText('Уникальных файлов в модели ·')} ${files.length}</span></div>
    <div class="cf-bar" aria-hidden="true">${items
      .map(([, n], i) => `<i style="flex:${n};background:${color(i)}"></i>`)
      .join('')}</div>
    <ul>${items
      .map(
        ([name, n], i) =>
          `<li><i style="background:${color(i)}"></i><b>${esc(name)}</b> ${percent.format(n / files.length)} <span>(${n})</span></li>`,
      )
      .join('')}</ul>
  </section>`
}

export function codeFilterButton(model) {
  if (!visible(model, 'code')) return ''
  return `<button type="button" class="cf-button" data-code-filter title="${uiText('Фильтр кода')}"
    aria-label="${uiText('Фильтр кода')}" aria-haspopup="dialog" aria-controls="code-filters" aria-expanded="false">
    <svg class="icon" width="16" height="16" viewBox="0 0 24 24" aria-hidden="true">
      <path d="M3 4h18l-7 9v6l-4 2v-8z"/>
    </svg><span hidden></span></button>`
}

function options(files, field, title) {
  return `<fieldset><legend>${title}</legend><div>${counts(files, field)
    .map(
      ([name, n]) =>
        `<label><input type="checkbox" name="${field}" value="${esc(name)}">
      ${esc(name || uiText('Без расширения'))} <span>${n}</span></label>`,
    )
    .join('')}</div></fieldset>`
}

function result(file, model, onMap) {
  const destinations = []
  for (const id of file.nodes) {
    const node = model.data.components?.[id]
    if (!node) continue
    const label = icon('crosshair', 13) + esc(node.title)
    destinations.push(
      onMap
        ? `<button type="button" data-code-node="${esc(id)}">${label}</button>`
        : `<a href="#/architecture?zoom=2&amp;node=${encodeURIComponent(id)}">${label}</a>`,
    )
  }
  const handlers = new Map()
  for (const ref of file.refs) {
    const name = model.data.implements[ref].handler || ref
    if (!handlers.has(name)) handlers.set(name, [])
    handlers.get(name).push(ref)
  }
  for (const [name, refs] of handlers) {
    if (refs.length > 1) destinations.push(`<code>${esc(name)}</code>`)
    for (const ref of refs) {
      destinations.push(`<a href="#/module/${esc(ref.replace('.', '/'))}" title="${esc(ref)}">
        ${icon('arrow-up-right', 13)}${esc(refs.length > 1 ? ref : name)}</a>`)
    }
  }
  const source = file.source
    ? `<button type="button" class="icon-btn open-source" data-open-source="${esc(file.source)}"
        title="${uiText('Открыть исходный код')}" aria-label="${uiText('Открыть исходный код ·')} ${esc(file.path)}">${icon('code-xml', 16)}</button>`
    : ''
  return `<li><div><code>${esc(file.path)}</code>${source}</div>
    <div><span>${esc(file.language)}</span>${destinations.join('')}</div></li>`
}

// Mark matches without removing graph geometry or hiding other layers.
function markMap(main, model, matches) {
  const nodes = new Set(matches.flatMap((f) => [...f.nodes]))
  const refs = new Set(matches.flatMap((f) => [...f.refs]))
  const paths = new Set(matches.map((f) => f.path))
  for (const [ref, binding] of Object.entries(model.data.implements || {})) {
    if (!binding.source && nodes.has(binding.at)) refs.add(ref)
  }
  for (const id of nodes) {
    const owner = model.data.components?.[id]?.parent
    if (owner) nodes.add(owner)
  }
  const modules = new Set([...refs].map((ref) => ref.split('.')[0]))
  const mark = (el, yes) => {
    el.dataset.codeMatch = yes ? 'yes' : 'no'
  }
  for (const el of main.querySelectorAll('.am-board [data-node]')) mark(el, nodes.has(el.dataset.node))
  for (const el of main.querySelectorAll('[data-code-path]')) mark(el, paths.has(el.dataset.codePath))
  for (const el of main.querySelectorAll('.am-method[data-refs]'))
    mark(
      el,
      el.dataset.refs.split(' ').some((ref) => refs.has(ref)),
    )
  for (const el of main.querySelectorAll('[data-module]')) {
    const mod = model.data.modules?.[el.dataset.module]
    const usesNode = mod?.edges?.some((edge) =>
      edge.path?.some((id) => {
        const link = model.data.connections?.[id]
        if (!link) return false
        return nodes.has(link.from) || nodes.has(link.to)
      }),
    )
    mark(el, modules.has(el.dataset.module) || usesNode)
  }
}

export function mountCodeFilter(main, model, focusNode) {
  const toggle = main.querySelector('[data-code-filter]')
  if (!toggle || !visible(model, 'code')) return () => {}
  const files = codeFiles(model)
  const roots = main.querySelector('.am-roots')
  const overlay = main.querySelector('[data-overlay="code"], [data-layer="status"]')
  const panel = document.createElement('section')
  panel.className = 'cf-panel'
  panel.hidden = true
  panel.id = 'code-filters'
  panel.setAttribute('role', 'dialog')
  panel.setAttribute('aria-labelledby', 'cf-title')
  panel.innerHTML = `<div class="cf-heading"><h2 id="cf-title">${uiText('Фильтр кода')}</h2>
    <button type="button" data-cf-reset>${uiText('Сбросить')}</button>
    <button type="button" class="icon-btn" data-cf-close aria-label="${uiText('Закрыть')}">${icon('x', 16)}</button></div>
    ${files.length ? options(files, 'language', uiText('Языки')) + options(files, 'ext', uiText('Расширения')) : ''}
    <div class="cf-total" role="status"></div><ul class="cf-results"></ul>`
  main.append(panel)
  const counter = toggle.querySelector('span')
  const reset = panel.querySelector('[data-cf-reset]')
  const results = panel.querySelector('.cf-results')
  const status = panel.querySelector('.cf-total')
  let matches, active

  function refresh() {
    const selected = (key) =>
      [...panel.querySelectorAll(`input[name="${key}"]:checked`)].map((el) => el.value)
    const langs = selected('language'),
      extensions = selected('ext')
    const size = langs.length + extensions.length
    toggle.disabled = Boolean(overlay && !overlay.checked)
    active = !toggle.disabled && size > 0
    main.classList.toggle('code-filter-active', active)
    counter.hidden = !active
    counter.textContent = size
    reset.disabled = !size
    matches = files.filter(
      ({ language, ext }) =>
        (!langs.length || langs.includes(language)) && (!extensions.length || extensions.includes(ext)),
    )
    if (active) markMap(main, model, matches)
    else for (const el of main.querySelectorAll('[data-code-match]')) delete el.dataset.codeMatch
    if (toggle.disabled) close()
    if (!panel.hidden) renderResults()
  }

  function renderResults() {
    status.textContent = files.length
      ? `${uiText('Файлы ·')} ${matches.length} ${uiText('из')} ${files.length}`
      : uiText('В модели нет путей к файлам кода')
    results.innerHTML =
      matches.map((file) => result(file, model, roots)).join('') ||
      (files.length ? `<li>${uiText('Нет совпадений. Измените язык или расширение.')}</li>` : '')
  }

  function place() {
    if (panel.hidden) return
    const box = toggle.getBoundingClientRect()
    const right = Math.max(8, window.innerWidth - box.right - 130)
    panel.style.right = Math.min(right, window.innerWidth - panel.offsetWidth - 8) + 'px'
    panel.style.top = box.bottom + 7 + 'px'
    panel.style.maxHeight = Math.max(130, window.innerHeight - box.bottom - 20) + 'px'
  }
  function close(focus = false) {
    panel.hidden = true
    toggle.setAttribute('aria-expanded', 'false')
    if (focus) toggle.focus({ preventScroll: true })
  }
  function outside(event) {
    if (!panel.hidden && !panel.contains(event.target) && !toggle.contains(event.target)) close()
  }
  function keyboard(event) {
    if (panel.hidden || event.key !== 'Escape') return
    event.stopPropagation()
    close(true)
  }
  function openNode(id) {
    if (focusNode?.(id)) return
    const button = [...roots.querySelectorAll('[data-node]')].find((el) => el.dataset.node === id)
    if (!button) return
    const range = main.querySelector('.am-zoom input')
    if (range && range.valueAsNumber < 2) {
      range.value = 2
      range.dispatchEvent(new Event('input'))
    }
    button.click()
    button.focus({ preventScroll: true })
    button.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  }
  const controller = new AbortController()
  const { signal } = controller
  toggle.addEventListener(
    'click',
    () => {
      if (!panel.hidden) return close()
      toggle.setAttribute('aria-expanded', 'true')
      panel.hidden = false
      renderResults()
      place()
      panel.scrollTop = 0
      const first = panel.querySelector('input') || panel.querySelector('[data-cf-close]')
      first.focus({ preventScroll: true })
    },
    { signal },
  )
  panel.addEventListener(
    'click',
    (event) => {
      const button = event.target.closest('button, a')
      if (!button) return
      if (button === reset) {
        for (const el of panel.querySelectorAll('input:checked')) el.checked = false
        refresh()
        panel.scrollTop = 0
        panel.querySelector('input')?.focus({ preventScroll: true })
        return
      }
      close(true)
      if (button.dataset.codeNode) openNode(button.dataset.codeNode)
    },
    { signal },
  )
  panel.addEventListener('change', refresh, { signal })
  overlay?.addEventListener('change', refresh, { signal })
  document.addEventListener('pointerdown', outside, { signal })
  document.addEventListener('focusin', outside, { signal })
  document.addEventListener('keydown', keyboard, { capture: true, signal })
  window.addEventListener('resize', place, { signal })
  main.addEventListener('scroll', () => {
    if (panel.hidden) return
    // A scroll queued by the browser while focusing the toggle may arrive
    // after its click. Keep the menu attached until the anchor leaves view.
    if (toggle.getBoundingClientRect().bottom < main.getBoundingClientRect().top) close()
    else place()
  }, { signal })
  const observer = new MutationObserver(() => {
    if (active) markMap(main, model, matches)
  })
  if (roots) observer.observe(roots, { childList: true })
  refresh()
  const node = new URLSearchParams(location.hash.split('?')[1]).get('node')
  if (roots && node && !toggle.disabled) openNode(node)
  return () => {
    controller.abort()
    observer.disconnect()
    close()
    counter.hidden = true
    for (const el of main.querySelectorAll('[data-code-match]')) delete el.dataset.codeMatch
    main.classList.remove('code-filter-active')
    panel.remove()
  }
}
