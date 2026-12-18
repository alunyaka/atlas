"""Bounded dependency graph construction shared by the offline readers."""
from collections import defaultdict
import hashlib
import json
from pathlib import PurePosixPath
import re
from urllib.parse import quote


class Invalid(ValueError):
    """Unsupported or malformed metadata. Never include raw input in diagnostics."""


def check(condition):
    if not condition:
        raise Invalid()


def mapping(value):
    check(isinstance(value, dict))
    return value


def array(value):
    check(isinstance(value, list))
    return value


def read_json(text):
    def unique(items):
        obj = dict(items)
        check(len(items) == len(obj))
        return obj
    return mapping(json.loads(text, object_pairs_hook=unique))


def token(value):
    check(isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.+-]{0,179}", value))
    return value


def name_for(value, ecosystem):
    if ecosystem == "npm" and isinstance(value, str) and value.startswith("@"):
        parts = value[1:].split("/")
        check(len(parts) == 2)
        return "@" + "/".join(map(token, parts))
    token(value)
    return re.sub(r"[-_.]+", "-", value).lower() if ecosystem == "pypi" else value


def request(value):
    """Only package ranges, never a locator, index option, path or authentication data."""
    check(isinstance(value, str) and len(value) <= 192)
    if value.startswith("workspace:"):
        return "workspace:" + request(value[10:])
    check(re.fullmatch(r"[0-9A-Za-z.*+!~=^<>,|() _-]*", value))
    return value.strip()


def package_url(package):
    name = package["name"]
    if group := package.get("group"):
        name = group + "/" + name
    purl = "pkg:" + package["ecosystem"] + "/" + quote(name, safe="/.-_")
    if package["version"]:
        purl += "@" + quote(package["version"], safe=".-_")
    if classifier := package.get("classifier"):
        purl += "?classifier=" + quote(classifier, safe=".-_")
    return purl


def version_matches(spec, version):
    """Three-valued matching. Numeric ranges only; never approximate a prerelease."""
    if not spec or spec == "*":
        return True
    if not version:
        return None
    if spec == version or spec == "==" + version:
        return True
    if not re.fullmatch(r"\d{1,12}(?:\.\d{1,12}){0,5}", version):
        return None
    if "||" in spec:
        values = [version_matches(item.strip(), version) for item in spec.split("||")]
        return True if True in values else None if None in values else False
    actual = [int(piece) for piece in version.split(".")]
    actual += [0] * (6 - len(actual))
    rest = spec.strip()
    answers = []
    while rest:
        match = re.match(r"(~=|==|!=|>=|<=|~|\^|=|<|>)?\s*(\d{1,12}(?:\.\d{1,12}){0,5})(\.[*xX])?(?=$|[ ,])", rest)
        if not match:
            return None
        op, number, wildcard = match.groups()
        digits = [int(piece) for piece in number.split(".")]
        n = len(digits)
        target = digits + [0] * (6 - n)
        if wildcard or (op is None and n < 3):
            if op not in (None, "==", "!="):
                return None
            matched = actual[:n] == digits
            answers.append(not matched if op == "!=" else matched)
        elif op in ("~", "~=", "^"):
            if op == "^":
                prefix = next((i + 1 for i, x in enumerate(digits) if x), n)
            else:
                prefix = max(1, n - 1) if op == "~=" else min(2, n)
            answers.append(actual >= target and actual[:prefix] == target[:prefix])
        else:
            answers.append({">=": actual >= target, ">": actual > target, "<=": actual <= target,
                            "<": actual < target, "!=": actual != target}.get(op, actual == target))
        rest = rest[match.end():].lstrip(" ,")
    return all(answers)


