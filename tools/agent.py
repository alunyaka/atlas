"""Bounded queries and explicit migrations over an Atlas model. Standard library only."""

import argparse
from collections import defaultdict
import json
import os
from pathlib import Path
import subprocess
import sys

if __package__:
    from .atlas import IDENTIFIER, UNSAFE_NAMES, equal_value, load
    from .migrate import migrate
    from .links import check_links
else:
    from atlas import IDENTIFIER, UNSAFE_NAMES, equal_value, load
    from migrate import migrate
    from links import check_links


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


class Index:
    """One snapshot per invocation. Keys are typed since DSL names may overlap."""

    def __init__(self, model, root):
        self.rows = {}
        self.related = defaultdict(set)
        self.files = defaultdict(set)
        self.ids = defaultdict(list)
        self.covered = defaultdict(set)
        self.children = defaultdict(set)
        self.states = {}
        self.base = root if root.is_dir() else root.parent
        for table in ("requirements", "modules", "scenarios", "tests", "implements",
                      "components", "connections", "artifacts", "triggers"):
            for name, data in model[table].items():
                kind = data["kind"] if table == "triggers" else table[:-1]
                self.add(kind, name, data, name)
        for name, component in model["components"].items():
            if "parent" in component:
                self.children[component["parent"]].add(("component", name))
        for name, module in model["modules"].items():
            self.states[name] = module["states"]
            for tid, edge in module["transitions"].items():
                ref = f"{name}.{tid}"
                node = self.add("transition", ref, edge, tid)
                self.link(node, "module", name)
                self.link(node, "implement", ref)
                for trigger in [edge["on"], *edge["emit"]]:
                    self.link(node, model["triggers"][trigger]["kind"], trigger)
                for conn in edge.get("path", ()):
                    self.link(node, "connection", conn)
        for name, req in model["requirements"].items():
            for field, kind in (("transitions", "transition"), ("scenarios", "scenario")):
                for ref in req[field]:
                    self.link(("requirement", name), kind, ref)
        for name, test in model["tests"].items():
            scenario = test["scenario"]
            self.link(("test", name), "scenario", scenario)
            self.covered[scenario].update(test["covers"])
            path = test["marker"]["path"] if test.get("marker") else test["target"].partition("::")[0]
            self.files[path].add(("test", name))
        for name, case in model["scenarios"].items():
            key = ("scenario", name)
            steps = []
            for step in case["steps"]:
                ref = f'{case["use"][step["instance"]]}.{step["transition"]}'
                steps.append({**step, "transition": ref})
                self.link(key, "transition", ref)
            self.rows[key]["steps"] = steps
            self.rows[key]["uncovered"] = sorted(case["expects"].keys() - self.covered[name])
        for name, conn in model["connections"].items():
            for end in ("from", "to"):
                self.link(("connection", name), "component", conn[end])
        for name, binding in model["implements"].items():
            if binding.get("source"):
                self.files[binding["source"]].add(("implement", name))
            if binding.get("at"):
                self.link(("implement", name), "component", binding["at"])
        for name, artifact in model["artifacts"].items():
            self.link(("artifact", name), "component", name)
            for path in artifact["files"]:
                self.files[path].add(("artifact", name))

    def add(self, kind, name, data, token):
        key = kind, name
        source, line = token.location.rsplit(":", 1)
        file = Path(source)
        location = f"{file.relative_to(self.base).as_posix()}:{line}"
        row = {"kind": kind, "id": name, "location": location}
        for field, value in data.items():
            if field == "id" or value is None:
                continue
            if field in ("states", "transitions") and kind == "module":
                value = len(value)
            row["type" if field == "kind" else field] = value
        for ext in data.get("extensions", ()):
            for field in ext["meta"]:
                path, number = field.location.rsplit(":", 1)
                self.files[Path(os.path.relpath(path)).as_posix()].add(key)
                prop = f'{ext["namespace"]}.{field}'
                row.setdefault("extension_locations", {})[prop] = f"{Path(path).relative_to(self.base).as_posix()}:{number}"
        self.rows[key] = row
        self.ids[name].append(key)
        self.files[Path(os.path.relpath(file)).as_posix()].add(key)
        return key

    def link(self, node, kind, name):
        other = kind, name
        if other in self.rows:
            self.related[node].add(other)
            self.related[other].add(node)

    def neighbors(self, nodes, kind):
        return {other for node in nodes for other in self.related[node] if other[0] == kind}

    def resolve(self, query):
        kind, sep, name = query.partition(":")
        if sep:
            if (kind, name) in self.rows:
                return kind, name
        else:
            choices = self.ids.get(query, [])
            if len(choices) == 1:
                return choices[0]
            if ("transition", query) in choices:
                return "transition", query
            if choices:
                options = ", ".join(f"{k}:{n}" for k, n in sorted(choices))
                raise ValueError(f"Неоднозначный ID. Укажите тип — {options}")
        raise ValueError(f"Неизвестный объект {query}")

    def expand(self, seeds):
        """Follow the selected routes without expanding again via shared infrastructure."""
        near = self.neighbors
        services = {k for k in seeds if k[0] == "component"}
        services |= near({k for k in seeds if k[0] == "artifact"}, "component")
        endpoints = services | near(services, "connection") | near(services, "implement")

        # Select scenarios once. Branches sharing a step with a selected scenario
        # are only interesting when the step itself was the starting point.
        direct = {k for k in seeds if k[0] == "transition"}
        entrances = {k for k in seeds if k[0] not in ("scenario", "requirement")}
        direct |= near(endpoints | entrances, "transition")
        cases = {k for k in seeds if k[0] == "scenario"} | near(seeds | direct, "scenario")
        edges = direct | near(seeds | cases, "transition")
        bindings = near(edges, "implement")
        links = near(edges, "connection")
        children = {child for _, name in services for child in self.children[name]}

        # A small page should show the requested test and its own scenario
        # before rules that merely mention one of the scenario's transitions.
        groups = [
            seeds, cases, near(cases | direct, "requirement"), near(cases, "test"),
            bindings, edges, near(edges, "module"), links, services, children,
            near(links | bindings | seeds, "component"), near(services, "artifact"),
            near(edges, "requirement"),
        ]
        seen = set()
        for group in groups:
            for key in sorted(group - seen):
                yield self.rows[key]
            seen.update(group)


