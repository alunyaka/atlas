import { uiText } from './i18n.js'
import { esc, icon } from './model.js'

// Keep this independent of model lookup. Each button belongs to the object
// already visible in its layer, including the editor's draft preview.
export function annotationButton(item) {
  if (!item?.annotation && !item?.link) return ''
  const label = item.title || item.handler || item.id || item.transition
  const payload = JSON.stringify([item.annotation, item.link])
  return `<button class="annotation-btn" type="button" aria-expanded="false" aria-haspopup="dialog"
    title="${uiText('Аннотация')}" aria-label="${uiText('Аннотация')}${label ? ' · ' + esc(label) : ''}" data-annotation="${esc(payload)}">
    <svg class="icon" aria-hidden="true" width="16" height="16" viewBox="0 0 24 24">
      <path d="M7 3.5h10a4 4 0 0 1 4 4v7a4 4 0 0 1-4 4H9l-6 3v-14a4 4 0 0 1 4-4Z"/>
      <path d="M8 9h8m-8 4h5"/>
    </svg>
  </button>`
}

export function withAnnotation(html, item) {
  const button = annotationButton(item)
  return button ? `<div class="annotation-row">${html}${button}</div>` : html
}

function externalLink(value) {
  // Recheck the protocol with the browser's own URL parser before setting href.
  if (!/^https?:\/\/[^/\\?#]/i.test(value) || /[\s\\\p{Cc}\p{Cf}]/u.test(value)) return ''
  try {
    const url = new URL(value)
    if (!url.hostname || url.username || url.password) return ''
    return `<a href="${esc(url.href)}" target="_blank" rel="noopener noreferrer">
      ${icon('external-link', 15)}<span dir="ltr">${esc(value)}</span></a>`
  } catch {
    return ''
  }
}

// Place a single panel outside scrollable inspectors and transformed map nodes.
let current
function closeAnnotation(restoreFocus = false) {
  if (!current) return
  const { button, panel, listeners } = current
  current = null
  listeners.abort()
  panel.remove()
  button.removeAttribute('aria-controls')
  button.setAttribute('aria-expanded', 'false')
  if (restoreFocus) button.focus({ preventScroll: true })
}

function toggleAnnotation(button) {
  const wasOpen = current?.button === button
  closeAnnotation(wasOpen)
  if (wasOpen) return
  const [text, url] = JSON.parse(button.dataset.annotation)
  const panel = document.createElement('aside')
  panel.id = 'atlas-annotation'
  panel.className = 'annotation-popover'
  panel.setAttribute('role', 'dialog')
  panel.setAttribute('aria-label', button.getAttribute('aria-label'))
  panel.innerHTML = `<div><strong>${uiText('Аннотация')}</strong>
    <button class="icon-btn" type="button" aria-label="${uiText('Закрыть аннотацию')}">${icon('x', 16)}</button></div>
    ${text ? '<p dir="auto">' + esc(text) + '</p>' : ''}
    ${url ? externalLink(url) : ''}`
  document.body.append(panel)
  const rect = button.getBoundingClientRect()
  const left = Math.min(innerWidth - panel.offsetWidth - 10, rect.x + rect.width / 2 - panel.offsetWidth / 2)
  const top =
    rect.bottom + panel.offsetHeight + 16 <= innerHeight ? rect.bottom + 6 : rect.y - panel.offsetHeight - 6
  panel.style.left = Math.max(10, left) + 'px'
  panel.style.top = Math.max(10, top) + 'px'
  button.setAttribute('aria-controls', panel.id)
  button.setAttribute('aria-expanded', 'true')

  const close = panel.querySelector('button')
  close.onclick = () => closeAnnotation(true)
  close.focus({ preventScroll: true })
  const listeners = new AbortController()
  current = { button, panel, listeners }
  const options = { signal: listeners.signal, capture: true }
  function dismiss(event) {
    if (panel.contains(event.target) || button.contains(event.target)) return
    // Scrolling a button into view can dispatch its scroll event after the click.
    if (event.type === 'scroll') {
      const now = button.getBoundingClientRect()
      if (now.top === rect.top && now.left === rect.left) return
    }
    closeAnnotation()
  }
  document.addEventListener('pointerdown', dismiss, options)
  document.addEventListener('focusin', dismiss, options)
  document.addEventListener('scroll', dismiss, options)
  window.addEventListener('resize', () => closeAnnotation(), options)
  window.addEventListener('hashchange', () => closeAnnotation(), options)
  document.addEventListener(
    'keydown',
    (event) => {
      if (event.key !== 'Escape') return
      event.stopPropagation()
      event.preventDefault()
      closeAnnotation(true)
    },
    options,
  )
}

if (typeof document !== 'undefined') {
  document.addEventListener('click', (event) => {
    const button = event.target.closest('button[data-annotation]')
    if (button) toggleAnnotation(button)
  })
}
