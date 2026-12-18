"""Read-only resolution of Atlas intent and its source evidence, R3.5."""

from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from ..links import safe_path
from ..repo import MANIFEST, MAX_FILE, MAX_PROJECT
from ..service import parse_files
from .core import digest, git, git_files, load, save, scan
from .delivery_release import release
from .delivery_plan import plan


RESOLVED = frozenset({"matched", "moved", "accepted"})
DECISIONS = {"accept": "accepted", "reject": "rejected", "defer": "deferred"}


def read_model(model, *, repo=None, ref=None):
    """Read an Atlas directory or a single model. Resolve Git without a checkout."""
    if isinstance(model, dict):
        if ref is not None:
            raise ValueError("Для чтения модели из Git укажите путь к файлам")
        return model
    path = Path(model)
    files = {}
    size = 0

    def include(key, length, read):
        nonlocal size
        if key != MANIFEST and not key.endswith(".atlas"):
            return
        size += length
        if not safe_path(key) or length > MAX_FILE or size > MAX_PROJECT:
            raise ValueError("Проверьте путь и размер модели Atlas")
        files[key] = read().decode("utf-8")

    if ref is None:
        if repo is not None:
            base = Path(repo).resolve()
            path = base / path
            if ".." in path.parts or not path.is_relative_to(base) or path.resolve() != path:
                raise ValueError("Модель должна находиться внутри выбранной рабочей копии")
        if path.is_symlink():
            raise ValueError("Символическая ссылка на модель запрещена")
        paths = [path] if path.is_file() else [path / MANIFEST, *sorted(path.rglob("*.atlas"))]
        for file in paths:
            if file.is_symlink():
                raise ValueError("Символическая ссылка на файл модели запрещена")
            if file.is_file():
                key = file.name if path == file else file.relative_to(path).as_posix()
                include(key, file.stat().st_size, file.read_bytes)
    else:
        repo = repo or "."
        if path.is_absolute():
            if not path.is_relative_to(Path(repo).resolve()):
                raise ValueError("Модель должна находиться в выбранном репозитории")
            path = path.relative_to(Path(repo).resolve())
        if ".." in path.parts or not ref or ref.startswith("-"):
            raise ValueError("Проверьте ревизию и относительный путь модели")
        revision = git(repo, "rev-parse", "--verify", "--end-of-options", ref + "^{tree}").decode().strip()
        skipped = []
        inventory = git_files(repo, revision, skipped=skipped)
        if any(PurePosixPath(name).is_relative_to(path) and name.endswith((".atlas", MANIFEST))
               for name in skipped):
            raise ValueError("В репозитории пропущена ссылка или нестандартный файл модели")
        for name, (length, blob) in inventory.items():
            file = PurePosixPath(name)
            if file.is_relative_to(path):
                key = file.name if path == file else file.relative_to(path).as_posix()
                include(key, length, lambda: git(repo, "cat-file", "blob", blob))
    if not files:
        raise ValueError("Не найдены файлы модели .atlas")
    return parse_files(files, unassigned=MANIFEST not in files)[0]


def _symbol(value):
    return (value or "").removesuffix("()").replace(".", "::")


def _address(obj, role):
    if role == "implement":
        return obj.get("source"), _symbol(obj.get("handler")), None
    if marker := obj.get("marker"):
        return marker["path"], _symbol(marker["symbol"]), [marker["start"], marker["end"]]
    path, _, symbol = obj["target"].partition("::")
    return path, _symbol(symbol), None


def _location(node):
    return {k: node.get(k) for k in ("id", "path", "symbol", "line", "end")}


def _content(node):
    return [node.get(k) for k in ("digest", "assertions", "signature")]


