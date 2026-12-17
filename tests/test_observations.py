"""One synthetic OTLP trace and CI report shared with API and browser tests."""

from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from tools.atlas import load
from tools.observations import normalize_otlp
from tools.service import Problem, check_run

ROOT = Path(__file__).resolve().parents[1]
TRACE_ID = "ab" * 16
SHA = "12" * 20


def demo_otlp(revision):
    def span(index, step, call, ms, status, name="POST /api/commit"):
        start = 1_722_535_200_000_000_000 + index * 100_000_000
        return {
            "traceId": TRACE_ID, "spanId": f"{index:016x}", "name": name,
            "startTimeUnixNano": str(start), "endTimeUnixNano": str(start + ms * 1_000_000),
            "status": {"code": status, "message": "PRIVATE"},
            "attributes": [
                {"key": "atlas.test", "value": {"stringValue": "qa_commit"}},
                {"key": "atlas.revision", "value": {"stringValue": revision}},
                {"key": "atlas.step", "value": {"stringValue": step}},
                {"key": "atlas.call", "value": {"intValue": str(call)}},
                {"key": "http.request.body", "value": {"stringValue": "PRIVATE"}},
            ],
        }

    spans = [
        span(1, "denied", 1, 12, 2),
        span(3, "save", 1, 32, "STATUS_CODE_OK"),
        span(2, "save", 1, 21, 1),
        span(4, "save", 2, 4, 1, "GET /api/files"),
        span(5, "save", 2, 8, 1, "GET /api/PRIVATE"),
        {**span(6, "retry", 1, 9, 2), "traceId": "cd" * 16},
    ]
    return {"resourceSpans": [{
        "resource": {"attributes": [
            {"key": "service.name", "value": {"stringValue": "atlas-api"}},
            {"key": "host.name", "value": {"stringValue": "PRIVATE"}},
        ]},
        "scopeSpans": [{"spans": spans}],
    }]}


def demo_report(revision):
    confirmed = ["scope", "denied", "published", "conflict"]
    return {
        "revision": revision, "created": "2026-03-20T12:00:00+00:00",
        "environment": "synthetic-ci", "ciUrl": "https://ci.example.org/runs/42",
        "results": [{
            "test": "qa_commit", "status": "passed",
            "steps": ["login", "protected", "create", "open", "denied", "save", "retry"],
            "checks": confirmed, "outcomes": dict.fromkeys(confirmed, "passed"),
            "trace": normalize_otlp(demo_otlp(revision), TRACE_ID, "qa_commit", revision),
        }],
    }


class ObservationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = load(ROOT / "examples" / "atlas")

    def test_otlp(self):
        trace = normalize_otlp(demo_otlp(SHA), TRACE_ID, "qa_commit", SHA)
        self.assertEqual(trace["scenario"], "save_tests")
        operations = trace["operations"]
        self.assertEqual([(op["step"], op["call"], op["operation"]) for op in operations], [
            ("denied", 1, "commit"), ("save", 1, "commit"),
            ("save", 1, "commit"), ("save", 2, "files"),
        ])
        self.assertEqual([(op["durationMs"], op["status"]) for op in operations],
                         [(12, "error"), (21, "ok"), (32, "ok"), (4, "ok")])
        self.assertTrue(all(op["component"] == "Api" for op in operations))
        for value in (TRACE_ID, "0000000000000001", "PRIVATE", "traceId", "spanId", SHA, "attributes"):
            self.assertNotIn(value, json.dumps(trace))

    def test_correlation(self):
        for test, revision, ident in (
            ("other", SHA, TRACE_ID), ("qa_commit", "a" * 40, TRACE_ID),
            ("qa_commit", SHA, "0" * 32), ("qa_commit", SHA, "11" * 16),
        ):
            with self.assertRaises(ValueError):
                normalize_otlp(demo_otlp(SHA), ident, test, revision)
        for change in (
            lambda spans: spans.append(spans[0]),
            lambda spans: spans[0].update(endTimeUnixNano="1"),
            lambda spans: spans[0].update(startTimeUnixNano=None),
            lambda spans: spans[0]["attributes"].pop(0),
            lambda spans: spans[0]["attributes"].append(spans[0]["attributes"][0]),
            lambda spans: spans.clear(),
        ):
            otlp = demo_otlp(SHA)
            change(otlp["resourceSpans"][0]["scopeSpans"][0]["spans"])
            with self.assertRaises(ValueError):
                normalize_otlp(otlp, TRACE_ID, "qa_commit", SHA)

    def test_run_fields(self):
        doc = demo_report(SHA)
        self.assertEqual(check_run(doc, self.model)["ciUrl"], "https://ci.example.org/runs/42")
        for url in (
            "http://ci.example.org/1", "https://user:PRIVATE@ci.example.org/1",
            "https://ci.example.org/1?token=PRIVATE", "https://ci.example.org/1#PRIVATE",
            "https://ci.example.org/%0a", "https://ci.example.org/../1", "javascript:alert(1)",
            "https://ci.example.org:99999", "https://ci.example.org/\n", [], None,
        ):
            with self.assertRaises(Problem):
                check_run({**doc, "ciUrl": url}, self.model)
        del doc["ciUrl"]
        result = doc["results"][0]
        del result["trace"], result["outcomes"]
        self.assertEqual(check_run(doc, self.model), doc)
        for outcomes in ({"audit": "passed"}, {"scope": "failed"}, {"denied": "skipped"}, []):
            result["outcomes"] = outcomes
            with self.assertRaises(Problem):
                check_run(doc, self.model)
        result.update(status="failed", checks=["scope"], outcomes={"denied": "failed", "published": "skipped"})
        self.assertEqual(check_run(doc, self.model), doc)
        result["outcomes"]["published"] = "passed"
        with self.assertRaises(Problem):
            check_run(doc, self.model)

    def test_trace_fields(self):
        for extra in (
            {"name": "PRIVATE"}, {"operation": "other"}, {"component": "Origin"}, {"durationMs": True},
            {"durationMs": -1}, {"status": "passed"}, {"step": "foreign"}, {"call": 0}, {"call": []},
        ):
            doc = demo_report(SHA)
            doc["results"][0]["trace"]["operations"][0].update(extra)
            with self.assertRaises(Problem):
                check_run(doc, self.model)
        for fields in ({"scenario": "other"}, {"operations": []}, {"operations": [{}] * 257}, {"raw": "PRIVATE"}):
            doc = demo_report(SHA)
            doc["results"][0]["trace"].update(fields)
            with self.assertRaises(Problem):
                check_run(doc, self.model)
        doc = demo_report(SHA)
        for obj in (doc, doc["results"][0]):
            obj["headers"] = "PRIVATE"
            with self.assertRaises(Problem):
                check_run(doc, self.model)
            del obj["headers"]
        other = deepcopy(self.model)
        other["tests"]["alias"] = other["tests"]["qa_commit"]
        doc["results"][0]["test"] = "alias"
        with self.assertRaises(Problem):
            check_run(doc, other)

    def test_compare_trace(self):
        doc = demo_report(SHA)
        result = check_run(doc, self.model)["results"][0]
        self.assertEqual(result["status"], "passed")
        self.assertNotIn("audit", result["outcomes"])
        self.assertEqual(set(result["trace"]), {"scenario", "rows"})
        rows = result["trace"]["rows"]
        self.assertEqual([(r["number"], r["kind"]) for r in rows if r["step"] in ("denied", "save", "retry")
                          and r["kind"] != "extra"], [
            ("5.1", "matched"), ("6.1", "matched"), ("6.1", "repeat"),
            ("6.2", "unknown"), ("7.1", "unknown"),
        ])
        self.assertEqual([(r["kind"], r.get("durationMs"), r.get("status")) for r in rows if "status" in r],
                         [("matched", 12, "error"), ("matched", 21, "ok"), ("repeat", 32, "ok"), ("extra", 4, "ok")])
        self.assertEqual([r["operation"] for r in rows if r["kind"] == "extra"], ["files"])
        self.assertTrue(all("durationMs" not in r and "status" not in r for r in rows if r["kind"] == "unknown"))
        for change in ("target", "name"):
            model = deepcopy(self.model)
            if change == "target":
                model["connections"]["commit"]["to"] = "Origin"
            else:
                model["implements"]["Branch.save"]["calls"]["commit"] = "POST /api/other"
            rows = check_run(doc, model)["results"][0]["trace"]["rows"]
            self.assertEqual([r["kind"] for r in rows if r.get("number") == "6.1"], ["unknown"])

    def test_otlp_cli(self):
        with TemporaryDirectory() as work:
            folder = Path(work)
            report, otlp, upload = (folder / f"{name}.json" for name in ("report", "otlp", "upload"))
            doc = demo_report(SHA)
            del doc["results"][0]["trace"]
            report.write_text(json.dumps(doc))
            otlp.write_text(json.dumps(demo_otlp(SHA)))
            args = [sys.executable, "-m", "tools.observations", "--test", "qa_commit", "--report", report,
                    "--otlp", otlp, "--trace-id", TRACE_ID, "--output", upload]
            result = subprocess.run(args, cwd=ROOT, timeout=10, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            prepared = json.loads(upload.read_text())
            self.assertEqual(prepared, demo_report(SHA))
            self.assertNotIn("PRIVATE", upload.read_text())
            self.assertEqual(check_run(prepared, self.model)["results"][0]["status"], "passed")
            bad = folder / "invalid.json"

            def rejected(body):
                report.write_text(json.dumps(body))
                result = subprocess.run([*args[:-1], bad], cwd=ROOT, timeout=10, capture_output=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(bad.exists())
                self.assertNotIn(b"PRIVATE", result.stdout + result.stderr)
                self.assertNotIn(TRACE_ID.encode(), result.stdout + result.stderr)
                self.assertNotIn(b"Traceback", result.stderr)

            hidden = {"authorization": "PRIVATE"}
            row = doc["results"][0]
            for fields in (
                {"steps": [hidden]}, {"checks": [["PRIVATE"]]}, {"outcomes": {"scope": hidden}},
                {"status": hidden}, {"outcomes": {"scope": "failed"}}, {"checks": ["scope", "scope"]},
                {"outcomes": {"PRIVATE token": "skipped"}}, {"checks": "PRIVATE"},
            ):
                with self.subTest(fields=fields):
                    rejected({**doc, "results": [{**row, **fields}]})
            rejected({**doc, "results": [row, {**row, "test": "other", "steps": [hidden]}]})
            rejected({**doc, "results": [row, row]})
            rejected({**doc, "environment": hidden})
            rejected({**doc, "project": hidden})
            otlp.write_text(json.dumps(demo_otlp("a" * 40)))
            rejected(doc)
