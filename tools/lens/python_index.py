"""Static Python definitions and conservative, locally resolvable call sites."""
import ast
from collections import defaultdict
from pathlib import PurePosixPath
import warnings

from ..reconcile import inspect_tree
from .core import digest, load, save


def _module(path):
    return path[:-3].replace("/", ".").removesuffix(".__init__")


def _imports(tree, path):
    package = path.split("/")[:-1]
    result = {}
    for item in tree.body:
        if isinstance(item, ast.Import):
            for alias in item.names:
                key = alias.asname or alias.name.split(".")[0]
                result[key] = alias.name if alias.asname else key
        if isinstance(item, ast.ImportFrom):
            parts = package[:len(package) + 1 - item.level] if item.level else []
            if item.module:
                parts.append(item.module)
            for alias in item.names:
                if alias.name != "*":
                    result[alias.asname or alias.name] = ".".join([*parts, alias.name])
    return result


def _calls(node):
    # A nested definition is not executed when its enclosing function is called.
    work = list(node.body)
    while work:
        item = work.pop()
        if isinstance(item, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        if isinstance(item, ast.Call):
            name = item.func
            parts = []
            while isinstance(name, ast.Attribute):
                parts.append(name.attr)
                name = name.value
            if isinstance(name, ast.Name):
                yield (name.id, *reversed(parts)), item.lineno
        work.extend(ast.iter_child_nodes(item))


def _signature(node):
    if isinstance(node, ast.ClassDef):
        values = [*node.bases, *node.keywords]
    else:
        values = [node.args, node.returns]
    # Hash rather than send default values or decorators verbatim.
    return digest([type(node).__name__, [ast.dump(t) for t in values + node.decorator_list if t]])


def _parse(text, path):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        tree = ast.parse(text)
    state, symbols, routes = inspect_tree(tree, True)
    if state != "ok":
        raise ValueError("ambiguous")
    definitions = {n.lineno: n for n in ast.walk(tree)
                   if isinstance(n, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))}
    rows, calls = [], []
    for item in symbols:
        n = definitions[item["start"]]
        symbol = item["name"].replace(".", "::")
        kind = item["kind"]
        if kind != "class" and n.name.startswith(("test_", "verify_")):
            kind = "test"
        body = n.body
        if ast.get_docstring(n) is not None:
            body = body[1:]
        if kind == "class":
            body = [x for x in body if not isinstance(x, (ast.FunctionDef, ast.AsyncFunctionDef))]
        else:
            calls.extend((symbol, name, line) for name, line in _calls(n))
        rows.append(dict(symbol=symbol, kind=kind, line=n.lineno, end=n.end_lineno, signature=_signature(n),
                         assertions=item["assertions"] if kind == "test" else "",
                         digest=digest([ast.dump(x) for x in body])))
    return rows, routes, calls, _imports(tree, path)


def _cached_parse(path, text, graph):
    # Reuse declaration metadata, never cache source text. All inter-file edges
    # are resolved again against the complete index of the selected revision.
    if not graph.cache_dir:
        return _parse(text, path)
    key = digest([path, text])
    target = graph.cache_dir / key[:2] / (key + ".json")
    if target.is_file():
        try:
            hit = load(target)
            if hit["key"] == key and digest(hit["data"]) == hit["digest"]:
                return hit["data"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
    value = _parse(text, path)
    try:
        save(target, dict(key=key, data=value, digest=digest(value)))
    except (OSError, ValueError):
        pass
    return value


def collect(files, graph):
    modules = defaultdict(list)
    refs = {}
    for path, text in files.items():
        if not path.endswith(".py"):
            continue
        try:
            rows, routes, calls, aliases = _cached_parse(path, text, graph)
        except (ValueError, SyntaxError, RecursionError, OverflowError) as exc:
            code = "ambiguous" if str(exc) == "ambiguous" else "invalid"
            graph.issue(path, "Повтор определения" if code == "ambiguous" else "Не удалось разобрать Python", code)
            continue
        modules[_module(path)].append(path)
        refs[path] = (calls, aliases)
        for row in rows:
            symbol = row["symbol"]
            ident = "py:" + path + "::" + symbol
            graph.node(ident, name=symbol.replace("::", "."), path=path, language="python", **row)
            if "::" in symbol:
                graph.edge(ident.rsplit("::", 1)[0], ident, "contains")
        for route in routes:
            symbol = (route["handler"] or "").replace(".", "::")
            name = route["method"] + " " + route["path"]
            key = "route:" + path + "::" + name + "::" + symbol
            graph.node(key, "route", name, path, route["line"], method=route["method"], url=route["path"],
                       handler=symbol)
            if symbol:
                graph.edge(key, "py:" + path + "::" + symbol, "calls", certainty="explicit")
    for path, (calls, aliases) in refs.items():
        for target in aliases.values():
            paths = modules.get(target) or modules.get(target.rpartition(".")[0])
            if paths and len(paths) == 1:
                graph.edge("file:" + path, "file:" + paths[0], "imports")
        for symbol, parts, line in calls:
            first, *rest = parts
            owner, _, _ = symbol.partition("::")
            file = path
            if first in ("self", "cls") and "::" in symbol:
                target = [owner] + rest
            elif first in aliases:
                expanded = aliases[first].split(".") + rest
                for cut in range(len(expanded)-1, 0, -1):
                    paths = modules.get(".".join(expanded[:cut]))
                    if paths:
                        break
                else:
                    continue
                if len(paths) != 1:
                    continue
                file, target = paths[0], expanded[cut:]
            else:
                target = parts
            callee = "py:" + file + "::" + "::".join(target)
            if callee in graph.nodes:
                graph.edge("py:" + path + "::" + symbol, callee, "calls", line=line, certainty="explicit")
