"""Project-scoped Lens views. Called with Project.lock held, after Project.select.

The Git cache contains the whole repository. Only the exact regular files that
the current session can open via /api/file are inputs to a scan. Neither a URL
parameter nor a catalog document can extend this set.
"""
from dataclasses import dataclass, replace
import json

from ..comparison import layout, read_side
from ..service import Problem, require
from . import core
from .changes import diff, impact
from .delivery import bind


LAYERS = ("code", "tests")
CACHE_BYTES = 8 * 1024**2


def _layer(ref):
    return "tests" if ref.startswith("tests:") else "code"


@dataclass
class _Area:
    repository: str
    commit: str
    model: dict
    refs: dict

    @property
    def layer(self):
        return "code" if any(_layer(ref) == "code" for ref in self.refs) else "tests"

    def scope(self):
        return {(_layer(ref), path) for ref, path in self.refs.items()}

    def restrict(self, scope):
        return replace(self, refs={ref: path for ref, path in self.refs.items() if (_layer(ref), path) in scope})

    def sources(self):
        # A file with several symbols needs just one authorized ref for /api/file.
        return {self.refs[ref]: ref for ref in sorted(self.refs, reverse=True)}

    def bindings(self):
        # A path or symbol can have the same spelling in two different repositories.
        return self.model | {
            "artifacts": {},
            "implements": {k: v for k, v in self.model["implements"].items() if "code:" + k in self.refs},
            "tests": {k: v for k, v in self.model["tests"].items() if "tests:" + k in self.refs},
        }


def _areas(project, access, branches, branch, revision, *, remember=True):
    repo = project.repo
    main = branches[project.config["base"]]
    key = (project.scope, branch, revision, main, tuple(sorted(access.items())),
           project.config["code"], project.config["tests"])
    # Cache only interactive views. A background pass visits every project and
    # must not leave the full parsed model for each one resident in the server.
    cached = getattr(project, "_lens_area", None)
    if cached and cached[0] == key:
        return cached[1]
    baseline = main, *layout(repo, main)
    model, _ = read_side(repo, revision, baseline, access)
    heads = repo.resolve(revision, branch) if project.spec else {project.id: revision}
    areas = {}
    for ref, path in project.source_paths(model, revision).items():
        layer = _layer(ref)
        rid = repo.keys[layer] if project.spec else project.id
        if access[layer] == "none" or (project.spec and rid in repo.api):
            continue
        if rid not in areas:
            areas[rid] = _Area(rid, heads[rid], model, {})
        areas[rid].refs[ref] = path
    if remember:
        project._lens_area = key, areas
    return areas


def scan_scope(cache_path, repository, commit, scope, **options):
    """Scan only files resolved against this exact Git tree, without Project state."""
    # core.scan treats empty roots as the repository root. Never use that
    # default in a server request, including comparisons with no common files.
    require(scope, "Для этой области нет доступных исходников.", 409)
    try:
        document = core.scan(cache_path, commit, roots=sorted({path for _, path in scope}), cache=False, **options)
    except (ValueError, RecursionError, OverflowError, OSError):
        raise Problem(422, "Не удалось построить техническую карту для выбранной версии.") from None
    document["repo"] = repository
    tests_only = all(layer == "tests" for layer, _ in scope)
    for node in document["nodes"]:
        if tests_only or ("tests", node["path"]) in scope:
            node["testOnly"] = True
    return document


def _scan(project, area):
    scope = area.scope()
    key = (core.ANALYZER, area.repository, area.commit, frozenset(scope))
    cache = getattr(project, "_lens_scans", {})
    if key in cache:
        return json.loads(cache[key])
    repo = project.repo.repos[area.repository] if project.spec else project.repo
    document = scan_scope(repo.cache, area.repository, area.commit, scope)
    # Never use the CLI's disk cache in a server. Keep a bounded set of small
    # immutable scans, without model bindings, comparisons or session data.
    encoded = core.encode(document)
    if len(encoded) <= CACHE_BYTES:
        while len(cache) >= 4 or sum(map(len, cache.values())) + len(encoded) > CACHE_BYTES:
            del cache[next(iter(cache))]
        cache[key] = encoded
        project._lens_scans = cache
    return document


def summaries(project, access, branches, branch, revision):
    """Return one read-only inventory per eligible Git repository for the catalog."""
    if all(access[layer] == "none" for layer in LAYERS):
        return []
    areas = _areas(project, access, branches, branch, revision)
    return [{"layer": area.layer, "snapshot": _scan(project, area),
             "revision": revision, "branch": branch}
            for area in sorted(areas.values(), key=lambda area: area.layer)]


def view(project, access, branches, branch, revision, query):
    """Build the technical map and optionally compare two authorized revisions."""
    require(any(access[layer] != "none" for layer in LAYERS))
    require(query.keys() <= {"project", "branch", "revision", "layer", "base"},
            "Проверьте параметры технической карты.", 422)
    requested = query.get("layer")
    if requested is not None:
        require(requested in LAYERS, "Выберите код или тесты.", 422)
        require(access[requested] != "none")
    base = query.get("base")
    if base is not None:
        project.select(branches, branch, base)
    areas = _areas(project, access, branches, branch, revision)
    layers = sorted(area.layer for area in areas.values())
    response = dict(revision=revision, base=base, layer=None, layers=layers,
                    sources={"head": {}, "base": {}}, snapshot=None)
    selected = requested or (layers[0] if layers else None)
    head = next((area for area in areas.values() if any(_layer(ref) == selected for ref in area.refs)), None)
    if head is None:
        return response | {"message": "Нет доступных файлов Git. Публикация через API не содержит исходников."}
    response["layer"] = head.layer
    before = previous = None
    if base is not None:
        old = _areas(project, access, branches, branch, base).get(head.repository)
        common = old.scope() & head.scope() if old else set()
        if not common:
            return response | {"message": "У этих версий нет общих доступных файлов для сравнения."}
        # Files that fall outside one side's permissions are not deletions.
        if old.scope() != head.scope():
            response["message"] = "Состав файлов изменился. Сравнение ограничено общими доступными файлами."
            old, head = old.restrict(common), head.restrict(common)
        response["sources"]["base"] = old.sources()
        before, previous = _scan(project, old), old.bindings()
    response["sources"]["head"] = head.sources()
    document, model = _scan(project, head).copy(), head.bindings()
    mapping = bind(document, model, base=before, previous=previous)
    if before is not None:
        document["diff"] = diff(before, document)
        document["impact"] = impact(before, document, model=model, base_model=previous, analysis=document["diff"])
    if not model["tests"]:
        # No observable tests is not evidence that checks are missing.
        mapping["testsAvailable"] = False
        mapping["gaps"] = []
        mapping["counts"]["gaps"] = None
        mapping["summary"] = "В выбранной области нет доступных исходников тестов."
        for scenario in mapping["scenarios"]:
            for expectation in scenario["expectations"]:
                expectation["gap"] = None
        for row in document.get("impact", {}).get("bindings", []):
            row["gaps"] = []
    if not model["implements"]:
        for scenario in mapping["scenarios"]:
            scenario["implementation"] = "unknown"
    response["snapshot"] = document | {"bindings": mapping}
    return response
