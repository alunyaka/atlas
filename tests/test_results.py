"""Проверка отчёта отдельным процессом pytest, включая реальные сбои и пропуски."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.atlas import load
from tools.service import check_run


ROOT = Path(__file__).resolve().parents[1]
PILOT = ROOT / "examples" / "helpdesk"
SHA = "1234567890" * 4


class PilotTests(unittest.TestCase):
    def test_requirements_and_tests_cover_the_pilot(self):
        model = load(PILOT / "atlas")
        modules = model["modules"]
        transitions = {f"{m}.{t}" for m, mod in modules.items() for t in mod["transitions"]}
        requirements = model["requirements"].values()
        self.assertEqual({name for r in requirements for name in r["transitions"]}, transitions)
        self.assertEqual({name for r in requirements for name in r["scenarios"]}, set(model["scenarios"]))
        self.assertEqual(set(model["implements"]), transitions)
        for test in model["tests"].values():
            scenario = model["scenarios"][test["scenario"]]
            self.assertEqual(set(test["covers"]), set(scenario["expects"]))


@unittest.skipUnless(importlib.util.find_spec("pytest"), "Установите pytest 8 для проверки плагина")
class ResultsTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name) / "pilot"
        shutil.copytree(PILOT, self.project, ignore=shutil.ignore_patterns(
            ".git", ".venv", "artifacts", "__pycache__", ".pytest_cache"
        ))
        self.report = self.project / "artifacts" / "run.json"
        self.tests = self.project / "tests" / "test_flow.py"

    def run_pytest(self, *args, expected=0, sha=SHA):
        cmd = [sys.executable, "-m", "pytest", "-q", "-p", "tools.pytest_atlas",
               "--atlas-model", "atlas", "--atlas-environment", "ci",
               "--atlas-report", str(self.report), *args]
        if sha is not None:
            cmd.extend(["--atlas-revision", sha])
        env = dict(os.environ, PYTHONPATH=str(ROOT), PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
                   PYTEST_ADDOPTS="", PYTHONDONTWRITEBYTECODE="1")
        proc = subprocess.run(cmd, capture_output=True, text=True, cwd=self.project, env=env)
        self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
        if expected == 4:
            self.assertFalse(self.report.exists())
            return
        return json.loads(self.report.read_text(encoding="utf-8"))

    @unittest.skipUnless(shutil.which("git"), "Нужен Git")
    def test_pilot_reports_the_tested_commit_and_actual_steps(self):
        def git(*args):
            return subprocess.check_output(["git", *args], cwd=self.project, text=True).strip()

        git("init", "-q")
        git("add", ".")
        git("-c", "user.email=ci@example.invalid", "-c", "user.name=CI", "commit", "-qm", "pilot")
        data = self.run_pytest(sha=None)
        self.assertEqual(data["revision"], git("rev-parse", "HEAD"))
        self.assertEqual(data["environment"], "ci")
        self.assertIsNotNone(datetime.fromisoformat(data["created"]).tzinfo)
        model = load(self.project / "atlas")
        self.assertEqual(check_run(data, model), data)
        self.assertEqual(len(data["results"]), len(model["tests"]))
        for result in data["results"]:
            binding = model["tests"][result["test"]]
            scenario = model["scenarios"][binding["scenario"]]
            self.assertEqual(result["status"], "passed")
            self.assertEqual(result["steps"], [s["id"] for s in scenario["steps"]])
            self.assertEqual(result["checks"], binding["covers"])

        self.report.unlink()
        self.run_pytest(expected=4, sha="a" * 40)
        self.tests.write_text("def test_regular(): pass", encoding="utf-8")
        self.run_pytest(expected=4, sha=None)
        self.run_pytest(expected=4, sha=data["revision"])

    def test_late_escalation_is_visible_even_with_unchanged_bindings(self):
        work = self.project / "helpdesk" / "work.py"
        work.write_text(work.read_text(encoding="utf-8").replace(
            "elapsed_minutes < SLA_MINUTES", "elapsed_minutes <= SLA_MINUTES"
        ), encoding="utf-8")
        result, = self.run_pytest("-k", "test_timeout", expected=1)["results"]
        self.assertEqual(result, {"test": "timeout", "status": "failed", "checks": ["before"],
                                  "steps": ["received", "ranked", "assigned", "waiting"],
                                  "deviation": {"step": "escalated", "kind": "transition", "observed": "job.wait"}})

    def test_declaration_or_partial_trace_cannot_pass_even_when_pytest_is_green(self):
        self.tests.write_text('''
def test_regular():
    pass

def test_missing_description(atlas):
    first = atlas.step("form.reject")
    atlas.step("response.clarify", via=first)
    atlas.check("unassigned", True)

def test_timeout(atlas):
    atlas.check("before", True)
    atlas.check("on_time", True)

def test_unmapped():
    pass
''', encoding="utf-8")
        data = self.run_pytest(expected=1)
        self.assertEqual(data["revision"], SHA)
        self.assertEqual(data["results"], [
            {"test": "regular", "status": "incomplete", "steps": [], "checks": []},
            {"test": "missing_description", "status": "incomplete",
             "steps": ["declined", "prompted"], "checks": ["unassigned"]},
            {"test": "timeout", "status": "incomplete", "steps": [], "checks": ["before", "on_time"]},
        ])

    def test_wrong_order_cause_failed_and_foreign_checks(self):
        self.tests.write_text('''
import pytest

def test_regular(atlas):
    atlas.step("job.solve")

def test_missing_description(atlas):
    atlas.step("form.reject")
    atlas.step("response.clarify", via="other")

def test_timeout(atlas):
    atlas.check("before", True)
    atlas.check("on_time", False)

def test_outage(atlas):
    atlas.check("before", True)

@pytest.mark.skip(reason="не запускать")
def test_duplicate(atlas):
    pass
''', encoding="utf-8")
        results = {r["test"]: r for r in self.run_pytest(expected=1)["results"]}
        self.assertEqual({k: r["status"] for k, r in results.items()}, {
            "regular": "failed", "missing_description": "failed", "timeout": "failed",
            "outage": "failed", "duplicate": "skipped"
        })
        self.assertEqual(results["regular"]["steps"], [])
        self.assertEqual(results["missing_description"]["steps"], ["declined"])
        self.assertEqual(results["timeout"]["checks"], ["before"])
        self.assertEqual(results["outage"]["checks"], [])

    def test_teardown_failure_overrides_successful_checks(self):
        before = self.tests.read_text(encoding="utf-8")
        self.tests.write_text(before + '''
import pytest

@pytest.fixture(autouse=True)
def broken_teardown():
    yield
    raise RuntimeError("Невозможно завершить обработку")
''', encoding="utf-8")
        result, = self.run_pytest("-k", "test_missing_description", expected=1)["results"]
        self.assertEqual(result, {"test": "missing_description", "status": "failed",
                                  "steps": ["declined", "prompted"], "checks": ["unassigned", "prompt"]})

    def test_xfail_and_non_strict_xpass_are_not_confirmations(self):
        self.tests.write_text('''
import pytest

@pytest.mark.xfail()
def test_regular(atlas):
    atlas.check("assigned_first", False)

@pytest.mark.xfail(strict=False)
def test_missing_description(atlas):
    first = atlas.step("form.reject")
    atlas.step("response.clarify", via=first)
    atlas.check("unassigned", True)
    atlas.check("prompt", True)
''', encoding="utf-8")
        results = self.run_pytest()["results"]
        self.assertEqual([r["status"] for r in results], ["skipped", "skipped"])

    def test_invalid_revision_is_not_exported(self):
        self.run_pytest(expected=4, sha="1234")

    def test_export_first_deviation(self):
        self.tests.write_text('''
import pytest

def test_regular(atlas):
    received = atlas.step("form.accept")
    ranked = atlas.step("triage.standard", via=received)
    with pytest.raises(AssertionError):
        atlas.step("job.expedite", via=ranked)
    atlas.step("job.assign", via=ranked)

def test_missing_description(atlas):
    atlas.step("form.reject")
    atlas.step("response.clarify")

def test_timeout(atlas):
    atlas.step("PRIVATE.request")

def test_outage(atlas):
    atlas.step("form.accept")
    atlas.step("triage.urgent", via="PRIVATE")
''', encoding="utf-8")
        report = self.run_pytest(expected=1)
        self.assertEqual(check_run(report, load(self.project / "atlas")), report)
        results = {r["test"]: r for r in report["results"]}
        self.assertEqual(results["regular"]["steps"], ["received", "ranked"])
        self.assertEqual(results["regular"]["deviation"], {
            "kind": "transition", "step": "assigned", "observed": "job.expedite",
        })
        self.assertEqual(results["missing_description"]["deviation"], {
            "kind": "via", "step": "prompted", "observed": None,
        })
        self.assertNotIn("PRIVATE", json.dumps(report))
        for test in ("timeout", "outage"):
            self.assertEqual(results[test]["status"], "failed")
            self.assertNotIn("deviation", results[test])
