"""Operator-supplied measurements, scoped to one authorized Atlas snapshot."""

import argparse
import json
import os
import sqlite3
import sys
import time
from datetime import date
from pathlib import Path

from .admin import Store, home, permissions
from .links import safe_path
from .repo import MAX_FILE, RepoError
from .service import Project, SHA, parse_files

LAYERS = {"inventory": "analysis", "defects": "code", "churn": "code", "freshness": "code"}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def read_json(raw):
    def unique(pairs):
        values = dict(pairs)
        check(len(values) == len(pairs), "Повтор поля JSON")
        return values

    check(len(raw) <= MAX_FILE, "Допустим JSON размером до 1 МиБ")
    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        raise ValueError("Нужен JSON в UTF-8") from None


def fields(obj, *keys):
    check(isinstance(obj, dict) and obj.keys() == set(keys), "Ожидаются поля " + ", ".join(keys))


def text(value, limit=200):
    check(
        isinstance(value, str) and value.strip() and len(value) <= limit and value.isprintable(),
        "Нужна непустая печатная строка длиной до " + str(limit),
    )


def calendar_day(value):
    text(value, 10)
    try:
        if date.fromisoformat(value).isoformat() == value:
            return
    except ValueError:
        pass
    raise ValueError("Ожидается календарная дата ГГГГ-ММ-ДД")


def entries(rows, key, *, empty=False):
    check(isinstance(rows, list) and (empty or rows), "Проверьте список записей")
    seen = set()
    for row in rows:
        check(isinstance(row, dict), "Ожидается объект JSON")
        value = row.get(key)
        text(value, 1024 if key == "path" else 120)
        check(value not in seen, "Повтор значения " + key)
        seen.add(value)
        yield row


def validate_evidence(sections, model):
    """Only allow bindings explicitly declared by this version. Never open supplied paths."""
    check(sections and sections.keys() <= LAYERS.keys(), "Укажите разделы " + ", ".join(LAYERS))
    paths = {path for artifact in model["artifacts"].values() for path in artifact["files"]}
    paths.update(item["source"] for item in model["implements"].values() if item.get("source"))

    for name, section in sections.items():
        if section is None:
            continue  # Explicitly clear only this section.
        check(isinstance(section, dict), "Проверьте раздел " + name)
        text(section.get("source"))
        if name == "inventory":
            fields(section, "source", "revision", "scope", "features")
            text(section["scope"], 16384)
            text(section["revision"], 40)
            check(SHA.fullmatch(section["revision"]), "Укажите SHA исходного перечня")
            for row in entries(section["features"], "id"):
                fields(row, "id", "title", "gap" if "gap" in row else "requirements")
                text(row["title"], 1024)
                if "gap" in row:
                    text(row["gap"], 2048)
                else:
                    refs = row["requirements"]
                    check(
                        isinstance(refs, list) and refs
                        and all(isinstance(r, str) and r in model["requirements"] for r in refs)
                        and len(set(refs)) == len(refs),
                        "Проверьте привязки требований в перечне",
                    )
        elif name == "defects":
            fields(section, "source", "items")
            for row in entries(section["items"], "id", empty=True):
                fields(row, "id", "severity", "transition")
                check(row["severity"] in ("critical", "high", "medium", "low"), "Проверьте серьёзность")
                ref = row["transition"]
                check(isinstance(ref, str) and ref in model["implements"], "Неизвестный переход кода")
        elif name == "churn":
            fields(section, "source", "periods")
            periods = section["periods"]
            check(isinstance(periods, list) and periods, "Нужны периоды истории")
            seen = set()
            for period in periods:
                fields(period, "from", "to", "partial", "files")
                start, end = period["from"], period["to"]
                calendar_day(start)
                calendar_day(end)
                check(start <= end and (start, end) not in seen, "Неверный или повторный период")
                seen.add((start, end))
                check(type(period["partial"]) is bool, "Укажите признак неполной истории")
                for row in entries(period["files"], "path"):
                    fields(row, "path", "changes")
                    check(safe_path(row["path"]) and row["path"] in paths, "Неизвестный файл кода")
                    n = row["changes"]
                    check(type(n) is int and 0 <= n <= 2147483647, "Проверьте число изменений")
        elif name == "freshness":
            fields(section, "source", "files")
            for row in entries(section["files"], "path"):
                fields(row, "path", "reviewed", "changed")
                check(safe_path(row["path"]) and row["path"] in paths, "Неизвестный файл кода")
                calendar_day(row["reviewed"])
                check(type(row["changed"]) is bool, "Укажите признак изменения файла")


