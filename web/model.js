import { uiText, language } from './i18n.js'
// UI metadata is separate from the model. IDs, relationships and counts come from Atlas.
const appearance = new Map([
  ['Order', ['shopping-bag', 'blue']],
  ['Payment', ['credit-card', 'green']],
  ['Seller', ['store', 'amber']],
  ['Shipment', ['truck', 'violet']],
  ['Refund', ['undo-2', 'pink']],
  ['Intake', ['files', 'blue']],
  ['Triage', ['split', 'amber']],
  ['Work', ['circle-check', 'green']],
  ['Notice', ['monitor', 'violet']],
])
export const icon = (name, size = 18) =>
  `<svg class="icon" width="${size}" height="${size}" aria-hidden="true"><use href="assets/icons.svg#${name}"/></svg>`
export const esc = (text) =>
  String(text)
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;')
export const count = (n, variants) =>
  n +
  ' ' +
  variants[
    language === 'en'
      ? n === 1
        ? 0
        : 2
      : n % 100 >= 11 && n % 100 <= 14
        ? 2
        : n % 10 === 1
          ? 0
          : [2, 3, 4].includes(n % 10)
            ? 1
            : 2
  ]
export const statesLabel = (n) => count(n, [uiText('состояние'), uiText('состояния'), uiText('состояний')])
export const edgesLabel = (n) => count(n, [uiText('переход'), uiText('перехода'), uiText('переходов')])
export const casesLabel = (n) => count(n, [uiText('сценарий'), uiText('сценария'), uiText('сценариев')])
export const stepsLabel = (n) => count(n, [uiText('шаг'), uiText('шага'), uiText('шагов')])
export const theme = (key) => appearance.get(key)?.[1] || 'blue'
export function tile(key, size = 20) {
  return `<span class="tile ${theme(key)}">${icon(appearance.get(key)?.[0] || 'box', size)}</span>`
}
export const button = (action, symbol, label, size = 18) =>
  `<button type="button" class="icon-btn" data-action="${action}" title="${label}" aria-label="${label}">${icon(symbol, size)}</button>`

export function indexModel(data) {
  const tests = Object.values(data.tests)
  const scenarios = Object.values(data.scenarios)
  const modules = Object.values(data.modules)
  const links = new Map()
  const gaps = []
  let total = 0
  for (const mod of modules) {
    mod.edges = Object.values(mod.transitions)
    mod.size = Object.keys(mod.states).length
    mod.ready = mod.edges.filter((t) => data.implements[mod.id + '.' + t.id]?.status === 'done').length
  }
  for (const scenario of scenarios) {
    scenario.tests = tests.filter((t) => t.scenario === scenario.id)
    scenario.checks = Object.entries(scenario.expects).map(([id, title]) => {
      const bound = scenario.tests.filter((t) => t.covers.includes(id))
      if (!bound.length) gaps.push({ scenario, id, title })
      total++
      return { id, title, bound }
    })
    const seen = new Map()
    scenario.steps.forEach((s, i) => {
      const mod = data.modules[scenario.use[s.instance]]
      const edge = mod.transitions[s.transition]
      const via = seen.get(s.via)
      Object.assign(s, { num: i + 1, mod, edge, viaStep: via, ref: mod.id + '.' + edge.id })
      if (via) {
        const key = via.mod.id + '/' + mod.id
        if (!links.has(key))
          links.set(key, { from: via.mod.id, to: mod.id, events: new Set(), scenarios: new Set() })
        links.get(key).events.add(edge.on)
        links.get(key).scenarios.add(scenario)
      }
      seen.set(s.id, s)
    })
  }
  const requirements = Object.values(data.requirements || {})
  const handlers = Object.entries(data.implements)
    .filter(([, binding]) => binding.group || binding.at || binding.meta || binding.extensions?.length)
    .map(([id, binding]) => ({ id, title: binding.handler || id, group: binding.group || [binding.module] }))
  return {
    data,
    tests,
    scenarios,
    modules,
    links,
    gaps,
    total,
    requirements,
    handlers,
    ready: total - gaps.length,
  }
}
