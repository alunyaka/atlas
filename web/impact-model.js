import { uiText } from './i18n.js'

const rank = { direct: 0, indirect: 1, possible: 2 }

function visibility(source, state) {
  const available = (name) => source?.access?.[name] !== 'none' &&
    (!source?.availability || source.availability[name] === 'available')
  const enabled = (name) => (!state?.allowed || state.allowed.has(name)) && state?.show?.[name] !== false
  const scenarios = available('analysis') && enabled('scenarios')
  return {
    scenarios, code: available('code') && enabled('code'),
    tests: scenarios && available('tests') && enabled('tests'),
  }
}

// Work with raw DSL data and with the enriched map without mutating either.
// Edges keep their declared direction even when inspected from the consumer.
export function impactIndex({ model, source = {} }, state, access = visibility(source, state)) {
  const items = new Map(), links = new Map(), tests = new Map()
  function add(kind, id, title = '', fields = {}) {
    const key = kind + ':' + id
    if (!items.has(key)) {
      items.set(key, { key, kind, id, title, ...fields })
      links.set(key, [])
    }
    return items.get(key)
  }
  function connect(from, to, label, type, ref) {
    if (!from || !to) return
    links.get(from.key).push({ target: to, label, type, ref, forward: true })
    links.get(to.key).push({ target: from, label, type, ref, forward: false })
  }
  const component = (id) => items.get('component:' + id) || items.get('table:' + id)
  for (const part of Object.values(model.components || {}))
    add(part.kind === 'table' ? 'table' : 'component', part.id, part.title)
  for (const part of Object.values(model.components || {}))
    if (part.parent) connect(component(part.parent), component(part.id), uiText('Содержит'), 'contains')
  for (const edge of Object.values(model.connections || {}))
    add('connection', edge.id, edge.title, { direction: edge.from + ' → ' + edge.to })
  if (access.code) {
    for (const artifact of Object.values(model.artifacts || {}))
      artifact.files.forEach((path, i) => connect(component(artifact.id), add('file', path), uiText('Файл компонента'),
        'artifact', 'artifact:' + artifact.id + ':' + i))
  }
  for (const trigger of Object.values(model.triggers))
    add('event', trigger.id, trigger.title, { signal: trigger.kind === 'event' })
  for (const mod of Object.values(model.modules)) {
    for (const step of Object.values(mod.transitions)) {
      const id = mod.id + '.' + step.id
      const binding = access.code && model.implements[id]
      const transition = add('transition', id, mod.title, {
        handler: binding?.handler,
        status: access.code ? binding?.status || 'none' : null,
      })
      connect(items.get('event:' + step.on), transition, uiText('Получатель'), 'event')
      for (const event of step.emit || [])
        connect(transition, items.get('event:' + event), uiText('Отправитель'), 'event')
      if (binding?.handler) {
        const method = add('method', binding.handler, '', { files: new Set() })
        if (binding.source) method.files.add(binding.source)
        connect(transition, method, [uiText('Обработчик'), binding.source].filter(Boolean).join(' · '))
      }
      if (binding?.source) connect(transition, add('file', binding.source), uiText('Исходник'), 'source', 'code:' + id)
      if (binding?.at) connect(component(binding.at), transition, uiText('Реализация'))
      for (const key of step.path || []) {
        const path = items.get('connection:' + key)
        const edge = model.connections[key]
        const label = [binding?.calls?.[key] || edge.title, path.direction].join(' · ')
        connect(transition, path, label)
        connect(component(edge.from), transition, label)
        connect(transition, component(edge.to), label)
      }
    }
  }
  if (access.scenarios) {
    for (const route of Object.values(model.scenarios)) {
      const scenario = add('scenario', route.id, route.title)
      for (const step of route.steps) {
        const id = route.use[step.instance] + '.' + step.transition
        connect(scenario, items.get('transition:' + id), uiText('Шаг') + ' ' + step.id)
      }
      for (const [id, title] of Object.entries(route.expects)) {
        const check = add('check', route.id + '.' + id, title, {
          scenario: route.id, check: id, gap: access.tests,
        })
        connect(scenario, check, uiText('Ожидание'))
      }
    }
  }
  for (const rule of Object.values(model.requirements || {})) {
    const requirement = add('requirement', rule.id, rule.title)
    for (const id of rule.transitions) connect(requirement, items.get('transition:' + id), uiText('Переход'))
    if (access.scenarios)
      for (const id of rule.scenarios) connect(requirement, items.get('scenario:' + id), uiText('Сценарий'))
  }
  if (access.tests) {
    for (const test of Object.values(model.tests)) {
      const item = add('test', test.id, test.scenario)
      tests.set(test.id, test)
      connect(item, items.get('scenario:' + test.scenario), uiText('Проверяет сценарий'))
      for (const id of test.covers) {
        const check = items.get('check:' + test.scenario + '.' + id)
        check.gap = false
        connect(item, check, uiText('Проверяет ожидание'))
      }
      const path = test.marker?.path || (test.target.includes('::') && test.target.split('::')[0])
      if (path) connect(item, add('file', path), uiText('Файл теста'), 'test', 'tests:' + test.id)
    }
  }
  return { items, links, tests, component, access, source }
}