def counts(model):
    result = {key: len(model[key]) for key in ("modules", "requirements", "scenarios", "tests")}
    result["transitions"] = sum(len(module["transitions"]) for module in model["modules"].values())
    return result


def overview(index):
    for key in sorted(index.rows):
        if key[0] == "module":
            yield index.rows[key]


def search(index, query, meta=None, subtype=None):
    needle = query.strip().casefold()
    if not needle and meta is None and subtype is None:
        raise ValueError("Пустой поисковый запрос")
    if meta is not None:
        field, exact, text = meta.partition("=")
        parts = field.split(".")
        if len(parts) > 2 or any(not IDENTIFIER.fullmatch(k) or k in UNSAFE_NAMES for k in parts):
            raise ValueError("Укажите --meta ключ[=значение] или пространство.ключ[=значение]")
        try:
            expected = json.loads(text)
        except (ValueError, RecursionError):
            expected = text
    matches = []
    for key, row in index.rows.items():
        if subtype is not None and row.get("subtype") != subtype:
            continue
        properties = dict(row.get("meta", {}))
        for ext in row.get("extensions", ()):
            properties.update({f'{ext["namespace"]}.{k}': v for k, v in ext["meta"].items()})
        if meta is not None and (field not in properties or (exact and not equal_value(properties[field], expected))):
            continue
        # Do not match field names, e.g. 'source' on every implementation.
        fields = [v for k, v in row.items() if k not in ("kind", "extensions", "meta", "extension_locations")]
        fields.extend(properties)
        fields.extend(encode(v) for v in properties.values())
        if key[0] == "module":
            fields.append(index.states[key[1]])
        if any(needle in str(value).casefold() for value in fields):
            matches.append(key)
    for key in sorted(matches, key=lambda k: (k[1].casefold() != needle, k)):
        yield {k: v for k, v in index.rows[key].items()
               if k in ("kind", "id", "location", "title", "handler", "source", "target", "group",
                        "meta", "subtype", "extensions", "extension_locations")}


