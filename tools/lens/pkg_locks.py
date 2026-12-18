"""Resolve declarations from explicit local locks, never by guessing installed versions."""
from collections import defaultdict
from fnmatch import fnmatchcase
import posixpath
import tomllib

from .pkg_data import (Invalid, array, check, mapping, name_for, read_json, token,
                       version_matches)
from .pkg_manifests import GROUPS
from .pkg_workspace import mark_transitive


def _npm_entries(lock):
    if "packages" in lock:
        return mapping(lock["packages"])
    # npm v1 encodes nested installs recursively; requires names the dependency edges.
    entries = {}
    stack = [("", mapping(lock.get("dependencies")))]
    while stack:
        base, dependencies = stack.pop()
        for name, record in dependencies.items():
            location = posixpath.join(base, "node_modules", name_for(name, "npm"))
            check(len(location) <= 900 and len(entries) < 12000)
            record = mapping(record)
            entries[location] = dict(record, dependencies=record.get("requires", {}))
            stack.append((location, mapping(record.get("dependencies", {}))))
    return entries


def _installed(entries, location, name):
    """Lookup like node_modules, preferring the nearest nested install."""
    name_for(name, "npm")
    while True:
        if posixpath.basename(location) != "node_modules":
            node = entries.get(posixpath.join(location, "node_modules", name))
            if node:
                return node
        if not location:
            return None
        location = posixpath.dirname(location)


def npm_lock(inv, path):
    inv.manifest(path, "npm-lock")
    parent = posixpath.dirname(path)
    if path.endswith("package-lock.json") and posixpath.join(parent, "npm-shrinkwrap.json") in inv.files:
        inv.warn(path, "Приоритет у npm-shrinkwrap.json")
        return
    lock = read_json(inv.files[path])
    check(lock.get("lockfileVersion", 1) in (1, 2, 3))
    raw = _npm_entries(lock)
    installed = {}
    for key, entry in raw.items():
        check(not key.startswith("/") and ".." not in key.split("/") and len(key) <= 900)
        if not key or "node_modules/" not in key:
            continue
        record = mapping(entry)
        if record.get("link"):
            continue
        try:
            name = name_for(key.rsplit("node_modules/", 1)[1], "npm")
            check(record.get("name", name) == name)
            scope = "dev" if record.get("dev") else "optional" if record.get("optional") else "runtime"
            installed[key] = inv.package(path, "npm", name, version=token(record.get("version")),
                                         qualifier=key, scope=scope, evidence="lock",
                                         line=inv.line(path, key))
        except Invalid:
            inv.warn(path)
    for key, package in installed.items():
        for group in ("dependencies", "optionalDependencies", "peerDependencies"):
            for name in mapping(raw[key].get(group, {})):
                child = _installed(installed, key, name)
                if child:
                    inv.connect(package["id"], child["id"], "depends", scope=GROUPS[group])
                elif group == "dependencies":
                    inv.warn(path, "В графе npm отсутствует зависимость")
    root = posixpath.join(parent, "package.json")
    manifest = inv.nodes.get("manifest:" + root, {})
    workspaces = manifest.get("workspaces", [])
    # A workspace must be explicitly listed and belong to this lock.
    locations = [""] + [key for key in raw if key and "node_modules/" not in key
                          and any(fnmatchcase(key, pattern) for pattern in workspaces)]
    for location in locations:
        source = posixpath.join(parent, location, "package.json")
        if location and posixpath.join(parent, location, "package-lock.json") in inv.files:
            continue
        if location and "manifest:" + source in inv.nodes:
            inv.connect("manifest:" + root, "manifest:" + source, "includes")
        for pkg in inv.by_path.get(source, ()):
            entry = _installed(installed, location, pkg["name"])
            if entry:
                inv.resolve(pkg, entry)
            elif pkg["scope"] == "runtime" and not pkg["requested"].startswith("workspace:"):
                inv.warn(path, "В lock-файле npm отсутствует объявленный пакет")
    mark_transitive(inv, installed.values())


def python_lock(inv, path):
    """Poetry/uv TOML. Preserve ambiguity where markers select different versions."""
    inv.manifest(path, posixpath.basename(path))
    packages = array(tomllib.loads(inv.files[path]).get("package"))
    rows = []
    by_name = defaultdict(list)
    for entry in packages:
        info = mapping(entry)
        source = mapping(info.get("source", {}))
        if any(key in source for key in ("editable", "virtual")):
            continue
        try:
            name = name_for(info.get("name"), "pypi")
            version = token(info.get("version"))
            scope = "dev" if info.get("groups") == ["dev"] else token(info.get("category", "runtime"))
            package = inv.package(path, "pypi", name, version=version, scope=scope, evidence="lock")
        except Invalid:
            inv.warn(path)
            continue
        by_name[name].append(package)
        rows.append((package, info.get("dependencies", [])))
    for package, children in rows:
        if isinstance(children, dict):
            children = [{"name": key, "range": value if isinstance(value, str) else ""}
                        for key, value in children.items()]
        for item in array(children):
            name = name_for(mapping(item).get("name"), "pypi")
            choices = by_name.get(name, [])
            if "version" in item:
                choices = [p for p in choices if p["version"] == item["version"]]
            elif item.get("range"):
                choices = [p for p in choices if version_matches(item["range"], p["version"]) is not False]
            if len(choices) == 1:
                inv.connect(package["id"], choices[0]["id"], "depends")
            else:
                inv.warn(path, "Неоднозначная или отсутствующая зависимость в графе Python")
    project = posixpath.join(posixpath.dirname(path), "pyproject.toml")
    if all(posixpath.join(posixpath.dirname(path), lock) in inv.files for lock in ("uv.lock", "poetry.lock")):
        inv.warn(path, "Два lock-файла Python, выбор профиля неоднозначен")
        return
    for package in inv.by_path.get(project, ()):
        choices = by_name.get(package["name"], [])
        if len(choices) == 1:
            inv.resolve(package, choices[0])
        elif package["scope"] == "runtime":
            inv.warn(path, "Объявление Python без однозначной версии из lock-файла")
    mark_transitive(inv, (node for node, _ in rows))
