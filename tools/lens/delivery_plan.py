"""R3.9. Compare immutable base, target and implementation, then join exact release evidence."""

from datetime import datetime, timezone

from .core import digest


def _require(value, reason="Проверьте документ цели"):
    if not value:
        raise ValueError(reason)


def _text(value):
    return isinstance(value, str) and 0 < len(value) <= 8192 and value.isprintable()


def _version(doc, *, target=False):
    """Normalize a binding report or a compact, independently reviewed statement of intent."""
    _require(isinstance(doc, dict) and doc.get("schema") in ("atlas-bindings/1", "atlas-goal/1"),
             "Ожидается atlas-goal/1 или полный документ atlas-bindings/1")
    _require(not doc.get("truncated"), "Для сравнения нужны все страницы")
    if doc["schema"] == "atlas-bindings/1":
        _require(isinstance(doc.get("scenarios"), list) and _text(doc.get("product")))
        source = (dict(scenario=case["id"], expectation=e["id"], title=e["title"],
                       rule=case["rule"], implementation=case["implementation"],
                       tests=e.get("declaredTests", e["tests"]) if target else e["tests"])
                  for case in doc["scenarios"] for e in case["expectations"])
        project = doc["product"]
    else:
        source = doc.get("items")
        _require(isinstance(source, list))
        project = doc.get("project")
    _require(_text(project) and _text(doc.get("revision")))
    packages = doc.get("dependencies", [])
    _require(isinstance(packages, list) and all(map(_text, packages)))
    items = {}
    for entry in source:
        _require(isinstance(entry, dict) and _text(entry.get("title")))
        name, expect = entry.get("scenario"), entry.get("expectation")
        tests = entry.get("tests", [])
        state = entry.get("implementation", "missing")
        _require(_text(name) and _text(expect) and "." not in name and "." not in expect
                 and state in ("done", "partial", "missing") and isinstance(tests, list) and all(map(_text, tests)))
        key = name + "." + expect
        _require(key not in items, "Повторяется ожидание в документе цели")
        items[key] = {"scenario": name, "expectation": expect, "title": entry["title"],
                      "rule": entry.get("rule"), "implementation": state, "tests": sorted(set(tests))}
    scope = {k: doc[k] for k in ("feature", "environment", "audience") if k in doc}
    _require(all(map(_text, scope.values())))
    return {"project": project, "revision": doc["revision"], "items": items, "scope": scope,
            "dependencies": sorted(set(packages)), "partial": bool(doc.get("partial")),
            "profile": doc.get("profile"), "repo": doc.get("repo")}


def _intent(item, compare_rule=True):
    if item:
        return item["title"], item.get("rule") if compare_rule else None
    return None


def _delta(before, after, *, intent_only=False):
    a, b = before["items"], after["items"]
    old, new = set(before["dependencies"]), set(after["dependencies"])
    changed = [key for key in a.keys() & b.keys()
               if (_intent(a[key]) != _intent(b[key]) if intent_only else a[key] != b[key])]
    return {"added": sorted(b.keys() - a.keys()), "removed": sorted(a.keys() - b.keys()),
            "changed": sorted(changed), "dependenciesAdded": sorted(new - old),
            "dependenciesRemoved": sorted(old - new)}


def _decide(history, project, base, target, decision, actor, reason):
    if history is not None:
        _require(isinstance(history, dict) and history.get("schema") == "atlas-plan/1"
                 and history.get("project") == project and isinstance(history.get("history"), list),
                 "Предыдущая история относится к другой цели")
    ledger = list(history["history"]) if history else []
    # Keep each version of an agreement, including archived versions, outside the DSL.
    fingerprint = digest([base, target])
    if decision is not None:
        _require(decision in ("approve", "reject", "archive", "defer") and _text(actor) and _text(reason),
                 "Для решения по цели укажите автора и основание")
        ledger.append({"actor": actor, "reason": reason, "decision": decision, "fingerprint": fingerprint,
                       "base": base["revision"], "target": target, "created": datetime.now(timezone.utc).isoformat()})
    prior = ledger[-1] if ledger else {}
    _require(isinstance(prior, dict))
    status = prior.get("decision") if prior.get("fingerprint") == fingerprint else "pending"
    return ledger, status, fingerprint


def _check_result(test_ids, check, report):
    outcomes = []
    for test in test_ids:
        row = report.get(test, {})
        status = row.get("status")
        individual = row.get("outcomes", {}).get(check)
        if individual == "failed":
            return "failed"
        if check in row.get("checks", []):
            outcomes.append("passed")
        elif status == "skipped" or individual == "skipped":
            outcomes.append("skipped")
        else:
            outcomes.append("unknown")
    if outcomes and all(s == "passed" for s in outcomes):
        return "passed"
    return "skipped" if outcomes and all(s == "skipped" for s in outcomes) else "unknown"


