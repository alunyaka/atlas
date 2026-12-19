"""Synthetic catalog benchmark. Exercise the real Git, SQLite and session code."""

import argparse
from hashlib import sha256
from io import BytesIO
import json
import math
import os
from pathlib import Path
import platform
import random
import secrets
from statistics import median
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch
from urllib.parse import urlencode
from wsgiref.util import setup_testing_defaults

from tools.admin import Store
from tools.company import App


COUNT = 100
SAMPLES = 50
MODULES = 16
LIMITS = {
    "build_s": 120,
    "unchanged_p95_ms": 150,
    "update_ms": 1500,
    "search_p95_ms": 80,
    "list_p95_ms": 120,
}


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def git(repo, *args):
    return subprocess.check_output(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=Atlas Benchmark",
         "-c", "user.email=synthetic@example.invalid", *args],
        cwd=repo, text=True, timeout=30,
    ).strip()


def commit(repo, message):
    git(repo, "add", ".")
    git(repo, "commit", "-qm", message)
    return git(repo, "rev-parse", "HEAD")


def build_projects(root, state, count):
    """Create distinct, deterministic Git histories with one authorized source area."""
    heads = {}
    for i in range(count):
        project = f"synthetic-{i:03}"
        repo = root / project
        src, atlas = repo / "src", repo / "atlas"
        src.mkdir(parents=True)
        atlas.mkdir()
        git(repo, "init", "-q", "--template=", "-b", "main")
        # Inside the allowed directory, but outside the model's declared files.
        (src / "private").mkdir()
        (src / "private/requirements.txt").write_text("excluded-library==1.0\n")
        (src / "requirements.txt").write_text(
            f"shared-library==1.0\ngroup-{i % 10}==1.0\nitem-{i:03}==1.0\n"
        )
        for n in range(MODULES):
            (src / f"part{n}.py").write_text(f"def amount(value):\n    return value * {i + 1} + {n}\n")
        files = "".join(f'  file "src/{path.name}"\n' for path in sorted(src.iterdir()) if path.is_file())
        (atlas / "analysis.atlas").write_text(
            f'atlas "1.0"\nproduct Sample "{project}"\ncomponent Api "API" {{ kind service }}\n'
        )
        (atlas / "code.atlas").write_text('atlas "1.0"\nartifact Api {\n' + files + '}\n')
        (atlas / "tests.atlas").write_text('atlas "1.0"\n')
        (atlas / "atlas.project.json").write_text(json.dumps({
            "format": "atlas-project/1", "product": "Sample",
            "layers": {layer: [f"{layer}.atlas"] for layer in ("analysis", "code", "tests")},
        }))
        heads[project] = commit(repo, "Initial synthetic project")
        state.register(project, str(repo / ".git"), "atlas", "main", project, "src")
        state.grant("member", project, "viewer")
    return heads


def request(app, action, cookie="", body=None, **query):
    """Time the WSGI call and response bytes, excluding client-side decoding."""
    env = {"REQUEST_METHOD": "POST" if body else "GET", "PATH_INFO": "/api/" + action,
           "QUERY_STRING": urlencode(query), "HTTP_COOKIE": cookie, "wsgi.url_scheme": "https"}
    if body:
        raw = json.dumps(body).encode()
        env.update({"CONTENT_TYPE": "application/json", "CONTENT_LENGTH": str(len(raw)),
                    "wsgi.input": BytesIO(raw), "HTTP_X_ATLAS": "1"})
    setup_testing_defaults(env)
    result = []
    start = perf_counter()
    data = b"".join(app(env, lambda status, headers: result.append((status, dict(headers)))))
    elapsed = (perf_counter() - start) * 1000
    (status, headers), = result
    require(status.startswith("200 "), f"{action} failed with {status}")
    return elapsed, json.loads(data), headers


def login(app, name, password):
    _, _, headers = request(app, "login", body={"name": name, "password": password})
    return headers["Set-Cookie"].split(";", 1)[0]


def services(app, cookie, heads, expected, **options):
    duration, data, _ = request(app, "catalog/v1/services", cookie, scope="all", **options)
    index = data["index"]
    require(index["ready"] == index["total"] == len(heads) and not data["partial"],
            f"Expected {len(heads)} complete projects, got {index}")
    require(data["total"] == len(expected), f"Incorrect count for {options}")
    for row in data["items"]:
        pid = row["project"]
        require(pid in expected and row["revision"] == heads[pid] and not row["stale"],
                f"Unexpected project or revision for {options}")
    if "offset" not in options:
        require(sorted(row["project"] for row in data["items"]) == sorted(expected),
                f"Missing or duplicate projects for {options}")
    return duration, data


def stats(times):
    return {"n": len(times), "p50_ms": median(times),
            "p95_ms": sorted(times)[math.ceil(len(times) * .95) - 1], "max_ms": max(times),
            "samples_ms": [round(t, 4) for t in times]}


