// Only count objects declared in this snapshot. A check belongs to its scenario,
// not to an individual call. Sibling scopes may therefore overlap.
const filesOf = (data, id) => data.artifacts[id]?.files || []
const values = Object.values
const layers = {
  done: 'code', coverage: 'tests', inventory: 'analysis', runs: 'tests',
  defects: 'code', churn: 'code', freshness: 'code',
}
function availability(source, layer) {
  const mode = source.availability?.[layer]
  if (mode === 'invalid' || mode === 'missing') return 'unknown'
  return source.access?.[layer] === 'none' || mode === 'hidden' ? 'hidden' : null
}
function reportFor(source) {
  return source.revision && source.report?.revision === source.revision ? source.report : null
}

export function createRiskIndex(model, architecture) {
  const { data, source = {} } = model
  const report = !availability(source, 'tests') && reportFor(source)
  const runs = new Map((report?.results || []).map(row => [row.test, row.status]))
  const scopes = new Map()
  const refs = new Set(model.modules.flatMap(m => m.edges.map(edge => m.id + '.' + edge.id)))
  const allFiles = new Set(values(data.artifacts).flatMap(item => item.files || []))
  for (const link of values(data.implements)) if (link.source) allFiles.add(link.source)

  function scope(id) {
    if (scopes.has(id)) return scopes.get(id)
    const node = id && architecture.nodes.get(id)
    const transitions = node ? new Set(node.refs) : new Set(refs)
    const files = node ? new Set() : allFiles
    function include(part) {
      for (const ref of part.refs) transitions.add(ref)
      for (const file of filesOf(data, part.id)) files.add(file)
      for (const file of part.files) files.add(file)
      for (const child of part.children) include(child)
    }
    if (node) include(node)
    const scenarios = model.scenarios.filter(s => !node || s.steps.some(step => transitions.has(step.ref)))
    const scenarioIds = new Set(scenarios.map(s => s.id))
    const rules = new Set(model.requirements.filter(r => !node || r.transitions.some(t => transitions.has(t)) ||
      r.scenarios.some(s => scenarioIds.has(s))).map(r => r.id))
    const checks = scenarios.flatMap(s => s.checks.map(c => ({
      id: s.id + '.' + c.id, scenario: s.id, check: c.id, text: c.title,
      critical: s.priority === 'critical', covered: !!c.bound.length,
    })))
    const tests = model.tests.filter(t => scenarioIds.has(t.scenario))
    const result = { node, transitions, files, rules, checks, tests }
    scopes.set(id, result)
    return result
  }
  return { source, model, scope, runs, report }
}