def local_project(state, name):
    with state.db() as db:
        config = db.execute("SELECT * FROM projects WHERE id=?", (name,)).fetchone()
    check(config, "Проект не найден")
    return Project(state, config)


def snapshot_identity(project, branch=None):
    """Read the server's own refs and API publications without any remote fetch."""
    base, repo = project.config["base"], project.repo
    branch = branch or base
    if project.spec:
        repo.reload()
        check(not repo.missing(repo.main_heads()), "Ожидается публикация слоёв")
    branches = repo.branches()
    check(
        base in branches and branch in branches and (branch == base or branch.startswith("atlas/")),
        "Ветка недоступна. Обновите проект в Atlas.",
    )
    return {"project": project.id, "revision": branches[branch], "layout": project.version}


def import_evidence(project, doc, branch=None):
    """Apply a validated partial replacement and audit it in the same transaction."""
    base = project.config["base"]
    branch = branch or base
    current = snapshot_identity(project, branch)
    check(
        isinstance(doc, dict) and all(doc.get(k) == v for k, v in current.items()),
        "Проверьте проект, конфигурацию и точную ревизию ветки",
    )
    revision = current["revision"]
    repo = project.repo
    branches = repo.branches()
    if project.spec and branch != base:
        repo.observe(base)
    project.select(branches, branch, revision)
    model, trusted = parse_files(repo.files(branches[base]))
    if branch != base:
        model = project.snapshot(revision, trusted, permissions("viewer"))
    sections = {key: value for key, value in doc.items() if key not in current}
    validate_evidence(sections, model)

    with project.state.db() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT version FROM layouts WHERE project=?", (project.id,)).fetchone()
        check(
            (row[0] if row else "") == project.version and snapshot_identity(project, branch) == current,
            "Снимок изменился. Обновите проект в Atlas.",
        )
        key = project.scope, revision
        prior = db.execute("SELECT payload FROM evidence WHERE project=? AND revision=?", key).fetchone()
        data = (json.loads(prior[0]) if prior else {}) | sections
        data = {k: v for k, v in data.items() if v is not None}
        payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        db.execute("INSERT OR REPLACE INTO evidence VALUES(?,?,?)", (*key, payload))
        db.execute(
            "INSERT INTO audit VALUES(NULL,?,?,?,?,?,?)",
            (int(time.time()), "operator", "evidence", project.id, branch, revision),
        )
    return current


def visible_evidence(project, revision, access):
    with project.state.db() as db:
        row = db.execute(
            "SELECT payload FROM evidence WHERE project=? AND revision=?",
            (project.scope, revision),
        ).fetchone()
    if not row:
        return {}
    data = json.loads(row[0])
    return {k: data[k] for k, layer in LAYERS.items() if k in data and access[layer] != "none"}


def seed_inventory(state, name):
    """Import the packaged inventory only when creating the bundled self-demo."""
    project = local_project(state, name)
    check(project.repo.protocol == "file", "Для примера нужен локальный Git")
    project.repo.refresh()
    source = "docs/atlas-inventory.json"
    inventory = read_json((Path(__file__).resolve().parents[1] / source).read_bytes())
    # Implementation and test symbols are not part of the analysis layer.
    for feature in inventory["features"]:
        feature.pop("sources", None)
    import_evidence(project, snapshot_identity(project) | {"inventory": {"source": source, **inventory}})


def main():
    os.umask(0o077)
    cli = argparse.ArgumentParser(description="Импорт измерений Atlas из JSON через stdin")
    cli.add_argument("project")
    cli.add_argument("--branch", help="Основная ветка по умолчанию")
    cli.add_argument("--identity", action="store_true", help="Вывести проект, ревизию и конфигурацию")
    args = cli.parse_args()
    try:
        project = local_project(Store(home()), args.project)
        if args.identity:
            result = snapshot_identity(project, args.branch)
        else:
            doc = read_json(sys.stdin.buffer.read(MAX_FILE + 1))
            result = import_evidence(project, doc, args.branch)
        print(json.dumps(result, ensure_ascii=False))
    except (ValueError, RepoError, sqlite3.Error, OSError) as exc:
        cli.error(str(exc))


if __name__ == "__main__":
    main()
