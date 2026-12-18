"""Convert OTLP locally. The Atlas server accepts only the resulting closed schema."""

import argparse
from datetime import datetime
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

from .atlas import IDENTIFIER
from .deviation import validate_deviation


# One explicit integration. Do not copy span names, resource attributes, endpoint
# paths, IDs, exception messages or other free text from telemetry to Atlas.
TEST, SCENARIO = "qa_commit", "save_tests"
STEPS = {"login", "protected", "create", "open", "denied", "save", "retry"}
OPERATIONS = {
    ("atlas-api", "POST /api/login"): ("Api", "login"),
    ("atlas-api", "GET /api/files"): ("Api", "files"),
    ("atlas-api", "POST /api/create"): ("Api", "create"),
    ("atlas-api", "POST /api/commit"): ("Api", "commit"),
    ("atlas-db", "INSERT"): ("Sessions", "sessions"),
    ("atlas-git", "git push"): ("Origin", "push"),
}
NAMES = {pair: name for (_, name), pair in OPERATIONS.items()}
REPORT_KEYS = {"revision", "created", "environment", "results", "ciUrl", "project", "layout"}
RESULT_KEYS = {"test", "status", "steps", "checks", "outcomes", "deviation"}
MAX_OPERATIONS = 256
MAX_MS = 86_400_000


def _check(condition):
    if not condition:
        raise ValueError("Недопустимый формат отчёта или наблюдений")


def _list(value):
    _check(isinstance(value, list))
    return value


def _object(value):
    _check(isinstance(value, dict))
    return value


def _ci_url(value):
    _check(isinstance(value, str) and len(value) <= 1024)
    _check(re.fullmatch(r"https://[A-Za-z0-9.-]+(?::[0-9]{1,5})?(?:/[A-Za-z0-9_./-]*)?", value))
    url = urlsplit(value)
    _check(url.port is None or url.port > 0)
    _check(len(url.hostname) <= 253 and all(
        re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
        for label in url.hostname.split(".")
    ))
    _check(not set(url.path.split("/")) & {".", ".."})
    return value


def _attribute(record, key, kind="stringValue"):
    values = [
        item.get("value") for item in _list(record.get("attributes", []))
        if _object(item).get("key") == key
    ]
    if not values:
        return None
    _check(len(values) == 1 and set(_object(values[0])) == {kind})
    value = values[0][kind]
    if kind == "stringValue":
        _check(isinstance(value, str))
    return value


def _uint(value):
    # OTLP JSON represents 64-bit integers as decimal strings.
    _check(type(value) in (str, int) and re.fullmatch(r"[0-9]{1,20}", str(value)))
    number = int(value)
    _check(number < 2**64)
    return number


def _operation(span, pair, test, revision):
    _check(_attribute(span, "atlas.test") == test and _attribute(span, "atlas.revision") == revision)
    step = _attribute(span, "atlas.step")
    call = _uint(_attribute(span, "atlas.call", "intValue"))
    _check(step in STEPS and 1 <= call <= MAX_OPERATIONS)
    start = _uint(span.get("startTimeUnixNano"))
    elapsed = _uint(span.get("endTimeUnixNano")) - start
    _check(0 <= elapsed <= MAX_MS * 1_000_000)
    code = _object(span.get("status", {})).get("code", 0)
    if type(code) is int:
        _check(0 <= code <= 2)
        status = ("unset", "ok", "error")[code]
    else:
        _check(code in ("STATUS_CODE_UNSET", "STATUS_CODE_OK", "STATUS_CODE_ERROR"))
        status = code.removeprefix("STATUS_CODE_").lower()
    return start, {
        "step": step, "call": call, "component": pair[0], "operation": pair[1],
        "durationMs": (elapsed + 500_000) // 1_000_000, "status": status,
    }


