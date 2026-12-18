"""Static inventory of pinned Git blobs and per-layer reconciliation against Atlas DSL."""

import argparse
import ast
import hashlib
import json
import os
import re
import subprocess
import warnings
from collections import defaultdict
from pathlib import PurePosixPath
from tempfile import TemporaryFile

from .links import _locations, safe_path
from .repo import MAX_FILE
from .service import Problem


METHODS = ("GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS")
STATUSES = ("ok", "unsupported", "invalid", "large", "skipped", "ambiguous")
LAYERS = ("code", "tests")
MAX_BYTES = 32 * MAX_FILE
MAX_FILES = 4096
MAX_ITEMS = 20000


def _check(condition, message="Проверьте состав и значения полей описи", status=422):
    if not condition:
        raise Problem(status, message)


def _sha(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", value)


def _path(value):
    return safe_path(value) and value == value.strip() and len(value.encode()) <= 1024


def _inside(path, roots):
    return any(path == root or path.startswith(root + "/") for root in roots)


def _paths(names):
    _check(isinstance(names, list) and len(names) <= 128 and all(map(_path, names)))
    _check(len(set(names)) == len(names), "Путь в описи указан дважды")


def _name(value):
    return (isinstance(value, str) and len(value) <= 256 and value.count(".") <= 1
            and all(part.isidentifier() for part in value.split(".")))


def _endpoint(value):
    return (isinstance(value, str) and len(value) <= 512 and re.fullmatch(r"/[\w/{}.:<>~-]*", value)
            and "//" not in value and not {".", ".."}.intersection(value.split("/")))


def _line(n):
    return type(n) is int and 0 < n <= MAX_FILE


def _fields(row, keys):
    _check(isinstance(row, dict) and row.keys() == set(keys.split()))


def _validate_file(file, layer, has_base):
    symbols, routes = file["symbols"], file["routes"]
    _check(isinstance(symbols, list) and isinstance(routes, list))
    _check(file["status"] in STATUSES and (not routes or layer == "code"))
    if file["status"] != "ok":
        _check(not symbols and not routes)
        return
    _check(file["path"].endswith(".py"))
    names = set()
    for symbol in symbols:
        _fields(symbol, "name kind start end digest assertions before beforeAssertions")
        start, end, name, kind = (symbol[k] for k in ("start", "end", "name", "kind"))
        _check(_line(start) and _line(end) and start <= end)
        _check(_name(name) and name not in names)
        names.add(name)
        _check((kind == "method" and "." in name) or (kind in ("function", "class") and "." not in name)
               or (layer == "tests" and kind == "test"))
        before = symbol["before"] is not None
        _check((not before or has_base) and before == (symbol["beforeAssertions"] is not None))
        digests = ("digest", "assertions", "before", "beforeAssertions") if before else ("digest", "assertions")
        for key in digests:
            _check(isinstance(symbol[key], str) and re.fullmatch("[a-f0-9]{64}", symbol[key]))
    seen = set()
    for route in routes:
        _fields(route, "method path line handler")
        method, path, handler = (route[k] for k in ("method", "path", "handler"))
        _check(method in METHODS and _endpoint(path) and _line(route["line"]))
        _check(handler is None or (_name(handler) and handler in names))
        identity = method, path, handler
        _check(identity not in seen)
        seen.add(identity)


def validate_scan(doc, *, project, revision, layout, commits):
    """Check a complete CI envelope before replacing any of its layers."""
    _fields(doc, "project revision layout layers")
    _check(all(isinstance(doc[k], str) for k in ("project", "revision", "layout")))
    _check((doc["project"], doc["revision"], doc["layout"]) == (project, revision, layout),
           "Изменилась версия проекта или его настройки", 409)
    _check(_sha(revision) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,62}", project))
    _check(re.fullmatch(r"[a-zA-Z0-9_-]{0,64}", layout))
    layers = doc["layers"]
    _check(isinstance(layers, dict) and layers and layers.keys() <= set(LAYERS))
    for name, layer in layers.items():
        _fields(layer, "commit base roots exclude files")
        _check(_sha(layer["commit"]))
        _check(layer["commit"] == commits.get(name), "Опись относится к другому коммиту слоя", 409)
        if layer["base"] is not None:
            _check(_sha(layer["base"]) and len(layer["base"]) == len(layer["commit"]))
        roots, exclude, files = (layer[k] for k in ("roots", "exclude", "files"))
        _paths(roots)
        _paths(exclude)
        _check(roots and all(_inside(path, roots) for path in exclude))
        _check(isinstance(files, list) and len(files) <= MAX_FILES)
        paths, count = set(), 0
        for file in files:
            _fields(file, "path status symbols routes")
            path = file["path"]
            _check(_path(path) and path not in paths and _inside(path, roots) and not _inside(path, exclude))
            paths.add(path)
            _validate_file(file, name, layer["base"] is not None)
            count += len(file["symbols"]) + len(file["routes"])
            _check(count <= MAX_ITEMS, "Слишком много объектов в описи слоя")
    return layers


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _assertion(node):
    if isinstance(node, ast.Assert):
        return True
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        owner, name = node.func.value, node.func.attr
        return isinstance(owner, ast.Name) and (
            (owner.id == "self" and name.startswith("assert")) or (owner.id == "atlas" and name == "check"))
    return False


def _literal(node):
    return node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None


def _items(node):
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return [_literal(item) for item in node.elts]
    return []


def inspect_python(raw, code):
    """No imports, bytecode, source snippets or literal argument values in the inventory."""
    # Syntax warnings may include fragments of the source in a CI job's log.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        tree = ast.parse(raw.decode("utf-8-sig"))
    return inspect_tree(tree, code)


def inspect_tree(tree, code):
    """Common symbol and route semantics for the reconciliation API and offline scans."""
    symbols, routes = {}, {}
    functions = (ast.FunctionDef, ast.AsyncFunctionDef)

    def route(method, path, line, handler):
        if method in METHODS and _endpoint(path):
            routes[method, path, handler] = dict(method=method, path=path, line=line, handler=handler)

    def record(node, kind, owner=""):
        name = owner + node.name
        if not _name(name):
            raise ValueError
        if name in symbols:
            return False
        if not code and kind != "class" and node.name.startswith("test_"):
            kind = "test"
        symbols[name] = dict(
            name=name, kind=kind, start=node.lineno, end=node.end_lineno,
            digest=_digest(ast.dump(node)),
            assertions=_digest([ast.dump(sub) for sub in ast.walk(node) if _assertion(sub)]),
            before=None, beforeAssertions=None,
        )
        if code and kind != "class":
            for deco in node.decorator_list:
                if not isinstance(deco, ast.Call) or not isinstance(deco.func, ast.Attribute) or not deco.args:
                    continue
                method = deco.func.attr.upper()
                methods = [method]
                if method == "ROUTE":
                    methods = next((_items(kw.value) for kw in deco.keywords if kw.arg == "methods"), ["GET"])
                for verb in methods:
                    if verb:
                        route(verb.upper(), _literal(deco.args[0]), deco.lineno, name)
        return True

    for node in tree.body:
        if isinstance(node, functions):
            if not record(node, "function"):
                return "ambiguous", [], []
        elif isinstance(node, ast.ClassDef):
            if not record(node, "class"):
                return "ambiguous", [], []
            for child in node.body:
                if isinstance(child, functions) and not record(child, "method", node.name + "."):
                    return "ambiguous", [], []
        elif code and isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in ("POST", "GET"):
                    for action in _items(node.value):
                        if action:
                            route(target.id, action if action.startswith("/") else "/api/" + action, node.lineno, None)
    return "ok", list(symbols.values()), list(routes.values())


def _git(repo, *args, data=b"", limit=4 * MAX_FILE, index=None):
    """Read local Git objects only. Neither inherited Git overrides nor lazy fetches apply."""
    command = ["git", "--no-replace-objects", "--literal-pathspecs", "-c", "core.hooksPath=/dev/null",
               "-c", "core.fsmonitor=false", *args]
    env = dict(PATH=os.environ.get("PATH", os.defpath), LC_ALL="C", GIT_ALLOW_PROTOCOL="",
               GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_CONFIG_NOSYSTEM="1")
    if index is not None:
        env["GIT_INDEX_FILE"] = str(index)
    try:
        with TemporaryFile() as output:
            subprocess.run(command, cwd=repo, env=env, input=data, stdout=output,
                           stderr=subprocess.DEVNULL, check=True, timeout=60)
            _check(output.tell() <= limit, "Превышен размер данных Git")
            output.seek(0)
            return output.read()
    except (OSError, subprocess.SubprocessError):
        raise Problem(422, "Проверьте локальный репозиторий, коммит и его базу") from None


def _inventory(repo, sha, roots, excluded, code):
    tree = _git(repo, "ls-tree", "-rzl", "--full-tree", sha, "--", *roots)
    files, queue, total = [], [], 0
    for row in tree.split(b"\0"):
        if not row:
            continue
        header, raw = row.split(b"\t", 1)
        mode, kind, oid, size = header.split()
        path = raw.decode("utf-8")
        if not _path(path) or _inside(path, excluded):
            continue
        _check(_inside(path, roots) and len(files) < MAX_FILES, "Проверьте каталоги и число файлов")
        file = dict(path=path, symbols=[], routes=[], status="skipped")
        files.append(file)
        if mode not in (b"100644", b"100755") or kind != b"blob":
            continue
        if not path.endswith(".py"):
            file["status"] = "unsupported"
        elif int(size) > MAX_FILE:
            file["status"] = "large"
        else:
            total += int(size)
            _check(total <= MAX_BYTES, "В слое больше 32 МиБ исходников Python")
            queue.append((oid, int(size), file))
    if not queue:
        return files
    data = b"".join(oid + b"\n" for oid, _, _ in queue)
    batch = _git(repo, "cat-file", "--batch", data=data, limit=MAX_BYTES + MAX_FILE)
    offset = count = 0
    for oid, size, file in queue:
        header = oid + b" blob " + str(size).encode() + b"\n"
        _check(batch.startswith(header, offset), "Git не вернул содержимое файла")
        offset += len(header)
        try:
            file["status"], file["symbols"], file["routes"] = inspect_python(batch[offset:offset + size], code)
        except (ValueError, SyntaxError, RecursionError, OverflowError):
            file["status"] = "invalid"
        count += len(file["symbols"]) + len(file["routes"])
        _check(count <= MAX_ITEMS, "Слишком много объектов в описи слоя")
        offset += size + 1
    return files


def collect(repo, commit, *, code=(), tests=(), exclude=(), base=None):
    """Return one or both independent layer inventories at a pinned local commit."""
    code, tests, exclude = list(code), list(tests), list(exclude)
    areas = {k: v for k, v in (("code", code), ("tests", tests)) if v}
    _check(areas and _sha(commit) and (base is None or _sha(base)), "Укажите полный SHA и корни слоя")
    for names in [*areas.values(), exclude]:
        _paths(names)
    _check(not any(_inside(path, tests) for path in code) and not any(_inside(path, code) for path in tests),
           "Разделите корни кода и тестов")
    _check(all(_inside(p, code) or _inside(p, tests) for p in exclude), "Исключение вне выбранных каталогов")
    for sha in [commit] + ([base] if base else []):
        resolved = _git(repo, "rev-parse", "--verify", "--end-of-options", sha + "^{commit}")
        _check(resolved.strip() == sha.encode(), "Нужен полный SHA коммита")
    if base:
        _git(repo, "merge-base", "--is-ancestor", base, commit)
    result = {}
    for layer, roots in areas.items():
        excluded = [p for p in exclude if _inside(p, roots)]
        files = _inventory(repo, commit, roots, excluded, layer == "code")
        if base:
            previous = _inventory(repo, base, roots, excluded, layer == "code")
            old = {(f["path"], s["name"]): s for f in previous for s in f["symbols"]}
            for file in files:
                for symbol in file["symbols"]:
                    if prior := old.get((file["path"], symbol["name"])):
                        symbol.update(before=prior["digest"], beforeAssertions=prior["assertions"])
        result[layer] = dict(commit=commit, base=base, roots=roots, exclude=excluded, files=files)
    return result


def _declaration(edge):
    """Parser tokens carry absolute staging paths. Only expose the logical DSL filename."""
    location = getattr(edge["id"], "location", "")
    filename, _, line = location.rpartition(":")
    path = PurePosixPath(filename).name
    if path.endswith(".atlas") and _path(path) and line.isdecimal():
        return path, int(line)
    return None, None


def _test_location(binding):
    if loc := binding.get("marker"):
        return loc["path"], loc["symbol"].replace("::", ".")
    if binding.get("runner") == "pytest":
        path, _, selector = binding["target"].partition("::")
        return path, selector.partition("[")[0].replace("::", ".")
    return None, None


def compare_bindings(model, layer, inventory):
    """Join one visible layer to analysis. No other inventory or bindings are consulted."""
    code = layer == "code"
    checked = {file["path"]: file for file in inventory["files"] if file["status"] == "ok"}
    symbols = {(path, s["name"]): s for path, file in checked.items() for s in file["symbols"]}
    linked, declared = set(), set()
    rules, scenarios = defaultdict(set), defaultdict(set)
    if code:
        bindings = model["implements"]
        for key, scenario in model["scenarios"].items():
            for step in scenario["steps"]:
                module = scenario["use"][step["instance"]]
                scenarios[f"{module}.{step['transition']}"].add(key)
        for key, rule in model["requirements"].items():
            for ref in rule["transitions"]:
                rules[ref].add(key)
    else:
        bindings = model["tests"]
        scenario_rules = defaultdict(set)
        for key, rule in model["requirements"].items():
            for scenario in rule["scenarios"]:
                scenario_rules[scenario].add(key)
        for ref, test in bindings.items():
            scenarios[ref].add(test["scenario"])
            rules[ref].update(scenario_rules[test["scenario"]])

    findings = []
    hints = defaultdict(set)
    budget = 16 * MAX_FILE

    def emit(kind, ref, path, *, symbol=None, line=None, end=None, current=None, proposed=None,
             nearby=False, fact=None):
        nonlocal budget
        anchors = hints[path] if nearby else (ref,)
        row = dict(layer=layer, kind=kind, ref=ref, path=path, line=line, end=end or line,
                   symbol=symbol, current=current, proposed=proposed,
                   requirements=sorted({key for anchor in anchors for key in rules[anchor]}),
                   scenarios=sorted({key for anchor in anchors for key in scenarios[anchor]}))
        row["id"] = _digest([layer, kind, ref, path, symbol])
        row["fingerprint"] = _digest([row, inventory["commit"], inventory["base"], fact])
        budget -= len(json.dumps(row, ensure_ascii=False).encode())
        _check(budget >= 0, "Слишком много замечаний. Уточните каталоги проверки.")
        findings.append(row)

    if code:
        for module, data in model["modules"].items():
            for key, edge in data["transitions"].items():
                ref = f"{module}.{key}"
                state = bindings.get(ref, {}).get("status")
                if state != "done":
                    path, line = _declaration(edge)
                    emit("implementation", ref, path, line=line, current=state)

    for ref, binding in bindings.items():
        if code:
            declared.update(binding.get("calls", {}).values())
            source, handler = binding["source"], binding["handler"]
            if source:
                hints[source].add(ref)
            if not handler:
                continue
            try:
                options = set(_locations(handler, source))
            except ValueError:
                continue  # Non-Python handlers have no reliable name to compare.
        else:
            path, name = _test_location(binding)
            if not path or not _name(name):
                continue
            hints[path].add(ref)
            options = {(path, name)}
        candidates = options.intersection(symbols)
        linked.update(candidates)
        if not candidates:
            # Missing files might be excluded or unavailable. Only a parsed, explicit file is evidence.
            bound = source if code else path
            if bound in checked and options and (not code or binding["status"] == "done"):
                emit("missing_symbol", ref, bound, symbol=handler if code else name)
            continue
        if len(candidates) != 1:
            continue
        (path, name), = candidates
        hints[path].add(ref)
        actual = symbols[path, name]
        start, end = actual["start"], actual["end"]
        where = dict(symbol=name, line=start, end=end, fact=actual)
        if not code and (loc := binding.get("marker")) and (start, end) != (loc["start"], loc["end"]):
            proposed = f"{path}::{loc['symbol']} - {start}:{end}"
            emit("marker", ref, path, current=binding["target"], proposed=proposed, **where)
        if actual["before"] is not None and actual["digest"] != actual["before"]:
            assertions = not code and actual["assertions"] != actual["beforeAssertions"]
            emit("assertions" if assertions else "changed", ref, path, **where)

    if code:
        for path, file in checked.items():
            for route in file["routes"]:
                ref = f"{route['method']} {route['path']}"
                name = route["handler"]
                if ref not in declared:
                    emit("route", ref, path, symbol=name, line=route["line"],
                         fact=symbols.get((path, name)), nearby=True)
                linked.add((path, name))

    for (path, name), actual in symbols.items():
        if (path, name) in linked:
            continue
        if code:
            if actual["kind"] == "class" or any(part.startswith("_") for part in name.split(".")):
                continue
        elif actual["kind"] != "test":
            continue
        emit("handler" if code else "test", name, path, symbol=name,
             line=actual["start"], end=actual["end"], nearby=True, fact=actual)
    return findings


def reconcile(model, layers):
    """No filesystem or Git access here, including when a CI-only project is read."""
    rows = [row for key in LAYERS if key in layers for row in compare_bindings(model, key, layers[key])]
    return sorted(rows, key=lambda row: (row["layer"], row["kind"], row["ref"], row["id"]))


def main():
    parser = argparse.ArgumentParser(description="Собрать опись для сверки с Atlas из коммита локального Git")
    parser.add_argument("--repo", default=".")
    parser.add_argument("--commit", required=True, help="Полный SHA коммита слоя")
    parser.add_argument("--base", help="Полный SHA предка для сравнения")
    parser.add_argument("--project", required=True)
    parser.add_argument("--revision", help="SHA снимка Atlas, по умолчанию SHA коммита")
    parser.add_argument("--layout", default="", help="Версия настроек составного проекта")
    for option in ("code", "tests", "exclude"):
        parser.add_argument("--" + option, action="append", default=[], metavar="PATH")
    args = parser.parse_args()
    try:
        layers = collect(args.repo, args.commit, code=args.code, tests=args.tests,
                         exclude=args.exclude, base=args.base)
        identity = dict(project=args.project, revision=args.revision or args.commit, layout=args.layout)
        doc = dict(**identity, layers=layers)
        validate_scan(doc, **identity, commits={key: args.commit for key in layers})
        content = json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        _check(len(content.encode()) < 16 * MAX_FILE, "Опись больше 16 МиБ. Сократите область проверки.")
    except Problem as exc:
        parser.error(str(exc))
    except UnicodeError:
        parser.error("В Git найден путь с недопустимой кодировкой")
    print(content)


if __name__ == "__main__":
    main()