class _Symbols:
    """A file and a fully qualified name are needed for an exact match."""

    def __init__(self, snapshot):
        self.lookup, self.names, self.digests = (defaultdict(list) for _ in range(3))
        for node in snapshot["nodes"]:
            if node.get("kind") not in ("class", "function", "test", "method") or not node.get("symbol"):
                continue
            name = _symbol(node["symbol"])
            self.lookup[node["path"], name].append(node)
            self.names[name].append(node)
            if node.get("digest"):
                self.digests[node["kind"], node["digest"]].append(node)
        self.partial = snapshot.get("partial", False)
        self.skipped = {i.get("path") for i in snapshot.get("issues", [])}
        self.roots = snapshot.get("roots") or ["."]

    def complete(self, path):
        if not path or path in self.skipped or not path.endswith((".py", ".js", ".mjs")):
            return False
        if not any(PurePosixPath(path).is_relative_to(r) for r in self.roots):
            return False
        return not self.partial

    def exact(self, path, symbol, *, module=False):
        direct = self.lookup.get((path, symbol), [])
        if direct or not module or not path or not path.endswith(".py") or not symbol:
            return direct
        # A Python implementation can include its complete module path in
        # the DSL. An actual Class.method on this file always takes precedence.
        prefix = path[:-3].removesuffix("/__init__").replace("/", "::") + "::"
        return self.lookup.get((path, symbol.removeprefix(prefix)), [])

    def find(self, path, symbol, old, *, module=False):
        direct = self.exact(path, symbol, module=module)
        if direct:
            return direct, len(direct) == 1
        candidates = {n["id"]: n for n in self.names.get(symbol, [])}
        if old:
            candidates.update({n["id"]: n for n in self.digests.get((old["kind"], old.get("digest")), [])})
        return [candidates[key] for key in sorted(candidates)], False


def _meaning(obj, role, model):
    if role == "test":
        scenario = model["scenarios"][obj["scenario"]]
        return [obj["scenario"], {k: scenario["expects"][k] for k in obj["covers"]},
                scenario["given"], scenario["steps"], scenario["use"]]
    return [model["modules"][obj["module"]]["transitions"][obj["transition"]],
            obj.get("at"), obj.get("status"), obj.get("calls")]


def _resolve(symbols, path, symbol, span, old, current, direct, changed, planned):
    if planned:
        return "planned", "Точка входа запланирована"
    if not path or not symbol:
        return "unknown", "В модели нет точного пути и символа"
    if current and not direct:
        return "review", "Выберите соответствие или подтвердите перенос"
    if not current:
        if symbols.complete(path):
            return "missing", "В проверенной области нет указанного символа"
        return "unknown", "Нет достаточных данных об исходнике"
    if changed:
        return "review", "Изменилось правило, привязка или состав проверок"
    if old and old.get("assertions") != current.get("assertions"):
        return "review", "Изменились утверждения теста"
    if old and _content(old) != _content(current):
        return "review", "Изменился обработчик или тело теста"
    if span and span != [current["line"], current["end"]]:
        return "moved", "Адрес пересчитан по файлу и имени символа"
    return "matched", "Сопоставлено по файлу и символу"


def _owner(obj):
    return obj.get("meta", {}).get("owner")


def _route(model, scenario):
    steps = []
    for step in scenario["steps"]:
        module = scenario["use"][step["instance"]]
        edge = model["modules"][module]["transitions"][step["transition"]]
        trigger = model["triggers"][edge["on"]]
        steps.append({"id": step["id"], "title": trigger.get("title") or edge["on"],
                      "transition": f'{module}.{step["transition"]}', "condition": edge["when"],
                      "instance": step["instance"], "via": step.get("via"),
                      "from": edge["source"], "to": edge["target"]})
    return steps


def _routes(model):
    keyed, transitions, requirements = {}, defaultdict(set), defaultdict(set)
    for key, req in model["requirements"].items():
        for ref in req["transitions"]:
            requirements[ref].add(key)
        for name in req["scenarios"]:
            requirements[name].add(key)
    for name, case in sorted(model["scenarios"].items()):
        route = _route(model, case)
        linked = set(requirements[name])
        related = set()
        for step in route:
            transitions[step["transition"]].add(name)
            related.update(requirements[step["transition"]])
            # Sharing login or a storage handler with another scenario does not
            # make this scenario responsible for the other scenario's rules.
            step["requirements"] = sorted(k for k in requirements[step["transition"]]
                                          if not model["requirements"][k]["scenarios"]
                                          or name in model["requirements"][k]["scenarios"])
            linked.update(step["requirements"])
        keyed[name] = {"id": name, "title": case["title"], "steps": route, "requirements": sorted(linked),
                       "directRequirements": [{"id": key, "title": model["requirements"][key]["title"]}
                                              for key in sorted(requirements[name])],
                       "relatedRequirements": sorted(related - requirements[name]),
                       "priority": case["priority"], "given": case["given"], "owner": _owner(case),
                       "rule": digest([case["given"], route,
                                       {k: model["requirements"][k]["text"] for k in sorted(linked)}])}
    return keyed, transitions, requirements


