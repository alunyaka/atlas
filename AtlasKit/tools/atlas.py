"""Проверка модели Atlas DSL 0.1 и 1.0. Использование — python tools/atlas.py examples/marketplace"""

import argparse
import json
from decimal import Decimal, InvalidOperation
import re
import sys
from ipaddress import IPv4Address, IPv6Address
from pathlib import Path
from urllib.parse import urlsplit

if __package__:
    from .links import check_links, safe_path, marker
else:  # python tools/atlas.py
    from links import check_links, safe_path, marker


class AtlasError(ValueError):
    """Некорректная модель или недоступный исходный файл."""


class Token(str):
    """Идентификаторы сохраняют адрес в исходнике до проверки ссылок."""

    def __new__(cls, text, location):
        token = super().__new__(cls, text)
        token.location = location
        return token

    def __getnewargs__(self):
        return str(self), self.location

    def error(self, message):
        return AtlasError(f"{self.location}: {message}")


# Расширения 0.1 (включая component, path, group и call) контекстны.
# Старые проекты 0.1 могли использовать каждое из них как идентификатор.
KEYWORDS = set("""
    atlas product input event module initial state final transition on when emit
    scenario priority critical high normal given use step via expect
    implement status planned doing done handler ticket test for runner target covers
""".split())
IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
PUNCT = {"{", "}", "[", "]", ":", ".", ",", "->"}
LEXEME = re.compile(r'\s+|#.*|"(?:[^"\\]|\\.)*"|[A-Za-z_][A-Za-z_0-9]*|-?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?|->|[{}:.,\[\]]')
LAYERS = {
    "analysis": {"product", "input", "event", "module", "scenario", "requirement",
                 "component", "connection", "placement"},
    "code": {"implement", "artifact"},
    "tests": {"test"},
}


DSL_VERSIONS = ("0.1", "1.0")
TARGETS = ("component", "connection", "module", "scenario", "requirement", "implement", "test", "artifact")
UNSAFE_NAMES = {"__proto__", "constructor", "prototype"}


def equal_value(left, right):
    """Compare parsed JSON values, treating 1 and 1.0 as the same number."""
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(equal_value(v, right[k]) for k, v in left.items())
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(equal_value(a, b) for a, b in zip(left, right))
    # Python considers False and 0 equal. Atlas distinguishes them.
    return isinstance(left, bool) == isinstance(right, bool) and left == right


def valid_layer(name):
    if not isinstance(name, str) or len(name) > 63:
        return False
    base, dot, suffix = name.partition(".")
    return base in LAYERS and (not dot or (
        suffix != "default" and suffix not in UNSAFE_NAMES and bool(IDENTIFIER.fullmatch(suffix))
    ))


def lex(path):
    try:
        contents = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        line = exc.object[:exc.start].count(b"\n") + 1
        raise AtlasError(f"{path}:{line}: требуется UTF-8") from exc
    except OSError as exc:
        raise AtlasError(f"{path}:1: {exc}") from exc

    for number, line in enumerate(contents.split("\n"), 1):
        location = f"{path}:{number}"
        pos = 0
        need_space = False
        while pos < len(line):
            match = LEXEME.match(line, pos)
            if not match:
                reason = "незакрытая строка" if line[pos] == '"' else f"лишний символ {line[pos]!r}"
                raise AtlasError(f"{location}: {reason}")
            word = match.group()
            pos = match.end()
            if word.isspace() or word.startswith("#"):
                need_space = False
                continue
            if need_space and word not in PUNCT:
                raise AtlasError(f"{location}: нужен пробел перед {word!r}")
            need_space = word not in PUNCT
            yield Token(word, location)
    yield Token("", location)


def insert(table, key, value, kind):
    if key in table:
        raise key.error(f"повторное объявление ({kind}) {key}")
    table[key] = value


def resolve(table, key, kind):
    if key not in table:
        raise key.error(f"не найдено объявление ({kind}) {key}")
    return table[key]