export function riskMetric(index, kind, id, { show = {}, period = 0 } = {}) {
  const { model, source, runs, report } = index
  const layer = layers[kind]
  const access = availability(source, layer)
  const off = show[layer] === false
  const result = { kind, layer, n: null, total: null, critical: [], rows: [] }
  if (access || off) return { ...result, reason: access || 'disabled' }
  const { node, transitions, checks, tests, files, rules } = index.scope(id)
  // The global critical indicator remains independent of the active measure.
  if (!availability(source, 'tests') && show.tests !== false)
    result.critical = checks.filter(c => c.critical && !c.covered)
  const finish = (n, total, rows, extra = {}) =>
    ({ ...result, n, total, rows, ...extra })
  const unavailable = (reason = 'unknown', extra = {}) => ({ ...result, reason, ...extra })
  if (kind === 'coverage') {
    if (!checks.length) return unavailable('empty')
    const gaps = checks.filter(c => !c.covered)
    return finish(checks.length - gaps.length, checks.length, [...gaps, ...checks.filter(c => c.covered)])
  }
  if (kind === 'done') {
    if (!transitions.size) return unavailable('empty')
    const rows = [...transitions].map(ref => ({ ref, status: model.data.implements[ref]?.status || 'missing' }))
    const missing = rows.filter(r => r.status === 'missing').length
    rows.sort((a,b) => Number(a.status === 'done') - Number(b.status === 'done'))
    return finish(rows.filter(row => row.status === 'done').length, rows.length, rows, { missing })
  }
  if (kind === 'runs') {
    if (!tests.length) return unavailable('empty')
    const statuses = { passed: 0, failed: 0, incomplete: 0, skipped: 0, unknown: 0 }
    const rows = tests.map(t => {
      const status = runs.get(t.id) || 'unknown'
      statuses[status]++
      return { id: t.id, status }
    })
    rows.sort((a,b) => Number(a.status === 'passed') - Number(b.status === 'passed'))
    if (!report) return unavailable('unknown', { statuses, tests: tests.length })
    return finish(statuses.passed, rows.length, rows, { statuses, report })
  }

  const evidence = source.evidence?.[kind]
  if (!evidence) return unavailable()
  result.evidence = evidence
  if (kind === 'inventory') {
    // A feature with no rule cannot be localized. Keep it in the overall count.
    const rows = evidence.features.filter(f => !node || f.requirements?.some(key => rules.has(key)))
    if (!rows.length) return unavailable('unlocated')
    rows.sort((a,b) => Number(!!b.gap) - Number(!!a.gap))
    return finish(rows.filter(f => f.requirements?.length).length, rows.length, rows)
  }
  if (kind === 'defects') {
    if (!transitions.size) return unavailable('empty')
    const severity = { critical: 0, high: 0, medium: 0, low: 0 }
    const rows = evidence.items.filter(d => transitions.has(d.transition))
    for (const row of rows) severity[row.severity]++
    const order = Object.keys(severity)
    rows.sort((a,b) => order.indexOf(a.severity) - order.indexOf(b.severity))
    return finish(rows.length, new Set(rows.map(r => r.transition)).size, rows, { severity })
  }
  const churn = kind === 'churn'
  if (churn) result.period = evidence.periods[period] || evidence.periods[0]
  const group = churn ? result.period : evidence
  if (!files.size) return unavailable('empty')
  const rows = group.files.filter(r => files.has(r.path))
  const unmeasured = files.size - rows.length
  if (!rows.length) return unavailable('unknown', { unmeasured })
  const weight = row => churn ? row.changes : Number(row.changed)
  rows.sort((a,b) => weight(b) - weight(a))
  return finish(rows.reduce((sum, r) => sum + weight(r), 0), rows.length, rows, { unmeasured })
}

function releaseSummary({ model, source }) {
  const covered = new Set(values(model.tests).flatMap(t => t.covers.map(c => t.scenario + '.' + c)))
  const gaps = []
  let total = 0
  for (const scenario of values(model.scenarios)) {
    for (const [check, text] of Object.entries(scenario.expects)) {
      total++
      const id = scenario.id + '.' + check
      if (!covered.has(id) && scenario.priority === 'critical')
        gaps.push({ id, scenario: scenario.id, check, text })
    }
  }
  return { total, covered: covered.size, gaps, report: reportFor(source) }
}

// Input consists of two raw, server-authorized snapshots. Keep version IDs intact.
export function compareRisks({ left, right }) {
  if ([left, right].some(v => availability(v.source, 'tests') || availability(v.source, 'analysis'))) return null
  const before = releaseSummary(left)
  const after = releaseSummary(right)
  const wasCovered = new Set(values(left.model.tests).flatMap(t => t.covers.map(c => t.scenario + '.' + c)))
  const gains = new Map()
  for (const test of values(right.model.tests)) {
    for (const check of test.covers) {
      const id = test.scenario + '.' + check
      if (wasCovered.has(id)) continue
      if (!gains.has(id)) gains.set(id, { id, scenario: test.scenario, check, tests: [] })
      gains.get(id).tests.push(test.id)
    }
  }
  return {
    gains: [...gains.values()],
    before, after, delta: after.covered - before.covered, gaps: after.gaps,
    added: Object.keys(right.model.tests).filter(key => !Object.hasOwn(left.model.tests, key)),
    removed: Object.keys(left.model.tests).filter(key => !Object.hasOwn(right.model.tests, key)),
  }
}
