"""Restricted Yarn and pnpm lock readers. Parse mapping-shaped data, not arbitrary YAML."""
from collections import deque
from fnmatch import fnmatchcase
import posixpath
import re

from .pkg_data import Invalid, check, mapping, name_for, request, token, version_matches
from .pkg_manifests import GROUPS


def _literal(value):
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        value = value[1:-1]
    return value


def _mappings(text, yarn):
    """Only literal key/value pairs at two-space indents. Never expand anchors or tags."""
    doc, locations = {}, {}
    levels = [doc]
    for line, raw in enumerate(text.splitlines(), 1):
        body = raw.strip()
        if not body or body.startswith("#"):
            continue
        check(len(raw) <= 8192 and "\t" not in raw)
        spaces = len(raw) - len(raw.lstrip(" "))
        depth = spaces // 2
        check(not spaces % 2 and depth < min(len(levels), 9))
        del levels[depth + 1:]
        current = levels[-1]
        if body.endswith(":"):
            key, value = body[:-1], ""
        elif ": " in body:
            key, value = body.split(": ", 1)
        elif yarn and " " in body:
            # Yarn classic uses "version 1.2.3" without a colon.
            key, value = body.split(" ", 1)
        else:
            raise Invalid()
        key = _literal(key)
        check(key and key not in current and key != "<<" and not key.startswith(("!", "&", "*", "- ")))
        if not value or value == "{}":
            current[key] = {}
            levels.append(current[key])
        else:
            check(not value.startswith(("!", "&", "*", "|", "> ")))
            current[key] = _literal(value)
        if depth == 0 or (not yarn and depth == 1):
            locations[id(current), key] = line
    return doc, locations


def _link(inv, package, req, selected, optional=False):
    if not selected or version_matches(req, selected["version"]) is False:
        if not optional:
            inv.warn(package["path"], "В lock-файле не совпала зависимость или её версия")
    else:
        inv.connect(package["id"], selected["id"], "depends")


def mark_transitive(inv, packages):
    """A flat set alone cannot establish that a dependency is transitive."""
    entries = {p["id"]: p for p in packages}
    queue = deque()
    for key, package in entries.items():
        if package["direct"]:
            queue.append((key, package["testOnly"]))
    seen = set()
    while queue:
        key, test = queue.popleft()
        if (key, test) in seen:
            continue
        seen.add((key, test))
        for action, child in inv.links.get(key, ()):
            if action == "depends" and child in entries:
                queue.append((child, test))
    for key, package in entries.items():
        if not package["direct"] and ((key, True) in seen or (key, False) in seen):
            package["direct"] = False
            if (key, False) not in seen:
                package.update(testOnly=True, scope="dev")


def _yarn_request(raw):
    check(isinstance(raw, str))
    return request(raw.removeprefix("npm:"))


def yarn_lock(inv, path):
    inv.manifest(path, "yarn-lock")
    doc, lines = _mappings(inv.files[path], True)
    check("__metadata" not in doc or str(mapping(doc["__metadata"]).get("version")) in ("4", "5", "6", "7", "8"))
    choices, rows = {}, []
    parent = posixpath.dirname(path)
    root = posixpath.join(parent, "package.json")
    patterns = inv.nodes.get("manifest:" + root, {}).get("workspaces", [])
    check(len(patterns) <= 128)
    for key, info in doc.items():
        if key == "__metadata" or "@workspace:" in key:
            continue
        try:
            selectors = []
            for entry in key.split(","):
                item = entry.strip(" '\"")
                index = item.find("@", 1)
                check(index > 0)
                name = name_for(item[:index], "npm")
                selectors.append((name, _yarn_request(item[index + 1:])))
            check(len({k for k, _ in selectors}) == 1)
            item = inv.package(path, "npm", name, evidence="lock", version=token(mapping(info).get("version")),
                               qualifier=key, line=lines[id(doc), key])
            rows.append((item, info))
            for selector in selectors:
                if selector in choices:
                    choices[selector] = None
                    inv.warn(path, "Неоднозначный селектор Yarn")
                else:
                    choices[selector] = item
        except Invalid:
            inv.warn(path, "Неподдержанная запись Yarn")
    for pkg, info in rows:
        for field in ("dependencies", "optionalDependencies", "peerDependencies"):
            for name, req in mapping(info.get(field, {})).items():
                req = _yarn_request(req)
                _link(inv, pkg, req, choices.get((name, req)), field != "dependencies")
    for source in inv.by_path:
        if posixpath.basename(source) != "package.json":
            continue
        if source != root:
            relative = posixpath.relpath(posixpath.dirname(source), parent or ".")
            if relative.startswith("../") or not any(fnmatchcase(relative, pat) for pat in patterns):
                continue
            if posixpath.join(posixpath.dirname(source), "yarn.lock") in inv.files:
                continue
            inv.connect("manifest:" + root, "manifest:" + source, "includes")
        for pkg in inv.by_path[source]:
            target = choices.get((pkg["name"], pkg["requested"]))
            if target:
                inv.resolve(pkg, target)
            elif pkg["scope"] == "runtime":
                inv.warn(path, "В Yarn нет однозначного селектора для объявления")
    mark_transitive(inv, (pkg for pkg, _ in rows))


