"""Read-only comparison of authorized Git revisions and immutable Atlas snapshots."""

import json

from .admin import LAYERS
from .atlas import IDENTIFIER, KEYWORDS, safe_path, valid_layer
from .layers import LayerRepo
from .repo import MANIFEST, RepoError
from .service import Problem, compare, parse_files, redact, require


def layout(repo, revision):
    """Read the layout even if an optional layer listed in the manifest is missing.

    parse_files checks the product, layer declarations and their dependencies
    when assembling a visible model. No path from a historical manifest is opened.
    """
    if isinstance(repo, LayerRepo):
        return json.loads(repo.manifest()), {}

    def unique_keys(pairs):
        values = dict(pairs)
        if len(values) != len(pairs):
            raise ValueError
        return values

    try:
        files = repo.files(revision)
        manifest = json.loads(files[MANIFEST], object_pairs_hook=unique_keys)
        if not isinstance(manifest, dict) or set(manifest) != {"format", "product", "layers"}:
            raise ValueError
        product = manifest["product"]
        if (
            manifest["format"] != "atlas-project/1"
            or not isinstance(product, str)
            or not IDENTIFIER.fullmatch(product)
            or product in KEYWORDS
        ):
            raise ValueError
        layers = manifest["layers"]
        if not isinstance(layers, dict) or "analysis" not in layers or not all(map(valid_layer, layers)):
            raise ValueError
        # A revision predating an optional layer has no declarations for it.
        layers.setdefault("code", [])
        layers.setdefault("tests", [])
        seen = set()
        for names in layers.values():
            if not isinstance(names, list):
                raise ValueError
            for name in names:
                if not safe_path(name) or not name.endswith(".atlas") or name in seen:
                    raise ValueError
                seen.add(name)
    except (ValueError, RepoError, RecursionError):
        raise Problem(422, "Не удалось прочитать манифест выбранной версии.") from None
    return manifest, files


def historical_files(repo, revision, baseline):
    """Only paths still owned by the same layer may be used, even in old commits."""
    base, trusted, current = baseline
    if isinstance(repo, LayerRepo):
        heads = repo.resolve(revision)
        return lambda layer: repo.read_layers(heads, only=layer)
    manifest, files = (trusted, current) if revision == base else layout(repo, revision)
    require(
        manifest["product"] == trusted["product"],
        "Изменился продукт или формат манифеста.",
        409,
    )

    def read(layer):
        names = trusted["layers"][layer]
        if set(manifest["layers"].get(layer, ())) != set(names) or not all(p in files for p in names):
            return {}
        return {p: files[p] for p in names}

    return read


def read_side(repo, revision, baseline, access):
    """Validate visible layers independently. Code and tests each depend only on analysis."""
    _, trusted, _ = baseline
    read = historical_files(repo, revision, baseline)
    availability, parts = {}, {}
    ordered = (*LAYERS, *sorted(trusted["layers"].keys() - set(LAYERS)))
    for layer in ordered:
        if access.get(layer, access[layer.partition(".")[0]]) == "none":
            if "." in layer:
                continue
            availability[layer] = "hidden"
            continue
        try:
            files = read(layer)
        except RepoError:
            files = {}
        if files:
            parts[layer] = files
            availability[layer] = "available"
        else:
            availability[layer] = "missing"
    require("analysis" in parts, "Аналитика выбранной версии недоступна.", 422)

    def validate(included):
        layers = {k: list(parts[k]) if k in included else [] for k in ordered}
        manifest = json.dumps(trusted | {"layers": layers}, ensure_ascii=False)
        files = {path: text for k in included for path, text in parts[k].items()}
        return parse_files(files | {MANIFEST: manifest})[0]

    try:
        return validate(parts), availability
    except Problem:
        # A broken optional layer should not mask the other side or appear deleted.
        try:
            model = validate(["analysis"])
        except Problem:
            raise Problem(422, "Аналитика выбранной версии не прошла проверку.") from None
        accepted = ["analysis"]
        for layer in ordered[1:]:
            if layer in parts:
                try:
                    model = validate(accepted + [layer])
                    accepted.append(layer)
                except Problem:
                    availability[layer] = "invalid"
        return model, availability


def comparison(service, user, access, branches, baseline, query):
    def side(key, title):
        branch = query.get(key + "Branch") or service.config["base"]
        revision = query.get(key + "Revision") or branches.get(branch)
        try:
            service.select(branches, branch, revision)
            model, availability = read_side(service.repo, revision, baseline, access)
        except Problem as exc:
            raise Problem(exc.status, f"{title} · {exc}") from None
        visible = {k: "read" if v == "available" else "none" for k, v in availability.items()}
        fingerprints = {}
        result = service.workspace(
            user, visible, branches, branch, revision, model, writable=False, fingerprints=fingerprints
        )
        result["source"]["availability"] = availability
        return result, fingerprints

    left, before = side("left", "Левая версия")
    right, after = side("right", "Правая версия")
    # Lack of a layer on one side must not turn its entire contents into additions/removals.
    shared = {
        layer: "read" if all(s["source"]["access"].get(layer) == "read" for s in (left, right)) else "none"
        for layer in baseline[1]["layers"]
    }
    changes = compare(redact(left["model"], shared), redact(right["model"], shared))
    # A single edited file may contain several handlers or tests. Report the
    # file once without claiming every binding in it changed. Missing blobs
    # can also mean restricted access, so compare only resolvable pairs.
    for key in sorted(before.keys() & after.keys()):
        layer, path = key
        old, refs_before = before[key]
        new, refs_after = after[key]
        if old != new and shared[layer] == "read":
            changes.append(
                {
                    "kind": "testFiles" if layer == "tests" else "sourceFiles",
                    "op": "changed",
                    "id": path,
                    "before": {"refs": refs_before},
                    "after": {"refs": refs_after},
                }
            )
    return {"left": left, "right": right, "changes": changes}