def annotation_url(value):
    """Validate an explicit HTTP(S) destination without fetching or rewriting it."""
    # urlsplit alone strips some controls and accepts many invalid authorities.
    if not value.isprintable() or re.search(r'[ \\<>"`]|%(?![0-9a-fA-F]{2})', value):
        return False
    try:
        url = urlsplit(value)
        if url.scheme not in ("http", "https") or not url.hostname or "@" in url.netloc:
            return False
        if url.port == 0 or url.netloc.endswith(":"):
            return False
        if "[" in url.netloc:
            if not re.fullmatch(r"\[[\da-fA-F:.]+\](?::[0-9]+)?", url.netloc):
                return False
            IPv6Address(url.hostname)
            return True
        host = url.hostname.encode("idna").decode("ascii").removesuffix(".")
        if not host or len(host) > 253:
            return False
        # Browsers interpret numeric endings as IPv4, including shorthand and hex.
        if re.fullmatch(r"[0-9]+|0[xX][\da-fA-F]*", host.split(".")[-1]):
            IPv4Address(host)
            return True
        for label in host.split("."):
            if not re.fullmatch(r"(?!-)[a-zA-Z0-9-]{1,63}(?<!-)", label):
                return False
            if label.startswith("xn--"):
                label.encode("ascii").decode("idna")
        return True
    except ValueError:
        return False


