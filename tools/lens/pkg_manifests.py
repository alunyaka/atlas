"""Read local declarations. Never expand variables from the environment or fetch -r URLs."""
from collections import deque
from pathlib import PurePosixPath
import posixpath
import re
import tomllib
from xml.etree import ElementTree

from .pkg_data import Invalid, array, check, mapping, read_json, request, token


MARKERS = {"implementation_name", "implementation_version", "os_name", "platform_machine",
           "platform_release", "platform_system", "platform_version", "python_version",
           "platform_python_implementation", "python_full_version", "sys_platform", "extra",
           "dependency_groups", "extras", "in", "not", "and", "or"}
GROUPS = {"dependencies": "runtime", "devDependencies": "dev",
          "optionalDependencies": "optional", "peerDependencies": "peer"}


def python_requirement(inv, path, raw, scope="runtime", line=None, direct=True, constraint=False):
    check(isinstance(raw, str) and len(raw) <= 2048)
    spec, _, marker = raw.partition(";")
    match = re.fullmatch(r"\s*([\w.-]+)(?:\[([a-zA-Z0-9_., -]+)])?\s*(.*)", spec)
    check(match)
    name, extras, spec = match.groups()
    extras = sorted({token(x.strip()) for x in extras.split(",")}) if extras else []
    spec = spec.strip()
    if spec.startswith("(") and spec.endswith(")"):
        spec = spec[1:-1].strip()
    check(len(spec) <= 192 and all(re.fullmatch(r"[~=!<>]{1,3}\s*[A-Za-z0-9+!*._-]+", s.strip())
                                   for s in spec.rstrip(",").split(",") if s))
    marker = marker.strip()
    if marker:
        check(len(marker) <= 256 and re.fullmatch(r"""[\w.*+!~=<>(), '"-]+""", marker))
        names = re.sub(r"'[^']*'|\"[^\"]*\"", "", marker)
        check(all(part in MARKERS for part in re.findall(r"\w+", names)))
    inv.package(path, "pypi", name, line=line, requested=spec, scope=scope, marker=marker,
                extras=extras, evidence="constraint" if constraint else "declaration",
                direct=None if constraint else direct)


def logical_lines(text):
    chunks = []
    for i, row in enumerate(text.splitlines(), 1):
        if not chunks:
            start = i
        row = row.rstrip()
        if row.endswith("\\"):
            chunks.append(row[:-1])
        else:
            yield start, " ".join([*chunks, row]).strip()
            chunks.clear()
    if chunks:
        raise Invalid()


def include_ref(path, body):
    """Resolve an explicit local pip include, never a directory, URL or hidden path."""
    match = re.fullmatch(r"(-[rc]|--requirement|--constraint)(?:\s+|=)?(.+)", body)
    if not match:
        return None
    flag, relative = match.groups()
    if len(relative) >= 2 and relative[0] == relative[-1] and relative[0] in "'\"":
        relative = relative[1:-1]
    child = posixpath.normpath(posixpath.join(posixpath.dirname(path), relative))
    if (not re.fullmatch(r"[A-Za-z0-9_.-][A-Za-z0-9_./ -]{0,300}", relative)
            or any(part.startswith(".") for part in child.split("/"))
            or not child.endswith((".in", ".txt"))):
        child = None
    return child, flag in ("-c", "--constraint")


def requirements(inv, paths):
    """Walk -r and -c in the supplied set only. Includes and constraints are distinct."""
    queue = deque((path, PurePosixPath(path).name.startswith("constraints")) for path in paths)
    visited, edges = set(), {}
    while queue:
        path, constraint = queue.popleft()
        if (path, constraint) in visited:
            continue
        visited.add((path, constraint))
        inv.manifest(path, "requirements")
        scope = "dev" if re.search(r"(^|[./_-])(dev|test|tests)(?=[./_-]|$)", path) else "runtime"
        for line, raw in logical_lines(inv.files[path]):
            body = re.split(r"\s#", raw, maxsplit=1)[0].strip()
            if not body or body.startswith("#"):
                continue
            include = include_ref(path, body)
            if include:
                child, only_constraint = include
                if child not in inv.files:
                    inv.warn(path, "Файл включения недоступен или вне области анализа")
                    continue
                child_constraint = constraint or only_constraint
                inv.manifest(child, "requirements")
                inv.connect("manifest:" + path, "manifest:" + child,
                            "constrains" if child_constraint else "includes", line=line)
                edges.setdefault(path, set()).add(child)
                queue.append((child, child_constraint))
            elif body.startswith("-"):
                if not body.startswith(("--index-url", "--extra-index-url", "--no-index",
                                        "--find-links", "--trusted-host", "--require-hashes")):
                    inv.warn(path)
            else:
                try:
                    python_requirement(inv, path, re.split(r"\s--hash[ =]", body, 1)[0], scope,
                                       line, direct=None, constraint=constraint)
                except Invalid:
                    inv.warn(path, "Строка зависимостей пропущена, проверьте формат или внешний источник")
    # Iterative cycle check, independent of the maximum Python recursion depth.
    states = {}
    for source in edges:
        stack = [(source, False)]
        while stack:
            current, leaving = stack.pop()
            if leaving:
                states[current] = "done"
            elif states.get(current) == "active":
                inv.warn(current, "Цикл включений в файлах зависимостей")
            elif current not in states:
                states[current] = "active"
                stack.append((current, True))
                stack.extend((p, False) for p in sorted(edges.get(current, ())))