def measure(app, root, heads, password, samples):
    cookie = login(app, "member", password)
    ids = list(heads)
    first = ids[0]
    metrics = {}
    start = perf_counter()
    for pid in ids:
        app.index.refresh(pid)
    metrics["build_s"] = perf_counter() - start

    pages = []
    while True:
        _, page = services(app, cookie, heads, ids, offset=len(pages), limit=min(25, len(ids) - 1))
        page_ids = [row["project"] for row in page["items"]]
        pages.extend(page_ids)
        if page["next_offset"] is None:
            break
        require(page_ids and page["next_offset"] == len(pages) < len(ids), "Invalid next page")
    require(sorted(pages) == ids, "Pagination lost or duplicated a project")
    restricted = login(app, "limited", password)
    _, visible = services(app, restricted, {first: heads[first]}, [first])
    require([p["id"] for p in visible["projects"]] == [first], "Restricted project list leaked")
    services(app, restricted, {first: heads[first]}, [], package="item-001")

    cases = {
        "list": ({"limit": COUNT}, ids),
        "exact": ({"package": "item-000"}, [first]),
        "group": ({"package": "group-0"}, ids[::10]),
        "miss": ({"package": "excluded-library"}, []),
    }
    queries = {}
    for key, (options, expected) in cases.items():
        services(app, cookie, heads, expected, **options)
        queries[key] = []
    rng = random.Random(42)
    for _ in range(samples):
        for key in rng.sample(list(cases), len(cases)):
            options, expected = cases[key]
            duration, _ = services(app, cookie, heads, expected, **options)
            queries[key].append(duration)
    timings = {key: stats(times) for key, times in queries.items()}
    metrics["search_p95_ms"] = max(timings[k]["p95_ms"] for k in ("exact", "group", "miss"))
    metrics["list_p95_ms"] = timings["list"]["p95_ms"]

    unchanged = []
    for pid in ids[:10]:
        start = perf_counter()
        app.index.refresh(pid)
        unchanged.append((perf_counter() - start) * 1000)
    timings["unchanged"] = stats(unchanged)
    metrics["unchanged_p95_ms"] = timings["unchanged"]["p95_ms"]
    services(app, cookie, heads, ids, limit=COUNT)

    repo = root / first
    manifest = repo / "src/requirements.txt"
    manifest.write_text(manifest.read_text().replace("item-000", "replacement"))
    new = commit(repo, "Replace one dependency")
    require(new != heads[first], "Expected a new Git revision")
    start = perf_counter()
    app.index.refresh(first)
    metrics["update_ms"] = (perf_counter() - start) * 1000
    updated = {**heads, first: new}
    services(app, cookie, updated, [], package="item-000")
    services(app, cookie, updated, [first], package="replacement")
    services(app, cookie, updated, ids, limit=COUNT)
    return {"metrics": metrics, "timings": timings, "projects": len(pages),
            "old_revision": heads[first], "new_revision": new}


def benchmark(count=COUNT, samples=SAMPLES):
    """The CLI always runs the full synthetic set. Tests can use a smaller one."""
    if not (2 <= count <= COUNT and samples > 0):
        raise ValueError("Invalid benchmark size")
    with TemporaryDirectory(prefix="atlas-catalog-") as work:
        root = Path(work).resolve()
        env = {
            "HOME": str(root), "TMPDIR": str(root), "PATH": os.environ["PATH"],
            "PYTHONDONTWRITEBYTECODE": "1", "GIT_ALLOW_PROTOCOL": "file",
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_AUTHOR_DATE": "2025-01-01T00:00:00Z", "GIT_COMMITTER_DATE": "2025-01-01T00:00:00Z",
        }
        with patch.dict(os.environ, env, clear=True):
            state = Store(root / "data")
            password = secrets.token_urlsafe(24)
            for name in ("member", "limited"):
                state.account(name, password, f"{name}@example.invalid")
            heads = build_projects(root, state, count)
            state.grant("limited", next(iter(heads)), "viewer")
            app = App(state)
            try:
                report = measure(app, root, heads, password, samples)
            finally:
                app.index.close()
            return {
                "schema": "atlas-catalog-benchmark/1", "synthetic": True,
                "python": platform.python_version(), "git": git(root, "--version"),
                "declared_files_per_project": MODULES + 1,
                "source_digest": sha256("\n".join(heads.values()).encode()).hexdigest(),
                **report,
            }


def check_limits(metrics):
    """A missing or invalid measurement cannot produce a passing CI run."""
    failed = []
    for key, limit in LIMITS.items():
        value = metrics.get(key)
        if type(value) not in (int, float) or not math.isfinite(value) or not 0 < value <= limit:
            failed.append(key)
    return failed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="Save JSON metrics and raw latency samples")
    parser.add_argument("--summary", type=Path, help="Append Markdown results to the CI summary")
    parser.add_argument("--check", action="store_true", help="Fail when a metric exceeds its budget")
    args = parser.parse_args()
    result = benchmark()
    failed = check_limits(result["metrics"])
    result.update(revision=os.getenv("GITHUB_SHA"), limits=LIMITS, exceeded=failed)
    summary = [
        "## Atlas · 100 synthetic Git projects", "",
        "Metric | Observed | Budget | Result", "--- | ---: | ---: | ---",
    ]
    for key, limit in LIMITS.items():
        status = "FAIL" if key in failed else "OK"
        summary.append(f"{key} | {result['metrics'][key]:.3f} | {limit} | {status}")
    print("\n".join(summary))
    if args.output:
        args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    if args.summary:
        with args.summary.open("a", encoding="utf-8") as stream:
            stream.write("\n".join(summary) + "\n")
    if args.check and failed:
        raise SystemExit("Catalog performance budget exceeded: " + ", ".join(failed))


if __name__ == "__main__":
    main()