function better(candidate, prior) {
  return !prior || rank[candidate.degree] < rank[prior.degree] ||
    (candidate.degree === prior.degree && candidate.reasons.length < prior.reasons.length)
}

// Only event edges can carry a change beyond the first matched transitions.
// Shared steps give context, never a new starting point for unrelated scenarios.
function walk(index, seeds, origin) {
  const rows = new Map(), contexts = new Map(), queue = []
  const adjacent = (item) => index.links.get(item.key)
  function record(row) {
    if (better(row, rows.get(row.key))) rows.set(row.key, row)
    if (row.kind === 'scenario' && better(row, contexts.get(row.id))) contexts.set(row.id, row)
    return row
  }
  function follow(row, edge) {
    const degree = row.degree === 'possible' ? 'possible' : row.reasons.length ? 'indirect' : 'direct'
    const direction = edge.forward ? ' → ' : ' ← '
    const reason = row.id + direction + edge.target.id + ' · ' + edge.label
    return record({ ...edge.target, origin, degree, reasons: [...row.reasons, reason] })
  }
  function start(row, filter) {
    if (row.kind === 'transition') {
      queue.push({ row })
      return
    }
    if (row.kind === 'scenario') return
    const parts = [row], visited = new Set()
    for (const part of parts) {
      if (visited.has(part.key)) continue
      visited.add(part.key)
      const edges = adjacent(part)
      const exactFile = part.kind === 'file' && edges.some((e) => e.type === 'source' && (!filter || filter.has(e.ref)))
      for (const edge of edges) {
        if (part === row && filter && !filter.has(edge.ref)) continue
        if (edge.type === 'contains' && !edge.forward) continue
        if (edge.type === 'artifact' && exactFile) continue
        const next = follow(part, edge)
        if (next.kind === 'transition') queue.push({ row: next })
        else if (edge.type === 'contains' || (part.kind === 'file' && edge.type === 'artifact')) parts.push(next)
        else if (part.kind === 'file' && next.kind === 'test')
          for (const link of adjacent(next)) if (link.target.kind === 'scenario') follow(next, link)
      }
    }
  }
  for (const { item, filter } of seeds) {
    if (!item) continue
    const degree = item.kind === 'file' || item.files?.size > 1 ? 'possible' : 'direct'
    start(record({ ...item, origin, degree, reasons: [] }), filter)
  }
  // Following producers upstream and consumers downstream separately prevents
  // a common publisher from joining independent subscribers. Cycles terminate.
  const visited = new Map()
  for (const { row, direction } of queue) {
    const key = row.key + ':' + direction
    if (!better(row, visited.get(key))) continue
    visited.set(key, row)
    for (const edge of adjacent(row)) {
      const neighbor = follow(row, edge)
      if (edge.type !== 'event' || !neighbor.signal || row.degree === 'possible') continue
      if (direction != null && edge.forward !== direction) continue
      for (const next of adjacent(neighbor)) {
        if (next.forward !== edge.forward || next.target.key === row.key) continue
        queue.push({ row: follow(neighbor, next), direction: edge.forward })
      }
    }
  }
  for (const route of contexts.values()) {
    for (const edge of adjacent(route)) follow(route, edge)
  }
  return rows
}

