"""One disposable analyzer per changed project. The parent owns all SQL writes.

Use a new interpreter, including under threaded WSGI. Only pass immutable
descriptors through stdin. Never unpickle objects or execute project code.
"""
from dataclasses import asdict
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from . import core, projections


def invoke(captured):
    request = asdict(captured)
    request["workspace"] = str(captured.workspace)
    for source in request["sources"]:
        source["cache"] = str(source["cache"].resolve())
        source["scope"] = sorted(source["scope"])
    # The worker does not need the application's secrets or its import path.
    env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR") if k in os.environ}
    with tempfile.TemporaryFile() as output:
        subprocess.run(
            [sys.executable, "-B", "-m", "tools.lens.process_worker"],
            cwd=Path(__file__).resolve().parents[2], env=env, input=core.encode(request),
            stdout=output, stderr=subprocess.DEVNULL, check=True, timeout=600,
        )
        if output.tell() > 3 * core.MAX_OUTPUT:
            raise ValueError("Catalog projection exceeds size limit")
        output.seek(0)
        result = json.load(output)
    logging.getLogger("atlas").debug("Catalog analyzer statistics %s", result["stats"])
    return result


def _inputs(captured):
    # The directory is keyed by the project configuration signature. Include
    # every (repository, layer, exact path) below it. A missing file, symlink
    # or directory cannot be represented by a regular blob; fail closed to a
    # fresh analysis. A changed grant must never inherit an old projection.
    inputs = []
    for source in captured.sources:
        files = core.git_files(source.cache, source.commit)
        for layer, path in sorted(source.scope):
            if path not in files:
                return None
            inputs.append((source.repository, layer, path, files[path][1]))
    return core.digest(["projection/1", core.ANALYZER, captured.project,
                        captured.title, captured.branch, inputs])


def _reuse(path, key, captured):
    if not key or not path.is_file():
        return None
    try:
        cached = core.load(path)
        if cached["key"] != key or cached["digest"] != core.digest([key, cached["documents"]]):
            return None
        docs = cached["documents"]
        heads = {s.repository: s.commit for s in captured.sources}
        for mask in ("both", "code", "tests"):
            for doc in docs[mask]:
                head = heads[doc["repo"]]
                doc.update(projectRevision=captured.revision, revision=head,
                           layers={doc["layer"]: head})
        return docs
    except (OSError, KeyError, TypeError, ValueError, RecursionError):
        return None


def analyze(captured):
    directory = captured.workspace
    latest = directory / "latest.json"
    stats = {"pid": os.getpid()}
    key = _inputs(captured)
    docs = _reuse(latest, key, captured)
    stats["reused"] = docs is not None
    if docs is None:
        try:
            directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        except OSError:
            docs = projections.project_documents(captured)
        else:
            docs = projections.project_documents(captured, blob_cache=directory / "blobs.sqlite",
                                                 cache_stats=stats)
            if key:
                try:
                    core.save(latest, dict(key=key, documents=docs, digest=core.digest([key, docs])))
                except (OSError, ValueError):
                    pass  # The cache is disposable; publishing does not require it.
    return {"documents": docs, "stats": stats}


def main():
    request = json.load(sys.stdin.buffer)
    request["workspace"] = Path(request["workspace"])
    request["sources"] = tuple(
        projections._Source(s["repository"], Path(s["cache"]), s["commit"],
                            frozenset(tuple(pair) for pair in s["scope"]))
        for s in request["sources"]
    )
    result = analyze(projections._Capture(**request))
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False, separators=(",", ":"),
                                      allow_nan=False).encode())


if __name__ == "__main__":
    main()
