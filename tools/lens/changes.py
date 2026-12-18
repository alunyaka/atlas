"""Compare read-only scans, explain the effects of changes and run local or CI checks."""

from collections import Counter, defaultdict, deque
import json


_SYMBOLS = {"class", "function", "method", "test"}
_COORDINATES = {"line", "end", "column", "endColumn"}
_CATEGORIES = {
    "package": "dependency", "manifest": "dependency", "image": "build",
    "route": "api", "contract": "contract", "table": "schema", "column": "schema",
    "index": "schema", "migration": "schema", "module": "module", "file": "file",
}


def _compatible(before, after):
    for key in ("schema", "repo", "analyzer", "profile", "roots", "excluded"):
        a, b = before.get(key), after.get(key)
        if key in {"roots", "excluded"}:
            a, b = sorted(a or ()), sorted(b or ())
        if a != b:
            raise ValueError(f"Снимки несопоставимы ({key}). Повторите сканирование с одинаковыми настройками.")
    if before.get("schema") != "atlas-scan/1":
        raise ValueError("Требуются два снимка atlas-scan/1.")


def _header(schema, before, after):
    return {
        "schema": schema, "base": before["revision"], "head": after["revision"],
        "profile": after.get("profile"), "partial": bool(before.get("partial") or after.get("partial")),
        "issues": [{**issue, "side": side} for side, snapshot in (("base", before), ("head", after))
                   for issue in snapshot.get("issues", ())],
    }


def _index(snapshot):
    return {node["id"]: node for node in snapshot["nodes"]}


def _verified_python(snapshot):
    # An unresolved table does not prevent an exact comparison of two parsed Python files.
    if not snapshot.get("issues"):
        return set()
    skipped = {i["path"] for i in snapshot["issues"] if i["code"] not in {"info", "excluded", "sql"}}
    if "." in skipped:
        return set()
    return {n["path"] for n in snapshot["nodes"]
            if n.get("language") == "python" and n["kind"] in _SYMBOLS} - skipped


def _unknown(node, opposite, verified):
    return (opposite.get("partial") and
            not (node.get("language") == "python" and node["kind"] in _SYMBOLS and node["path"] in verified))


def _fields(a, b):
    changed = set()
    for key in a.keys() | b.keys():
        if key in _COORDINATES or (key in a and key in b and a[key] == b[key]):
            continue
        if key == "digest" and b["kind"] in _SYMBOLS:
            key = "body"
        changed.add(key)
    if a["path"] != b["path"]:
        changed.add("path")
    if any(a.get(key) != b.get(key) for key in _COORDINATES):
        changed.add("location")
    return sorted(changed)


