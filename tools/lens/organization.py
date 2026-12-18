"""Atlas sessions can query the catalog without sharing its publication or reader keys."""
from __future__ import annotations

import os
from pathlib import Path
import sqlite3
from time import monotonic

from ..repo import RepoError
from .catalog_query import query_page, validate_options
from .catalog_store import _project_node, registry, require, validate_snapshot, visible


# Stop starting more Git reads on a broad request. A project-specific query
# skips all other repositories. The project owns the per-revision cache.
READ_BUDGET = 5.0
SOURCE_ERRORS = (ValueError, KeyError, TypeError, OSError, sqlite3.Error, RepoError)


def _can_read(project, layer):
    return project['rights'].get(layer) in ('read', 'edit')


def _can_read_publication(project):
    # Existing publications combine both layers, without a trustworthy per-file ACL.
    return _can_read(project, 'code') and _can_read(project, 'tests')


def _live(project, summary):
    """Project.summaries already restricts roots and partitions repositories by layer."""
    layer = summary['layer']
    snap = summary['snapshot']
    require(snap['schema'] == 'atlas-scan/1' and summary['branch'] == project['base'])
    pid = project['id']
    sid = f'@{pid}/{layer}'  # Reserved prefix, invalid for published service IDs.
    roots = set(snap['roots'])
    projected, indices, edges = [], {}, []
    descriptor = {'service': sid, 'roots': ['.'], 'profile': snap['profile']}
    for node in snap['nodes']:
        if node['kind'] not in ('file', 'test', 'package', 'technology'):
            continue
        if node.get('path') not in roots:
            continue
        entry = _project_node(node, descriptor)
        if entry is None:
            continue
        if layer == 'tests':
            entry['testOnly'] = True
        if not _can_read(project, 'tests' if entry['testOnly'] else 'code'):
            continue
        indices[node['id']] = len(projected)
        projected.append(entry)
    for edge in snap['edges']:
        source, target = indices.get(edge['source']), indices.get(edge['target'])
        if (source is None or target is None or edge['kind'] not in ('imports', 'uses')
                or edge.get('certainty', 'explicit') not in ('explicit', 'confirmed')
                or edge.get('candidate') or edge.get('confidence') in ('possible', 'candidate')):
            continue
        edges.append(dict(kind=edge['kind'], source=source, target=target,
                          line=edge.get('line') or projected[target]['line']))
    return dict(service=sid, project=pid, title=project['title'], profile=snap['profile'],
                revision=snap['revision'], projectRevision=summary['revision'], branch=summary['branch'],
                repo=snap['repo'], layer=layer, layers={layer: snap['revision']}, build=None,
                origin='live', nodes=projected, edges=edges, observations=[], partial=bool(snap['partial']))


def _needed(projects, opts):
    """Plan reads before touching repositories. Project mode may need adjacent language evidence."""
    adjacent = opts['mode'] == 'project' and opts.get('language')
    service = opts.get('service', '').casefold()
    live = []
    publishers = set()
    for pid, project in projects.items():
        if opts.get('project') and opts['project'].casefold() != pid.casefold():
            continue
        if _can_read_publication(project):
            publishers.add(pid)
        if opts.get('profile', 'default').casefold() != 'default':
            continue
        if not adjacent:
            if opts.get('owner') or opts.get('environment') or opts.get('evidence') == 'observed':
                continue
            if service and not any(_can_read(project, layer) and service == f'@{pid}/{layer}'.casefold()
                                   for layer in ('code', 'tests')):
                continue
        live.append(project)
    return live, publishers


def _published(config, db, projects, allowed, opts):
    selected = set()
    for sid, source in config['services'].items():
        if source['project'] not in allowed:
            continue
        if opts.get('profile') and opts['profile'].casefold() != source['profile'].casefold():
            continue
        if not (opts['mode'] == 'project' and opts.get('language')):
            if opts.get('service') and opts['service'].casefold() != sid.casefold():
                continue
            if opts.get('owner') and opts['owner'].casefold() != source['owner'].casefold():
                continue
        selected.add(sid)
    if not selected or not db.exists():
        return
    for doc, published, stale in visible(config, db, {'services': selected}):
        # A previous standalone database can be mounted here. Never infer the
        # project from a name, path or branch supplied by the UI.
        validate_snapshot(doc)
        sid = doc['service']
        require(sid in selected and doc['project'] == config['services'][sid]['project'])
        project = projects[doc['project']]
        yield (dict(doc, title=project['title'], origin='publication', layer=None, projectRevision=None),
               published, stale)


def search(state, projects, read, kind, query):
    """Use only the current session's effective project permissions. Do not cache grants."""
    opts = validate_options(kind, query)
    allowed = {p['id']: p for p in projects if _can_read(p, 'code') or _can_read(p, 'tests')}
    live, publishers = _needed(allowed, opts)
    public = os.environ.get('ATLAS_CATALOG_PUBLIC_PROJECT') in publishers
    config, partial = {'services': {}}, False
    docs = []
    home = Path(state.home)
    if allowed and (kind != 'contracts' or public):
        try:
            path = home / 'catalog.json'
            if path.exists():
                require(path.is_file() and not path.is_symlink())
                config = registry(path)
        except SOURCE_ERRORS:
            partial = True
    if kind == 'contracts':
        return query_page(config, (), {}, kind, opts, partial=partial)

    # Read each accessible publication once, never enumerate records for hidden services.
    if publishers:
        try:
            docs.extend(_published(config, home / 'catalog.sqlite3', allowed, publishers, opts))
        except SOURCE_ERRORS:
            partial = True

    deadline = monotonic() + READ_BUDGET
    for project in live:
        if monotonic() >= deadline:
            partial = True
            break
        try:
            for summary in read(project):
                layer = summary['layer']
                if layer not in ('code', 'tests') or not _can_read(project, layer):
                    continue
                doc = _live(project, summary)
                config['services'][doc['service']] = {'owner': None}
                docs.append((doc, None, False))
        except SOURCE_ERRORS:
            # Missing publications, invalid projects and transient Git failures
            # must not turn a partial answer into a definitive empty one.
            partial = True

    grant = {'sources': {doc['service'] for doc, _, _ in docs}}
    # A missing match on an incomplete index cannot rule out a dependency.
    partial = partial or any(doc['partial'] for doc, _, _ in docs)
    result = query_page(config, docs, grant, kind, opts, partial=partial)
    if kind in ('services', 'packages'):
        result['projects'] = [{k: p[k] for k in ('id', 'title')} for p in allowed.values()]
    return result
