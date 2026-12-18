"""Exercise the browser's impact model with Atlas DSL and server comparison results."""

import json
from pathlib import Path
import shutil
import subprocess
import unittest

from tools.atlas import load
from tools.service import compare, parse_files

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples"
NODE = shutil.which("node")
PRELUDE = """
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
globalThis.localStorage = {getItem() {}}
globalThis.document = {documentElement: {}, getElementById() {}, querySelector() {}, addEventListener() {}}
const {impactIndex, traceImpact, compareImpact, regressionPlan, exportPlan} = await import('./web/impact-model.js')
const fixture = JSON.parse(readFileSync(0, 'utf8'))
const direct = result => [...result.rows.values()].filter(r => r.kind === 'transition' &&
  r.degree === 'direct').map(r => r.id).sort()
const ids = result => regressionPlan(result).tests.map(row => row.test.id)
"""


@unittest.skipUnless(NODE, "Node.js is required for the browser's impact model")
class ImpactTests(unittest.TestCase):
    def verify(self, program, **fixtures):
        proc = subprocess.run(
            [NODE, "--input-type=module", "-e", PRELUDE + program],
            input=json.dumps(fixtures), text=True, capture_output=True, timeout=15, cwd=ROOT,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_report_handler(self):
        self.verify("""
        const {indexModel} = await import('./web/model.js')
        const {data} = indexModel(fixture.atlas)
        const before = JSON.stringify(data)
        const result = traceImpact(impactIndex({model:data}), 'method:Project.report')
        assert.deepEqual(direct(result), ['Report.absent', 'Report.history', 'Report.show'])
        const reasons = key => result.rows.get(key).reasons.join(' ')
        assert.match(reasons('table:Runs'), /Project.report.*SELECT.*Api → Runs/)
        for (const id of ['Report.reject', 'Report.store']) {
          const key = 'transition:' + id
          assert.equal(result.rows.get(key).degree, 'indirect')
          assert.match(reasons(key), /report_revision/)
          assert.notEqual(result.rows.get(key).handler, 'Project.report')
        }
        for (const key of ['scenario:report_revision','requirement:revision_scope','check:report_revision.fresh'])
          assert.match(reasons(key), /Project.report/)
        assert.deepEqual(ids(result), ['report_by_sha'])
        assert.equal(JSON.stringify(data), before)
        """, atlas=load(DEMO / "atlas"))

    def test_shared_handler(self):
        self.verify("""
        const result = traceImpact(impactIndex({model:fixture.shop}), 'method:add_to_korzina()')
        assert.deepEqual(direct(result), ['Cart.add','Cart.unavailable'])
        assert.equal(result.rows.get('transition:Cart.open').degree, 'indirect')
        assert(result.rows.has('scenario:shopping') && result.rows.has('scenario:sold_out'))
        assert.deepEqual(ids(result), ['add_to_korzina'])
        """, shop=load(DEMO / "storefront"))

    def test_event_cycle(self):
        self.verify("""
        const index = impactIndex({model:fixture.market})
        const event = traceImpact(index, 'event:RefundRequested')
        assert.deepEqual(direct(event), ['Order.late','Order.return_item','Refund.reject','Refund.start'])
        assert.match(event.rows.get('transition:Order.return_item').reasons[0], /RefundRequested ← Order.return_item/)
        assert.match(event.rows.get('transition:Refund.start').reasons[0], /RefundRequested → Refund.start/)
        const result = traceImpact(index, 'method:refunds.start')
        for (const key of ['transition:Order.late','transition:Refund.retry','transition:Refund.settle'])
          assert.equal(result.rows.get(key).degree, 'indirect')
        const tests = ids(result)
        assert(tests.includes('late_money') && tests.includes('retained_balance'))
        assert.equal(tests.length, new Set(tests).size)
        assert(regressionPlan(result).manual.some(item => item.id === 'retry_refund.same_key'))
        // A producer can also consume a downstream event. Exercise an explicit back edge.
        fixture.market.modules.Order.transitions.decline.emit = ['RefundRequested']
        const loop = traceImpact(impactIndex({model:fixture.market}), 'event:RefundRequested')
        assert(loop.rows.has('transition:Order.decline'))
        assert.equal(ids(loop).length, new Set(ids(loop)).size)
        """, market=load(DEMO / "marketplace"))

    def test_file_precision(self):
        self.verify("""
        const change = (model, id, refs) => compareImpact({left:{model}, right:{model},
          changes:[{kind:'sourceFiles', op:'changed', id, before:{refs}, after:{refs}}]})
        const result = change(fixture.atlas, 'tools/service.py', ['code:Report.show'])
        assert.equal(result.rows.get('method:Project.report').degree, 'possible')
        assert.deepEqual(direct(result), [])
        assert.deepEqual(ids(result), ['report_by_sha'])
        assert(!result.rows.has('scenario:save_tests'))
        const artifact = change(fixture.shop, 'backend/goods.java', ['artifact:Catalog:0'])
        assert.equal(artifact.rows.get('transition:Cart.add').degree, 'possible')
        const bindings = fixture.shop.implements
        bindings['Cart.add'].source = 'backend/a.java'
        bindings['Cart.unavailable'].source = 'backend/b.java'
        const sameName = traceImpact(impactIndex({model:fixture.shop}), 'method:add_to_korzina()')
        assert.equal(sameName.rows.get('transition:Cart.add').degree, 'possible')
        assert.equal(sameName.rows.get('transition:Cart.unavailable').degree, 'possible')
        """, atlas=load(DEMO / "atlas"), shop=load(DEMO / "storefront"))

    def test_compare_reversed(self):
        folder = DEMO / "atlas"
        before = parse_files({
            p.relative_to(folder).as_posix(): 'atlas "0.1"\n' if p.parent == folder / "release" else p.read_text(encoding="utf-8")
            for p in folder.rglob("*.atlas")
        } | {"atlas.project.json": (folder / "atlas.project.json").read_text(encoding="utf-8")})[0]
        after = load(folder)
        shop = load(DEMO / "storefront")
        # Keep the test ID but change both its scenario and its marker. Compare
        # just the modified step first, then include the rebind in the review.
        original = shop["tests"]["add_to_korzina"]
        rebound = original | {
            "scenario": "sold_out", "covers": ["unchanged"],
            "marker": original["marker"] | {"end": 73},
            "target": original["target"].replace("35:74", "35:73"),
        }
        route = shop["scenarios"]["shopping"]
        updated = shop | {
            "scenarios": shop["scenarios"] | {
                "shopping": route | {"steps": [route["steps"][0], route["steps"][1] | {"id": "added"}]}
            },
            "tests": {"add_to_korzina": rebound},
        }
        unbound = shop | {"tests": {}}
        self.verify("""
        const left = {model:fixture.before, source:{revision:'v1'}}
        const right = {model:fixture.after, source:{revision:'v2'}}
        const original = JSON.stringify(fixture)
        const added = compareImpact({left,right,changes:fixture.forward})
        assert.deepEqual(ids(added), ['report_by_sha'])
        const removed = compareImpact({left:right,right:left,changes:fixture.reverse})
        for (const key of ['scenario:report_revision','test:report_by_sha']) {
          assert.equal(added.rows.get(key).origin, 'right')
          assert.equal(removed.rows.get(key).origin, 'left')
        }
        assert.deepEqual(ids(removed), [])
        assert.equal(JSON.stringify(fixture), original)
        const source = {project:'storefront', revision:'new'}
        const review = (model, changes) => compareImpact({left:{model:fixture.shop}, right:{model,source}, changes})
        const steps = fixture.rebound.filter(row => row.kind === 'scenarios')
        const oldOnly = review(fixture.updated, steps)
        const key = 'test:add_to_korzina'
        assert.equal(oldOnly.rows.get(key).origin, 'left')
        assert.deepEqual(exportPlan(oldOnly, ['add_to_korzina']).tests, [])
        const both = review(fixture.updated, fixture.rebound)
        const plan = regressionPlan(both)
        assert.equal(plan.tests.length, 1)
        assert.equal(plan.tests[0].item.origin, 'right')
        assert.equal(plan.tests[0].test.scenario, 'sold_out')
        assert.equal(exportPlan(both, ['add_to_korzina']).tests[0].marker.end, 73)
        const orphan = review(fixture.unbound, fixture.deletion)
        assert.deepEqual(ids(orphan), [])
        assert.deepEqual(regressionPlan(orphan).manual.map(row => row.id).sort(), ['shopping.item','shopping.quantity'])
        """, before=before, after=after, forward=compare(before, after), reverse=compare(after, before),
                    shop=shop, updated=updated, unbound=unbound,
                    rebound=compare(shop, updated), deletion=compare(shop, unbound))

    def test_visibility_and_layout(self):
        shop = load(DEMO / "storefront")
        moved = shop | {"placements": {"Catalog": {"id": "Catalog", "x": 20, "y": 45}}}
        self.verify("""
        const left = {model:fixture.shop}, right = {model:fixture.moved}
        assert.equal(compareImpact({left,right,changes:fixture.placements}).rows.size, 0)
        left.source = {access:{code:'none'}, availability:{analysis:'available',code:'hidden',tests:'missing'}}
        const changes = [{kind:'scenarios', id:'shopping', op:'changed'},
          {kind:'tests', id:'add_to_korzina', op:'added'},{kind:'implements', id:'Cart.add', op:'added'}]
        const diff = compareImpact({left,right,changes})
        const disabled = impactIndex(right, {show:{tests:false,code:false}})
        for (const result of [diff, traceImpact(disabled, 'scenario:shopping')]) {
          assert(result.rows.has('check:shopping.item'))
          assert(!result.index.items.has('method:add_to_korzina()'))
          assert(!result.index.items.has('test:add_to_korzina'))
          assert(!result.rows.get('check:shopping.item').gap)
          assert.deepEqual(regressionPlan(result), {tests:[],manual:[]})
          assert.equal(exportPlan(result, ['add_to_korzina']), null)
        }
        """, shop=shop, moved=moved, placements=compare(shop, moved))

    def test_export_selection(self):
        self.verify("""
        const source = {project:'shop', revision:'snapshot', layers:{tests:{sha:'test-side'}}}
        const shop = traceImpact(impactIndex({model:fixture.shop,source}), 'method:add_to_korzina()')
        const plan = exportPlan(shop, ['add_to_korzina','extra','add_to_korzina'])
        assert.equal(plan.project, 'shop')
        assert.equal(plan.revision, 'snapshot')
        assert.equal(plan.testsRevision, 'test-side')
        assert.deepEqual(plan.tests.map(t => t.id), ['add_to_korzina'])
        assert.deepEqual(plan.tests[0].marker, {path:'tests/test_add_to_korzina.py',
          symbol:'test_add_to_korzina', start:35, end:74})
        assert.deepEqual(plan.manual.map(m => m.scenario+'.'+m.check).sort(),
          ['sold_out.unchanged','sold_out.warning'])
        const market = traceImpact(impactIndex({model:fixture.market,source}), 'method:refunds.start')
        const subset = exportPlan(market, ['retained_balance','late_money','late_money','unknown'])
        assert.deepEqual(subset.tests.map(t => t.id).sort(), ['late_money','retained_balance'])
        for (const test of subset.tests) {
          assert.equal(test.marker, null)
          assert.equal(test.target, fixture.market.tests[test.id].target)
        }
        """, shop=load(DEMO / "storefront"), market=load(DEMO / "marketplace"))
