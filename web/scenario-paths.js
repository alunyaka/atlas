// The same transition can appear several times in different scenarios or attempts.
export function flowIndex(data) {
  const routes = new Map()
  const uses = new Map()
  const steps = new Map()
  const start = new Map()
  for (const scenario of Object.values(data.scenarios)) {
    // Match only actions after the same prefix. Returning to the initial state
    // does not turn a subsequent attempt into an alternative to the first step.
    let prefix = start
    const instances = new Map()
    const attempts = new Map()
    const positions = new Map()
    const rows = scenario.steps.map((step, i) => {
      const mod = data.modules[scenario.use[step.instance]]
      const edge = mod.transitions[step.transition]
      const ref = mod.id + '.' + edge.id
      if (!instances.has(step.instance)) instances.set(step.instance, i)
      const command = [instances.get(step.instance), mod.id, edge.source, edge.on].join('/')
      const action = command + '/' + (positions.get(step.via) ?? '')
      if (!prefix.has(action)) prefix.set(action, new Map())
      const options = prefix.get(action)
      const row = { scenario, step, mod, edge, ref, number: i + 1, options }
      steps.set(step, row)
      if (!step.via) {
        row.previous = attempts.get(command)
        attempts.set(command, row.number)
      }
      if (!options.has(ref)) options.set(ref, { rows: [], next: new Map() })
      options.get(ref).rows.push(row)
      prefix = options.get(ref).next
      positions.set(step.id, i)
      if (!uses.has(ref)) uses.set(ref, [])
      uses.get(ref).push(row)
      return row
    })
    routes.set(scenario.id, rows)
  }
  function alternatives(step) {
    const row = steps.get(step)
    if (!row || row.options.size === 1) return []
    return Array.from(row.options, ([ref, option]) => ref === row.ref ? [] : option.rows).flat()
  }
  return { routes, uses, steps, alternatives }
}