class Parser:
    def __init__(self, path):
        self.tokens = lex(path)
        self.current = next(self.tokens)

    def take(self, *choices):
        token = self.current
        if not token or (choices and token not in choices):
            expected = " или ".join(choices) or "значение"
            raise token.error(f"ожидалось {expected}, получено {token or 'конец файла'}")
        self.current = next(self.tokens)
        return token

    def accept(self, word):
        if self.current != word:
            return False
        self.take(word)
        return True

    def identifier(self):
        token = self.take()
        if token in KEYWORDS or not IDENTIFIER.fullmatch(token):
            raise token.error(f"недопустимый идентификатор {token!r}")
        return token

    def ids(self, *, qualified=False):
        ids, seen = [], set()
        while True:
            key = self.identifier()
            if qualified:
                self.take(".")
                key = Token(f"{key}.{self.identifier()}", key.location)
            if key in seen:
                raise key.error(f"повтор в списке {key}")
            ids.append(key)
            seen.add(key)
            if not self.accept(","):
                return ids

    def string(self, *, allow_empty=False):
        token = self.take()
        if not token.startswith('"'):
            raise token.error("ожидалась строка в двойных кавычках")
        try:
            value = json.loads(token)
            value.encode("utf-8")  # JSON также допускает непарные суррогаты.
        except (json.JSONDecodeError, UnicodeEncodeError) as exc:
            raise token.error("некорректная строка JSON") from exc
        if not allow_empty and not value.strip():
            raise token.error("строка не может быть пустой")
        return value

    def property_name(self):
        token = self.take()
        if not IDENTIFIER.fullmatch(token) or token in UNSAFE_NAMES:
            raise token.error(f"недопустимое имя свойства или пространства {token!r}")
        return token

    def scalar(self):
        token = self.current
        if token.startswith('"'):
            return self.string(allow_empty=True)
        if token in ("true", "false"):
            return self.take() == "true"
        try:
            # Round-tripping through browser JSON must not silently change a number.
            value = json.loads(self.take())
            if type(value) not in (int, float) or not abs(value) <= 2**53 - 1 or Decimal(token) != Decimal(str(value)):
                raise ValueError
            return value
        except (ValueError, InvalidOperation, OverflowError):
            raise token.error("meta ожидает строку, безопасное число JSON или true/false") from None

    def properties(self):
        self.take("meta")
        self.take("{")
        fields = {}
        while self.current != "}":
            key = self.property_name()
            if self.accept("["):
                value = []
                if self.current != "]":
                    while True:
                        value.append(self.scalar())
                        if not self.accept(","):
                            break
                self.take("]")
                if len({type(v) if type(v) is not float else int for v in value}) > 1:
                    raise key.error(f"элементы списка {key} должны быть одного типа")
            else:
                value = self.scalar()
            insert(fields, key, value, "meta")
        if not fields:
            raise self.current.error("пустой блок meta")
        self.take("}")
        return fields

    def extension(self, layer):
        kind = self.take(*TARGETS)
        name = self.identifier()
        if kind == "implement":
            self.take(".")
            name = Token(f"{name}.{self.identifier()}", name.location)
        owner = next(k for k, kinds in LAYERS.items() if kind in kinds)
        layer = layer or owner
        base, _, suffix = layer.partition(".")
        if owner not in ("analysis", base):
            raise kind.error(f"extend {kind} недопустимо в слое {layer}")
        namespace = self.property_name() if self.accept("namespace") else suffix or "default"
        if suffix and namespace != suffix:
            raise name.error(f"namespace должен совпадать с именем слоя {suffix}")
        self.take("{")
        props = self.properties()
        self.take("}")
        return kind, name, layer, namespace, props

    def parse(self, model, layer=None):
        extensions = []
        self.take("atlas")
        version = self.current
        self.version = self.string()
        if self.version not in DSL_VERSIONS:
            raise version.error('поддерживаются версии atlas "0.1" и "1.0"')
        self.v1 = self.version == "1.0"
        if layer is not None and not valid_layer(layer):
            raise version.error(f"недопустимый слой {layer}")
        if layer and "." in layer and not self.v1:
            raise version.error("дополнительный слой требует atlas 1.0")
        while self.current:
            if self.v1 and self.accept("extend"):
                extensions.append(self.extension(layer))
                continue
            kind = self.take("product", "input", "event", "module", "scenario", "requirement",
                             "implement", "test", "component", "connection", "placement", "artifact")
            if layer is not None and kind not in LAYERS.get(layer, ()):
                raise kind.error(f"объявление {kind} недопустимо в слое {layer}")
            key = self.identifier()
            if kind == "product":
                if model["product"] is not None:
                    raise key.error("допускается только один product в проекте")
                model["product"] = {"id": key, "title": self.string()}
            elif kind in ("input", "event"):
                trigger = {"id": key, "kind": kind, "title": self.string()}
                insert(model["triggers"], key, trigger, "input/event")
            elif kind == "module":
                insert(model["modules"], key, self.module(key), kind)
            elif kind == "scenario":
                insert(model["scenarios"], key, self.scenario(key), kind)
            elif kind == "requirement":
                insert(model["requirements"], key, self.requirement(key), kind)
            elif kind in ("component", "connection", "artifact"):
                insert(model[kind + "s"], key, self.architecture(kind, key), kind)
            elif kind == "placement":
                insert(model["placements"], key, self.placement(key), kind)
            elif kind == "implement":
                binding = self.implementation(key)
                name = Token(f"{key}.{binding['transition']}", key.location)
                insert(model["implements"], name, binding, kind)
            else:
                insert(model["tests"], key, self.test(key), kind)

        return extensions

    def metadata(self, *, grouped=False):
        fields = {}
        if grouped and self.accept("group"):
            token = self.current
            parts = [s.strip() for s in self.string().split("/")]
            if not all(parts) or len(parts) > 16:
                raise token.error("group требует от 1 до 16 непустых названий через /")
            fields["group"] = parts
        if self.accept("annotation"):
            fields["annotation"] = self.string()
        if self.accept("link"):
            token = self.current
            fields["link"] = self.string()
            if not annotation_url(fields["link"]):
                raise token.error("link требует абсолютный HTTP(S) URL с хостом без логина и пароля")
        if self.v1 and self.current == "meta":
            fields["meta"] = self.properties()
        return fields

    def placement(self, key):
        data = {"id": key}
        self.take("{")
        for field, low, high in (("x", 0, 100000), ("y", 0, 100000),
                                 ("width", 120, 4096), ("height", 54, 4096)):
            self.take(field)
            token = self.take()
            # Check the digit count before converting potentially very long input.
            digits = token.lstrip("0") or "0"
            value = int(digits) if digits.isdecimal() and len(digits) <= len(str(high)) else None
            if value is None or not low <= value <= high:
                raise token.error(f"placement {field} требует целое число от {low} до {high}")
            data[field] = value
        self.take("}")
        return data

    def architecture(self, kind, key):
        data = {"id": key}
        if kind != "artifact":
            data["title"] = self.string()
        self.take("{")
        if kind == "component":
            self.take("kind")
            data["kind"] = self.take("actor", "system", "service", "database", "table")
            if self.accept("parent"):
                data["parent"] = self.identifier()
        elif kind == "connection":
            self.take("from")
            data["from"] = self.identifier()
            self.take("to")
            data["to"] = self.identifier()
            if self.accept("protocol"):
                data["protocol"] = self.string()
        else:
            if self.accept("technology"):
                data["technology"] = self.string()
            data["files"] = []
            while self.accept("file"):
                token = self.current
                path = self.string()
                if not safe_path(path) or path in data["files"]:
                    raise token.error("file требует уникальный относительный путь")
                data["files"].append(path)
            if not data["files"] and "technology" not in data:
                raise key.error("artifact требует technology или file")
        if kind != "artifact":
            if self.v1 and self.accept("subtype"):
                data["subtype"] = self.string()
            data.update(self.metadata())
        elif self.v1 and self.current == "meta":
            data["meta"] = self.properties()
        self.take("}")
        return data

    def module(self, key):
        title = self.string()
        self.take("{")
        states, transitions = {}, {}
        initial = None
        while self.current not in ("}", "annotation", "link", "meta"):
            kind = self.take("initial", "state", "final", "transition")
            name = self.identifier()
            if kind == "transition":
                insert(transitions, name, self.transition(name), kind)
            else:
                if kind == "initial":
                    if initial:
                        raise name.error(f"в модуле {key} уже есть initial {initial}")
                    initial = name
                state = {"id": name, "kind": kind, "title": self.string()}
                insert(states, name, state, "state")
        extra = self.metadata()
        self.take("}")
        if not initial:
            raise key.error(f"в модуле {key} отсутствует initial")
        return {"id": key, "title": title, "initial": initial,
                "states": states, "transitions": transitions, **extra}

    def transition(self, name):
        source = self.identifier()
        self.take("->")
        target = self.identifier()
        self.take("on")
        trigger = self.identifier()
        condition = self.string() if self.accept("when") else None
        events = self.ids() if self.accept("emit") else []
        path = self.ids() if self.accept("path") else []
        return {"id": name, "source": source, "target": target,
                "on": trigger, "when": condition, "emit": events, **({"path": path} if path else {})}

    def requirement(self, key):
        title = self.string()
        self.take("{")
        self.take("priority")
        priority = self.take("critical", "high", "normal")
        self.take("text")
        text = self.string()
        transitions = self.ids(qualified=True) if self.accept("transitions") else []
        scenarios = self.ids() if self.accept("scenarios") else []
        extra = self.metadata(grouped=True)
        self.take("}")
        return {"id": key, "title": title, "priority": priority, "text": text,
                "transitions": transitions, "scenarios": scenarios, **extra}

    def scenario(self, key):
        title = self.string()
        self.take("{")
        self.take("priority")
        priority = self.take("critical", "high", "normal")
        self.take("given")
        given = self.string()
        instances, steps, expects = {}, {}, {}
        self.take("use")
        while True:
            alias = self.identifier()
            self.take(":")
            insert(instances, alias, self.identifier(), "use")
            if not self.accept("use"):
                break
        self.take("step")
        while True:
            name = self.identifier()
            self.take(":")
            alias = self.identifier()
            self.take(".")
            transition = self.identifier()
            via = self.identifier() if self.accept("via") else None
            step = {"id": name, "instance": alias, "transition": transition, "via": via}
            insert(steps, name, step, "step")
            if not self.accept("step"):
                break
        self.take("expect")
        while True:
            name = self.identifier()
            insert(expects, name, self.string(), "expect")
            if not self.accept("expect"):
                break
        extra = self.metadata(grouped=True)
        self.take("}")
        return {"id": key, "title": title, "priority": priority, "given": given,
                "use": instances, "steps": list(steps.values()), "expects": expects, **extra}

    def implementation(self, module):
        self.take(".")
        transition = self.identifier()
        self.take("{")
        self.take("status")
        status = self.take("planned", "doing", "done")
        handler = self.string() if self.accept("handler") else None
        if status == "done" and handler is None:
            raise status.error("статус done требует handler")
        source = None
        if self.accept("source"):
            token = self.current
            source = self.string()
            if not safe_path(source):
                raise token.error("source должен быть относительным путём без скрытых сегментов")
        ticket = self.string() if self.accept("ticket") else None
        extra = {}
        if self.accept("at"):
            extra["at"] = self.identifier()
        while self.accept("call"):
            link = self.identifier()
            insert(extra.setdefault("calls", {}), link, self.string(), "call")
        extra.update(self.metadata(grouped=True))
        self.take("}")
        return {"module": module, "transition": transition, "status": status,
                "handler": handler, "source": source, "ticket": ticket, **extra}

    def test(self, key):
        self.take("for")
        scenario = self.identifier()
        self.take("{")
        runner = self.string() if self.accept("runner") else None
        extra = {}
        if self.accept("level"):
            extra["level"] = self.take("unit", "integration", "e2e")
        self.take("target")
        token = self.current
        target = self.string()
        location = None
        if not runner or " - " in target.partition("::")[2]:
            try:
                location = marker(target)
            except ValueError as exc:
                raise token.error(str(exc)) from None
        self.take("covers")
        covers = self.ids()
        extra.update(self.metadata(grouped=True))
        self.take("}")
        return {"id": key, "scenario": scenario, "runner": runner,
                "target": target, "covers": covers, **({"marker": location} if location else {}), **extra}