class Inventory:
    """Build a staging area; emit nodes once after resolution so digests are final."""
    def __init__(self, files, graph):
        self.files = files
        self.graph = graph
        self.nodes = {}
        self.edges = {}
        self.issues = set()
        self.by_path = defaultdict(list)
        self.identities = defaultdict(int)
        self.links = defaultdict(list)
        self.lines = {}

    def warn(self, path, message="Неполные или неподдержанные сведения о зависимостях"):
        self.issues.add((path, message))

    def line(self, path, value):
        if path not in self.lines:
            locations = {}
            for i, line in enumerate(self.files[path].splitlines(), 1):
                for word in re.findall(r"""["']([^"'\n]{1,200})["']|<artifactId>([^<]{1,200})""", line):
                    locations.setdefault(word[0] or word[1], i)
            self.lines[path] = locations
        return self.lines[path].get(value, 1)

    def add(self, key, kind, name, path, line=1, **fields):
        check(len(self.nodes) < 12000 and key not in self.nodes)
        self.nodes[key] = dict(id=key, kind=kind, name=name, path=path, line=line, **fields)
        return self.nodes[key]

    def connect(self, source, target, kind, **extra):
        check(len(self.edges) < 48000)
        key = (source, target, kind)
        if key not in self.edges:
            self.edges[key] = extra
            self.links[source].append((kind, target))

    def manifest(self, path, fmt):
        key = "manifest:" + path
        return self.nodes.get(key) or self.add(key, "manifest", PurePosixPath(path).name, path,
                                               format=fmt, declarations=0, constraints=0)

    def package(self, path, ecosystem, name, *, line=None, requested="", scope="runtime",
                version=None, evidence="declaration", direct=None, qualifier="", **fields):
        """One stable vertex per occurrence, independent of source line and resolved release."""
        name = name_for(name, ecosystem)
        requested = request(requested)
        if version is not None:
            token(version)
        check(direct is None or type(direct) is bool)
        token(scope)
        manifest = self.nodes["manifest:" + path]
        coordinates = [ecosystem, fields.get("group", ""), name, fields.get("classifier", "")]
        suffix = ":".join(v for v in coordinates if v)
        if qualifier:
            suffix += ":" + hashlib.sha256(qualifier.encode()).hexdigest()[:14]
        key = "package:" + path + "::" + suffix
        self.identities[key] += 1
        if self.identities[key] > 1:
            key += ":" + str(self.identities[key])
        entry = dict(ecosystem=ecosystem, requested=requested, scope=scope, evidence=evidence,
                     module=str(PurePosixPath(path).parent), version=version, resolved=version,
                     direct=direct, service=None, owner=None, origin="unknown", packageType="unknown",
                     profile=self.graph.profile, testOnly=scope in ("dev", "test", "tests"))
        entry.update(fields)
        entry.setdefault("profiles", [entry["profile"]])
        constraint = evidence == "constraint"
        node = self.add(key, "constraint" if constraint else "package", name, path,
                        line or self.line(path, name), **entry)
        self.by_path[path].append(node)
        if constraint:
            manifest["constraints"] += 1
        elif evidence == "declaration":
            manifest["declarations"] += 1
        kind = {"declaration": "declares", "constraint": "constrains"}.get(evidence, "pins")
        self.connect(manifest["id"], key, kind)
        return node

    def resolve(self, declaration, locked):
        check(locked["version"] and declaration["name"] == locked["name"])
        if version_matches(declaration["requested"], locked["version"]) is False:
            declaration["conflict"] = True
            self.warn(declaration["path"], "Версия в lock-файле расходится с объявлением")
            return
        declaration.update(version=locked["version"], resolved=locked["version"], resolution=locked["path"])
        self.connect(declaration["id"], locked["id"], "resolves", line=locked["line"])
        if declaration["direct"] is True:
            if not locked["direct"] or not declaration["testOnly"]:
                locked.update(scope=declaration["scope"], testOnly=declaration["testOnly"])
            locked["direct"] = True

    def emit(self):
        for node in self.nodes.values():
            fields = dict(node)
            key, kind, name, path = (fields.pop(k) for k in ("id", "kind", "name", "path"))
            if kind in ("package", "constraint"):
                fields["purl"] = package_url(node)
            self.graph.node(key, kind, name, path, **fields)
        for (source, target, kind), extra in self.edges.items():
            self.graph.edge(source, target, kind, **extra)
        for path, reason in sorted(self.issues):
            self.graph.issue(path, reason)
