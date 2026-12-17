// Compute the graph from stable IDs in both versions. The server already
// excludes changes in missing and unauthorized layers.
function dependencies(model) {
  const edges = new Map()
  for (const scenario of Object.values(model.scenarios)) {
    const seen = new Map()
    for (const step of scenario.steps) {
      const to = scenario.use[step.instance]
      const from = seen.get(step.via)
      if (from) {
        const id = from + '/' + to
        if (!edges.has(id)) edges.set(id, { id, from, to, events: new Set(), scenarios: new Set() })
        const edge = model.modules[to].transitions[step.transition]
        edges.get(id).events.add(model.triggers[edge.on].title)
        edges.get(id).scenarios.add(scenario.id)
      }
      seen.set(step.id, to)
    }
  }
  return Object.fromEntries(
    [...edges].map(([id, e]) => [
      id,
      {
        ...e,
        events: [...e.events].sort(),
        scenarios: [...e.scenarios].sort(),
        title: [...e.events].sort().join(', '),
      },
    ]),
  )
}

const both = (a, b) => [...new Set([...Object.keys(a), ...Object.keys(b)])]
const own = (dict, key) => (Object.hasOwn(dict, key) ? dict[key] : null)
export function changesForMap({ left, right, changes }) {
  const before = dependencies(left.model)
  const after = dependencies(right.model)
  const connections = []
  for (const id of both(before, after)) {
    const a = before[id],
      b = after[id]
    const op = !a ? 'added' : !b ? 'removed' : JSON.stringify(a) !== JSON.stringify(b) ? 'changed' : ''
    if (op) connections.push({ id, kind: 'dependencies', op, before: a, after: b })
  }
  return { left, right, changes: [...changes, ...connections], dependencies: [before, after] }
}

export function projectChanges(data, kind, onlyChanged) {
  const { left, right, changes } = data
  const isHla = kind === 'components'
  const linkKind = isHla ? 'connections' : 'dependencies'
  const a = left.model[kind],
    b = right.model[kind]
  const [beforeLinks, afterLinks] = isHla
    ? [left.model.connections, right.model.connections]
    : data.dependencies
  const groups = new Map()
  function track(id, index) {
    if (!groups.has(id)) groups.set(id, new Set())
    groups.get(id).add(index)
  }
  for (const [i, row] of changes.entries()) {
    if (row.kind === kind || row.kind === linkKind) track(row.kind + '/' + row.id, i)
    if (isHla && (row.kind === 'artifacts' || row.kind === 'placements')) track(kind + '/' + row.id, i)
    if (row.kind === 'sourceFiles') {
      for (const [view, version] of [
        [left, row.before],
        [right, row.after],
      ]) {
        for (const ref of version.refs) {
          const [type, id] = ref.split(':')
          if (type === 'artifact' && isHla) track(kind + '/' + id, i)
          if (type === 'code') {
            const binding = view.model.implements[id]
            const owner = isHla ? binding?.at : binding?.module
            if (owner) track(kind + '/' + owner, i)
          }
        }
      }
    }
    if (row.kind === 'implements') {
      for (const binding of [row.before, row.after]) {
        if (!binding) continue
        const owner = isHla ? binding.at : binding.module
        if (owner) track(kind + '/' + owner, i)
        if (isHla) for (const id of Object.keys(binding.calls || {})) track(linkKind + '/' + id, i)
      }
    }
  }
  function decorate(type, id, object) {
    const rows = [...(groups.get(type + '/' + id) || [])]
    const direct = rows.find((i) => changes[i].kind === type)
    return {
      ...object,
      id,
      type,
      rows,
      op: direct !== undefined ? changes[direct].op : rows.length ? 'changed' : '',
    }
  }
  // Draw parallel links with the same status as one line. Keep all their
  // individual records available from the line label and the list.
  const bundles = new Map()
  for (const id of both(beforeLinks, afterLinks)) {
    const previous = own(beforeLinks, id),
      next = own(afterLinks, id)
    const edge = decorate(linkKind, id, next || previous)
    if (onlyChanged && !edge.op) continue
    const key = [edge.from, edge.to, edge.op].join('/')
    if (!bundles.has(key)) bundles.set(key, { ...edge, rows: [], links: [] })
    const bundle = bundles.get(key)
    bundle.links.push(edge)
    bundle.rows.push(...edge.rows)
    if (previous && next && (previous.from !== next.from || previous.to !== next.to)) {
      bundles.set('previous/' + id, { ...edge, ...previous, previous: true, links: [previous] })
    }
  }
  const edges = [...bundles.values()]
  const endpoints = new Set(edges.flatMap((e) => [e.from, e.to]))
  const nodes = both(a, b)
    .map((id) => decorate(kind, id, own(b, id) || a[id]))
    .filter((n) => !onlyChanged || n.op || endpoints.has(n.id))
  return { nodes, edges }
}