def check_scenario(model, scenario):
    instances = {a: resolve(model["modules"], m, "module") for a, m in scenario["use"].items()}
    states = {a: m["initial"] for a, m in instances.items()}
    emitted = {}
    for step in scenario["steps"]:
        alias, name, via = step["instance"], step["id"], step["via"]
        module = resolve(instances, alias, "use")
        edge = resolve(module["transitions"], step["transition"], "transition")
        if states[alias] != edge["source"]:
            raise name.error(f"шаг {name} требует {alias}.{edge['source']}, "
                             f"текущее состояние {alias}.{states[alias]}")
        trigger = edge["on"]
        if model["triggers"][trigger]["kind"] == "input":
            if via:
                raise via.error(f"для input {trigger} запрещено via")
        else:
            if not via:
                raise name.error(f"для event {trigger} требуется via")
            if via not in emitted:
                raise via.error(f"via {via} должен ссылаться на более ранний шаг")
            if trigger not in emitted[via]:
                raise via.error(f"шаг {via} не выпускает event {trigger}")
        states[alias] = edge["target"]
        emitted[name] = edge["emit"]


def validate(model):
    components = model["components"]
    parents = {"service": "system", "database": "system", "table": "database"}
    for node in components.values():
        if "parent" in node:
            parent = resolve(components, node["parent"], "component")
            # Strictly decreasing depth also rules out cycles.
            if parents.get(node["kind"]) != parent["kind"]:
                raise node["parent"].error(f"недопустимый parent для {node['kind']}")
        elif node["kind"] == "table":
            raise node["id"].error("table требует parent типа database")
    for connection in model["connections"].values():
        for endpoint in ("from", "to"):
            resolve(components, connection[endpoint], "component")
    for ref in model["placements"]:
        resolve(components, ref, "component")
    for ref in model["artifacts"]:
        resolve(components, ref, "component")
    for module in model["modules"].values():
        for edge in module["transitions"].values():
            previous = None
            for link in edge.get("path", []):
                conn = resolve(model["connections"], link, "connection")
                if previous and conn["from"] != previous:
                    raise link.error(f"разрыв path перед {link}, ожидается связь из {previous}")
                previous = conn["to"]
            source = resolve(module["states"], edge["source"], "state")
            if source["kind"] == "final":
                raise edge["source"].error(f"из final {source['id']} невозможен переход")
            resolve(module["states"], edge["target"], "state")
            resolve(model["triggers"], edge["on"], "input/event")
            for event in edge["emit"]:
                if resolve(model["triggers"], event, "event")["kind"] != "event":
                    raise event.error(f"emit принимает только event, получен input {event}")
    for scenario in model["scenarios"].values():
        check_scenario(model, scenario)
    for requirement in model["requirements"].values():
        for ref in requirement["transitions"]:
            module, transition = ref.split(".")
            if module not in model["modules"] or transition not in model["modules"][module]["transitions"]:
                raise ref.error(f"не найдено объявление (transition) {ref}")
        for scenario in requirement["scenarios"]:
            resolve(model["scenarios"], scenario, "scenario")
    for binding in model["implements"].values():
        module = resolve(model["modules"], binding["module"], "module")
        edge = resolve(module["transitions"], binding["transition"], "transition")
        path = edge.get("path", [])
        if "at" in binding:
            node = binding["at"]
            resolve(components, node, "component")
            if path and not any(node in (model["connections"][k]["from"],
                                         model["connections"][k]["to"]) for k in path):
                raise node.error(f"компонент {node} отсутствует в path перехода")
        for link in binding.get("calls", {}):
            if link not in path:
                raise link.error(f"связь {link} для call отсутствует в path перехода")
    for test in model["tests"].values():
        scenario = resolve(model["scenarios"], test["scenario"], "scenario")
        for expectation in test["covers"]:
            resolve(scenario["expects"], expectation, "expect")