def _history(history, repo, product):
    if history is None:
        return []
    if (not isinstance(history, dict) or history.get("schema") != "atlas-bindings/1" or history.get("truncated")
            or history.get("product") != product or history.get("repo") != repo
            or not isinstance(history.get("history"), list)):
        raise ValueError("История должна относиться к тому же репозиторию и продукту")
    for row in history["history"]:
        if (not isinstance(row, dict) or not all(isinstance(row.get(k), str) for k in
               ("key", "revision", "fingerprint", "actor", "reason", "created"))
                or row.get("decision") not in DECISIONS):
            raise ValueError("Некорректное решение о привязке")
    return list(history["history"])


def _human(value):
    return isinstance(value, str) and value.isprintable() and 0 < len(value.strip()) <= len(value) <= 512


def bind(snapshot, model, *, base=None, previous=None, history=None, decisions=()):
    """Resolve identities, keeping declaration, candidate, decision and historical address distinct."""
    model = read_model(model)
    product = model["product"]["id"]
    if (not all(snapshot.get(k) for k in ("repo", "revision")) or not isinstance(snapshot.get("nodes"), list)
            or snapshot.get("schema", "atlas-scan/1") != "atlas-scan/1"):
        raise ValueError("Ожидается полный снимок atlas-scan/1")
    repo, revision = snapshot["repo"], snapshot["revision"]
    if base is not None and any(snapshot.get(k) != base.get(k) for k in
                                ("repo", "profile", "analyzer", "roots")):
        raise ValueError("У снимков разные репозитории, профили, области или анализаторы")
    prior = read_model(previous) if previous is not None else model
    if product != prior["product"]["id"]:
        raise ValueError("Модели относятся к разным продуктам")
    ledger = _history(history, repo, product)
    latest = {r["key"]: r for r in ledger}
    proposed = {}
    for decision in decisions:
        if (not isinstance(decision, dict) or not _human(decision.get("key"))
                or decision["key"] in proposed or decision.get("decision") not in DECISIONS
                or not all(_human(decision.get(k)) for k in ("actor", "reason"))):
            raise ValueError("Укажите ключ, одно решение, автора и причину")
        proposed[decision["key"]] = decision
    symbols, before = _Symbols(snapshot), _Symbols(base) if base is not None else None
    cases, routes, rules = _routes(model)
    covered = defaultdict(list)
    declared = defaultdict(list)
    implements, entries = {}, []
    for role, table in (("test", "tests"), ("implement", "implements")):
        for name, obj in sorted(model[table].items()):
            key = f"{role}:{name}"
            path, symbol, span = _address(obj, role)
            old_obj = prior[table].get(name)
            module = role == "implement"
            original = before.exact(*_address(old_obj, role)[:2], module=module) if old_obj and before else []
            old = original[0] if len(original) == 1 else None
            candidates, direct = symbols.find(path, symbol, old, module=module)
            by_id = {node["id"]: node for node in candidates}
            prior_choice = latest.get(key, {})
            request = proposed.pop(key, None)
            selected = request.get("node") if request else prior_choice.get("node")
            node = by_id.get(selected) if selected else None
            if request and selected and node is None:
                raise ValueError(f"{key} — кандидат вне предлагаемого списка")
            if not node and len(candidates) == 1:
                node = candidates[0]
            if request and request["decision"] == "accept" and not node:
                raise ValueError(f"{key} — укажите один существующий символ")
            meaning = _meaning(obj, role, model)
            changed = old_obj and (meaning != _meaning(old_obj, role, prior)
                                   or (path, symbol) != _address(old_obj, role)[:2])
            planned = role == "implement" and obj["status"] == "planned"
            current = node or (candidates[0] if candidates else None)
            state, reason = _resolve(symbols, path, symbol, span, old, current, direct, changed, planned)
            fingerprint = digest([repo, product, snapshot.get("profile"), snapshot.get("analyzer"), key,
                                  meaning, path, symbol,
                                  [(n["id"], _content(n)) for n in candidates]])
            if request:
                if request.get("fingerprint", fingerprint) != fingerprint:
                    raise ValueError(f"{key} — предложение устарело, повторите просмотр")
                prior_choice = {"key": key, "fingerprint": fingerprint, "revision": revision,
                                "decision": request["decision"], "actor": request["actor"],
                                "reason": request["reason"], "node": node and node["id"],
                                "created": datetime.now(timezone.utc).isoformat()}
                latest[key] = prior_choice
                ledger.append(prior_choice)
            if prior_choice.get("fingerprint") == fingerprint:
                state, reason = DECISIONS[prior_choice["decision"]], prior_choice["reason"]
            elif prior_choice and candidates:
                state, reason = "review", "Основание предыдущего решения изменилось"
            route_ids = [obj["scenario"]] if role == "test" else sorted(routes[name])
            linked = set(rules[name]) if role == "implement" else set()
            for case_id in route_ids:
                linked.update(cases[case_id]["requirements"])
            row = {"key": key, "role": role, "title": obj.get("handler") or name,
                   "status": state, "reason": reason, "node": node and node["id"],
                   "path": node["path"] if node else path, "symbol": node["symbol"] if node else symbol,
                   "line": node and node["line"], "end": node and node["end"],
                   "declared": {"path": path, "symbol": symbol, "lines": span},
                   "previous": {**_location(old), "revision": base["revision"]} if old else None,
                   "candidates": [_location(n) for n in candidates] if not direct else [],
                   "owner": _owner(obj) or _owner(model["components"].get(obj.get("at"), {})),
                   "component": obj.get("at"), "requirements": sorted(linked), "scenarios": route_ids,
                   "covers": list(obj.get("covers", [])), "fingerprint": fingerprint}
            entries.append(row)
            if role == "implement":
                implements[name] = (state in RESOLVED and obj["status"] == "done")
            else:
                for expect in obj["covers"]:
                    declared[obj["scenario"], expect].append(name)
                    if state in RESOLVED:
                        covered[obj["scenario"], expect].append(name)
    if proposed:
        raise ValueError("Указана неизвестная привязка")
    gaps = []
    for name, case in cases.items():
        case["expectations"] = []
        done = [implements.get(s["transition"], False) for s in case["steps"]]
        case["implementation"] = "done" if all(done) else ("partial" if any(done) else "missing")
        for expect, title in model["scenarios"][name]["expects"].items():
            tests = covered[name, expect]
            case["expectations"].append({"id": expect, "title": title, "gap": not tests,
                                         "tests": tests, "declaredTests": declared[name, expect]})
            if not tests:
                gaps.append({"scenario": name, "expectation": expect, "title": title,
                             "reason": "unverified" if declared[name, expect] else "uncovered"})
    counts = {"tests": len(model["tests"]), "implementations": len(model["implements"]),
              "resolved": sum(r["status"] in RESOLVED for r in entries),
              "review": sum(r["status"] == "review" for r in entries), "gaps": len(gaps)}
    profile = snapshot.get("profile")
    dependencies = sorted({n.get("purl") or n["id"] for n in snapshot["nodes"] if n["kind"] == "package"
                           and (profile in (None, "default") or profile in n.get("profiles", ()))})
    requirements = [dict(id=key, title=req["title"], text=req["text"], priority=req["priority"])
                    for key, req in sorted(model["requirements"].items())]
    return {"schema": "atlas-bindings/1", "command": "bind", "product": product, "repo": repo,
            "modelDigest": digest(model),
            "revision": revision, "base": base and base["revision"], "profile": snapshot.get("profile"),
            "summary": (f"Сопоставлено {counts['resolved']} из {len(entries)}. "
                        f"На пересмотре {counts['review']}. Ожиданий без подтверждённой связи {len(gaps)}."),
            "counts": counts, "items": entries, "scenarios": list(cases.values()), "gaps": gaps,
            "requirements": requirements,
            "partial": bool(snapshot.get("partial")), "dependencies": dependencies, "history": ledger}


