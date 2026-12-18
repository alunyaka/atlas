"""Read literal Docker targets and a small explicit import catalogue, without running code."""
import ast
from collections import defaultdict, deque
import json
import posixpath
import re
import shlex
import warnings

from .pkg_data import Invalid, check, token
from .pkg_manifests import logical_lines


# Explicit distribution/namespace pairs. Unrecognised imports are not package evidence.
IMPORTS = {"python3-saml": "onelogin", "xmlsec": "xmlsec", "isodate": "isodate",
           "lxml": "lxml", "packaging": "packaging", "gunicorn": "gunicorn",
           "pytest": "pytest", "pyyaml": "yaml", "pillow": "PIL", "requests": "requests",
           "fastapi": "fastapi", "django": "django", "flask": "flask", "sqlalchemy": "sqlalchemy"}
COMMANDS = {"gunicorn": "gunicorn", "pytest": "pytest", "uvicorn": "uvicorn"}


def _copy(inv, stage, names, words, path, workdir, files, targets, line):
    source_stage = None
    while words and words[0].startswith("--"):
        flag = words.pop(0)
        if flag.startswith("--from="):
            source_stage = flag[7:]
    check(len(words) >= 2)
    destination = posixpath.normpath(posixpath.join(workdir, words[-1]))
    if source_stage is not None:
        parent = names.get(source_stage)
        if parent:
            for source in words[:-1]:
                source = posixpath.normpath(source)
                # Copying one arbitrary binary from a builder does not copy its dependencies.
                for location, manifest in targets[parent].items():
                    if location == source or location.startswith(source.rstrip("/") + "/"):
                        inv.connect(stage, parent, "copies", line=line, manifest=manifest)
                        targets[stage][destination] = manifest
                    elif source.startswith(location.rstrip("/") + "/"):
                        inv.warn(path, "Скопирована часть каталога пакетов")
        return
    for original in words[:-1]:
        source = posixpath.normpath(original.lstrip("/"))
        if "*" in source or "$" in source:
            inv.warn(path, "Динамический COPY требует данных сборки")
            continue
        final = posixpath.join(destination, posixpath.basename(source)) if (
            words[-1] in (".", "./") or words[-1].endswith("/") or len(words) > 2) else destination
        files[final] = source
        if source == "." or original.endswith("/"):
            files[destination] = source


def _install(inv, stage, path, command, workdir, files, targets, line):
    for match in re.finditer(r"\bpip3?\s+install\s+([^;&|]+)", command):
        args = shlex.split(match[1])
        if len(args) > 2048:
            raise Invalid()
        package_dir = None
        requirements = []
        for i, arg in enumerate(args):
            if arg in ("-r", "--requirement", "-t", "--target") and i + 1 < len(args):
                if arg in ("-r", "--requirement"):
                    requirements.append(args[i + 1])
                else:
                    package_dir = args[i + 1]
            elif arg.startswith("--target="):
                package_dir = arg.split("=", 1)[1]
            elif arg.startswith("--requirement="):
                requirements.append(arg.split("=", 1)[1])
            elif arg.startswith("-r") and len(arg) > 2:
                requirements.append(arg[2:])
        if not requirements:
            inv.warn(path, "Установка pip без поддержанного файла зависимостей")
        for file in requirements:
            location = posixpath.normpath(posixpath.join(workdir, file))
            manifest = files.get(location)
            if not manifest:
                for dest, src in files.items():
                    if location.startswith(dest.rstrip("/") + "/"):
                        candidate = posixpath.normpath(posixpath.join(src, posixpath.relpath(location, dest)))
                        if "manifest:" + candidate in inv.nodes:
                            manifest = candidate
                            break
            if manifest and "manifest:" + manifest in inv.nodes:
                inv.connect(stage, "manifest:" + manifest, "installs", line=line)
                if package_dir:
                    targets[stage][posixpath.normpath(posixpath.join(workdir, package_dir))] = manifest
            else:
                inv.warn(path, "Нет однозначного пути COPY для установки pip")


