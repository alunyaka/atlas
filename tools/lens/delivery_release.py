"""R3.8. Reconcile a deployment journal with existing Atlas reports, without executing CI."""

from datetime import datetime, timedelta, timezone
import re

from ..service import check_run
from .core import digest


_ID = re.compile(r"[\w][\w.:-]{0,127}")
_SHA = re.compile(r"(?:[a-f0-9]{40}|[a-f0-9]{64})")
_ARTIFACT = re.compile(r"sha256:[a-f0-9]{64}")


def _check(value, message="Проверьте поля журнала поставок"):
    if not value:
        raise ValueError(message)


def _id(value):
    _check(isinstance(value, str) and _ID.fullmatch(value))
    return value


def _date(value):
    _check(isinstance(value, str) and 10 < len(value) <= 48 and value.isprintable())
    timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    _check(timestamp.tzinfo is not None, "Время события должно включать часовой пояс")
    return timestamp.astimezone(timezone.utc)


def _fields(obj, required, optional=()):
    _check(isinstance(obj, dict) and set(required) <= obj.keys() <= set(required) | set(optional))


def _records(evidence, key, required, optional=()):
    items = evidence.get(key, [])
    _check(isinstance(items, list))
    rows = {}
    for item in items:
        _fields(item, ["id", *required], optional)
        name = _id(item["id"])
        _check(name not in rows, "Повторяется идентификатор события")
        for field in ("build", "deployment", "environment", "audience", "feature", "profile", "name"):
            if field in item:
                _id(item[field])
        if "created" in item:
            _date(item["created"])
        if "revision" in item:
            _check(isinstance(item["revision"], str) and _SHA.fullmatch(item["revision"]))
        _check(isinstance(item["artifact"], str) and _ARTIFACT.fullmatch(item["artifact"]))
        rows[name] = item
    return rows


def _journal(data):
    _fields(data, ["schema", "project", "builds", "deployments"], ["publisher", "runs", "migrations"])
    _check(data["schema"] == "atlas-evidence/1", "Ожидается atlas-evidence/1")
    _id(data["project"])
    if "publisher" in data:
        _id(data["publisher"])
    ref = ["revision", "artifact", "created"]
    builds = _records(data, "builds", ref, ["profile", "sources"])
    for build in builds.values():
        sources = build.get("sources", {})
        _check(isinstance(sources, dict) and all(_id(k) and isinstance(v, str)
                                                 and _SHA.fullmatch(v) for k, v in sources.items()))
    deployments = _records(data, "deployments", [*ref, "build", "environment", "audience", "enabled"],
                           ["feature"])
    for event in deployments.values():
        _check(type(event["enabled"]) is bool)
    migrations = _records(data, "migrations", [*ref, "deployment", "name", "status"])
    for migration in migrations.values():
        _check(migration["status"] in ("applied", "failed", "reverted"))
    runs = _records(data, "runs", ["build", "artifact", "report"], ["deployment"])
    for item in runs.values():
        report = item["report"]
        _check(isinstance(report, dict) and isinstance(report.get("revision"), str)
               and _SHA.fullmatch(report["revision"]) and isinstance(report.get("results"), list))
        _date(report.get("created"))
    return builds, deployments, migrations, runs


def _latest(rows):
    if not rows:
        return None
    ordered = sorted(rows, key=lambda e: _date(e["created"]), reverse=True)
    _check(len(ordered) == 1 or _date(ordered[0]["created"]) != _date(ordered[1]["created"]),
           "События с одинаковым временем нельзя упорядочить. Уточните область и время.")
    return ordered[0]


def _scope_match(row, criteria):
    return all(v is None or row.get(k) == v for k, v in criteria.items())


def _timeline(runs, builds, deployments, project, cutoff, now):
    """Keep historical references after rollback. Never retain the raw telemetry payload."""
    scope = {event["id"]: event for event in deployments}
    referenced = {event["build"] for event in deployments}
    items = []
    for run in runs.values():
        report = run["report"]
        ts = _date(report["created"])
        build = builds.get(run["build"])
        if not (cutoff <= ts <= now and build and build["id"] in referenced):
            continue
        if "deployment" in run:
            deployed = scope.get(run["deployment"])
            if (not deployed or deployed["build"] != run["build"]
                    or deployed["environment"] != report.get("environment")
                    or _date(deployed["created"]) > ts
                    or not _scope_match(deployed, {k: build[k] for k in ("revision", "artifact")})):
                continue
        if (run["artifact"] == build["artifact"] and report["revision"] == build["revision"]
                and report.get("project", project) == project and ts >= _date(build["created"])):
            items.append({"id": run["id"], "created": report["created"], "deployment": run.get("deployment"),
                          "build": run["build"], "artifact": run["artifact"], "revision": report["revision"]})
    return sorted(items, key=lambda r: _date(r["created"]))


