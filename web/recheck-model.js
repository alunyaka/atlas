// A recommendation comes from declarations in the two authorized snapshots.
// Neither the outcome of a run nor a changed source file proves a rule has changed.
function index(model) {
  const routes = new Map(), checks = new Map()
  for (const scenario of Object.values(model.scenarios)) {
    for (const step of scenario.steps) {
      const ref = scenario.use[step.instance] + '.' + step.transition
      if (!routes.has(ref)) routes.set(ref, new Set())
      routes.get(ref).add(scenario.id)
    }
    for (const check of Object.keys(scenario.expects)) {
      checks.set(scenario.id + '.' + check, { scenario: scenario.id, check, tests: [] })
    }
  }
  for (const test of Object.values(model.tests))
    for (const check of test.covers) checks.get(test.scenario + '.' + check).tests.push(test.id)

  return (kind, ref, value) => {
    const links = new Map()
    if (!value) return links
    if (kind === 'check') return links.set(ref, checks.get(ref))
    const include = (id, via) => {
      for (const check of Object.keys(model.scenarios[id].expects)) {
        const key = id + '.' + check
        if (!links.has(key)) links.set(key, { ...checks.get(key), via })
      }
    }
    // A requirement may link to scenarios explicitly, or only to transitions.
    // In the former case do not follow a shared transition into an unrelated rule.
    if (kind === 'requirement' && value.scenarios.length) {
      for (const id of value.scenarios) include(id)
    } else {
      for (const edge of kind === 'transition' ? [ref] : value.transitions)
        for (const id of routes.get(edge) || []) include(id, edge)
    }
    return links
  }
}

function related(previous, current) {
  const links = Array.from(current.values(), (link) => ({ ...link, side: 'right' }))
  for (const [key, link] of previous) {
    // Match all three IDs. A reused test ID alone does not establish a current link.
    const now = current.get(key)
    const tests = link.tests.filter((id) => !now?.tests.includes(id))
    if (!now || tests.length) links.push({ ...link, tests, side: 'left' })
  }
  return links
}

const fields = {
  requirement: ['title', 'text', 'scenarios', 'transitions'],
  transition: ['when', 'source', 'target', 'on', 'emit', 'path'],
  check: ['text'],
}
function property(value, key) {
  if (!value || !Object.hasOwn(value, key)) return null
  const field = value[key]
  if (Array.isArray(field) && !field.length) return null
  // Declaration order does not change requirement membership. Path order does matter.
  if (key === 'scenarios' || key === 'transitions') return [...field].sort()
  return field
}

export function recheckChanges({ left, right, changes }) {
  // An absent or restricted side is unknown, never a set of removed tests.
  for (const { source } of [left, right]) {
    for (const layer of ['analysis', 'tests']) {
      if (source?.availability?.[layer] !== 'available' ||
          !['read', 'edit'].includes(source.access?.[layer])) return null
    }
  }
  const previous = index(left.model), current = index(right.model)
  const rows = []
  function add(row, kind, ref, a, b) {
    const differences = []
    for (const key of fields[kind]) {
      const before = property(a, key), after = property(b, key)
      if (JSON.stringify(before) !== JSON.stringify(after)) differences.push({ key, before, after })
    }
    if (!differences.length) return
    const links = related(previous(kind, ref, a), current(kind, ref, b))
    if (!links.length) return
    rows.push({ row, kind, ref, op: !a ? 'added' : !b ? 'removed' : 'changed', differences, links })
  }

  for (const [i, { kind, id, before, after }] of changes.entries()) {
    if (kind === 'requirements') {
      add(i, 'requirement', id, before, after)
    } else if (kind === 'modules' || kind === 'scenarios') {
      const edge = kind === 'modules'
      const a = (edge ? before?.transitions : before?.expects) || {}
      const b = (edge ? after?.transitions : after?.expects) || {}
      const entry = (dict, name) =>
        !Object.hasOwn(dict, name) ? null : edge ? dict[name] : { text: dict[name] }
      for (const name of new Set([...Object.keys(a), ...Object.keys(b)]))
        add(i, edge ? 'transition' : 'check', id + '.' + name, entry(a, name), entry(b, name))
    }
  }
  // Put the most precise cause first, ahead of the broader route or rule.
  const rank = { check: 0, transition: 1, requirement: 2 }
  return rows.sort((a, b) => rank[a.kind] - rank[b.kind])
}