def context(index, query):
    return index.expand({index.resolve(query)})


def git_changes(base):
    """Compare the current checkout against a local commit without asking Git for patches."""
    def git(*args):
        result = subprocess.run(
            ["git", "-c", "core.fsmonitor=false", *args], capture_output=True, timeout=30,
            env={**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0"},
        )
        if result.returncode:
            raise ValueError(result.stderr.decode(errors="replace").strip() or "Ошибка Git")
        return result.stdout

    if git("rev-parse", "--show-prefix").strip():
        raise ValueError("Запустите --diff из корня репозитория")
    commit = git("rev-parse", "--verify", "--end-of-options", base + "^{commit}").decode().strip()
    diff = ("diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--name-only", "-z")
    staged = git(*diff, "--cached", commit, "--")
    changed = git(*diff, "--")
    new = git("ls-files", "--others", "--exclude-standard", "-z")
    return sorted(set((staged + changed + new).decode().split("\0")) - {""})


def impact(index, paths):
    files = defaultdict(list)
    for path in sorted(set(paths)):
        matches = index.files.get(Path(path).as_posix())
        if not matches:
            yield {"kind": "unmatched", "id": path}
            continue
        # An explicit handler is stronger evidence than membership in a
        # component's (possibly very large) artifact list.
        handlers = {key for key in matches if key[0] == "implement"}
        for key in matches:
            if key[0] == "artifact" and handlers and not path.endswith(".atlas"):
                continue
            files[key].append(path)
    for row in index.expand(set(files)):
        paths_found = files.get((row["kind"], row["id"]))
        yield {**row, "matched_files": paths_found} if paths_found else row


def gaps(index, module):
    if module and ("module", module) not in index.rows:
        raise ValueError(f"Неизвестный модуль {module}")
    for key in sorted(index.rows):
        kind, name = key
        row = index.rows[key]

        def gap(reason, identifier=name):
            return {"kind": "gap", "id": identifier, "reason": reason, "location": row["location"]}

        if kind == "transition":
            if module and name.partition(".")[0] != module:
                continue
            handler = index.rows.get(("implement", name))
            if not handler:
                yield gap("no_implementation")
            elif handler["status"] != "done":
                yield gap("not_done")
            if not row.get("path"):
                yield gap("no_path")
        elif kind in ("requirement", "scenario"):
            if module and not any(ref.partition(".")[0] == module
                                  for _, ref in index.neighbors({key}, "transition")):
                continue
            if kind == "requirement" and not row["scenarios"]:
                yield gap("no_scenario")
            elif kind == "scenario":
                for expectation in row["uncovered"]:
                    yield gap("uncovered", f"{name}.{expectation}")


def validate(model, root):
    if root:
        errors = check_links(model, root)
        if errors:
            raise ValueError("\n".join(errors))
    return {"status": "ok", "links_checked": bool(root), "counts": counts(model)}


def render(header, items, as_json):
    if as_json:
        return encode({**header, "items": items})
    info = "  ".join(f"{k}={encode(v)}" for k, v in header.items())
    lines = [info]
    for item in items:
        details = "  ".join(f"{k}={encode(v)}" for k, v in item.items()
                            if k not in ("kind", "id", "location"))
        identifier = encode(item["id"])[1:-1]
        location = encode(item.get("location", ""))[1:-1]
        lines.append(f'{item["kind"]}:{identifier}  {location}  {details}'.rstrip())
    if header["next_offset"] is not None:
        lines.append(f'→ --offset {header["next_offset"]}')
    return "\n".join(lines)


def page(args, header, rows):
    """Keep complete records where possible. Never cut serialized JSON."""
    items = list(rows)
    start = args.offset

    def output(part):
        end = start + len(part)
        meta = dict(header, total=len(items), offset=start,
                    truncated=end < len(items) or any(item.get("shortened") for item in part),
                    next_offset=end if end < len(items) else None)
        return render(meta, part, args.json)

    # Each serialized record takes at least one character.
    lo, hi = 0, min(args.limit, args.max_chars, max(0, len(items) - start))
    while lo < hi:
        n = (lo + hi + 1) // 2
        if len(output(items[start:start + n])) < args.max_chars:
            lo = n
        else:
            hi = n - 1
    if lo or start >= len(items):
        result = output(items[start:start + lo])
    else:
        row = items[start]
        short = {k: row[k] for k in ("kind", "id", "location", "reason") if k in row}
        result = output([{**short, "shortened": True}])
    if len(result) >= args.max_chars:
        raise ValueError("Увеличьте --max-chars, чтобы вместить идентификатор и путь")
    return result


def arguments(argv):
    parser = argparse.ArgumentParser(prog="atlas", description="Локальные запросы к Atlas DSL 0.1 и 1.0")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--model", type=Path, default=Path("atlas"), help="каталог модели (atlas/)")
    common.add_argument("--json", action="store_true", help="вывести JSON")
    common.add_argument("--limit", type=int, default=30, help="число записей (30)")
    common.add_argument("--offset", type=int, default=0, help="пропустить N записей")
    common.add_argument("--max-chars", type=int, default=8000, help="лимит символов (8000, минимум 512)")
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name, help_text):
        return commands.add_parser(name, help=help_text, description=help_text, parents=[common])

    command("overview", "Сводка проекта и список модулей")
    find = command("search", "Поиск по ID, тексту, пути и свойствам")
    find.add_argument("query", nargs="?", default="")
    find.add_argument("--meta", metavar="KEY[=VALUE]", help="свойство или пространство.ключ, точное значение JSON")
    find.add_argument("--subtype", help="точный подтип компонента или связи")
    upgrade = command("migrate", "Переход с 0.1 на 1.0. Запись только с --to без --check и --dry-run")
    upgrade.add_argument("--to", choices=["1.0"])
    modes = upgrade.add_mutually_exclusive_group()
    modes.add_argument("--check", action="store_true", help="проверить возможность перехода")
    modes.add_argument("--dry-run", action="store_true", help="показать план без записи")
    command("context", "Связанные объекты и маршрут").add_argument("query", metavar="[KIND:]ID")
    changes = command("impact", "Связи файлов по текущей модели")
    changes.add_argument("paths", nargs="*", metavar="PATH")
    changes.add_argument("--diff", action="store_true", help="изменения Git из корня репозитория")
    changes.add_argument("--base", help="локальная ревизия для сравнения (HEAD)")
    command("gaps", "Пробелы модели и покрытия").add_argument("--module", metavar="ID")
    check = command("validate", "Проверить модель без запуска тестов")
    check.add_argument("--check-links", type=Path, metavar="ROOT")
    args = parser.parse_args(argv)
    if args.limit < 1 or args.offset < 0 or args.max_chars < 512:
        parser.error("--limit >= 1, --offset >= 0, --max-chars >= 512")
    if args.command == "impact":
        if bool(args.paths) == args.diff or (args.base is not None and not args.diff):
            parser.error("impact PATH ... или impact --diff [--base REV]")
    return args


def query(args):
    model = load(args.model)
    header = {"product": model["product"]["id"], "command": args.command}
    if args.command == "validate":
        header.update(validate(model, args.check_links))
        return page(args, header, [])
    if args.command == "migrate":
        header.update(mode="check" if args.check else "dry-run" if args.dry_run else "apply", target="1.0")
        return migrate(args.model, args.to, check=args.check, dry_run=args.dry_run,
                       render=lambda rows: page(args, header, rows))
    index = Index(model, args.model)
    if args.command == "overview":
        header["counts"] = counts(model)
        rows = overview(index)
    elif args.command == "search":
        rows = search(index, args.query, args.meta, args.subtype)
    elif args.command == "context":
        rows = context(index, args.query)
    elif args.command == "gaps":
        rows = gaps(index, args.module)
    else:
        paths = git_changes(args.base or "HEAD") if args.diff else args.paths
        header["files"] = len(set(paths))
        rows = impact(index, paths)
    return page(args, header, rows)


def main(argv=None):
    args = arguments(argv)
    try:
        print(query(args))
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        error = str(exc)
        if len(error) >= args.max_chars:
            error = error[:args.max_chars - 3] + " …"
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
