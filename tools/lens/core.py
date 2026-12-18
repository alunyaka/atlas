"""Read-only inventory of a Git tree or an explicitly selected working copy."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import tempfile

from ..reconcile import _git
from ..service import Problem

SCHEMA = "atlas-scan/1"
ANALYZER = "1.0.1"
MAX_FILE = 2 * 1024**2
MAX_INPUT = 48 * 1024**2
MAX_OUTPUT = 128 * 1024**2
MAX_FILES = 8000
SKIP_DIRS = {"node_modules", "__pycache__", "venv", "target", "dist", "build", "vendor"}


def load(path):
    with open(path, "rb") as stream:
        raw = stream.read(MAX_OUTPUT + 1)
    if len(raw) > MAX_OUTPUT:
        raise ValueError("Документ превышает 128 МиБ")
    result = json.loads(raw)
    if not isinstance(result, dict):
        raise ValueError("Ожидается объект JSON")
    return result


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


def save(path, doc):
    raw = encode(doc) + b"\n"
    if len(raw) > MAX_OUTPUT:
        raise ValueError("Слишком большой документ. Сузьте область анализа.")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        tmp = Path(out.name)
        out.write(raw)
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


class Graph:
    def __init__(self, profile="default"):
        self.profile = profile
        self.nodes = {}
        self.edges = []
        self.issues = []
        self._seen = set()
        self._notes = set()
        self.cache_dir = None

    def node(self, id, kind, name, path, line=1, end=None, **extra):
        if len(self.nodes) >= 60000:
            raise ValueError("Слишком много объектов. Ограничьте --root.")
        item = dict(id=id, kind=kind, name=name, path=path, line=line, end=end or line, **extra)
        if "digest" not in item:
            item["digest"] = digest([kind, name, extra])
        self.nodes[id] = item
        if kind != "file" and "file:" + path in self.nodes:
            self.edge("file:" + path, id, "contains")
        return item

    def edge(self, source, target, kind, **extra):
        if len(self.edges) >= 160000:
            raise ValueError("Слишком много связей. Ограничьте --root.")
        key = (source, target, kind, encode(extra))
        if key not in self._seen:
            self._seen.add(key)
            self.edges.append(dict(source=source, target=target, kind=kind, **extra))

    def issue(self, path, reason, code="partial"):
        if (path, reason, code) in self._notes:
            return
        if len(self.issues) < 8000:
            self._notes.add((path, reason, code))
            self.issues.append(dict(path=path, reason=reason, code=code))

    def result(self):
        edges = [e for e in self.edges if e["source"] in self.nodes and e["target"] in self.nodes]
        if len(edges) < len(self.edges):
            self.issue(".", "Часть связей выходит за пределы снимка")
        return dict(nodes=[self.nodes[k] for k in sorted(self.nodes)],
                    edges=sorted(edges, key=encode), issues=sorted(self.issues, key=encode),
                    partial=any(i["code"] not in {"info", "excluded"} for i in self.issues))


def git(repo, *args, data=b"", limit=MAX_INPUT + 1024**2, index=None):
    try:
        return _git(repo, *args, data=data, limit=limit, index=index)
    except Problem as exc:
        raise ValueError("Git не прочитал локальные данные. Проверьте репозиторий и ревизию.") from exc


def _safe(path):
    return (path and path.isprintable() and "\\" not in path and ":" not in path
            and all(part not in ("", ".", "..") for part in path.split("/")) and not path.startswith("/"))


def git_files(repo, sha, *, skipped=None):
    if not re.fullmatch(r"[a-f0-9]{40,64}", sha):
        raise ValueError("Нужен полный идентификатор Git")
    result = {}
    for entry in git(repo, "ls-tree", "-rzl", "--full-tree", sha).split(b"\0"):
        if not entry:
            continue
        meta, raw = entry.split(b"\t", 1)
        mode, kind, blob, size = meta.split()
        name = raw.decode("utf-8", "replace")
        if not _safe(name) or name.encode() != raw or mode not in (b"100644", b"100755") or kind != b"blob":
            if skipped is not None:
                skipped.append(name if _safe(name) else "?")
            continue
        result[name] = (int(size), blob.decode())
    return result


def _blobs(repo, queue):
    if not queue:
        return
    data = b"".join(blob.encode() + b"\n" for _, _, blob in queue)
    raw = git(repo, "cat-file", "--batch", data=data)
    start = 0
    for name, size, blob in queue:
        header = f"{blob} blob {size}\n".encode()
        if not raw.startswith(header, start):
            raise ValueError("Git не вернул ожидаемый объект")
        start += len(header)
        yield name, raw[start:start + size]
        start += size + 1


def local_file(repo, name):
    if not _safe(name):
        raise ValueError("Некорректный путь")
    base = Path(repo).resolve()
    target = base / name
    if target.resolve() != target or not target.is_file() or target.stat().st_size > MAX_FILE:
        raise ValueError("Пропущена ссылка или большой файл")
    return target.read_bytes()


def _local(repo, graph):
    files = {}
    for folder, dirs, names in os.walk(repo, followlinks=False, onerror=lambda e: graph.issue(".", "Нет доступа к каталогу")):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in SKIP_DIRS)
        for filename in sorted(names):
            name = (Path(folder) / filename).relative_to(repo).as_posix()
            try:
                f = repo / name
                if _safe(name) and f.is_file() and not f.is_symlink():
                    files[name] = (f.stat().st_size, "")
                else:
                    graph.issue(name if _safe(name) else "?", "Пропущена ссылка или особый путь")
            except OSError:
                graph.issue(name, "Нет доступа")
    return files


def _fingerprint(repo, name):
    # Keep absolute local paths out of portable documents.
    return digest([str(repo), name])


def _sources(repo, ref, staged, worktree, roots, graph, accepts):
    mode = "index" if staged else "worktree" if worktree else "commit"
    skipped = []
    if staged and worktree or (staged or worktree) and ref != "HEAD":
        raise ValueError("Укажите один источник снимка")
    if not repo.is_dir():
        raise ValueError("Нужен каталог проекта")
    if worktree:
        candidates = _local(repo, graph)
        revision = ""
    else:
        if git(repo, "rev-parse", "--show-prefix").strip():
            raise ValueError("Запускайте из корня репозитория или укажите --repo")
        if staged:
            revision = git(repo, "write-tree", index=os.environ.get("GIT_INDEX_FILE")).decode().strip()
        else:
            revision = git(repo, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()
        candidates = git_files(repo, revision, skipped=skipped)
    def inside(p):
        return any(r == "." or p == r or p.startswith(r + "/") for r in roots)
    for name in skipped:
        if inside(name):
            graph.issue(name, "Ссылка, подмодуль или особый путь")
    size = 0
    queue = []
    ignored = 0
    includes = {}
    for p, (n, oid) in sorted(candidates.items()):
        parts = p.split("/")
        if not inside(p) or any(t.startswith(".") or t in SKIP_DIRS for t in parts):
            continue
        if not accepts(p):
            if p.endswith((".txt", ".in")) and n <= MAX_FILE:
                includes[p] = (p, n, oid)
            ignored += 1
            if p.endswith((".rb", ".rs", ".php", ".go", ".kt", ".swift", ".cs", ".cpp", ".c")):
                graph.issue(p, "Нет анализатора для этого языка", "unsupported")
            continue
        if n > MAX_FILE:
            graph.issue(p, "Файл больше 2 МиБ", "large")
            continue
        if size + n > MAX_INPUT or len(queue) >= MAX_FILES:
            graph.issue(p, "Достигнут предел размера снимка. Сузьте --root.", "limit")
            break
        size += n
        queue.append((p, n, oid))
    for root in roots:
        if not any(root == "." or p == root or p.startswith(root + "/") for p in candidates):
            graph.issue(root, "Указанный корень отсутствует")
    if not queue:
        graph.issue(".", "Поддерживаемые файлы в области анализа не найдены", "unsupported")
    return revision, mode, queue, ignored, includes


def _read(repo, queue, graph, worktree):
    def local():
        for path, _, _ in queue:
            try:
                yield path, local_file(repo, path)
            except (OSError, ValueError):
                graph.issue(path, "Файл недоступен", "error")
    sources = local() if worktree else _blobs(repo, queue)
    files = {}
    for p, raw in sources:
        try:
            if b"\0" in raw:
                raise ValueError
            files[p] = raw.decode("utf-8-sig")
        except ValueError:
            graph.issue(p, "Нужен текст UTF-8", "error")
            continue
        graph.node("file:" + p, "file", PurePosixPath(p).name, p, end=max(1, len(files[p].splitlines())),
                   digest=hashlib.sha256(raw).hexdigest())
    return files


def scan(repo=".", ref="HEAD", *, profile="default", roots=(), worktree=False, staged=False, cache=True):
    from . import python_index, javascript, packages, schemas
    repo = Path(repo).resolve()
    roots = sorted(set(str(r).rstrip("/") for r in roots or ["."]))
    if any(r != "." and not _safe(r) for r in roots):
        raise ValueError("Укажите корни относительно репозитория")
    graph = Graph(profile)
    def accepts(path):
        return path.endswith((".py", ".js", ".mjs")) or packages.accepts(path) or schemas.accepts(path)
    revision, mode, queue, ignored, includes = _sources(repo, ref, staged, worktree, roots, graph, accepts)
    info = dict(schema=SCHEMA, repo=repo.name, revision=revision, profile=profile, analyzer=ANALYZER,
                roots=roots, mode=mode, excluded=sorted(SKIP_DIRS) + [".*"], otherFiles=ignored)
    key = _fingerprint(repo, info)
    dest = Path(os.environ.get("XDG_CACHE_HOME", Path.home()/".cache")) / "atlas" / "snapshots" / (key + ".json")
    if cache and not worktree and not dest.resolve().is_relative_to(repo) and dest.is_file():
        try:
            hit = load(dest)
            if hit["key"] == key and digest(hit["snapshot"]) == hit["digest"]:
                return hit["snapshot"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
    if cache and not dest.resolve().is_relative_to(repo):
        graph.cache_dir = dest.parents[1] / "python" / ANALYZER
    files = _read(repo, queue, graph, worktree)
    size = sum(row[1] for row in queue)
    batch = files.copy()
    for _ in range(32):
        requested = {child for path, text in batch.items() for child in packages.includes(path, text)}
        rows = [includes.pop(p) for p in sorted(requested) if p in includes]
        if not rows:
            break
        size += sum(row[1] for row in rows)
        if size > MAX_INPUT or len(rows) + len(files) > MAX_FILES:
            graph.issue(".", "Превышен размер файлов включений", "limit")
            break
        batch = _read(repo, rows, graph, worktree)
        info["otherFiles"] -= len(batch)
        files.update(batch)
    else:
        graph.issue(".", "Достигнут предел вложенности файлов требований", "limit")
    if worktree:
        info["revision"] = digest([(p, n["digest"]) for p,n in graph.nodes.items()])
    for collector in (python_index, javascript, packages, schemas):
        collector.collect(files, graph)
    result = {**info, **graph.result()}
    if cache and not worktree and not dest.resolve().is_relative_to(repo):
        try:
            save(dest, dict(key=key, snapshot=result, digest=digest(result)))
        except (ValueError, OSError):
            pass  # Cache availability never determines scan correctness.
    return result
