"""Offline, source-addressable package inventory and bounded reverse lookup."""
from collections import defaultdict, deque
import posixpath
import re
from xml.etree.ElementTree import ParseError

from .core import MAX_EDGES, MAX_NODES
from .pkg_data import Inventory, check, version_matches
from .pkg_docker import docker, link_usage
from .pkg_exports import dependencies, sbom
from .pkg_locks import npm_lock, python_lock
from .pkg_manifests import include_ref, logical_lines, npm, pom, pyproject, requirements
from .pkg_workspace import yarn_lock, pnpm_lock


def _requirements(path):
    return bool(re.fullmatch(r"(requirements|constraints)[\w.-]*\.(txt|in)", posixpath.basename(path)))


def _reader(path):
    name = posixpath.basename(path)
    if _requirements(path):
        return "requirements"
    if name == "Dockerfile" or name.startswith("Dockerfile.") or name.endswith(".Dockerfile"):
        return "docker"
    if name in {"package.json", "pom.xml", "pyproject.toml", "atlas-dependencies.json",
                "uv.lock", "poetry.lock", "package-lock.json", "npm-shrinkwrap.json",
                "pnpm-lock.yaml", "yarn.lock"}:
        return name
    if name.endswith((".cdx.json", ".spdx.json", ".sbom.json")) or name in {
            "bom.json", "sbom.json", "cyclonedx.json", "spdx.json"}:
        return "sbom"
    return None


def accepts(path):
    return _reader(path) is not None


def includes(path, text):
    """Targets for the scanner's next pass, subject to its regular root and size limits."""
    result = set()
    if path.endswith((".in", ".txt")):
        try:
            for _, raw in logical_lines(text):
                ref = include_ref(path, re.split(r"\s#", raw, maxsplit=1)[0].strip())
                if ref and ref[0]:
                    result.add(ref[0])
        except ValueError:
            pass  # Incomplete continuation is reported when reading the manifest itself.
    return sorted(result)


def collect(files, graph):
    """Use already authorized input only. Partial results survive malformed manifests."""
    inv = Inventory(files, graph)
    paths = defaultdict(list)
    for path in sorted(files):
        if fmt := _reader(path):
            paths[fmt].append(path)
    locks = defaultdict(set)
    for fmt, manager in (("yarn.lock", "yarn"), ("pnpm-lock.yaml", "pnpm"),
                         ("package-lock.json", "npm"), ("npm-shrinkwrap.json", "npm")):
        for path in paths[fmt]:
            locks[posixpath.dirname(path)].add(manager)
    try:
        requirements(inv, paths["requirements"])
    except (ValueError, RecursionError):
        for path in paths["requirements"]:
            inv.warn(path)
    for fmt, reader in (
            ("package.json", npm), ("pyproject.toml", pyproject), ("pom.xml", pom),
            ("package-lock.json", npm_lock), ("npm-shrinkwrap.json", npm_lock),
            ("yarn.lock", yarn_lock), ("pnpm-lock.yaml", pnpm_lock),
            ("uv.lock", python_lock), ("poetry.lock", python_lock),
            ("atlas-dependencies.json", dependencies), ("sbom", sbom), ("docker", docker)):
        for path in paths[fmt]:
            if reader in (npm_lock, yarn_lock, pnpm_lock) and len(locks[posixpath.dirname(path)]) > 1:
                inv.warn(path, "Несколько менеджеров пакетов в одном каталоге, профиль не определён")
                continue
            try:
                reader(inv, path)
            except (ValueError, RecursionError, ParseError, OverflowError, TypeError, KeyError):
                inv.warn(path, "Формат или содержимое файла зависимостей не поддерживается полностью")
    try:
        link_usage(inv)
    except ValueError:
        inv.warn(".", "Превышено число связей зависимостей. Ограничьте область анализа")
    inv.emit()


def package_paths(identifier, nodes, incoming, depth, limit, profile=None):
    """Bound breadth, depth and work even when the exported graph contains cycles."""
    paths = []
    queue = deque([(identifier,)])
    truncated = False
    budget = max(100, limit * depth * 4)
    while queue and len(paths) < limit and budget:
        chain = queue.popleft()
        current = chain[0]
        is_stage = profile and nodes[current]["kind"] == "image"
        if is_stage and nodes[current]["name"] == profile:
            paths.append(list(chain))
            continue
        parents = {}
        for edge in incoming.get(current, ()):
            parent = edge["source"]
            budget -= 1
            if not budget:
                truncated = True
                break
            if parent in chain:
                truncated = True
                continue
            if edge["kind"] == "copies" and "manifest:" + edge["manifest"] not in chain:
                continue
            if profile and nodes[parent]["kind"] == "image" and (
                    profile not in nodes[parent].get("profiles", [nodes[parent]["name"]])):
                continue
            parents[parent] = None
        if len(chain) > depth or not parents:
            if not is_stage or parents:
                paths.append(list(chain))
            truncated |= bool(parents)
        else:
            queue.extend((key,) + chain for key in parents)
    return paths, bool(queue or truncated)