def _edge_index(snapshot):
    # Coordinates change on an ordinary line shift, including the location of every call.
    result = {}
    for edge in snapshot["edges"]:
        attrs = {k: v for k, v in edge.items() if k not in _COORDINATES}
        key = json.dumps(attrs, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        result.setdefault(key, edge)
    return result


def _edge_diff(before, after):
    old, new = _edge_index(before), _edge_index(after)
    result = []
    for key in sorted(old.keys() ^ new.keys()):
        if key in old:
            edge, status = old[key], "unknown" if after.get("partial") else "removed"
        else:
            edge, status = new[key], "unknown" if before.get("partial") else "added"
        result.append({**edge, "status": status, "side": "base" if key in old else "head"})
    return result


def _identity(node):
    return node["kind"], node.get("language"), node.get("symbol", node["name"]), node.get("digest")


def _candidate_index(nodes):
    by_identity, by_body, by_name = defaultdict(list), defaultdict(list), defaultdict(list)
    for node in nodes:
        if node["kind"] in _SYMBOLS and node.get("digest"):
            by_identity[_identity(node)].append(node["id"])
            by_body[(node["kind"], node["digest"])].append(node["id"])
            # A split such as save() -> save_order(), save_items() needs a human decision.
            by_name[(node["kind"], node["path"], node["name"].split("_", 1)[0])].append(node["id"])
    return by_identity, by_body, by_name


def _row(a, b, status, fields=()):
    node = b or a
    return {"id": node["id"], "kind": node["kind"], "status": status,
            "category": _CATEGORIES.get(node["kind"], "symbol" if node["kind"] in _SYMBOLS else node["kind"]),
            "fields": list(fields), "before": a, "after": b}


def _one_sided(old, new, before, after):
    base_files, head_files = _verified_python(before), _verified_python(after)
    removed = sorted(old.keys() - new.keys())
    added = sorted(new.keys() - old.keys())
    complete = not (before.get("partial") or after.get("partial"))
    previous, _, _ = _candidate_index(old[k] for k in removed)
    identities, bodies, names = _candidate_index(new[k] for k in added)
    paired = set()
    for key in removed:
        node = old[key]
        identity = _identity(node)
        targets = identities.get(identity, ())
        if complete and len(targets) == 1 and len(previous[identity]) == 1:
            candidate = new[targets[0]]
            if candidate["path"] != node["path"]:
                paired.add(candidate["id"])
                yield {**_row(node, candidate, "moved", _fields(node, candidate)), "certainty": "candidate"}
                continue
        row = _row(node, None, "unknown" if _unknown(node, after, head_files) else "removed")
        if node["kind"] in _SYMBOLS:
            candidates = bodies.get((node["kind"], node.get("digest")))
            if not candidates:
                candidates = names.get((node["kind"], node["path"], node["name"].split("_", 1)[0]))
            if candidates:
                row.update(candidates=candidates[:10], candidatesTruncated=len(candidates) > 10)
        yield row
    for key in added:
        if key not in paired:
            yield _row(None, new[key], "unknown" if _unknown(new[key], before, base_files) else "added")


def diff(before, after, *, hide_relocations=False):
    """Keep evidence on both sides. A probable move never rewrites a binding."""
    _compatible(before, after)
    old, new = _index(before), _index(after)
    rows = list(_one_sided(old, new, before, after))
    for key in old.keys() & new.keys():
        fields = _fields(old[key], new[key])
        if fields:
            status = "relocated" if fields == ["location"] else "changed"
            rows.append(_row(old[key], new[key], status, fields))
    rows.sort(key=lambda r: r["id"])
    counts = Counter(row["status"] for row in rows)
    if hide_relocations:
        rows = [row for row in rows if row["status"] != "relocated"]
    return {**_header("atlas-diff/1", before, after), "changes": rows,
            "counts": dict(counts), "edges": _edge_diff(before, after)}


def _focus(nodes, selectors):
    aliases = defaultdict(set)
    for key, node in nodes.items():
        if node["kind"] == "file":
            aliases[node["path"]].add(key)
        if node.get("symbol"):
            aliases[node["symbol"]].add(key)
            aliases[node["symbol"].replace("::", ".")].add(key)
            aliases[node["path"] + "::" + node["symbol"]].add(key)
        aliases[node["name"]].add(key)
    result = set()
    for selector in selectors:
        if selector in nodes:
            result.add(selector)
            continue
        matches = sorted(aliases.get(selector, ()))
        if not matches:
            raise ValueError(f"Объект не найден в снимках: {selector}.")
        if len(matches) > 1:
            raise ValueError("Укажите точный ID объекта. Возможны " + ", ".join(matches[:5]))
        result.add(matches[0])
    return result


def _affected(analysis):
    result = {node["id"] for row in analysis["changes"] if row["status"] != "relocated"
              for node in (row["before"], row["after"]) if node}
    # Changing an import or wiring an existing API can change a consumer without changing its body.
    result.update(edge["source"] for edge in analysis["edges"] if edge["kind"] != "contains")
    return result


def _candidate(edge):
    return edge.get("certainty", "explicit") not in {"explicit", "confirmed"}


def _walk(snapshot, nodes, roots, side, depth, limit):
    backwards = defaultdict(list)
    connections = set()
    for edge in snapshot["edges"]:
        if edge["source"] not in nodes or edge["target"] not in nodes:
            continue
        if edge["kind"] == "contains":
            # Table-level reads may rely on the altered column. A container by itself is not a caller.
            if nodes[edge["source"]]["kind"] != "table" or nodes[edge["target"]]["kind"] not in {"column", "index"}:
                continue
            edge = {**edge, "certainty": "candidate"}
        identity = (edge["source"], edge["target"], edge["kind"], _candidate(edge))
        if identity in connections:
            continue
        connections.add(identity)
        backwards[edge["target"]].append(edge)
    for adjacent in backwards.values():
        adjacent.sort(key=lambda edge: (_candidate(edge), edge["source"], edge["kind"]))
    # A traversal may start from thousands of changes. Limit the work as well as the returned paths.
    queue = deque(([key], []) for key in sorted(roots & nodes.keys()))
    paths = defaultdict(list)
    seen = set()
    remaining = min(100_000, max(1000, 20 * limit))
    truncated = False
    while queue and remaining:
        ids, edges = queue.popleft()
        cursor = ids[-1]
        for edge in backwards.get(cursor, ()):
            source = edge["source"]
            if source in ids:
                continue
            if len(edges) >= depth:
                truncated = True
                break
            if not remaining:
                truncated = True
                break
            remaining -= 1
            route = ids + [source]
            chain = edges + [edge]
            if len(paths[source]) < 3:
                paths[source].append({
                    "side": side, "ids": route, "edges": chain,
                    "certainty": "candidate" if any(_candidate(e) for e in chain) else "explicit",
                })
            else:
                truncated = True
            # Expand each origin/consumer pair only once. Keep other reasons on the consumer itself.
            if (ids[0], source) not in seen:
                queue.append((route, chain))
                seen.add((ids[0], source))
    return paths, bool(queue) or truncated


def _state(key, old, new, before, after, base_files, head_files):
    if key in old and key in new:
        return "existing"
    if key in old:
        return "unknown" if _unknown(old[key], after, head_files) else "removed"
    return "unknown" if _unknown(new[key], before, base_files) else "added"


def impact(before, after, *, focus=(), depth=5, limit=200, model=None, base_model=None,
           history=None, analysis=None):
    """Walk reversed dependencies on both sides independently, never splicing two revisions."""
    if not (1 <= depth <= 20 and 1 <= limit <= 5000):
        raise ValueError("Допустимая глубина 1–20, число результатов 1–5000.")
    _compatible(before, after)
    old, new = _index(before), _index(after)
    if focus:
        roots = _focus({**old, **new}, [focus] if isinstance(focus, str) else focus)
        # Selecting a whole file or a class explicitly includes its members as separate origins.
        roots |= {edge["target"] for snapshot in (before, after) for edge in snapshot["edges"]
                  if edge["kind"] == "contains" and edge["source"] in roots
                  and (new.get(edge["source"]) or old[edge["source"]])["kind"] in {"file", "class"}}
    else:
        if analysis is not None and (analysis["base"], analysis["head"]) != (before["revision"], after["revision"]):
            raise ValueError("Сравнение относится к другим ревизиям.")
        roots = _affected(analysis if analysis is not None else diff(before, after))
    left, cut_left = _walk(before, old, roots, "base", depth, limit)
    right, cut_right = _walk(after, new, roots, "head", depth, limit)
    items = []
    base_files, head_files = _verified_python(before), _verified_python(after)
    for key in left.keys() | right.keys():
        paths = left.get(key, []) + right.get(key, [])
        paths.sort(key=lambda x: (len(x["edges"]), x["certainty"] != "explicit", x["side"], x["ids"]))
        node = new[key] if key in right else old[key]
        items.append({
            **{k: node[k] for k in ("id", "kind", "name", "path", "line", "end", "symbol") if k in node},
            "side": ("both" if key in left else "head") if key in right else "base",
            "degree": "direct" if len(paths[0]["edges"]) == 1 else "indirect",
            "distance": len(paths[0]["edges"]),
            "status": _state(key, old, new, before, after, base_files, head_files),
            "paths": paths,
        })
    items.sort(key=lambda item: (item["distance"], item["status"] != "existing", item["id"]))
    truncated = cut_left or cut_right or len(items) > limit
    bindings = []
    selected = items[:limit]
    for side, snapshot, data in (("base", before, base_model), ("head", after, model)):
        if data is not None:
            from .delivery import bind, impact_bindings
            ids = {row["id"] for row in selected if row["side"] in {side, "both"}} | roots
            ids.intersection_update(old if side == "base" else new)
            mapping = bind(snapshot, data, base=before, previous=base_model, history=history) if side == "head" else None
            for binding in impact_bindings(snapshot, data, sorted(ids), bindings=mapping):
                bindings.append({**binding, "side": side})
    return {**_header("atlas-impact/1", before, after), "roots": sorted(roots),
            "items": selected, "bindings": bindings, "truncated": truncated, "depth": depth,
            "limit": limit, "total": len(items)}


def _pair(args):
    from .core import scan
    opts = dict(profile=args.profile, roots=args.root, cache=not args.no_cache and not getattr(args, "ci", False))
    before = scan(args.repo, args.base, **opts)
    if args.command == "check" and not args.ci:
        after = scan(args.repo, staged=args.staged, worktree=not args.staged, **opts)
    else:
        after = scan(args.repo, args.head, **opts)
    return before, after


def _summary(report):
    """The complete, machine-readable evidence remains available via --json."""
    lines = [f"Atlas · {report['base'][:12]} → {report['head'][:12]} · {report['profile']}"]
    details = []
    if report["schema"] == "atlas-diff/1":
        names = {"added": "добавлен", "removed": "удалён", "changed": "изменён",
                 "moved": "возможный перенос", "relocated": "сдвиг строк", "unknown": "неизвестно"}
        lines.append(" · ".join(f"{names[key]} {n}" for key, n in report["counts"].items())
                     or "Изменений объектов нет")
        for row in report["changes"]:
            addresses = [f"{n['path']}:{n['line']}–{n['end']}" for n in (row["before"], row["after"]) if n]
            details.append(" · ".join([names[row["status"]], row["id"], " → ".join(addresses),
                                       ", ".join(row["fields"])]).strip(" ·"))
        for edge in report["edges"]:
            details.append(f"{names[edge['status']]} · {edge['source']} → {edge['kind']} → {edge['target']}")
    elif report["schema"] == "atlas-impact/1":
        lines.append(f"Исходных объектов {len(report['roots'])} · потребителей в выдаче {len(report['items'])}")
        for row in report["items"]:
            path = row["paths"][0]
            degree = "прямое" if row["degree"] == "direct" else "косвенное"
            if path["certainty"] == "candidate":
                degree += " (предположение)"
            details.append(f"{degree} · {row['status']} · {row['side']} · " + " ← ".join(path["ids"]))
        for row in report["bindings"]:
            details.append(f"{row['side']} · {row['node']} · {row['scenario']} · {row['status']} · "
                           f"проверки {', '.join(row['tests']) or '—'} · пробелы {', '.join(row['gaps']) or '—'}")
        if report["truncated"]:
            lines.append("Обход ограничен. Уточните --focus, --depth или --limit.")
    else:
        lines.append(f"{report['mode']} · {report['status']} · правил {len(report['rules'])} · "
                     f"изменений {len(report['changes'])} · сообщений {len(report['findings'])}")
        for row in report["findings"]:
            source = row["source"]
            details.append(f"{row['status']} · {row['rule']} · {row['owner']} · {row['object']} · "
                           f"{source['path']}:{source['line']} · {row['message']} {row['fix']}")
        if not report["rules"]:
            lines.append("Без файла --policy доступны только сведения об изменениях и диагностике.")
            details.extend(f"{row['status']} · {row['id']}" for row in report["changes"])
    if report.get("partial") or report.get("dataStatus", "complete") != "complete":
        lines.append("Данные неполны. Сохраняйте остальные проверки в плане регрессии.")
    for issue in report["issues"][:5]:
        lines.append(f"{issue['side']} · {issue['path']} · {issue['reason']}")
    lines.extend(details[:60])
    if len(details) > 60 or len(report["issues"]) > 5:
        lines.append("Часть строк свёрнута. Все доступные результаты — с --json.")
    return "\n".join(lines)


def run_diff(args):
    report = diff(*_pair(args), hide_relocations=args.hide_relocations)
    return report if args.json else _summary(report)


def run_impact(args):
    before, after = _pair(args)
    models = {}
    if args.history:
        from .core import load
        if not args.model:
            raise ValueError("Для истории привязок требуется --model.")
        models["history"] = load(args.history)
    if args.model or args.base_model:
        from .delivery import read_model
        for field, snapshot in (("model", after), ("base_model", before)):
            path = getattr(args, field)
            if path:
                models[field] = read_model(path, repo=args.repo, ref=snapshot["revision"])
    report = impact(before, after, focus=args.focus, depth=args.depth, limit=args.limit, **models)
    return report if args.json else _summary(report)


def _policy(repo, source, path):
    from .core import MAX_FILE, git, git_files, local_file
    if source["mode"] == "worktree":
        raw = local_file(repo, path)
    else:
        file = git_files(repo, source["revision"]).get(path)
        if not file or file[0] > MAX_FILE:
            raise ValueError("В доверенном дереве нет обычного файла правил размером до 2 МиБ.")
        raw = git(repo, "cat-file", "blob", file[1], limit=MAX_FILE)
    def unique(items):
        result = dict(items)
        if len(result) != len(items):
            raise ValueError("Повтор ключа.")
        return result

    try:
        return json.loads(raw, object_pairs_hook=unique)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise ValueError("Укажите корректный файл правил JSON.") from exc


def run_check(args):
    from .changes_policy import check
    if args.ci:
        if not args.policy or not args.base or not args.head:
            raise ValueError("Для CI укажите --base, --head и путь --policy внутри базовой ревизии.")
    elif args.head or args.base:
        raise ValueError("Для проверки указанной пары ревизий используйте --ci.")
    else:
        args.base = "HEAD"
    before, after = _pair(args)
    source = before if args.ci else after
    policy = _policy(args.repo, source, args.policy) if args.policy else {"schema": "atlas-policy/1", "rules": []}
    result = check(before, after, policy, ci=args.ci, require_complete=args.require_complete)
    result.update(mode="ci" if args.ci else "staged" if args.staged else "worktree",
                  policyPath=args.policy, policyRevision=source["revision"] if args.policy else None)
    if not args.json:
        result["_text"] = _summary(result)
    return result


def register(subparsers):
    descriptions = {
        "diff": ("Сравнить снимки двух ревизий Git", run_diff),
        "impact": ("Показать потребителей и цепочки влияния", run_impact),
        "check": ("Проверить рабочее дерево, индекс Git или кандидат в CI", run_check),
    }
    for name, (description, run) in descriptions.items():
        parser = subparsers.add_parser(name, help=description, description=description)
        parser.set_defaults(run=run, command=name)
        parser.add_argument("--repo", default=".", help="Корень локального Git-репозитория")
        parser.add_argument("--root", action="append", default=[], help="Область поиска. Можно повторить.")
        parser.add_argument("--profile", default="default", help="Один профиль для обеих сторон")
        parser.add_argument("--no-cache", action="store_true", help="Повторить сканирование без кеша")
        if name in {"diff", "impact"}:
            parser.add_argument("base", metavar="BASE", help="Базовая ревизия")
            parser.add_argument("head", metavar="HEAD", nargs="?", default="HEAD", help="Кандидат, по умолчанию HEAD")
        if name == "diff":
            parser.add_argument("--hide-relocations", action="store_true", help="Свернуть сдвиги координат")
        if name == "impact":
            parser.add_argument("--focus", action="append", default=[], help="ID или однозначное имя. Можно повторить.")
            parser.add_argument("--depth", type=int, default=5, help="Длина пути от 1 до 20")
            parser.add_argument("--limit", type=int, default=200, help="Число потребителей от 1 до 5000")
            parser.add_argument("--model", help="Каталог .atlas в ревизии кандидата")
            parser.add_argument("--base-model", help="Каталог .atlas в базовой ревизии")
            parser.add_argument("--history", help="Файл подтверждённых решений atlas-bindings/1")
        if name == "check":
            mode = parser.add_mutually_exclusive_group()
            mode.add_argument("--staged", "--pre-commit", action="store_true", help="Сравнить HEAD и индекс")
            mode.add_argument("--ci", action="store_true", help="Проверить две ревизии по правилам базы")
            parser.add_argument("--base", help="Базовая ревизия для CI")
            parser.add_argument("--head", help="Кандидат для CI")
            parser.add_argument("--policy", help="Относительный путь к JSON с правилами")
            parser.add_argument("--require-complete", action="store_true", help="Считать неполные данные сбоем проверки")
