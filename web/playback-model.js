// Return only presentation data. Indexed DSL objects carry references to code,
// other tests and their routes, even when one of the map layers is switched off.
const label = ({id, title}) => ({id, title})

function playbackFrames(model, index, scenario, codeVisible) {
  const {modules, triggers} = model.data
  const states = new Map()
  for (const [instance, id] of Object.entries(scenario.use)) {
    const mod = modules[id]
    states.set(instance, {instance, module: label(mod), state: label(mod.states[mod.initial])})
  }
  return index.routes.get(scenario.id).map(({step, path}) => {
    const {id, num, ref, instance, mod, edge} = step
    const participant = states.get(instance)
    const after = label(mod.states[edge.target])
    // Replace the one participant instead of mutating any earlier snapshot.
    states.set(instance, {...participant, state: after})
    const calls = []
    if (codeVisible) {
      for (const link of path) {
        const name = link.refs.get(ref)
        if (name) calls.push({
          id: link.id, number: num + '.' + (calls.length + 1), label: name,
          from: label(link.source), to: label(link.target),
        })
      }
    }
    const alternatives = index.flows.alternatives(step).map(other => ({
      scenario: other.scenario.id, title: other.scenario.title, step: other.step.id,
      when: other.edge.when, after: label(other.mod.states[other.edge.target]),
    }))
    return {
      id, num, ref, instance, module: participant.module,
      action: triggers[edge.on].title, when: edge.when,
      before: participant.state, after, states: [...states.values()],
      emit: edge.emit.map(event => label(triggers[event])),
      via: step.viaStep?.num ?? null, previous: index.flows.steps.get(step).previous ?? null,
      actor: path[0]?.source.kind === 'actor' ? label(path[0].source) : null,
      hasPath: path.length > 0, calls, alternatives,
    }
  })
}

// The server records an ordered prefix of step IDs and a set of confirmed
// expectations. Neither supplies actual calls, their timing or state changes.
function playbackReport(source, scenario, test, codeVisible) {
  const {revision, report} = source
  if (typeof revision !== 'string' || !/^[0-9a-f]{40}(?:[0-9a-f]{24})?$/.test(revision) ||
      report?.revision !== revision || !Array.isArray(report.results)) return null
  const results = report.results.filter(result => result?.test === test.id)
  if (results.length !== 1) return null
  const {status, steps, checks, outcomes = {}} = results[0]
  if (!['passed', 'failed', 'skipped', 'incomplete'].includes(status)) return null
  if (!Array.isArray(steps) || steps.length > scenario.steps.length ||
      !steps.every((id, i) => id === scenario.steps[i].id)) return null
  if (!Array.isArray(checks) || new Set(checks).size !== checks.length ||
      !checks.every(id => test.covers.includes(id))) return null
  if (!outcomes || typeof outcomes !== 'object' || Array.isArray(outcomes)) return null
  const verified = []
  for (const [id, outcome] of Object.entries(outcomes)) {
    if (!test.covers.includes(id) || !['passed','failed','skipped'].includes(outcome) ||
        checks.includes(id) !== (outcome === 'passed')) return null
    verified.push({id, status:outcome})
  }
  const partial = steps.length < scenario.steps.length
  if (status === 'passed' && (partial || checks.length !== test.covers.length)) return null
  return {
    revision, environment: report.environment, created: report.created, test: test.id,
    ...(codeVisible && results[0].trace?.scenario === scenario.id ? {hasTrace: true} : {}),
    status, partial, outcomes:verified, steps: [...steps], checks: [...checks],
  }
}

export function createPlayback(model, index, scenario, test, show = {}) {
  const source = model.source || {}
  const visible = layer => source.access?.[layer] !== 'none' &&
    (!source.availability || source.availability[layer] === 'available')
  const active = show.scenarios !== false && visible('analysis') &&
    model.scenarios.find(item => item.id === scenario?.id)
  const codeVisible = !!active && show.code !== false && visible('code')
  const testsVisible = !!active && show.tests !== false && visible('tests')
  if (!active) return {
    scenario: null, test: null, codeVisible, testsVisible, frames: [], checks: [], coverage: null, report: null,
  }
  const selected = testsVisible && active.tests.find(item => item.id === test?.id)
  const checks = active.checks.map(({id, title, bound}) => {
    let kind = 'hidden'
    if (testsVisible) {
      if (!bound.length) kind = 'missing'
      else if (!selected) kind = 'bound'
      else kind = bound.includes(selected) ? 'selected' : 'other'
    }
    return {id, title, kind}
  })
  return {
    scenario: label(active), test: selected ? {id: selected.id} : null, codeVisible, testsVisible,
    frames: playbackFrames(model, index, active, codeVisible), checks,
    coverage: testsVisible ? {
      covered: checks.filter(item => item.kind !== 'missing').length,
      selected: checks.filter(item => item.kind === 'selected').length,
      total: checks.length,
    } : null,
    report: selected ? playbackReport(source, active, selected, codeVisible) : null,
  }
}
