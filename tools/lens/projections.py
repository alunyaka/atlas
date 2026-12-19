"""Build per-layer catalog documents from a pinned, project-authorized file list."""

from dataclasses import dataclass
from pathlib import Path

from ..admin import permissions
from ..service import require
from .organization import _live
from .project import LAYERS, _areas, scan_scope


@dataclass(frozen=True)
class _Source:
    repository: str
    cache: Path
    commit: str
    scope: frozenset[tuple[str, str]]


@dataclass(frozen=True)
class _Capture:
    project: str
    title: str
    branch: str
    revision: str
    sources: tuple[_Source, ...]
    workspace: Path | None = None


def capture(service, branches, branch, revision):
    """Called under Project.lock after select. Keep no mutable model or credentials."""
    require(branch == service.config["base"] and revision == branches.get(branch),
            "Для каталога нужна текущая версия основной ветки.", 409)
    # Each approved ref belongs to exactly one layer. Resolve it once, retaining
    # both (layer, path) pairs if two layers explicitly declare the same file.
    areas = _areas(service, permissions("viewer"), branches, branch, revision, remember=False)
    sources = []
    for area in sorted(areas.values(), key=lambda item: item.layer):
        repo = service.repo.repos[area.repository] if service.spec else service.repo
        sources.append(_Source(area.repository, repo.cache, area.commit, frozenset(area.scope())))
    return _Capture(service.id, service.config["title"], branch, revision, tuple(sources))


def build(captured):
    """Outside Project.lock, return only compact catalog rows, never raw scans."""
    if captured.workspace is not None:
        from .process_worker import invoke
        return invoke(captured)["documents"]
    return project_documents(captured)


def project_documents(captured, **options):
    documents = {mask: [] for mask in ("both", *LAYERS)}
    for source in captured.sources:
        # Restrict inputs before analysis. Hidden files must not influence even
        # the dependency versions or links inferred from a visible manifest.
        scopes = {}
        for mask in documents:
            scope = frozenset(pair for pair in source.scope if mask in ("both", pair[0]))
            if scope:
                scopes.setdefault(scope, []).append(mask)
        # With separate repositories each layer has the same inputs alone and
        # together. Scan that scope once, but project its nodes for each role.
        for scope, masks in scopes.items():
            snapshot = scan_scope(source.cache, source.repository, source.commit, scope, **options)
            layer = "code" if any(name == "code" for name, _ in scope) else "tests"
            summary = dict(layer=layer, snapshot=snapshot, revision=captured.revision, branch=captured.branch)
            for mask in masks:
                rights = {name: "read" if mask in ("both", name) else "none" for name in LAYERS}
                project = dict(id=captured.project, title=captured.title, base=captured.branch, rights=rights)
                documents[mask].append(_live(project, summary))
    return documents
