"""Offline OpenAPI operations and Protobuf declarations. Never resolve an external URL."""
from collections import defaultdict
import json
from pathlib import PurePosixPath
import re

from .core import digest
from .schema_sources import Syntax

_HTTP = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}
_FIELD = re.compile(r'''("[^"]+"|'[^']+'|[^:'"\s][^:]*?):(?:\s+|$)(.*)''')
_WORD = re.compile(r"[A-Za-z_]\w*")
_VERSION = re.compile(r"v\d+(?:(?:alpha|beta)\d*)?", re.I)


def api_file(file):
    name = file.stem.lower()
    return file.suffix.lower() in {".json", ".yaml", ".yml"} and (
        "openapi" in name or "swagger" in name or name == "api")


def _unique(pairs):
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError("Повтор ключа")
    return result


def _flow(payload, depth=0):
    """Small YAML flow values such as info: {title: Shop, version: 1.0}."""
    if depth > 40:
        raise ValueError("Вложенность YAML")
    if not payload.startswith(("{", "[")):
        return payload.strip("'\"")
    mapping = payload.startswith("{")
    if not payload.endswith("}" if mapping else "]"):
        raise ValueError("Скобки YAML")
    body = payload[1:-1] + ","
    quoted, level, start = None, 0, 0
    items = []
    for i, ch in enumerate(body):
        if quoted:
            if ch == quoted and body[i - 1] != "\\":
                quoted = None
        elif ch in ("'", '"'):
            quoted = ch
        elif ch in "[{":
            level += 1
        elif ch in "]}":
            level -= 1
        elif ch == "," and not level:
            item = body[start:i].strip()
            if item and mapping:
                field = _FIELD.fullmatch(item)
                if not field:
                    raise ValueError("Поле YAML")
                items.append((field[1].strip("'\""), _flow(field[2], depth + 1)))
            elif item:
                items.append(_flow(item, depth + 1))
            start = i + 1
    if quoted or level:
        raise ValueError("Незакрытое значение YAML")
    return _unique(items) if mapping else items


def _yaml(text):
    """Parse a limited block mapping/list syntax. No Python tags, anchors or includes."""
    root = {}
    stack = [(-1, root)]
    positions = {}
    skip = None
    for line, raw in enumerate(text.splitlines(), 1):
        value = raw.lstrip(" ")
        indent = len(raw) - len(value)
        if not value or value.startswith("#") or value.strip() in {"---", "..."}:
            continue
        if skip is not None and indent > skip:
            continue
        skip = None
        if value.startswith("\t") or len(stack) > 100:
            raise ValueError("Отступ YAML")
        while stack[-1][0] >= indent:
            stack.pop()
        current = stack[-1][1]
        if value.startswith("- "):
            # Lists are ordered maps with integer slots for the purposes of the digest.
            slot = len(current)
            value = value[2:].lstrip()
            if not _FIELD.fullmatch(value):
                current[str(slot)] = value
                continue
            current[str(slot)] = {}
            current = current[str(slot)]
            stack.append((indent, current))
            indent += 2
        field = _FIELD.fullmatch(value)
        if not field:
            raise ValueError("Поддерживаются блочные пары ключ-значение")
        key, payload = field.groups()
        key = key.strip().strip("'\"")
        if key in current or key == "<<" or payload.startswith(("!", "*", "&")):
            raise ValueError("Неоднозначное объявление YAML")
        positions[id(current), key] = line
        if not payload or payload.startswith("#"):
            current[key] = {}
            stack.append((indent, current[key]))
        elif payload.startswith((">", "|")):
            skip = indent  # Descriptive block scalar, never interpreted.
            current[key] = ""
        elif payload.startswith(("{", "[")):
            try:
                current[key] = json.loads(payload, object_pairs_hook=_unique)
            except ValueError:
                current[key] = _flow(payload)
        else:
            current[key] = payload.split(" #", 1)[0].strip().strip("'\"")
    return root, positions


def _parse_api(text):
    if not text.lstrip().startswith("{"):
        return _yaml(text)
    doc = json.loads(text, object_pairs_hook=_unique)
    positions = {}
    keys = iter(line for line, raw in enumerate(text.splitlines(), 1)
                for _ in re.finditer(r'"(?:[^"\\]|\\.)*"\s*:', raw))

    def locate(obj):
        if isinstance(obj, dict):
            for key, value in obj.items():
                positions[id(obj), key] = next(keys, 1)
                locate(value)
        elif isinstance(obj, list):
            for value in obj:
                locate(value)

    locate(doc)
    return doc, positions


def _fingerprint(api, operation, graph, path, budget):
    """Follow local references exactly once per operation, including recursive schemas."""
    refs = {}
    pending = [operation]
    while pending:
        budget[0] -= 1
        if budget[0] < 0:
            raise ValueError("Слишком большой контракт")
        part = pending.pop()
        if isinstance(part, list):
            pending.extend(part)
        if not isinstance(part, dict):
            continue
        pending.extend(part.values())
        if "$ref" not in part:
            continue
        key = part["$ref"]
        if not isinstance(key, str):
            raise ValueError("Ожидалась строка $ref")
        if key not in refs:
            ref = api
            if key.startswith("#/"):
                for item in key[2:].split("/"):
                    item = item.replace("~1", "/").replace("~0", "~")
                    ref = ref.get(item) if isinstance(ref, dict) else None
            else:
                ref = None
            if ref is None:
                graph.issue(path, "Ссылка OpenAPI за пределами документа или не найдена")
            refs[key] = ref
            pending.append(ref)
    return digest([operation, refs])


