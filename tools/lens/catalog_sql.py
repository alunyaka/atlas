"""SQLite search projections for the live catalog.

The worker prepares compact examples and indexed package declarations once.
Search reconstructs only matching declarations and their supporting paths.
catalog_query still owns the public rules for evidence, aliases and pagination.
"""
from collections import defaultdict
import json


def _encode(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _service(doc):
    nodes = doc.get("nodes", [])
    summary = {k: v for k, v in doc.items() if k not in ("nodes", "edges")}
    examples = []
    counts = defaultdict(int)
    declarations = []
    flags = set()
    for i, node in enumerate(nodes):
        test = node["testOnly"]
        flags.add(test)
        if node["kind"] in ("file", "test"):
            # Six preserve the first five and the "more" flag even when the
            # caller narrows the query to a single language or layer.
            key = test, node["kind"], node.get("language")
            counts[key] += 1
            if counts[key] <= 6:
                examples.append((i, node))
        elif node["kind"] == "package":
            declarations.append(i)
    sources, uses = defaultdict(set), defaultdict(dict)
    for edge in doc.get("edges", []):
        src, dest = edge["source"], edge["target"]
        if nodes[src]["kind"] != "file":
            continue
        if edge["kind"] == "imports" and nodes[dest]["kind"] == "package":
            sources[dest].add(src)
        elif edge["kind"] == "uses" and nodes[dest]["kind"] == "technology":
            uses[src][dest] = edge["line"]
    proofs = []
    has_paths = False
    for src in sorted({i for group in sources.values() for i in group}):
        links = [(dest, nodes[dest], line) for dest, line in uses.get(src, {}).items()]
        has_paths |= bool(links)
        proofs.append((src, _encode((nodes[src], links))))
    # This is the stable candidate ordering used by catalog_query._rows.
    # With no possible path evidence a service page needs only the first 50.
    declarations.sort(key=lambda i: (nodes[i]["ecosystem"], nodes[i]["name"], str(nodes[i]["version"])))
    packages = []
    for rank, i in enumerate(declarations):
        pkg = nodes[i]
        packages.append((rank, pkg["name"].casefold(), (pkg["version"] or "unknown").casefold(),
                         pkg["testOnly"], _encode((i, pkg, sorted(sources.get(i, ()))))))
    summary.update(_scopes=sorted(flags), _paths=has_paths, _examples=examples)
    return _encode(summary), packages, proofs


def prepare(projections):
    """Do the expensive part outside the SQLite write transaction."""
    return [(mask, ordinal, *_service(doc))
            for mask, docs in projections.items() for ordinal, doc in enumerate(docs)]


def replace(db, pid, rows):
    """Use the same transaction as the revision and the full diagnostic copy."""
    db.execute("DELETE FROM catalog_services WHERE project=?", (pid,))
    for mask, ordinal, header, packages, proofs in rows:
        sid = db.execute(
            "INSERT INTO catalog_services(project,mask,ordinal,summary) VALUES(?,?,?,?)",
            (pid, mask, ordinal, header),
        ).lastrowid
        db.executemany("INSERT INTO catalog_packages VALUES(?,?,?,?,?,?)",
                       ((sid, *row) for row in packages))
        db.executemany("INSERT INTO catalog_imports VALUES(?,?,?)",
                       ((sid, *row) for row in proofs))


def _matching(db, sid, doc, opts, kind):
    clauses, params = ["service=?"], [sid]
    for key in ("package", "version"):
        if opts.get(key):
            clauses.append("name=?" if key == "package" else "version=?")
            params.append(opts[key].casefold())
    if opts["scope"] != "all":
        clauses.append("test=?")
        params.append(int(opts["scope"] == "tests"))
    where = " AND ".join(clauses)
    limit = ""
    if kind != "packages" and not doc["_paths"] and not opts.get("uses") and not opts.get("evidence"):
        doc["_packageCount"] = db.execute(
            "SELECT count(*) FROM catalog_packages WHERE " + where, params
        ).fetchone()[0]
        limit = " LIMIT 50"
    sql = "SELECT data FROM catalog_packages WHERE " + where + " ORDER BY ordinal" + limit
    for row in db.execute(sql, params):
        yield json.loads(row[0])


def _restore(db, sid, doc, opts, kind):
    # Original node order matters for file examples and the choice of evidence.
    nodes = dict(doc.pop("_examples"))
    links = []
    sources = set()
    for idx, package, imports in _matching(db, sid, doc, opts, kind):
        nodes[idx] = package
        sources.update(imports)
        links.extend((src, idx, "imports", 0) for src in imports)
    keys = sorted(sources)
    for start in range(0, len(keys), 500):
        ids = keys[start:start + 500]
        sql = "SELECT source,data FROM catalog_imports WHERE service=? AND source IN (" + ",".join("?" * len(ids)) + ")"
        for src, data in db.execute(sql, (sid, *ids)):
            nodes[src], uses = json.loads(data)
            for target, tech, line in uses:
                nodes[target] = tech
                links.append((src, target, "uses", line))
    order = sorted(nodes)
    offsets = {old: new for new, old in enumerate(order)}
    doc["nodes"] = [nodes[i] for i in order]
    doc["edges"] = [dict(source=offsets[src], target=offsets[dst], kind=kind, line=line)
                    for src, dst, kind, line in links]
    return doc


def select_documents(db, pid, mask, options, kind):
    """Only read the projection for this project's current permission mask."""
    sql = "SELECT id,summary FROM catalog_services WHERE project=? AND mask=? ORDER BY ordinal"
    return [_restore(db, sid, json.loads(header), options, kind)
            for sid, header in db.execute(sql, (pid, mask))]