def impact_bindings(snapshot, model, ids, *, bindings=None):
    """Expand selected nodes to their exact routes. Never infer coverage from a shared method."""
    if bindings is None:
        bindings = bind(snapshot, model)
    if bindings["revision"] != snapshot["revision"] or bindings["repo"] != snapshot["repo"]:
        raise ValueError("Карта связей относится к другому снимку")
    selected = set(ids)
    cases = {c["id"]: c for c in bindings["scenarios"]}
    rows = []
    for item in bindings["items"]:
        if item["node"] not in selected:
            continue
        role, name = item["key"].split(":", 1)
        for key in item["scenarios"] or [None]:
            case = cases.get(key, {})
            checks = [e for e in case.get("expectations", [])
                      if role != "test" or e["id"] in item["covers"]]
            tests = sorted({t for e in checks for t in e["tests"] if role != "test" or t == name})
            steps = [s["id"] for s in case.get("steps", []) if s["transition"] == name] if role == "implement" else []
            for step in steps or [None]:
                rows.append({"node": item["node"], "role": role, "scenario": key, "step": step,
                             "title": case.get("title", item["title"]),
                             "transition": name if role == "implement" else None,
                             "status": item["status"], "requirements": case.get("requirements", item["requirements"]),
                             "owner": item["owner"] or case.get("owner"), "tests": tests,
                             "expectations": [e["id"] for e in checks],
                             "gaps": [e["id"] for e in checks if e["gap"]]})
    return rows


