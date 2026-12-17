"""Playback against actual DSL projects, using the application's map and flow indices."""

import json
import shutil
import subprocess
import unittest
from pathlib import Path

from tools.atlas import load

ROOT = Path(__file__).resolve().parents[1]
PRELUDE = """
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
globalThis.localStorage = {getItem() {}}
globalThis.document = {documentElement:{},getElementById(){},addEventListener(){},querySelector(){}}
const {indexModel} = await import('./web/model.js')
const {architectureIndex} = await import('./web/architecture-model.js')
const {createPlayback} = await import('./web/playback-model.js')
const projects = JSON.parse(readFileSync(0, 'utf8'))
function freeze(item) {
  if (!item || typeof item !== 'object' || Object.isFrozen(item)) return item
  Object.freeze(item)
  for (const child of Object.values(item)) freeze(child)
  return item
}
for (const [name, raw] of Object.entries(projects)) {
  const model = indexModel(raw)
  projects[name] = {model, index:architectureIndex(model)}
  freeze(model.data)
}
const revision = 'a'.repeat(40)
function play(project, scenario, test, source = {}, show = {}) {
  const {model, index} = projects[project]
  const version = freeze({revision, ...source})
  return createPlayback({...model, source:version}, index,
    model.data.scenarios[scenario], model.data.tests[test], show)
}
const route = ['login','protected','create','open','denied','save','retry']
const bound = ['scope','denied','published','conflict']
const complete = {test:'qa_commit', status:'passed', steps:route, checks:bound}
const run = (row = complete) => ({
  revision, created:'2026-03-30T14:00:00Z', environment:'CI-fixture', results:[row]
})
const commit = (source, show) => play('atlas','save_tests','qa_commit',source,show)
"""