def pyproject(inv, path):
    manifest = inv.manifest(path, "pyproject")
    doc = tomllib.loads(inv.files[path])
    project = mapping(doc.get("project", {}))
    if project.get("name"):
        manifest["project"] = token(project["name"])
    if any(k in array(project.get("dynamic", [])) for k in ("dependencies", "optional-dependencies")):
        inv.warn(path, "Динамические зависимости требуют сведений от CI")
    groups = [("runtime", project.get("dependencies", [])),
              ("build", mapping(doc.get("build-system", {})).get("requires", []))]
    groups.extend(mapping(project.get("optional-dependencies", {})).items())
    groups.extend(mapping(doc.get("dependency-groups", {})).items())
    for scope, rows in groups:
        for raw in array(rows):
            try:
                check(isinstance(raw, str))
                python_requirement(inv, path, raw, token(scope), inv.line(path, raw))
            except Invalid:
                inv.warn(path)
    poetry = mapping(mapping(doc.get("tool", {})).get("poetry", {}))
    groups = [("runtime", poetry), ("dev", {"dependencies": poetry.get("dev-dependencies", {})})]
    groups.extend(mapping(poetry.get("group", {})).items())
    for scope, section in groups:
        for name, spec in mapping(mapping(section).get("dependencies", {})).items():
            if name == "python":
                continue
            try:
                field_scope = scope
                if isinstance(spec, dict):
                    check(not set(spec) - {"version", "optional", "extras"})
                    if spec.get("optional"):
                        field_scope = "optional"
                    spec = spec.get("version", "")
                inv.package(path, "pypi", name, scope=field_scope, requested=spec, direct=True)
            except Invalid:
                inv.warn(path)


def npm(inv, path):
    manifest = inv.manifest(path, "npm")
    data = read_json(inv.files[path])
    workspaces = data.get("workspaces", [])
    if isinstance(workspaces, dict):
        workspaces = workspaces.get("packages", [])
    patterns = []
    for pattern in array(workspaces):
        check(isinstance(pattern, str) and len(pattern) < 190)
        if re.fullmatch(r"[a-zA-Z0-9.*_/-]+", pattern) and ".." not in pattern.split("/"):
            patterns.append(pattern.rstrip("/"))
        else:
            inv.warn(path)
    if patterns:
        manifest["workspaces"] = patterns
    for group, scope in GROUPS.items():
        for name, value in mapping(data.get(group, {})).items():
            try:
                inv.package(path, "npm", name, requested=value, scope=scope, direct=True)
            except Invalid:
                inv.warn(path, "Неподдержанная ссылка на пакет npm")


def pom(inv, path):
    """Direct static POM entries, never inherited versions or parent BOM evaluation."""
    inv.manifest(path, "maven")
    text = inv.files[path]
    check(not re.search(r"<!\s*(?:DOCTYPE|ENTITY)", text, re.IGNORECASE))
    root = ElementTree.fromstring(text)
    for element in root.iter():
        element.tag = element.tag.rsplit("}", 1)[-1]
    check(root.tag == "project")
    if any(root.find(tag) is not None for tag in ("parent", "profiles", "dependencyManagement")):
        inv.warn(path, "Полный граф наследования Maven требует выгрузки CI")
    properties = {item.tag: item.text for item in root.findall("./properties/*")}
    for dep in root.findall("./dependencies/dependency"):
        try:
            name = token(dep.findtext("artifactId"))
            group = token(dep.findtext("groupId"))
            spec = dep.findtext("version", "")
            if re.fullmatch(r"\$\{[\w.-]+}", spec):
                spec = properties.get(spec[2:-1], "")
            if not spec:
                inv.warn(path, "Версия зависимости Maven отсутствует или наследуется")
            scope = token(dep.findtext("scope", "compile"))
            binary = re.search(r"_(2\.\d+|3)$", name)
            classifier = dep.findtext("classifier", "")
            inv.package(path, "maven", name, group=group, classifier=token(classifier) if classifier else "",
                        scalaBinary=binary[1] if binary else None, requested=request(spec), scope=scope,
                        optional=dep.findtext("optional") == "true", direct=True)
        except Invalid:
            inv.warn(path)
