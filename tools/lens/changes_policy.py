"""Evaluate reviewed policy data against a candidate. Rules never execute product code."""

from collections import Counter, defaultdict, deque
from datetime import datetime, timezone
from fnmatch import fnmatchcase

from .changes import _candidate, _index, diff


_RULE_FIELDS = {
    "scope": {"allow"},
    "forbidden-call": {"caller", "target", "alternative"},
    "dependency": {"name", "ecosystem", "versions", "profile", "scope"},
    "event": {"name", "version"},
}
_COMMON = {"kind", "id", "owner"}
_OPTIONAL = {"event": {"consumer"}, "dependency": {"group", "classifier"}}
_EXCEPTION_FIELDS = {"rule", "object", "author", "reason", "expires"}


def _text(value):
    return isinstance(value, str) and value.isprintable() and value.strip() and len(value) <= 1024


def _valid(condition, message):
    if not condition:
        raise ValueError(f"Файл правил. {message}")


def _validate(document):
    _valid(isinstance(document, dict) and document.get("schema") == "atlas-policy/1"
           and not document.keys() - {"schema", "rules", "exceptions"}, "Ожидается atlas-policy/1.")
    rules = document.get("rules")
    _valid(isinstance(rules, list) and len(rules) <= 100, "Укажите список до 100 правил.")
    seen = set()
    for rule in rules:
        _valid(isinstance(rule, dict) and _text(rule.get("kind")) and rule["kind"] in _RULE_FIELDS,
               "Неизвестный вид правила.")
        kind = rule["kind"]
        required = _COMMON | _RULE_FIELDS[kind]
        optional = {"block"} | _OPTIONAL.get(kind, set())
        _valid(required <= rule.keys() <= required | optional, f"Проверьте набор полей {kind}.")
        for key in rule:
            if key == "block":
                _valid(isinstance(rule[key], bool), "Для block укажите true или false.")
            elif key in {"versions", "allow"}:
                _valid(isinstance(rule[key], list) and 1 <= len(rule[key]) <= 100
                       and all(map(_text, rule[key])), f"Нужен список строк {key}.")
            else:
                _valid(_text(rule[key]), f"Заполните строку {key}.")
        _valid(rule["id"] not in seen, "Повторяется ID правила.")
        if kind == "dependency" and rule["ecosystem"] == "maven":
            _valid("group" in rule, "Для Maven нужна группа пакета.")
        seen.add(rule["id"])
    exceptions = document.get("exceptions", [])
    _valid(isinstance(exceptions, list) and len(exceptions) <= 1000, "Допускается до 1000 исключений.")
    validated = {}
    for item in exceptions:
        _valid(isinstance(item, dict) and item.keys() == _EXCEPTION_FIELDS and all(map(_text, item.values()))
               and item["rule"] in seen, "Укажите правило, объект, автора, причину и срок исключения.")
        key = item["rule"], item["object"]
        _valid(key not in validated, "Повторяется исключение.")
        try:
            until = datetime.fromisoformat(item["expires"])
        except ValueError as exc:
            raise ValueError("Укажите срок исключения в формате ISO 8601.") from exc
        _valid(until.tzinfo is not None, "Укажите часовой пояс срока исключения.")
        validated[key] = (item, until)
    return validated


def _finding(rule, node, message, fix, *, evidence="confirmed", obj=None, side="head", **detail):
    return {
        "rule": rule["id"], "kind": rule["kind"], "owner": rule["owner"],
        "object": obj or node["id"], "evidence": evidence, "side": side,
        "source": {k: node[k] for k in ("id", "path", "line", "end") if k in node},
        "message": message, "fix": fix, **detail,
    }


def _scope(rule, changes):
    for change in changes:
        if change["kind"] != "file":
            continue
        node = change["after"] or change["before"]
        if not any(fnmatchcase(node["path"], pattern) for pattern in rule["allow"]):
            yield _finding(rule, node, "Затронут файл вне согласованной области.",
                           "Верните правку или согласуйте расширение плана с владельцем.",
                           side="head" if change["after"] else "base",
                           evidence="unknown" if change["status"] == "unknown" else "confirmed")


def _forbidden(rule, edges, nodes):
    for edge in edges:
        source, target = edge["source"], edge["target"]
        if (edge["kind"] != "calls" or edge["side"] != "head"
                or not fnmatchcase(source, rule["caller"]) or not fnmatchcase(target, rule["target"])):
            continue
        evidence = "candidate" if _candidate(edge) else "confirmed"
        if edge["status"] == "unknown":
            evidence = "unknown"
        yield _finding(rule, nodes[source], "Возможен прямой вызов внутреннего API.",
                       rule["alternative"], obj=f"{source} -> {target}", evidence=evidence, edge=edge)


def _build_path(key, profile, incoming, nodes):
    # Breadth first: one shortest explanation to a known build stage is sufficient for this rule.
    package = nodes[key]
    if (package.get("evidence") in {"graph", "sbom"} and package.get("artifactDigest")
            and package.get("profile") == profile):
        return [edge for edge in incoming.get(key, ()) if edge["kind"] == "pins"][:1]
    queue = deque([(key, None, [])])
    seen = {(key, None)}
    while queue:
        current, manifest, edges = queue.popleft()
        node = nodes[current]
        if node["kind"] == "image" and node.get("profile", node["name"]) == profile:
            return edges
        if len(edges) >= 32:
            continue
        for edge in incoming.get(current, ()):
            parent = edge["source"]
            if edge["kind"] == "copies" and edge.get("manifest") != manifest:
                continue
            via = node["path"] if edge["kind"] == "installs" else manifest
            if (parent, via) not in seen and parent in nodes and not _candidate(edge):
                seen.add((parent, via))
                queue.append((parent, via, edges + [edge]))
    return []