def _pnpm_version(raw):
    check(isinstance(raw, str) and len(raw) <= 512)
    core, peers, tail = raw.partition("(")
    if peers:
        check(re.fullmatch(r"[\w@./()+-]+", tail) and tail.endswith(")"))
    return token(core)


def _pnpm_selector(raw):
    value = raw.removeprefix("/")
    offset = value.find("@", 1)
    if offset < 0:  # pnpm v5 used /name/version
        offset = value.rfind("/")
    check(offset > 0)
    return name_for(value[:offset], "npm"), value[offset + 1:]


def pnpm_lock(inv, path):
    inv.manifest(path, "pnpm-lock")
    doc, lines = _mappings(inv.files[path], False)
    check(doc.get("lockfileVersion") in ("5.3", "5.4", "6.0", "9.0"))
    records = mapping(doc.get("snapshots", doc.get("packages")))
    installed = {}
    for key, info in records.items():
        try:
            name, raw = _pnpm_selector(key)
            check((name, raw) not in installed)
            scope = "dev" if mapping(info).get("dev") == "true" else "runtime"
            installed[name, raw] = inv.package(path, "npm", name, evidence="lock", scope=scope,
                                               version=_pnpm_version(raw), qualifier=key,
                                               line=lines[id(records), key])
        except Invalid:
            inv.warn(path, "Неподдержанная запись pnpm")
    for key, info in records.items():
        try:
            package = installed.get(_pnpm_selector(key))
            if not package:
                continue
            for field in ("dependencies", "optionalDependencies"):
                for name, raw in mapping(info.get(field, {})).items():
                    target = installed.get((name, raw))
                    _link(inv, package, "", target, field == "optionalDependencies")
        except Invalid:
            inv.warn(path)
    parent = posixpath.dirname(path)
    root = posixpath.join(parent, "package.json")
    for location, groups in mapping(doc.get("importers", {".": doc})).items():
        check(not location.startswith("/") and ".." not in location.split("/"))
        source = posixpath.normpath(posixpath.join(parent, location, "package.json"))
        if source != root and "manifest:" + source in inv.nodes and "manifest:" + root in inv.nodes:
            inv.connect("manifest:" + root, "manifest:" + source, "includes")
        for package in inv.by_path.get(source, ()):
            group = next(k for k, v in GROUPS.items() if v == package["scope"])
            record = mapping(mapping(groups).get(group, {})).get(package["name"])
            if isinstance(record, dict):
                if "specifier" in record and record["specifier"] != package["requested"]:
                    inv.warn(path, "Объявление не совпадает с селектором pnpm")
                    continue
                record = record.get("version")
            entry = installed.get((package["name"], record))
            if entry:
                inv.resolve(package, entry)
            elif package["scope"] == "runtime":
                inv.warn(path, "В pnpm нет однозначного селектора для объявления")
    mark_transitive(inv, installed.values())
