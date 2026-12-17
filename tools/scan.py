"""Compare only the inventories supplied for the caller's exact Atlas snapshot.

A scan cannot extend the source allowlist, read arbitrary paths or change Git.
Decisions refer to a single finding and are invalidated with their evidence.
"""

import json
import secrets
import time

from .links import permalink
from .reconcile import reconcile, validate_scan
from .service import require


def _commits(project, revision):
    if not project.spec:
        return {"code": revision, "tests": revision}
    heads = project.repo.resolve(revision)
    return {layer: heads[project.repo.keys[layer]] for layer in ("code", "tests")}


def _files(project, manifest, layer):
    if project.spec:
        return list(project.spec["layers"][layer]["paths"])
    root = project.repo.root
    return [(root + "/" if root else "") + path for path in manifest["layers"][layer]]


def _url(project, layer, commit, item):
    if not item["path"] or not item["line"] or item["kind"] == "implementation":
        return None  # The declaration of an unimplemented transition belongs to analysis.
    rid = project.repo.keys[layer] if project.spec else project.id
    remote = (project.repo.api.get(rid) if project.spec else None) or project.connections[rid]
    if not remote.get("web"):
        return None
    return permalink(remote["web"], remote["provider"], commit, {
        "path": item["path"], "start": item["line"], "end": item["end"] or item["line"],
    })


def _audit(db, project, revision, branch, actor, action):
    db.execute(
        "INSERT INTO audit VALUES(NULL,?,?,?,?,?,?)",
        (int(time.time()), actor, action, project.id, branch, revision),
    )


def store_scan(project, model, revision, branch, body):
    layers = validate_scan(
        body, project=project.id, revision=revision, layout=project.version,
        commits=_commits(project, revision),
    )
    findings = reconcile(model, layers)
    current = {(row["layer"], row["id"]): row["fingerprint"] for row in findings}
    with project.state.db() as db:
        db.execute("BEGIN IMMEDIATE")
        for layer, data in layers.items():
            key = project.scope, revision, layer
            serialized = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
            db.execute(
                """INSERT INTO scans VALUES(?,?,?,?,?)
                   ON CONFLICT(project,revision,layer) DO UPDATE SET
                   payload=excluded.payload,created=excluded.created
                   WHERE scans.payload<>excluded.payload""",
                (*key, int(time.time()), serialized),
            )
            previous = db.execute(
                "SELECT finding,fingerprint FROM scan_decisions WHERE project=? AND revision=? AND layer=?", key
            ).fetchall()
            # Discard old decisions even when the same ID might later reappear.
            db.executemany(
                "DELETE FROM scan_decisions WHERE project=? AND revision=? AND layer=? AND finding=?",
                [(*key, name) for name, digest in previous if current.get((layer, name)) != digest],
            )
        _audit(db, project, revision, branch, "CI", "scan")
    # A CI token can publish, but is not a read token for project data.
    return {"revision": revision}


def read_scan(project, model, revision, manifest, access, is_head):
    allowed = {layer for layer in ("code", "tests") if access[layer] != "none"}
    require(allowed)
    key = project.scope, revision
    with project.state.db() as db:
        records = db.execute("SELECT layer,created,payload FROM scans WHERE project=? AND revision=?", key)
        raw, layers = {}, {}
        for layer, created, payload in records:
            if layer not in allowed:
                continue
            source = raw[layer] = json.loads(payload)
            layers[layer] = {
                **{k: source[k] for k in ("commit", "base", "roots", "exclude")},
                "files": [{"path": f["path"], "status": f["status"]} for f in source["files"]],
                "created": created, "editable": is_head and access[layer] == "edit",
                "allowedFiles": _files(project, manifest, layer),
            }
        saved = {
            (row["layer"], row["finding"], row["fingerprint"]):
                {k: row[k] for k in ("action", "reason", "author", "created", "version")}
            for row in db.execute("SELECT * FROM scan_decisions WHERE project=? AND revision=?", key)
            if row["layer"] in allowed
        }
    findings = reconcile(model, raw) if raw else []
    for item in findings:
        layer = item["layer"]
        item["decision"] = saved.get((layer, item["id"], item["fingerprint"]))
        item["url"] = _url(project, layer, layers[layer]["commit"], item)
    return {
        "project": project.id, "revision": revision, "layout": project.version,
        "layers": layers, "findings": findings,
    }


def decide_scan(project, model, revision, branch, manifest, actor, access, body):
    # Project.execute serializes this entire operation with scan publication.
    action, reason = body.get("action"), body.get("reason")
    fields = {"revision", "layout", "id", "fingerprint", "action", "reason"}
    require(
        body.keys() <= fields | {"previous"} and fields <= body.keys()
        and action in ("accept", "reject", "reopen")
        and all(isinstance(body[k], str) for k in body)
        and len(reason) <= 500 and reason.isprintable()
        and (bool(reason.strip()) if action == "reject" else not reason),
        "Проверьте решение и причину отклонения", 422,
    )
    require(access["code"] == "edit" or access["tests"] == "edit")
    result = read_scan(project, model, revision, manifest, access, True)
    item = next((row for row in result["findings"] if row["id"] == body["id"]), None)
    require(item and item["fingerprint"] == body["fingerprint"], "Основание изменилось. Сверьте снова.", 409)
    layer = item["layer"]
    require(access[layer] == "edit")
    key = project.scope, revision, layer, item["id"]
    with project.state.db() as db:
        if action == "reopen":
            cursor = db.execute(
                """DELETE FROM scan_decisions WHERE project=? AND revision=? AND layer=? AND finding=?
                   AND fingerprint=? AND version=?""",
                (*key, item["fingerprint"], body.get("previous")),
            )
            item["decision"] = None
        else:
            decision = {
                "action": action, "reason": reason.strip(), "author": actor,
                "created": int(time.time()), "version": secrets.token_hex(16),
            }
            cursor = db.execute(
                "INSERT OR IGNORE INTO scan_decisions VALUES(?,?,?,?,?,?,?,?,?,?)",
                (*key, item["fingerprint"], *decision.values()),
            )
            item["decision"] = decision
        require(cursor.rowcount == 1, "Решение изменилось. Сверьте снова.", 409)
        _audit(db, project, revision, branch, actor, "scan:" + action)
    return result