def _dependency(rule, nodes, incoming):
    for key, node in nodes.items():
        if (node["kind"] != "package" or node["name"] != rule["name"]
                or node.get("ecosystem") != rule["ecosystem"] or node.get("scope") != rule["scope"]):
            continue
        if any(rule.get(k) != node.get(k) for k in ("group", "classifier")):
            continue
        profile = rule["profile"]
        if node.get("profiles") and profile not in node["profiles"]:
            continue
        if node.get("testOnly") and rule["scope"] == "runtime":
            continue
        if any(edge["kind"] == "resolves" and nodes[edge["source"]].get("scope") == rule["scope"]
               for edge in incoming.get(key, ())):
            continue  # Report the declaration and its resolution as a single instance.
        version = node.get("resolved")
        if version and version not in rule["versions"]:
            continue
        path = _build_path(key, profile, incoming, nodes)
        if not version or not path:
            yield _finding(rule, node, "Не подтверждены разрешённая версия или цепочка до сборки.",
                           "Сверьте lock-файл и целевую стадию сборки.",
                           evidence="unknown", version=version, profile=profile, edges=path)
        else:
            yield _finding(rule, node, "Версия библиотеки ограничена в профиле сборки.",
                           "Выберите согласованную версию и обновите фиксацию зависимостей.",
                           version=version, profile=profile, edges=path, artifactDigest=node.get("artifactDigest"))


def _events(rule, changes, consumers):
    for row in changes:
        old, new = row["before"], row["after"]
        if not old or old["kind"] != "contract" or old.get("contractType") != "message":
            continue
        if (rule["name"] != old.get("event", old["name"])
                or old.get("version") and rule["version"] != old["version"]):
            continue
        owners = {rule["consumer"]} if "consumer" in rule else set()
        owners.update(consumers.get(old["id"], ()))
        known = bool(owners) and row["status"] != "unknown" and old.get("version")
        yield _finding(rule, new or old, "Изменён контракт события.",
                       "Проверьте обратную совместимость с потребителем." if known
                       else "Уточните версию контракта и подтвердите потребителей.",
                       evidence="confirmed" if known else "unknown", side="head" if new else "base",
                       consumers=sorted(owners), version=old.get("version"),
                       nextVersion=new.get("version") if new else None)


def check(before, after, policy, *, ci=False, require_complete=False, now=None):
    """Only explicit, reproducible violations on a complete scan can activate a rule in CI."""
    now = now or datetime.now(timezone.utc)
    exceptions = _validate(policy)
    report = diff(before, after, hide_relocations=True)
    nodes = _index(after)
    incoming = defaultdict(list)
    consumers = defaultdict(set)
    for edge in after["edges"]:
        if edge["kind"] in {"installs", "inherits", "copies", "declares", "depends", "resolves", "includes", "pins"}:
            incoming[edge["target"]].append(edge)
    for edge in before["edges"] + after["edges"]:
        if edge["kind"] == "consumes" and not _candidate(edge):
            consumers[edge["target"]].add(edge["source"])
    failed = any(issue["code"] == "error" for issue in report["issues"])
    incomplete = report["partial"] or failed
    findings = []
    for rule in policy["rules"]:
        match rule["kind"]:
            case "scope":
                rows = _scope(rule, report["changes"])
            case "forbidden-call":
                rows = _forbidden(rule, report["edges"], nodes)
            case "dependency":
                rows = _dependency(rule, nodes, incoming)
            case "event":
                rows = _events(rule, report["changes"], consumers)
        for item in rows:
            item["revision"] = report[item["side"]]
            waiver = exceptions.get((rule["id"], item["object"]))
            if waiver:
                item.update(exception=waiver[0], expired=now >= waiver[1])
            if waiver and not item["expired"]:
                item["status"] = "excepted"
            elif item["evidence"] == "unknown":
                item["status"] = "unknown"
            elif ci and rule.get("block") and not incomplete and item["evidence"] == "confirmed":
                item["status"] = "blocked"
            else:
                item["status"] = "warning"
            findings.append(item)
    counts = Counter(item["status"] for item in findings)
    incomplete |= bool(counts["unknown"])
    data = "error" if failed else "incomplete" if incomplete else "complete"
    required = bool(require_complete and incomplete)
    status = "blocked" if counts["blocked"] else data if incomplete else "warning" if counts["warning"] else "ok"
    result = {
        "schema": "atlas-check/1", "base": report["base"], "head": report["head"],
        "status": status, "dataStatus": data, "profile": report["profile"],
        "findings": findings, "counts": dict(counts), "issues": report["issues"],
        "changes": [{"id": row["id"], "status": row["status"], "fields": row["fields"]}
                    for row in report["changes"]],
        "requiredFailed": required, "rules": [rule["id"] for rule in policy["rules"]],
    }
    if counts["blocked"] or required:
        result["_exit"] = 1
    return result