def _write(args, result):
    if args.output:
        save(args.output, result)
        if not args.json:
            return result["summary"] + "\n" + str(args.output)
    return result


def _decision_args(args):
    requests = {}
    for pair in args.decision:
        key, sep, action = pair.partition("=")
        if not sep or key in requests:
            raise ValueError("Ожидается одно решение на ключ")
        requests[key] = dict(key=key, decision=action, actor=args.actor, reason=args.reason)
    for field in ("node", "fingerprint"):
        for pair in getattr(args, field):
            key, sep, value = pair.partition("=")
            if not sep or key not in requests or field in requests[key] or not value:
                raise ValueError(f"Проверьте выбор --{field} для указанного решения")
            requests[key][field] = value
    return list(requests.values())


def _binding_page(doc, key, offset, limit):
    if offset < 0 or (limit is not None and not 1 <= limit <= 5000):
        raise ValueError("Смещение от 0, размер страницы от 1 до 5000")
    if not key and not offset and limit is None:
        return doc
    rows = [r for r in doc["items"] if not key or r["key"] == key]
    if key and not rows:
        raise ValueError("Нет привязки с таким ключом")
    page = rows[offset:offset + limit if limit is not None else None]
    cases = {s for item in page for s in item["scenarios"]}
    end = offset + len(page)
    keys = {item["key"] for item in page}
    requirements = {key for item in page for key in item["requirements"]}
    requirements.update(k for case in doc["scenarios"] if case["id"] in cases
                        for k in case["relatedRequirements"])
    return {**doc, "items": page, "total": len(rows), "offset": offset, "truncated": True,
            "next_offset": end if end < len(rows) else None,
            "scenarios": [r for r in doc["scenarios"] if r["id"] in cases],
            "requirements": [r for r in doc["requirements"] if r["id"] in requirements],
            "gaps": [r for r in doc["gaps"] if r["scenario"] in cases],
            "history": [r for r in doc["history"] if r["key"] in keys], "dependencies": []}


def _run_bind(args):
    if args.snapshot and (args.base or args.ref != "HEAD" or args.worktree or args.root):
        raise ValueError("Готовый снимок нельзя дополнить текущей ревизией Git")
    if args.decision and not args.output:
        raise ValueError("Для записи решения укажите --output")
    options = dict(roots=args.root, profile=args.profile, cache=not args.no_cache)
    current = load(args.snapshot) if args.snapshot else scan(args.repo, args.ref, worktree=args.worktree, **options)
    model = read_model(args.model) if args.snapshot else read_model(
        args.model, repo=args.repo, ref=None if args.worktree else current["revision"])
    old = scan(args.repo, args.base, **options) if args.base else None
    previous = read_model(args.model, repo=args.repo, ref=old["revision"]) if old else None
    doc = bind(current, model, base=old, previous=previous,
               history=load(args.history) if args.history else None, decisions=_decision_args(args))
    page = _binding_page(doc, args.key, args.offset, args.limit)
    outcome = _write(args, doc)
    return page if not args.output or args.json else outcome