@unittest.skipUnless(shutil.which("node"), "Node.js is required for playback")
class PlaybackTests(unittest.TestCase):
    def evaluate(self, program, *projects):
        data = {name: load(ROOT / "examples" / name) for name in projects}
        run = subprocess.run(
            ["node", "--input-type=module", "-e", PRELUDE + program],
            input=json.dumps(data), text=True, cwd=ROOT, capture_output=True, timeout=20,
        )
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_save_frames(self):
        self.evaluate("""
        const data = commit()
        assert.deepEqual(data.frames.map(frame => frame.id), route)
        const [denied, save, retry] = data.frames.slice(4)
        assert.match(denied.when, /403/)
        assert.match(retry.when, /409/)
        assert.deepEqual([denied,save,retry].flatMap(f => f.calls.map(c => [c.id,c.number,c.label])), [
          ['commit','5.1','POST /api/commit'],
          ['commit','6.1','POST /api/commit'], ['push','6.2','git push'],
          ['commit','7.1','POST /api/commit'],
        ])
        assert.deepEqual([denied,save,retry].map(f => [f.before.id,f.after.id]), [
          ['Working','Working'], ['Working','Saved'], ['Saved','Unchanged'],
        ])
        assert.deepEqual(save.emit.map(event => event.id), ['Committed'])
        assert.equal(save.actor.id, 'Member')
        assert.equal(save.calls[1].to.id, 'Origin')
        assert.equal(save.states.find(item => item.instance === 'branch').state.id, 'Saved')
        assert.deepEqual(data.coverage, {selected:4, covered:4, total:5})
        assert.deepEqual(data.checks.filter(c => c.kind === 'selected').map(c => c.id), bound)
        assert.deepEqual(data.checks.filter(c => c.kind === 'missing').map(c => c.id), ['audit'])
        assert.deepEqual(commit(), data)
        """, "atlas")

    def test_independent_instances(self):
        self.evaluate("""
        const {frames} = play('marketplace','split_delivery','both_sellers')
        const step = id => frames.find(frame => frame.id === id)
        const state = (id, name) => step(id).states.find(s => s.instance === name).state.id
        assert.equal(step('pay').num, 2)
        assert.equal(step('pack_a').via, 2)
        assert.equal(step('pack_b').via, 2)
        assert.equal(step('pack_b').previous, null)
        assert.equal(state('pack_a','seller_a'), 'Packed')
        assert.equal(state('pack_a','seller_b'), 'Waiting')
        assert.equal(state('pack_b','seller_b'), 'Packed')
        assert.equal(step('deliver_b').via, null)
        assert.equal(state('first','parcel_a'), 'Transit')
        assert.equal(state('first','parcel_b'), 'Delivered')
        assert.equal(state('first','o'), 'Partial')
        assert.equal(state('finish','o'), 'Delivered')
        assert.equal(state('pay','seller_a'), 'Waiting')
        assert.equal(state('pay','seller_b'), 'Waiting')
        """, "marketplace")

    def test_alternatives(self):
        self.evaluate("""
        const branch = id => play('storefront',id,'add_to_korzina')
        const shopping = branch('shopping')
        assert.deepEqual(shopping.frames[0].alternatives, [])
        const choices = shopping.frames[1].alternatives
        assert.equal(choices.length, 1)
        const option = choices[0]
        assert.equal(option.scenario, 'sold_out')
        assert.equal(option.step, 'refuse')
        assert.equal(option.after.id, 'SoldOut')
        const other = branch(option.scenario)
        assert.equal(other.test, null)
        assert.equal(other.report, null)
        assert.equal(other.frames[1].when, option.when)
        assert.deepEqual(other.checks.map(c => c.id), ['unchanged','warning'])
        assert.deepEqual(other.coverage, {selected:0,covered:0,total:2})
        assert.equal(other.frames[1].alternatives[0].step, 'put')
        assert.deepEqual(branch('shopping'), shopping)
        const [denied, save] = commit().frames.slice(4)
        assert.equal(denied.previous, null)
        assert.equal(save.previous, denied.num)
        assert.deepEqual(denied.alternatives, [])
        assert.deepEqual(save.alternatives, [])
        """, "atlas", "storefront")

    def test_layer_visibility(self):
        self.evaluate("""
        const report = run()
        for (const hidden of [commit({report,access:{tests:'none',code:'none'}}),
          commit({report},{tests:false,code:false}),
          commit({report,availability:{analysis:'available',tests:'missing',code:'invalid'}})]) {
          assert.equal(hidden.test, null)
          assert.equal(hidden.coverage, null)
          assert.equal(hidden.report, null)
          assert(hidden.checks.every(c => c.kind === 'hidden'))
          assert(hidden.frames.every(f => f.calls.length === 0))
          assert.equal(hidden.frames[5].after.id, 'Saved')
          assert.doesNotMatch(JSON.stringify(hidden), /qa_commit|git push|POST |CI-fixture|6[.]2/)
        }
        assert.equal(commit({report}, {code:false}).report.test, 'qa_commit')
        assert.equal(commit({report}, {tests:false}).frames[5].calls.length, 2)
        assert.deepEqual(commit({report}, {scenarios:false}).frames, [])
        const plain = play('marketplace','partial_refund','returned_amount')
        assert(plain.frames.every(f => !f.hasPath && f.actor === null && f.calls.length === 0))
        assert.deepEqual(plain.checks.map(c => c.kind), ['selected','other'])
        const unselected = play('marketplace','partial_refund',null)
        assert.deepEqual(unselected.checks.map(c => c.kind), ['bound','bound'])
        assert.deepEqual(unselected.coverage, {selected:0, covered:2, total:2})
        """, "atlas", "marketplace")

    def test_report_identity(self):
        self.evaluate("""
        const report = run()
        const actual = commit({report}).report
        assert.equal(actual.revision, revision)
        assert.equal(actual.test, 'qa_commit')
        assert.equal(actual.status, 'passed')
        assert.equal(actual.partial, false)
        assert.deepEqual(actual.steps, route)
        assert.deepEqual(actual.checks, bound)
        assert.equal(commit({report,revision:'b'.repeat(40)}).report, null)
        assert.equal(commit({report,revision:null}).report, null)
        assert.equal(commit({report:{...report,revision:null},revision:null}).report, null)
        assert.equal(commit({report:{...report,revision:'main'},revision:'main'}).report, null)
        assert.equal(play('atlas','save_tests',null,{report}).report, null)
        const invalid = [
          {test:'report_by_sha'}, {test:null}, {status:'unknown'},
          {status:'failed',steps:['login','save']}, {status:'failed',checks:['audit']},
          {status:'failed',checks:['scope','scope']}, {steps:route.slice(0,5)}, {checks:['scope']},
        ]
        for (const change of invalid) {
          assert.equal(commit({report:run({...complete,...change})}).report, null)
        }
        assert.equal(commit({report:{...report,results:[complete,complete]}}).report, null)
        """, "atlas")

    def test_partial_report(self):
        self.evaluate("""
        const steps = route.slice(0,5)
        const row = {test:'qa_commit', status:'failed', steps, checks:['scope']}
        const partial = commit({report:run(row)})
        assert.equal(partial.report.partial, true)
        assert.deepEqual(partial.report.steps, steps)
        assert.equal(partial.report.steps.at(-1), 'denied')
        assert.deepEqual(partial.report.checks, ['scope'])
        assert.deepEqual(commit({report:run({...row,checks:[]})}).report.checks, [])
        assert.equal(partial.frames[partial.report.steps.length].id, 'save')
        assert.deepEqual(partial.coverage, {selected:4,covered:4,total:5})
        const empty = commit({report:run({...row, status:'skipped',steps:[],checks:[]})}).report
        assert.equal(empty.status, 'skipped')
        assert.equal(empty.partial, true)
        assert.deepEqual(empty.steps, [])
        assert.deepEqual(empty.checks, [])
        assert.equal(commit().report, null)
        assert.equal(commit({report:{...run(),results:[]}}).report, null)
        """, "atlas")