def _version(version):
    if version is None:
        return None
    if not isinstance(version, (str, int, float)) or not re.fullmatch(r"[\w.+-]{1,96}", str(version)):
        raise ValueError("Не распознана версия")
    return str(version)


def _openapi(graph, path, text, routes):
    api, lines = _parse_api(text)
    if not isinstance(api, dict) or not str(api.get("openapi", api.get("swagger"))).startswith(("3.", "2.")):
        raise ValueError("Версия OpenAPI")
    paths = api.get("paths")
    if not isinstance(paths, dict) or not isinstance(api.get("info", {}), dict):
        raise ValueError("Ожидались пути OpenAPI")
    version = _version(api.get("info", {}).get("version"))
    budget = [200000]
    for url, obj in paths.items():
        if url.startswith("x-"):
            continue
        if not url.startswith("/") or not isinstance(obj, dict) or "$ref" in obj or "?" in url:
            graph.issue(path, "Не удалось прочитать путь OpenAPI")
            continue
        for key, body in obj.items():
            if key.lower() not in _HTTP:
                continue
            if not isinstance(body, dict):
                graph.issue(path, "Операция OpenAPI вне поддерживаемого синтаксиса")
                continue
            name = key.upper() + " " + url
            ident = f"contract:{path}::{name}"
            operation = [version, body, obj.get("parameters"), api.get("security")]
            line = lines.get((id(obj), key), lines.get((id(paths), url), lines.get((id(api), "paths"), 1)))
            graph.node(ident, "contract", name, path, line,
                       format="openapi", contractType="operation", version=version,
                       method=key.upper(), url=url, digest=_fingerprint(api, operation, graph, path, budget))
            for route in routes[name]:
                graph.edge(route, ident, "implements", certainty="candidate", evidence="method-path")


def _qualified(words):
    name = "".join(words)
    if not name or not all(_WORD.fullmatch(part) for part in name.lstrip(".").split(".")):
        raise ValueError("Имя Protobuf")
    return name


def _proto(graph, path, text, declarations, references):
    syntax = Syntax(text)
    tokens, pairs, lines = syntax.tokens, syntax.pairs, syntax.lines
    package = ""
    if "package" in tokens:
        offset = tokens.index("package") + 1
        package = _qualified(tokens[offset:tokens.index(";", offset)])
    version = next((part for part in reversed(package.split(".")) if _VERSION.fullmatch(part)), None)
    imports = set()
    for i, word in enumerate(tokens[:-1]):
        if word == "import":
            key = tokens[i + 2] if tokens[i + 1] in ("public", "weak") else tokens[i + 1]
            imports.add(key.strip('"\''))
    found = False
    enclosing = []
    for i, token in enumerate(tokens):
        if token not in ("message", "service", "enum", "rpc"):
            continue
        if i and tokens[i - 1] not in ("{", ";", "}"):
            continue
        while enclosing and enclosing[-1][0] < i:
            enclosing.pop()
        owner = enclosing[-1][1] if enclosing else package
        local = tokens[i + 1]
        if not _WORD.fullmatch(local):
            raise ValueError("Имя объявления Protobuf")
        if token == "rpc":
            start = i + 2
            stop = pairs[start]
            if tokens[start] != "(" or tokens[stop + 1] != "returns" or tokens[stop + 2] != "(":
                raise ValueError("Сигнатура RPC")
            last = pairs[stop + 2]
            end = pairs[last + 1] if tokens[last + 1] == "{" else last + 1
            if tokens[end] not in (";", "}"):
                raise ValueError("Ожидался конец RPC")
            name = owner + "/" + local
            extras = {}
            for role, types in (("request", tokens[start + 1:stop]), ("response", tokens[stop + 3:last])):
                extras[role] = _qualified(types[1:] if types[:1] == ["stream"] else types)
        else:
            if tokens[i + 2] != "{":
                raise ValueError("Тело Protobuf")
            end = pairs[i + 2]
            name = owner + "." + local if owner else local
            enclosing.append((end, name))
            if token == "service":
                continue
            extras = {"event": name} if token == "message" else {}
        ident = f"contract:{path}::{name}"
        if ident in graph.nodes:
            raise ValueError("Повтор имени Protobuf")
        found = True
        graph.node(ident, "contract", name, path, lines[i], lines[end],
                   format="protobuf", contractType=token, version=version,
                   digest=digest(tokens[i:end + 1]), **extras)
        if token == "rpc":
            for role, target in extras.items():
                references.append((ident, path, package, role, target, imports))
        else:
            declarations[name].append((ident, path))
    if not found:
        graph.issue(path, "Поддерживаемые объявления Protobuf не найдены")


def contracts(files, graph):
    routes, declarations, references = defaultdict(list), defaultdict(list), []
    for item in graph.nodes.values():
        if item["kind"] == "route":
            routes[item["name"]].append(item["id"])
    for path, text in sorted(files.items()):
        file = PurePosixPath(path)
        try:
            if file.suffix.lower() == ".proto":
                _proto(graph, path, text, declarations, references)
            elif api_file(file):
                _openapi(graph, path, text, routes)
        except (ValueError, KeyError, IndexError, OverflowError, RecursionError):
            graph.issue(path, "Контракт не разобран полностью. Проверьте формат и синтаксис")
    for ident, path, package, role, target, imports in references:
        absolute = target.lstrip(".")
        qualified = package + "." + target if package and not target.startswith(".") else absolute
        matches = [(key, file) for key, file in declarations.get(qualified, []) or declarations.get(absolute, [])
                   if file == path or file in imports or any(file.endswith("/" + name) for name in imports)]
        if len(matches) == 1:
            graph.edge(ident, matches[0][0], "uses", role=role)
        else:
            graph.issue(path, "Не найден однозначный тип сообщения RPC")
