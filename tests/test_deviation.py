"""First divergence in a versioned test report, including access and replacement."""

import json
import unittest

from test_audit_api import DESK, bearer, register_helpdesk
from test_company import CompanyCase, ROOT
from tools.atlas import load
from tools.observations import _report_row
from tools.service import Problem, check_run


def different_route(revision):
    return {
        "revision": revision, "created": "2026-03-20T12:00:00+00:00", "environment": "CI",
        "results": [{
            "test": "regular", "status": "failed", "steps": ["received", "ranked"], "checks": [],
            "deviation": {"kind": "transition", "step": "assigned", "observed": "job.expedite"},
        }],
    }


class DeviationTests(unittest.TestCase):
    def test_validate_deviation(self):
        model = load(ROOT / "examples/helpdesk/atlas")
        report = different_route("12" * 20)
        row, = report["results"]
        transition = row["deviation"]
        cause = {"kind": "via", "step": "assigned", "observed": "received"}
        missing = {"kind": "missing", "step": "assigned"}
        for value in (transition, cause, cause | {"observed": None}, missing):
            row["deviation"] = value
            self.assertEqual(_report_row(report, "regular"), row)
            self.assertEqual(check_run(report, model), report)
        del row["deviation"]
        self.assertEqual(check_run(report, model), report)
        row.update(steps=[], status="incomplete", deviation={"kind": "missing", "step": "received"})
        self.assertEqual(check_run(report, model), report)
        row.update(steps=["received", "ranked"], status="failed")

        # The server knows the next expected step, instance, transition and via.
        for value in (
            transition | {"step": "closed"}, transition | {"observed": "job.assign"},
            transition | {"observed": "other.expedite"}, transition | {"observed": "form.expedite"},
            cause | {"observed": "ranked"}, missing | {"step": "closed"},
        ):
            row["deviation"] = value
            with self.assertRaises(Problem) as failure:
                check_run(report, model)
            self.assertEqual(failure.exception.status, 422)

        # Both the local OTLP importer and the HTTP endpoint reject malformed data.
        for value in (
            None, [], {}, {"step": "assigned", "kind": ["transition"]},
            transition | {"step": "received"}, transition | {"step": "contains spaces"},
            transition | {"observed": []}, transition | {"observed": "form.accept.extra"},
            transition | {"observed": "PRIVATE text"}, transition | {"details": "PRIVATE"},
            cause | {"observed": "closed"}, cause | {"observed": {}},
            missing | {"observed": None}, missing | {"kind": "error"},
        ):
            row["deviation"] = value
            with self.assertRaises(ValueError):
                _report_row(report, "regular")
            with self.assertRaises(Problem):
                check_run(report, model)
        row["deviation"] = transition
        for status in ("skipped", "passed"):
            row["status"] = status
            with self.assertRaises(ValueError):
                _report_row(report, "regular")
            with self.assertRaises(Problem):
                check_run(report, model)


class DeviationApiTests(CompanyCase):
    def test_deviation_scope(self):
        scan = register_helpdesk(self.state)
        headers = {"HTTP_AUTHORIZATION": bearer(self.state, "helpdesk"), "HTTP_COOKIE": ""}
        report = different_route(scan["revision"])
        self.request("run", report, headers=headers, **DESK)
        self.state.grant("member", "helpdesk", "read,none,read")
        self.login()

        def current():
            return self.request("workspace", **DESK)["source"]["report"]

        self.assertEqual(current(), report)
        self.assertIsNone(self.request("workspace", project="helpdesk", branch="main")["source"]["report"])
        value = report["results"][0]["deviation"]
        value["observed"] = "job.PRIVATE"
        error = self.request("run", report, headers=headers, status=422, **DESK)
        self.assertNotIn("PRIVATE", json.dumps(error))
        with self.state.db() as db:
            self.assertFalse(any("PRIVATE" in row for row in db.iterdump()))
        self.assertEqual(current(), different_route(scan["revision"]))
        self.state.grant("member", "helpdesk", "guest")
        self.login()
        self.assertIsNone(current())
        self.state.grant("member", "helpdesk", "viewer")
        self.login()
        del report["results"][0]["deviation"]
        self.request("run", report, headers=headers, **DESK)
        self.assertEqual(current(), report)