def release(evidence, *, revision=None, environment=None, audience=None, artifact=None,
            model=None, feature=None, as_of=None, retain_days=30, publisher=None):
    """Choose a deployment first. Never filter to the desired hash before resolving a rollback."""
    builds, events, migrations, runs = _journal(evidence)
    _check(publisher is None or publisher == evidence.get("publisher"), "Неизвестный издатель поставки")
    _check(type(retain_days) is int and 1 <= retain_days <= 3650, "Срок наблюдений от 1 до 3650 дней")
    now = _date(as_of) if as_of else datetime.now(timezone.utc)
    cutoff = now - timedelta(days=retain_days)
    scope = dict(environment=environment, audience=audience, feature=feature)
    rows = [event for event in events.values()
            if _scope_match(event, scope) and _date(event["created"]) <= now]
    _check(len({(r["environment"], r["audience"], r.get("feature")) for r in rows}) <= 1,
           "Выберите одну среду, аудиторию и функцию")
    active = _latest(rows)
    result = {"schema": "atlas-release/1", "command": "release", "project": evidence["project"],
              "publisher": evidence.get("publisher"), "asOf": now.isoformat(), "retainDays": retain_days,
              **scope, "revision": None, "artifact": None, "deployment": None, "build": None,
              "available": None, "status": "unknown", "results": [], "run": None, "migrations": [],
              "observations": _timeline(runs, builds, rows, evidence["project"], cutoff, now),
              "issues": [], "deployments": sorted(rows, key=lambda r: _date(r["created"])),
              "summary": "В выбранной области нет сведений о поставке"}
    if not active:
        return result
    actual = {key: active.get(key) for key in (*scope, "build", "revision", "artifact")}
    result.update(actual, deployment=active["id"])
    build = builds.get(active["build"])
    if (not build or not _scope_match(active, {k: build[k] for k in ("revision", "artifact")})
            or not _scope_match(active, dict(revision=revision, artifact=artifact))
            or _date(build["created"]) > _date(active["created"])):
        result["status"] = "mismatch"
        result["summary"] = "Текущая поставка не подтверждает запрошенную сборку или ревизию"
        result["issues"].append(result["summary"])
        return result

    enabled = active["enabled"]
    result.update(available=enabled, status="deployed" if enabled else "disabled",
                  summary="Функция включена для выбранной аудитории" if enabled
                  else "Сборка установлена, функция для выбранной аудитории выключена",
                  sources=build.get("sources", {}), profile=build.get("profile"), built=build["created"])
    matching = dict(revision=active["revision"], artifact=active["artifact"])
    for item in migrations.values():
        if item["deployment"] != active["id"] or _date(item["created"]) > now:
            continue
        if _scope_match(item, matching) and _date(item["created"]) >= _date(build["created"]):
            result["migrations"].append(item)
        else:
            result["issues"].append(f"Миграция {item['id']} не соответствует сборке")
    result["migrations"].sort(key=lambda item: _date(item["created"]))

    # Only model-validated reports can reach the view. No raw spans, SQL or free-form logs.
    fresh = []
    eligible = {item["id"] for item in result["observations"]}
    for run in runs.values():
        report = run["report"]
        instant = _date(report["created"])
        if not (cutoff <= instant <= now):
            continue
        if run["build"] != build["id"] or ("deployment" in run and run["deployment"] != active["id"]):
            continue
        if run["id"] not in eligible:
            result["issues"].append(f"Запуск {run['id']} не соответствует поставке")
            continue
        fresh.append({"id": run["id"], "created": report["created"], "deployment": run.get("deployment")})
    latest = _latest(fresh)
    if not latest:
        result["issues"].append("Нет наблюдения для выбранной сборки в пределах срока хранения")
    elif model is None:
        result["issues"].append("Без модели нельзя проверить содержание отчёта")
    else:
        from .delivery import read_model

        model = read_model(model)
        _check(model["product"]["id"] == evidence["project"], "Отчёт относится к другому продукту")
        report = check_run(runs[latest["id"]]["report"], model)
        result.update(run=latest["id"], modelDigest=digest(model),
                      testedAt=report["created"], testEnvironment=report["environment"],
                      testScope="deployment" if latest["deployment"] else "build", results=report["results"])
    return result
