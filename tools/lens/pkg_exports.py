"""Consume CI dependency exports and JSON SBOMs; raw locators and private attributes stay local."""
import re
from urllib.parse import unquote

from .pkg_data import array, check, mapping, read_json, token


def _digest(value):
    if value is None:
        return None
    check(isinstance(value, str) and re.fullmatch(r"(?:sha256:)?[a-fA-F0-9]{64}", value))
    return "sha256:" + value.lower().removeprefix("sha256:")


def _optional(info, key):
    return token(info[key]) if info.get(key) is not None else None


def _link(inv, path, index, pairs):
    for left, right in pairs:
        check(isinstance(left, str) and isinstance(right, str))
        if left in index and right in index:
            inv.connect(index[left], index[right], "depends")
        else:
            inv.warn(path, "В выгрузке отсутствует конец связи зависимостей")


def dependencies(inv, path):
    """A small normalized export for effective build graphs (Maven, Gradle, sbt, etc.)."""
    manifest = inv.manifest(path, "atlas-dependencies")
    data = read_json(inv.files[path])
    check(data.get("schema") == "atlas-dependencies/1")
    profile = token(data.get("profile", inv.graph.profile))
    digest = _digest(data.get("artifactDigest"))
    index = {}
    pairs = []
    for row in array(data.get("packages")):
        info = mapping(row)
        key = info.get("id")
        check(isinstance(key, str) and 0 < len(key) <= 256 and key not in index)
        ecosystem = token(info.get("ecosystem"))
        check(ecosystem in ("pypi", "npm", "maven", "nuget", "golang", "cargo", "generic"))
        group = _optional(info, "group")
        classifier = _optional(info, "classifier")
        check(ecosystem != "maven" or group)
        name = token(info.get("name")) if ecosystem == "maven" else info.get("name")
        binary = re.search(r"_(2\.\d+|3)$", name) if ecosystem == "maven" else None
        origin = info.get("origin", "unknown")
        category = info.get("packageType", "unknown")
        check(origin in ("internal", "public", "unknown") and category in ("internal", "external", "unknown"))
        item = inv.package(path, ecosystem, name, qualifier=key, evidence="graph", group=group,
                           profile=profile, artifactDigest=digest, classifier=classifier,
                           requested=info.get("requested", ""), version=token(info.get("version")),
                           scalaBinary=binary[1] if binary else None,
                           scope=info.get("scope", "runtime"), direct=info.get("direct"),
                           service=_optional(data, "service"), owner=_optional(data, "owner"),
                           origin=origin, packageType=category)
        index[key] = item["id"]
        pairs.extend((key, child) for child in array(info.get("dependencies", [])))
    manifest["profile"] = profile
    _link(inv, path, index, pairs)


def _sha256(rows):
    for row in array(rows):
        algo = mapping(row).get("alg", row.get("algorithm"))
        if algo in ("SHA-256", "SHA256"):
            return _digest(row.get("content", row.get("checksumValue")))
    return None


def _coordinate(purl, entry):
    if not purl:
        return "generic", token(entry["name"]), None, None
    check(isinstance(purl, str) and purl.startswith("pkg:"))
    clean = purl[4:].split("?", 1)[0].split("#", 1)[0]
    eco, _, package = clean.partition("/")
    token(eco)
    head, version = package, None
    if "@" in package[1:]:
        head, version = package.rsplit("@", 1)
        version = token(unquote(version))
    label = unquote(head)
    group = None
    if eco == "maven":
        group, _, label = label.partition("/")
        token(group)
    return eco, label, group, version


def sbom(inv, path):
    """Only an explicit root artifact digest identifies the described build."""
    data = read_json(inv.files[path])
    index, pairs, roots = {}, [], set()
    if data.get("bomFormat") == "CycloneDX":
        manifest = inv.manifest(path, "cyclonedx")
        root = mapping(mapping(data.get("metadata", {})).get("component", {}))
        digest = _sha256(root.get("hashes", []))
        if root.get("bom-ref"):
            roots.add(root["bom-ref"])
        components = array(data.get("components", []))
        for dependency in array(data.get("dependencies", [])):
            pairs.extend((mapping(dependency).get("ref"), ref)
                         for ref in array(mapping(dependency).get("dependsOn", [])))
        spdx = False
    else:
        check(str(data.get("spdxVersion", "")).startswith("SPDX-2."))
        manifest = inv.manifest(path, "spdx")
        components = array(data.get("packages", []))
        roots.update(array(data.get("documentDescribes", [])))
        for row in array(data.get("relationships", [])):
            left = mapping(row).get("spdxElementId")
            right = row.get("relatedSpdxElement")
            if row.get("relationshipType") == "DESCRIBES":
                roots.add(right)
            elif row.get("relationshipType") == "DEPENDS_ON":
                pairs.append((left, right))
            elif row.get("relationshipType") == "DEPENDENCY_OF":
                pairs.append((right, left))
        root = next((r for r in components if mapping(r).get("SPDXID") in roots), {})
        digest = _sha256(root.get("checksums", [])) if len(roots) == 1 else None
        spdx = True
    if not digest:
        inv.warn(path, "У ведомости компонентов нет SHA-256 описанного артефакта")
    manifest["artifactDigest"] = digest
    direct = {right for left, right in pairs if left in roots}
    for record in components:
        row = mapping(record)
        ref = row.get("SPDXID" if spdx else "bom-ref")
        if ref in roots:
            continue
        check(not ref or (isinstance(ref, str) and ref not in index and len(ref) <= 512))
        purl = row.get("purl")
        if spdx:
            purl = next((r.get("referenceLocator") for r in array(row.get("externalRefs", []))
                         if mapping(r).get("referenceType") == "purl"), None)
        eco, name, group, version = _coordinate(purl, row)
        supplied = row.get("versionInfo" if spdx else "version")
        check(not supplied or not version or supplied == version)
        package = inv.package(path, eco, name, version=version or supplied, group=group, evidence="sbom",
                              artifactDigest=digest, direct=True if ref in direct else None)
        if ref:
            index[ref] = package["id"]
        if row.get("components"):
            inv.warn(path, "Вложенная ведомость компонентов требует отдельного разбора")
    _link(inv, path, index, [(a, b) for a, b in pairs if a not in roots])