def read_manifest(path, files):
    """Проверяет разметку уже найденных файлов, не открывая пути из JSON."""
    def error(reason):
        return AtlasError(f"{path}:1: {reason}")

    def unique_keys(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise error(f"повтор ключа {key!r}")
            obj[key] = value
        return obj

    if path.is_symlink() or not path.is_file():
        raise error("манифест должен быть обычным файлом без символьной ссылки")
    try:
        data = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_keys)
    except json.JSONDecodeError as exc:
        raise AtlasError(f"{path}:{exc.lineno}: некорректный JSON") from exc
    except (OSError, UnicodeDecodeError, RecursionError) as exc:
        raise error(f"не удалось прочитать манифест UTF-8 ({exc})") from exc

    if not isinstance(data, dict) or set(data) != {"format", "product", "layers"}:
        raise error("ожидаются только ключи format, product, layers")
    if data["format"] != "atlas-project/1":
        raise error("поддерживается только format atlas-project/1")
    product = data["product"]
    if not isinstance(product, str) or not IDENTIFIER.fullmatch(product) or product in KEYWORDS:
        raise error("поле product должно содержать идентификатор продукта")
    layers = data["layers"]
    if not isinstance(layers, dict) or not LAYERS.keys() <= layers.keys() or not all(map(valid_layer, layers)):
        raise error("нужны слои analysis, code, tests и допустимые имена дополнительных слоёв")

    available = {file.relative_to(path.parent).as_posix(): file for file in files}
    assigned = {}
    for layer, names in layers.items():
        if not isinstance(names, list):
            raise error(f"слой {layer} должен содержать список файлов")
        for name in names:
            if not isinstance(name, str) or "\\" in name or name not in available:
                raise error(f"неизвестный путь в слое {layer} — {name!r}")
            file = available[name]
            if file in assigned:
                raise error(f"файл {name!r} указан повторно")
            assigned[file] = layer
    for name, file in available.items():
        if file not in assigned:
            raise error(f"файл {name!r} не указан в layers")
    return product, assigned