def normalize_otlp(otlp, trace_id, test, revision):
    """Select one correlated trace in CI. Return only allowlisted operations."""
    _check(test == TEST and isinstance(revision, str) and re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", revision))
    _check(isinstance(trace_id, str) and re.fullmatch(r"[0-9a-fA-F]{32}", trace_id) and int(trace_id, 16))
    selected, seen = [], set()
    for resource in _list(_object(otlp).get("resourceSpans")):
        service = _attribute(_object(_object(resource).get("resource", {})), "service.name")
        if not any(key[0] == service for key in OPERATIONS):
            continue
        for scope in _list(resource.get("scopeSpans")):
            for span in _list(_object(scope).get("spans")):
                trace = _object(span).get("traceId")
                if not isinstance(trace, str) or trace.lower() != trace_id.lower():
                    continue
                name = span.get("name")
                pair = OPERATIONS.get((service, name)) if isinstance(name, str) else None
                if not pair:
                    continue
                ident = span.get("spanId")
                _check(isinstance(ident, str) and re.fullmatch(r"[0-9a-fA-F]{16}", ident))
                _check(int(ident, 16) and ident.lower() not in seen and len(seen) < MAX_OPERATIONS)
                seen.add(ident.lower())
                selected.append(_operation(span, pair, test, revision))
    _check(selected)
    selected.sort(key=lambda item: item[0])
    return {"scenario": SCENARIO, "operations": [operation for _, operation in selected]}


def _validate_operation(item, steps):
    _check(set(_object(item)) == {"step", "call", "component", "operation", "durationMs", "status"})
    _check(isinstance(item["step"], str) and item["step"] in STEPS and item["step"] in steps)
    _check(type(item["call"]) is int and 1 <= item["call"] <= MAX_OPERATIONS)
    _check(type(item["durationMs"]) is int and 0 <= item["durationMs"] <= MAX_MS)
    _check(item["status"] in ("ok", "error", "unset"))
    _check(isinstance(item["component"], str) and isinstance(item["operation"], str))
    _check((item["component"], item["operation"]) in NAMES)


def compare_observations(model, scenario, operations):
    """Align named calls in DSL path order, retaining every additional operation."""
    _check(scenario == SCENARIO and scenario in model["scenarios"])
    flow = model["scenarios"][scenario]
    steps = {step["id"] for step in flow["steps"]}
    _check(0 < len(_list(operations)) <= MAX_OPERATIONS)
    by_step = {}
    for item in operations:
        _validate_operation(item, steps)
        by_step.setdefault(item["step"], []).append(item)

    rows = []
    for num, step in enumerate(flow["steps"], 1):
        module, edge = flow["use"][step["instance"]], step["transition"]
        path = model["modules"][module]["transitions"][edge].get("path") or []
        calls = model["implements"].get(f"{module}.{edge}", {}).get("calls") or {}
        # The player numbers only named calls, including repeated links in a path.
        expected = [link for link in path if calls.get(link)]
        seen = set()
        observed = by_step.get(step["id"], [])
        for call, link in enumerate(expected, 1):
            pair = (model["connections"][link]["to"], link)
            position = {"step": step["id"], "call": call, "number": f"{num}.{call}"}
            matches = [
                (i, op) for i, op in enumerate(observed)
                if op["call"] == call and (op["component"], op["operation"]) == pair
                and NAMES.get(pair) == calls[link]
            ]
            if not matches:
                rows.append({**position, "kind": "unknown"})
            for repeat, (i, op) in enumerate(matches):
                seen.add(i)
                rows.append({**op, **position, "kind": "repeat" if repeat else "matched"})
        rows.extend({**op, "kind": "extra"} for i, op in enumerate(observed) if i not in seen)
    return rows


def _outcomes(item):
    values = _object(item["outcomes"])
    checks = set(item["checks"])
    for key, status in values.items():
        _check(isinstance(key, str) and IDENTIFIER.fullmatch(key))
        _check(status in ("passed", "failed", "skipped"))
        _check((key in checks) == (status == "passed"))
        if item["status"] == "passed":
            _check(status == "passed")
        if status == "failed":
            _check(item["status"] == "failed")
    return dict(values)


def enrich_run(doc, model, base):
    """Attach optional evidence to the already validated rows of exactly this run."""
    _check(set(doc) <= REPORT_KEYS)
    result = {**base, "results": []}
    if "ciUrl" in doc:
        result["ciUrl"] = _ci_url(doc["ciUrl"])
    for item, original in zip(doc["results"], base["results"], strict=True):
        _check(set(item) <= RESULT_KEYS | {"trace"} and item["test"] == original["test"])
        row = dict(original)
        binding = model["tests"][row["test"]]
        if "deviation" in item:
            row["deviation"] = validate_deviation(item, model["scenarios"][binding["scenario"]], model["modules"])
        if "outcomes" in item:
            row["outcomes"] = _outcomes(item)
            _check(set(row["outcomes"]) <= set(binding["covers"]))
        if "trace" in item:
            _check(row["test"] == TEST and binding["scenario"] == SCENARIO)
            trace = _object(item["trace"])
            _check(set(trace) == {"scenario", "operations"} and trace["scenario"] == SCENARIO)
            rows = compare_observations(model, SCENARIO, trace["operations"])
            row["trace"] = {"scenario": SCENARIO, "rows": rows}
        result["results"].append(row)
    return result


def _read(path):
    _check(path.stat().st_size <= 32 * 1024 * 1024)
    with path.open(encoding="utf-8") as file:
        return _object(json.load(file))


def _report_row(report, test):
    """Validate all fields that would be copied to the CI upload, including other tests.

    Only the server has the model at this revision and can check the declared
    coverage and step order. No nested data of arbitrary shape may leave CI.
    """
    _check({"revision", "environment", "created", "results"} <= set(report) <= REPORT_KEYS)
    env, created = report["environment"], report["created"]
    _check(isinstance(env, str) and 0 < len(env) <= 120 and env.isprintable())
    _check(isinstance(created, str) and len(created) <= 48 and created.isprintable())
    _check(datetime.fromisoformat(created.replace("Z", "+00:00")).tzinfo is not None)
    if "project" in report:
        project = report["project"]
        _check(isinstance(project, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,62}", project))
    if "layout" in report:
        _check(isinstance(report["layout"], str) and re.fullmatch(r"[a-zA-Z0-9_-]{0,64}", report["layout"]))
    if "ciUrl" in report:
        _ci_url(report["ciUrl"])
    rows = {}
    for row in _list(report["results"]):
        _check({"test", "status", "steps", "checks"} <= set(_object(row)) <= RESULT_KEYS)
        name = row["test"]
        _check(isinstance(name, str) and IDENTIFIER.fullmatch(name) and name not in rows)
        _check(row["status"] in ("passed", "failed", "skipped", "incomplete"))
        for field in ("steps", "checks"):
            ids = _list(row[field])
            _check(all(isinstance(value, str) and IDENTIFIER.fullmatch(value) for value in ids))
            _check(len(set(ids)) == len(ids))
        if "outcomes" in row:
            _outcomes(row)
        if "deviation" in row:
            validate_deviation(row)
        rows[name] = row
    _check(test in rows)
    return rows[test]


def main():
    parser = argparse.ArgumentParser(description="Сопоставить трассу OTLP с одним тестом CI локально")
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--otlp", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--trace-id", required=True)
    parser.add_argument("--test", required=True, choices=[TEST])
    args = parser.parse_args()
    try:
        report = _read(args.report)
        selected = _report_row(report, args.test)
        selected["trace"] = normalize_otlp(_read(args.otlp), args.trace_id, args.test, report["revision"])
        encoded = json.dumps(report, ensure_ascii=False, allow_nan=False, indent=2)
        with args.output.open("x", encoding="utf-8") as file:
            file.write(encoded + "\n")
    except (OSError, ValueError, RecursionError):
        parser.exit(1, "Не удалось подготовить отчёт. Проверьте входные файлы и привязку трассы.\n")


if __name__ == "__main__":
    main()