def docker(inv, path):
    stages, copies, targets, workdirs = {}, {}, defaultdict(dict), {}
    stage = None
    count = 0
    for line, raw in logical_lines(inv.files[path]):
        if not raw or raw.startswith("#"):
            continue
        operation, _, value = raw.partition(" ")
        operation, value = operation.upper(), value.strip()
        if operation == "FROM":
            words = [w for w in value.split() if not w.startswith("--")]
            check(words and count < 256)
            name = token(words[2]) if len(words) > 2 and words[1].lower() == "as" else str(count)
            parent = stages.get(words[0])
            stage = "image:" + path + "::" + name
            inv.add(stage, "image", name, path, line, profile=name, stage=name, default=False)
            stages[str(count)] = stages[name] = stage
            count += 1
            if parent:
                inv.connect(stage, parent, "inherits", line=line)
                targets[stage].update(targets[parent])
            workdirs[stage] = workdirs.get(parent, "/")
            copies[stage] = copies.get(parent, {}).copy()
        elif stage:
            if operation == "WORKDIR":
                workdirs[stage] = posixpath.normpath(posixpath.join(workdirs[stage], value))
            elif operation == "COPY":
                _copy(inv, stage, stages, shlex.split(value), path, workdirs[stage], copies[stage], targets, line)
            elif operation == "RUN":
                _install(inv, stage, path, value, workdirs[stage], copies[stage], targets, line)
            elif operation in ("CMD", "ENTRYPOINT"):
                args = json.loads(value) if value.startswith("[") else shlex.split(value)
                if isinstance(args, list) and args and isinstance(args[0], str):
                    command = posixpath.basename(args[0])
                    if command in COMMANDS:
                        inv.nodes[stage]["command"] = command
                        inv.nodes[stage]["commandLine"] = line
    check(stage)
    inv.nodes[stage]["default"] = True


def _profile_targets(inv):
    """Propagate each Docker stage only along proven installation paths."""
    profiles = defaultdict(set)
    remaining = 250000
    for image in inv.nodes.values():
        if image["kind"] != "image":
            continue
        queue = deque([(image["id"], None)])
        seen = set()
        while queue:
            current, only = queue.popleft()
            if (current, only) in seen:
                continue
            seen.add((current, only))
            remaining -= 1
            if remaining < 0:
                inv.warn(image["path"], "Слишком много путей сборки")
                break
            profiles[current].add(image["name"])
            for action, target in inv.links.get(current, ()):
                if action == "copies":
                    source = inv.edges[current, target, action]["manifest"]
                    if not only or only == source:
                        queue.append((target, source))
                elif action == "inherits":
                    queue.append((target, only))
                elif action == "installs":
                    if not only or target == "manifest:" + only:
                        queue.append((target, None))
                elif action in ("declares", "includes", "resolves", "depends"):
                    queue.append((target, None))
    for key, names in profiles.items():
        inv.nodes[key]["profiles"] = sorted(names)


def link_usage(inv):
    _profile_targets(inv)
    imports = defaultdict(list)
    commands = defaultdict(list)
    for pkg in inv.nodes.values():
        if pkg["kind"] != "package" or pkg["ecosystem"] != "pypi" or pkg["evidence"] != "declaration":
            continue
        if pkg["name"] in IMPORTS:
            imports[IMPORTS[pkg["name"]]].append(pkg)
        commands[pkg["name"]].append(pkg)
    for image in inv.nodes.values():
        if command := image.get("command"):
            line = image.pop("commandLine")
            matches = [p for p in commands[COMMANDS[command]] if image["name"] in p["profiles"]]
            if len(matches) == 1:
                inv.connect(image["id"], matches[0]["id"], "launches", line=line)
    if not imports:
        return
    for path, text in inv.files.items():
        if not path.endswith(".py") or not any(name in text for name in imports):
            continue
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                tree = ast.parse(text)
        except (ValueError, SyntaxError, RecursionError):
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules = [item.name for item in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                modules = [node.module]
            else:
                continue
            for name in modules:
                top = name.split(".")[0]
                if any(posixpath.join(parent, top + suffix) in inv.files
                       for parent in ("", posixpath.dirname(path)) for suffix in (".py", "/__init__.py")):
                    continue
                candidates = [p for p in imports.get(top, ())
                              if p["module"] == "." or path.startswith(p["module"] + "/")]
                if not candidates:
                    continue
                nearest = max(len(p["module"]) for p in candidates)
                eligible = [p for p in candidates if len(p["module"]) == nearest]
                if len(eligible) == 1:
                    inv.connect("file:" + path, eligible[0]["id"], "imports",
                                line=node.lineno, namespace=top, evidence="namespace")
