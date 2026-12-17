// Components describe containment. A path belongs to a transition, so the same
// architecture can be traversed in different orders by different scenarios.
export function architectureIndex(model) {
  const { components, connections, artifacts, implements: implementations } = model.data
  const nodes = new Map(
    Object.values(components).map((component) => [
      component.id,
      {
        ...component,
        children: [],
        refs: new Set(),
        scenarios: new Set(),
        actions: new Map(),
        methods: new Map(),
        files: new Set(artifacts[component.id]?.files),
        technology: artifacts[component.id]?.technology,
      },
    ]),
  )
  const roots = []
  for (const node of nodes.values()) {
    node.owner = nodes.get(node.parent)
    if (node.owner) node.owner.children.push(node)
    else roots.push(node)
  }
  const links = Object.values(connections).map((edge) => ({
    ...edge,
    source: nodes.get(edge.from),
    target: nodes.get(edge.to),
    refs: new Map(),
  }))
  const byID = new Map(links.map((link) => [link.id, link]))
  for (const { source, target } of links) {
    if (source.kind === 'actor') (target.owner || target).entry = true
  }
  const paths = new Map()
  for (const mod of model.modules) {
    for (const edge of mod.edges) {
      const ref = mod.id + '.' + edge.id
      const binding = implementations[ref]
      const path = (edge.path || []).map((id) => byID.get(id))
      paths.set(ref, path)
      const at = nodes.get(binding?.at)
      if (at) {
        at.refs.add(ref)
        if (binding.source) at.files.add(binding.source)
        if (binding.handler) at.methods.set(ref, binding.handler)
      }
      for (const link of path) {
        link.refs.set(ref, binding?.calls?.[link.id])
        for (const endpoint of [link.source, link.target]) {
          for (let part = endpoint; part; part = part.owner) part.refs.add(ref)
        }
        if (link.source.kind === 'actor') link.target.actions.set(ref, model.data.triggers[edge.on].title)
      }
    }
  }
  const routes = new Map()
  const branches = new Map()
  for (const scenario of model.scenarios) {
    const route = scenario.steps.map((step) => ({ step, path: paths.get(step.ref) }))
    for (const { step } of route) {
      const key = [step.mod.id, step.edge.source, step.edge.on].join('/')
      if (!branches.has(key)) branches.set(key, [])
      branches.get(key).push({ scenario, step })
    }
    routes.set(scenario.id, route)
    const involved = new Set(route.flatMap(({ path }) => path.flatMap((link) => [link.source, link.target])))
    for (const node of involved) {
      for (let part = node; part; part = part.owner) {
        if (part.scenarios.has(scenario)) break
        part.scenarios.add(scenario)
      }
    }
  }
  function alternatives(step, current) {
    const key = [step.mod.id, step.edge.source, step.edge.on].join('/')
    const results = new Map()
    for (const item of branches.get(key) || []) {
      if (item.step.ref !== step.ref && item.scenario !== current)
        results.set(item.scenario, item.step.edge.when)
    }
    return results
  }
  return { nodes, roots, links, routes, alternatives }
}

function ancestor(node, level) {
  while (node.owner && (level === 0 || (level === 1 && node.kind === 'table'))) node = node.owner
  return node
}

// Project every endpoint onto its nearest visible ancestor. Collapse parallel
// edges while retaining the ordered, unmerged trace in index.routes.
export function projectArchitecture(index, level, refs) {
  const bundles = new Map()
  for (const link of index.links) {
    const source = ancestor(link.source, level)
    const target = ancestor(link.target, level)
    if (source === target && (source !== link.source || target !== link.target)) continue
    const id = source.id + '/' + target.id + (level === 3 ? '/' + link.id : '')
    if (!bundles.has(id))
      bundles.set(id, { source, target, links: [], active: false, calls: new Set(), allCalls: new Set() })
    const bundle = bundles.get(id)
    bundle.links.push(link)
    for (const [ref, call] of link.refs) {
      if (refs.has(ref)) bundle.active = true
      if (call) {
        bundle.allCalls.add(call)
        if (refs.has(ref)) bundle.calls.add(call)
      }
    }
  }
  return [...bundles.values()]
}