def merge_extensions(model, extensions, missing=()):
    """Resolve after all files, retaining layer ownership for ACLs, diffs and CLI."""
    groups, seen = {}, set()
    for kind, name, layer, namespace, props in extensions:
        for key in props:
            ref = kind, name, namespace, key
            if ref in seen:
                raise key.error(f"конфликт extend {kind} {name} — {namespace}.{key}")
            seen.add(ref)
        group = groups.setdefault((kind, name, namespace, layer), {})
        group.update(props)
    for (kind, name, namespace, layer), props in sorted(groups.items()):
        table = model[kind + "s"]
        if name not in table and any(kind in LAYERS[base] for base in missing):
            continue  # pipeline snapshot still waiting for the target layer
        target = resolve(table, name, kind)
        target.setdefault("extensions", []).append(
            {"namespace": namespace, "layer": layer, "meta": props}
        )


def load(path: str | Path, *, assignments=None) -> dict:
    """Сначала собирает объявления из всех файлов, затем разрешает ссылки."""
    root = Path(path)
    product, layers = None, {}
    paths = [root]
    if root.is_dir():
        manifest = root / "atlas.project.json"
        layered = manifest.is_symlink() or manifest.exists()
        paths = []
        for file in sorted(root.rglob("*.atlas")):
            if layered and file.is_symlink():
                raise AtlasError(f"{file}:1: символьные ссылки на файлы проекта запрещены")
            if file.is_file():
                paths.append(file)
        if assignments is not None:
            # The server already knows the exact paths and roles of staged files.
            layers = {file: assignments[file.relative_to(root).as_posix()] for file in paths}
        elif layered:
            product, layers = read_manifest(manifest, paths)
    if not paths:
        raise AtlasError(f"{root}:1: не найдены файлы *.atlas")
    model = {"product": None, "triggers": {}, "modules": {}, "requirements": {},
             "components": {}, "connections": {}, "placements": {}, "artifacts": {},
             "scenarios": {}, "implements": {}, "tests": {}}
    extensions = []
    for file in paths:
        extensions.extend(Parser(file).parse(model, layers.get(file)))
    missing = LAYERS.keys() - set(assignments.values()) if assignments is not None else set()
    merge_extensions(model, extensions, missing)
    if assignments is not None and "analysis" not in assignments.values():
        # A pipeline may send tests or code before the analysis has arrived.
        # Parsing still enforces declaration types, syntax and uniqueness.
        return model
    if model["product"] is None:
        raise AtlasError(f"{paths[0]}:1: в проекте отсутствует product")
    if product is not None and model["product"]["id"] != product:
        raise model["product"]["id"].error(f"в atlas.project.json указан другой product {product}")
    validate(model)
    return model


def main():
    parser = argparse.ArgumentParser(description="Проверка модели Atlas DSL 0.1 и 1.0")
    parser.add_argument("path", help="файл или каталог проекта")
    parser.add_argument("--check-links", metavar="ROOT", type=Path,
                        help="проверить диапазоны маркеров и ссылки на Python и JavaScript от корня репозитория")
    args = parser.parse_args()
    try:
        model = load(args.path)
    except AtlasError as exc:
        print(exc, file=sys.stderr)
        return 1
    if args.check_links is not None:
        errors = check_links(model, args.check_links)
        if errors:
            print(*errors, sep="\n", file=sys.stderr)
            return 1
        print("Ссылки проверены. Код и тесты не запускались.")
    print(f"OK — {model['product']['title']}. Требований {len(model['requirements'])}, "
          f"модулей {len(model['modules'])}, "
          f"сценариев {len(model['scenarios'])}, тестов {len(model['tests'])}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