def _run_release(args):
    result = release(load(args.evidence), revision=args.revision, artifact=args.artifact, model=args.model,
                     publisher=args.publisher, environment=args.environment, audience=args.audience,
                     feature=args.feature, as_of=args.as_of, retain_days=args.retain_days)
    return _write(args, result)


def _run_plan(args):
    def document(ref):
        if not args.model:
            return load(ref)
        snapshot = scan(args.repo, ref, profile=args.profile, cache=not args.no_cache)
        return bind(snapshot, read_model(args.model, repo=args.repo, ref=snapshot["revision"]))

    if args.decision and not args.output:
        raise ValueError("Для записи решения укажите --output")
    result = plan(document(args.base), document(args.target), document(args.current),
                  evidence=load(args.release) if args.release else None,
                  history=load(args.history) if args.history else None, decision=args.decision,
                  actor=args.actor, reason=args.reason)
    return _write(args, result)


def register(subparsers):
    links = subparsers.add_parser("bind", help="Сверить сценарии, вызовы и проверки с исходниками")
    links.add_argument("--model", required=True, help="Путь к .atlas или каталогу модели")
    links.add_argument("--snapshot", help="Сравнить сохранённый снимок с локальной моделью")
    links.add_argument("--ref", default="HEAD")
    links.add_argument("--base", help="Предыдущая ревизия модели и исходников")
    links.add_argument("--worktree", action="store_true", help="Исходники на диске и модель в --model")
    links.add_argument("--root", action="append", default=[])
    links.add_argument("--decision", action="append", default=[], metavar="KEY=accept|reject|defer")
    links.add_argument("--node", action="append", default=[], metavar="KEY=ID")
    links.add_argument("--fingerprint", action="append", default=[], metavar="KEY=HASH")
    links.add_argument("--key", help="Одна привязка, например test:qa_commit")
    links.add_argument("--limit", type=int)
    links.add_argument("--offset", type=int, default=0)
    links.set_defaults(run=_run_bind)

    deployed = subparsers.add_parser("release", help="Проверить сборку, поставку и наблюдения")
    deployed.add_argument("--evidence", required=True, help="Журнал atlas-evidence/1")
    deployed.add_argument("--model", help="Каталог модели для сверки результатов запуска")
    deployed.add_argument("--revision", help="Ожидаемая точная ревизия")
    deployed.add_argument("--artifact", help="Ожидаемый sha256:…")
    deployed.add_argument("--publisher")
    deployed.add_argument("--environment")
    deployed.add_argument("--audience")
    deployed.add_argument("--feature")
    deployed.add_argument("--as-of", help="Время с часовым поясом, по умолчанию сейчас")
    deployed.add_argument("--retain-days", type=int, default=30)
    deployed.set_defaults(run=_run_release)

    target = subparsers.add_parser("plan", help="Сопоставить основу, цель, реализацию и выпуск")
    for field in ("base", "target", "current"):
        target.add_argument("--" + field, required=True, help="Путь JSON или Git-ревизия при --model")
    target.add_argument("--model", help="Один путь модели относительно репозитория в трёх ревизиях")
    target.add_argument("--release", help="Результат команды release")
    target.add_argument("--decision", choices=("approve", "defer", "reject", "archive"))
    target.set_defaults(run=_run_plan)

    for parser in (links, target):
        parser.add_argument("--repo", default=".")
        parser.add_argument("--profile", default="default")
        parser.add_argument("--no-cache", action="store_true")
        parser.add_argument("--history", help="Предыдущий полный отчёт этой команды")
        parser.add_argument("--actor", help="Кто принял решение")
        parser.add_argument("--reason", help="Почему принято решение")
    for parser in (links, deployed, target):
        parser.add_argument("--output", "-o", help="Сохранить полный отчёт в JSON")
