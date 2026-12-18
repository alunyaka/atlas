"""Compare the browser's recommendations with real model changes from Helpdesk."""

from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess
import unittest

from tools.atlas import load
from tools.service import compare

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which("node")
PROGRAM = """
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { recheckChanges } from './web/recheck-model.js'
const data = JSON.parse(readFileSync(0, 'utf8'))
const {left, right} = data
const rows = () => recheckChanges(data)
const reason = ref => rows().find(row => row.ref === ref)
const tests = row => [...new Set(row.links.flatMap(link => link.tests))].sort()
const reverse = () => recheckChanges({left:right, right:left, changes:data.changes.map(
  row => ({...row, before:row.after, after:row.before})
)})
"""


@unittest.skipUnless(NODE, "Node.js is required for the browser's recheck model")
class RecheckTests(unittest.TestCase):
    def setUp(self):
        self.before = load(ROOT / "examples/helpdesk/atlas")
        self.after = deepcopy(self.before)

    def verify(self, assertions):
        def side(model):
            return {"model": model, "source": {
                "access": {"analysis": "read", "tests": "read", "code": "read"},
                "availability": {"analysis": "available", "tests": "available", "code": "available"},
            }}

        data = {"left": side(self.before), "right": side(self.after), "changes": compare(self.before, self.after)}
        result = subprocess.run(
            [NODE, "--input-type=module", "-e", PROGRAM + assertions],
            input=json.dumps(data), text=True, capture_output=True, timeout=15, cwd=ROOT,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_deadline(self):
        self.after["requirements"]["deadline"]["text"] = "Эскалация на 45-й минуте"
        self.after["modules"]["Work"]["transitions"]["escalate"]["when"] = "Прошло 45 минут"
        self.after["scenarios"]["sla_boundary"]["expects"]["on_time"] = "Передано на 45-й минуте"
        self.verify("""
        const before = JSON.stringify(data)
        assert.equal(rows().length, 3)
        assert.deepEqual(tests(reason('deadline')), ['duplicate', 'timeout'])
        const step = reason('Work.escalate')
        assert.deepEqual(step.differences, [
          {key:'when', before:'С регистрации прошло 30 минут или больше', after:'Прошло 45 минут'}
        ])
        assert.deepEqual(tests(step), ['duplicate', 'timeout', 'unauthorized'])
        assert(!step.links.some(link => link.scenario === 'routine_case'))
        assert.deepEqual(reason('sla_boundary.on_time').links, [
          {scenario:'sla_boundary', check:'on_time', tests:['timeout'], side:'right'}
        ])
        const result = rows()
        assert.equal(JSON.stringify(data), before)
        for (const status of ['passed', 'failed']) {
          right.source.report = {results:[{test:'timeout',status}]}
          left.source.access.code = 'none'
          left.source.availability.code = 'hidden'
          assert.deepEqual(rows(), result)
        }
        """)

    def test_routes(self):
        for model in (self.before, self.after):
            rule = model["requirements"]["deadline"]
            rule["scenarios"] = []
            rule["transitions"] = ["Work.ignore"]
            name = model["scenarios"]["delayed_timer"]
            name["steps"].append(dict(name["steps"][-1], id="again"))
        self.after["requirements"]["deadline"]["text"] = "Повтор не создаёт уведомление"
        self.after["modules"]["Work"]["transitions"]["ignore"]["emit"] = ["Escalated"]
        self.verify("""
        assert.equal(rows().length, 2)
        for (const ref of ['deadline', 'Work.ignore']) {
          const links = reason(ref).links
          assert.deepEqual(links.map(link => link.check), ['late','once'])
          assert(links.every(link => link.via === 'Work.ignore' && link.scenario === 'delayed_timer'))
          assert.deepEqual(tests(reason(ref)), ['duplicate'])
        }
        """)

    def test_previous(self):
        for model in (self.before, self.after):
            # An expectation ID is local to the scenario, unlike the test ID.
            model["scenarios"]["delayed_timer"]["expects"]["before"] = "Ещё не передано"
            model["tests"]["duplicate"]["covers"].append("before")
        checks = self.after["scenarios"]["sla_boundary"]["expects"]
        del checks["on_time"]
        checks["before"] = "На 44-й минуте заявку ещё не передали"
        checks["assigned"] = "На 45-й минуте назначен дежурный"
        checks["alert"] = "Отправлено уведомление"
        self.after["tests"]["timeout"]["covers"] = ["assigned"]
        self.verify("""
        const check = id => reason('sla_boundary.' + id)
        assert.equal(rows().length, 4)
        assert.equal(check('on_time').op, 'removed')
        assert.deepEqual(check('on_time').links.map(x=>[x.side,x.tests]), [['left',['timeout']]])
        assert.deepEqual(check('before').links.map(x=>[x.side,x.tests]), [['right',[]],['left',['timeout']]])
        assert.deepEqual(check('assigned').links.map(x=>[x.side,x.tests]), [['right',['timeout']]])
        assert.equal(check('alert').op, 'added')
        assert.deepEqual(check('alert').links.map(x=>[x.side,x.tests]), [['right',[]]])
        const reversed = reverse().find(row => row.ref === 'sla_boundary.on_time')
        assert.equal(reversed.op, 'added')
        assert.deepEqual(reversed.links.map(x=>[x.side,x.tests]), [['right',['timeout']]])
        """)

    def test_unavailable(self):
        self.after["requirements"]["deadline"]["text"] = "45 минут"
        self.verify("""
        assert.equal(rows().length, 1)
        for (const {source} of [left, right]) {
          for (const key of ['analysis','tests']) {
            for (const value of ['missing','invalid','hidden',undefined]) {
              source.availability[key] = value
              assert.equal(rows(), null)
            }
            source.availability[key] = 'available'
            source.access[key] = 'none'
            assert.equal(rows(), null)
            delete source.access[key]
            assert.equal(rows(), null)
            source.access[key] = 'read'
          }
        }
        """)

    def test_unrelated(self):
        rule = self.after["requirements"]["deadline"]
        rule["scenarios"].reverse()
        rule["transitions"].reverse()
        rule.update(annotation="Комментарий", group=["Поддержка"])
        self.after["modules"]["Work"]["title"] = "Заявки"
        self.after["scenarios"]["sla_boundary"]["title"] = "Таймер"
        self.after["tests"]["timeout"]["covers"] = ["on_time"]
        self.verify("""
        data.changes.push({kind:'testFiles', op:'changed', id:'tests/test_flow.py'})
        assert.deepEqual(rows(), [])
        """)