def search(snapshot, query="", *, profile=None, ecosystem=None, version=None, owner=None,
           service=None, scope=None, offset=0, limit=25, depth=10, max_paths=8):
    """Search a precomputed inventory without loading code or reaching a package index."""
    if not (0 < limit <= 100 and offset >= 0 and 1 <= depth <= 32 and 1 <= max_paths <= 32):
        raise ValueError("Допустимы --limit 1–100, --offset от 0, --depth и --max-paths 1–32")
    if len(query) > 300 or (version and len(version) > 192):
        raise ValueError("Слишком длинный запрос")
    try:
        check(snapshot["schema"] == "atlas-scan/1")
        check(len(snapshot["nodes"]) <= MAX_NODES and len(snapshot["edges"]) <= MAX_EDGES)
        nodes = {node["id"]: node for node in snapshot["nodes"]}
        check(len(nodes) == len(snapshot["nodes"]))
        incoming = defaultdict(list)
        for edge in snapshot["edges"]:
            if edge["kind"] in {"declares", "installs", "includes", "inherits", "copies", "depends",
                                "imports", "launches", "pins", "resolves"} and edge["source"] in nodes:
                incoming[edge["target"]].append(edge)
        hits = []
        for node in nodes.values():
            if node["kind"] != "package":
                continue
            if query.casefold() not in (node["name"] + " " + node.get("purl", "")).casefold():
                continue
            if profile and profile not in node.get("profiles", []):
                continue
            if any(want and want != node.get(field) for field, want in (
                    ("ecosystem", ecosystem), ("service", service), ("owner", owner), ("scope", scope))):
                continue
            if version and version_matches(version, node["version"]) is not True:
                continue
            hits.append(node)
        ordered = sorted(hits, key=lambda p: (p["ecosystem"], p["name"], p["path"], p["id"]))
        items = []
        for package in ordered[offset:offset + limit]:
            paths, cut = package_paths(package["id"], nodes, incoming, depth, max_paths, profile)
            items.append(dict(package, paths=paths, pathsTruncated=cut))
        more = offset + len(items) < len(hits)
        return dict(repo=snapshot["repo"], revision=snapshot["revision"], profile=profile,
                    partial=snapshot["partial"], total=len(hits), offset=offset, truncated=more,
                    next_offset=offset + len(items) if more else None, items=items)
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise ValueError("Проверьте формат снимка atlas-scan/1") from exc


def package_query(args):
    from .core import load, scan
    if args.snapshot and (args.ref != "HEAD" or args.root or args.worktree or args.staged):
        raise ValueError("Для выбора файлов укажите репозиторий вместо готового снимка")
    snapshot = load(args.snapshot) if args.snapshot else scan(
        args.repo, args.ref, roots=args.root, worktree=args.worktree, staged=args.staged)
    return search(snapshot, args.query, profile=args.profile, ecosystem=args.ecosystem,
                  version=args.version, owner=args.owner, service=args.service, scope=args.scope,
                  offset=args.offset, limit=args.limit, depth=args.depth, max_paths=args.max_paths)


def register(subparsers):
    parser = subparsers.add_parser("packages", help="Объявления, версии и пути до пакетов")
    parser.add_argument("query", nargs="?", default="", help="часть имени или purl")
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--snapshot", help="готовый JSON atlas-scan/1")
    source.add_argument("--repo", default=".", help="локальный Git-репозиторий")
    parser.add_argument("--ref", default="HEAD")
    parser.add_argument("--root", action="append", default=[], help="Область от корня проекта")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--worktree", action="store_true", help="Каталог проекта на диске")
    mode.add_argument("--staged", action="store_true", help="Подготовленное дерево индекса")
    for option in ("profile", "ecosystem", "owner", "service", "scope"):
        parser.add_argument("--" + option)
    parser.add_argument("--version", help="точная версия или числовой диапазон")
    parser.add_argument("--limit", type=int, default=25)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--depth", type=int, default=10)
    parser.add_argument("--max-paths", type=int, default=8)
    parser.set_defaults(run=package_query)
