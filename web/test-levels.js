import { uiText } from './i18n.js'

export const levelLabels = {
  '': uiText('Не указан'),
  unit: uiText('Модульный'),
  integration: uiText('Интеграционный'),
  e2e: uiText('Сквозной'),
}

export function levelSelect(selected = '') {
  return `<label>${uiText('Уровень теста')}<select name="level">
    ${Object.entries(levelLabels).map(([key, name]) =>
      `<option value="${key}" ${key === selected ? 'selected' : ''}>${name}</option>`).join('')}
  </select></label>`
}
