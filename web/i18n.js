import { english } from './english.js'
import { englishMessage } from './errors-en.js'

// Only UI literals use this catalog. Never walk or translate the rendered DOM,
// which also contains untrusted project data, Git messages and source code.
const key = 'atlas.interface.language'
function readLanguage() {
  try {
    return localStorage.getItem(key) === 'en' ? 'en' : 'ru'
  } catch {
    return new URLSearchParams(location.search).get('lang') === 'en' ? 'en' : 'ru'
  }
}
export const language = readLanguage()
export const locale = language === 'en' ? 'en-US' : 'ru-RU'
export const uiText = (message) =>
  language === 'en' && Object.hasOwn(english, message) ? english[message] : message
export const apiError = (message) => (language === 'en' ? englishMessage(message) : message)

export function historyTitle(commit) {
  if (commit.kind === 'redacted') return uiText('Изменения в репозитории')
  if (commit.kind === 'snapshot')
    return uiText('Снимок') + ' · ' + commit.subject.split(' · ').slice(1).join(' · ')
  return commit.subject
}

export function languageControl() {
  const title = language === 'en' ? 'Interface language' : 'Язык интерфейса'
  return `<label class="locale-picker"><span>${title}</span>
    <select aria-label="${title}" data-language>
    <option value="ru" lang="ru" ${language === 'ru' ? 'selected' : ''}>Русский</option>
    <option value="en" lang="en" ${language === 'en' ? 'selected' : ''}>English</option></select></label>`
}

document.documentElement.lang = language
document.getElementById('sidebar')?.setAttribute('aria-label', uiText('Навигация по проекту'))
document.querySelector('.scrim')?.setAttribute('aria-label', uiText('Закрыть навигацию'))
const loader = document.querySelector('main > .loading')
if (loader && language === 'en') loader.textContent = 'Loading project…'
document.addEventListener('change', (event) => {
  if (!event.target.matches('select[data-language]')) return
  const next = event.target.value
  if (next === language || !['ru', 'en'].includes(next)) return
  try {
    localStorage.setItem(key, next)
  } catch {
    const url = new URL(location.href)
    url.searchParams.set('lang', next)
    location.replace(url.href)
    return
  }
  location.reload()
})