export function traceImpact(index, key) {
  const rows = walk(index, [{ item: index.items.get(key) }], 'current')
  return { index, rows, key }
}

// A module change represents individual transitions. Diff those declarations
// to avoid attributing a new edge to all unrelated handlers of the module.
function changedItems(index, changes, left) {
  const { access, items, component } = index
  const seeds = new Map()
  const push = (item, filter) => {
    if (item) seeds.set(item.key, { item, filter })
  }
  const kinds = { requirements: 'requirement', connections: 'connection', triggers: 'event',
    scenarios: 'scenario', tests: 'test', implements: 'transition' }
  for (const change of changes) {
    const { id, kind, before, after } = change
    if (change.op === (left ? 'added' : 'removed')) continue
    if (!access.code && ['implements', 'artifacts', 'sourceFiles'].includes(kind)) continue
    if (!access.tests && ['tests', 'testFiles'].includes(kind)) continue
    if (kind === 'modules') {
      for (const [name, step] of Object.entries((left ? before : after).transitions)) {
        const previous = (left ? after : before)?.transitions?.[name]
        if (JSON.stringify(previous) !== JSON.stringify(step))
          push(items.get('transition:' + id + '.' + name))
      }
    } else if (kind === 'sourceFiles' || kind === 'testFiles') {
      const key = 'file:' + id
      push(items.get(key), new Set([...(seeds.get(key)?.filter || []), ...(left ? before : after).refs]))
    } else if (kind === 'components' || kind === 'artifacts') push(component(id))
    else if (Object.hasOwn(kinds, kind)) push(items.get(kinds[kind] + ':' + id))
  }
  return [...seeds.values()]
}

export function compareImpact({ left, right, changes }) {
  const a = visibility(left.source), b = visibility(right.source)
  const shared = { scenarios: a.scenarios && b.scenarios, code: a.code && b.code, tests: a.tests && b.tests }
  const before = impactIndex(left, null, shared)
  const index = impactIndex(right, null, shared)
  const history = walk(before, changedItems(before, changes, true), 'left')
  const current = walk(index, changedItems(index, changes, false), 'right')
  // Show old consumers for deletions. A shorter historical path must never
  // replace a current explanation or qualify a reused test ID for export.
  const rows = new Map([...history, ...current])
  return { index, rows, previous: left.source?.revision, current, history }
}

export function regressionPlan({ index, rows, current = rows, history }) {
  const tests = [], manual = []
  if (index.access.tests) {
    for (const item of current.values()) {
      if (item.kind !== 'test') continue
      const test = index.tests.get(item.id)
      if (test) tests.push({ test, item })
    }
    // A formerly bound expectation may have become a gap on the right.
    for (const item of index.items.values()) {
      if (item.kind !== 'check' || !item.gap) continue
      if (current.has('scenario:' + item.scenario) || history?.get(item.key)?.gap === false) manual.push(item)
    }
  }
  return { tests, manual }
}

export function exportPlan(result, selected) {
  const { source, access } = result.index
  const { project, revision } = source
  if (!access.tests || !project || !revision) return null
  const testsRevision = source.layers?.tests?.sha || revision
  const { tests, manual } = regressionPlan(result)
  const wanted = new Set(selected)
  return {
    version: 1, project, revision, testsRevision,
    tests: tests.filter(({ test }) => wanted.has(test.id))
      .map(({ test }) => ({ id: test.id, target: test.target, marker: test.marker || null })),
    manual: manual.map(({ scenario, check }) => ({ scenario, check })),
  }
}