def plan(base, target, current, *, evidence=None, history=None, decision=None, actor=None, reason=None):
    """Each promise keeps its intent, implementation, tests, checks and availability separate."""
    b, t, c = _version(base), _version(target, target=True), _version(current)
    _require(b["project"] == t["project"] == c["project"], "Выберите три версии одного продукта")
    for field in ("repo", "profile"):
        _require(len({v[field] for v in (b, t, c) if v[field] is not None}) <= 1,
                 "Несопоставимые профили или репозитории")
    ledger, verdict, fingerprint = _decide(history, t["project"], b, t, decision, actor, reason)
    intended, actual = _delta(b, t, intent_only=True), _delta(b, c)
    unexpected = sorted(set(actual["dependenciesAdded"]) - set(intended["dependenciesAdded"]))
    drift = {}
    for key in ("added", "changed", "removed", "dependenciesAdded", "dependenciesRemoved"):
        drift[key] = sorted(set(actual[key]) - set(intended[key]))
    conflicts = set()
    for key in b["items"].keys() | c["items"].keys() | t["items"].keys():
        # A compact proposal can specify only the promised outcome, without an implementation route.
        compare_rule = t["items"].get(key, {}).get("rule") is not None
        initial, goal, real = (_intent(v["items"].get(key), compare_rule) for v in (b, t, c))
        if real != initial and initial != goal and real != goal:
            conflicts.add(key)
    if history and history.get("base") != b["revision"]:
        conflicts.add("base")
    if target.get("base") and target["schema"] == "atlas-goal/1" and target["base"] != b["revision"]:
        conflicts.add("base")
    observed = evidence or {}
    if observed:
        _require(observed.get("schema") == "atlas-release/1", "Нужен результат команды release")
    authentic = bool(observed and observed.get("project") == c["project"]
                     and all(observed.get(k) == v for k, v in t["scope"].items())
                     and observed.get("revision") == c["revision"]
                     and observed.get("status") in ("deployed", "disabled")
                     and observed.get("available") is (observed.get("status") == "deployed")
                     and (observed.get("profile") or "default") == (c["profile"] or "default"))
    available = observed.get("available") if authentic else None
    same_model = bool(authentic and current.get("modelDigest")
                      and current["modelDigest"] == observed.get("modelDigest"))
    results = {r["test"]: r for r in observed.get("results", [])} if same_model else {}
    items = []
    verified = current["schema"] == "atlas-bindings/1"
    for key, goal in sorted(t["items"].items()):
        now = c["items"].get(key, {})
        match = (now.get("title") == goal["title"]
                 and (goal["rule"] is None or now.get("rule") == goal["rule"]))
        tests = now.get("tests", [])
        missing = sorted(set(goal["tests"]) - set(tests))
        result = _check_result(tests, goal["expectation"], results) if match else "unknown"
        implementation = now.get("implementation", "missing")
        ready = (verified and match and implementation == "done" and not missing and result == "passed"
                 and verdict == "approve" and key not in conflicts and "base" not in conflicts)
        status = "pending"
        if key in conflicts or now and not match or result == "failed":
            status = "review"
        elif ready and available is True:
            status = "met"
        items.append({"id": key, **goal, "implementation": implementation, "tests": tests,
                      "missingTests": missing, "result": result, "available": available,
                      "status": status, "samePromise": bool(match), "currentTitle": now.get("title")})
    for key in intended["removed"]:
        items.append({"id": key, **b["items"][key], "status": "removed",
                      "stillPresent": key in c["items"], "result": "unknown", "available": available})
    awaiting = sum(i["status"] in ("pending", "review") or i.get("stillPresent", False) for i in items)
    title = target.get("title") or t["project"]
    return {"schema": "atlas-plan/1", "command": "plan", "project": t["project"], "title": title,
            "base": b["revision"], "target": t["revision"], "revision": c["revision"],
            "intended": intended, "actual": actual, "deviations": drift, "unexpected": unexpected,
            "conflicts": sorted(conflicts), "items": items, "decision": verdict, "history": ledger,
            "partial": any(v["partial"] for v in (b, t, c)), "fingerprint": fingerprint,
            "releaseMatched": authentic, "modelMatched": same_model, "available": available,
            "profile": c["profile"], "feature": observed.get("feature"),
            "asOf": observed.get("asOf"), "build": observed.get("build") if authentic else None,
            "environment": observed.get("environment"),
            "audience": observed.get("audience"), "artifact": observed.get("artifact") if authentic else None,
            "summary": (f"Требуют подтверждения {awaiting}. Зависимостей вне плана {len(unexpected)}. "
                        + {True: "Функция включена.", False: "Функция выключена.",
                           None: "Доступность неизвестна."}[available])}
