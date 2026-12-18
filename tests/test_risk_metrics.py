"""Check map metrics using the same web code and DSL data as the application."""

import json
import shutil
import subprocess
import unittest
from pathlib import Path

from tools.atlas import load

ROOT = Path(__file__).resolve().parents[1]
PRELUDE = """
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
globalThis.localStorage = {getItem: () => null}
globalThis.document = {documentElement:{},getElementById(){},addEventListener(){},querySelector(){}}
const { indexModel } = await import('./web/model.js')
const { architectureIndex } = await import('./web/architecture-model.js')
const { createRiskIndex, riskMetric, compareRisks } = await import('./web/risk-model.js')

const raw = JSON.parse(readFileSync(0, 'utf8'))
const source = {revision: 'a'.repeat(40), access: {analysis: 'read', tests: 'read', code: 'read'}}
function scope(data = raw, version = source) {
  const model = indexModel(structuredClone(data))
  model.source = structuredClone(version)
  const index = createRiskIndex(model, architectureIndex(model))
  return (kind, id, options) => riskMetric(index, kind, id, options)
}
const pair = value => [value.n, value.total]
"""


@unittest.skipUnless(shutil.which("node"), "Node.js is required for map metrics")
class RiskMetricsTests(unittest.TestCase):
    def evaluate(self, program, project="storefront"):
        run = subprocess.run(
            ["node", "--input-type=module", "-e", PRELUDE + program],
            input=json.dumps(load(ROOT / "examples" / project)), text=True, cwd=ROOT,
            capture_output=True, timeout=20,
        )
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_distinct_objects(self):
        self.evaluate("""
        const step = raw.scenarios.shopping.steps[0]
        raw.scenarios.shopping.steps.push({...step, id:'repeat'})
        raw.tests.again = {...raw.tests.add_to_korzina, id:'again'}
        const metric = scope()
        for (const node of [null, 'Market', 'Backend', 'Catalog']) {
          assert.deepEqual(pair(metric('coverage', node)), [2, 4])
          assert.deepEqual(pair(metric('done', node)), [2, 3])
        }
        assert.deepEqual(pair(metric('coverage', 'Basket')), [2, 2])
        const before = {source, model:raw}
        const after = structuredClone(before)
        after.model.tests.extra = {...raw.tests.again, id:'extra'}
        assert.equal(compareRisks({left:before,right:after}).delta, 0)
        delete raw.implements['Cart.open']
        const incomplete = scope()('done')
        assert.equal(incomplete.missing, 1)
        assert.deepEqual(pair(incomplete), [1, 3])
        """)

    def test_no_evidence_is_not_zero(self):
        self.evaluate("""
        source.report = {revision: 'b'.repeat(40), results:[{test:'add_to_korzina',status:'passed'}]}
        assert.equal(scope()('runs').reason,'unknown')
        assert.equal(scope()('defects').reason,'unknown')
        assert.equal(scope()('coverage', null, {show:{tests:false}}).reason,'disabled')
        const guest = {...source, access:{tests:'none', code:'none'}}
        const restricted = scope(raw,guest)
        for (const kind of ['done','coverage','runs','defects','churn','freshness']) {
          const result = restricted(kind)
          assert.equal(result.reason,'hidden')
          assert.equal(result.n, null)
          assert.equal(result.total, null)
        }
        assert.equal(compareRisks({left:{source:guest,model:raw},right:{source,model:raw}}), null)
        raw.tests = {}
        assert.deepEqual(pair(scope()('coverage')), [0,4])
        raw.scenarios.shopping.expects = {}
        assert.equal(scope()('coverage','Basket').reason,'empty')
        source.evidence = {defects:{source:'Tracker',items:[]}}
        assert.equal(scope()('defects').n,0)
        """)

    def test_results_and_critical_gap(self):
        self.evaluate("""
        delete raw.tests.qa_commit_audit // demo-v2.0, before the audit check was added
        const keys = Object.keys(raw.tests).filter(k => k !== 'qa_commit')
        source.report = {revision:source.revision, results:[
          {test:'qa_commit',status:'passed'}, {test:keys[0],status:'failed'},
          {test:keys[1],status:'skipped'}, {test:keys[2],status:'incomplete'}
        ]}
        const read = scope()
        const result = read('runs')
        assert.deepEqual(result.statuses,{passed:1,failed:1,incomplete:1,skipped:1,unknown:keys.length-3})
        assert.deepEqual(pair(result), [1,keys.length+1])
        assert.ok(read('coverage','Server').critical.some(row => row.id === 'save_tests.audit'))
        const before = {model:structuredClone(raw), source}
        delete before.model.scenarios.report_revision
        delete before.model.tests.report_by_sha
        const diff = compareRisks({left:before,right:{source, model:raw}})
        assert.equal(diff.delta, 4)
        assert.deepEqual(diff.added, ['report_by_sha'])
        assert.ok(diff.gaps.some(row => row.id === 'save_tests.audit'))
        """, "atlas")

    def test_evidence_by_area(self):
        self.evaluate("""
        const path = 'backend/goods.java'
        source.evidence = {
          inventory:{source:'Shop',features:[{id:'stock',requirements:['check_stock']},{id:'other',gap:'missing'}]},
          defects:{source:'Tracker',items:[{id:'SHOP-1',severity:'high',transition:'Cart.unavailable'}]},
          churn:{source:'Git',periods:[
            {from:'2026-01-01',to:'2026-01-31',partial:true,files:[{path,changes:7}]},
            {from:'2025-12-01',to:'2025-12-31',partial:false,files:[{path,changes:0}]}]},
          freshness:{source:'Team',files:[{path,changed:true,reviewed:'2026-01-01'}]}
        }
        const metric = scope()
        assert.deepEqual(pair(metric('inventory')),[1,2])
        assert.deepEqual(pair(metric('inventory','Catalog')),[1,1])
        assert.equal(metric('defects','Catalog').n,1)
        assert.equal(metric('defects','Basket').n,0)
        assert.deepEqual(pair(metric('freshness','Backend')),[1,1])
        assert.equal(metric('freshness','Web').reason,'unknown')
        const january = metric('churn','Catalog')
        assert.equal(january.period.partial,true)
        assert.equal(january.n,7)
        const december = metric('churn','Backend',{period:1})
        assert.deepEqual(pair(december),[0,1])
        assert.equal(december.period.partial,false)
        assert.equal(metric('churn','Web').reason,'unknown')
        """)
