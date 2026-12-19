"""Atlas sessions can query the catalog without sharing its publication or reader keys."""
from __future__ import annotations

import os
from pathlib import Path
import sqlite3

from .catalog_query import query_page, validate_options
from .catalog_store import _project_node, registry, require, validate_snapshot, visible


INDEX_STATES = ('ready', 'building', 'updating', 'failed', 'waiting')
SOURCE_ERRORS = (ValueError, KeyError, TypeError, OSError, sqlite3.Error)


def _can_read(project, layer):
    return project['rights'].get(layer) in ('read', 'edit')


def _can_read_publication(project):
    # Existing publications combine both layers, without a trustworthy per-file ACL.
    return _can_read(project, 'code') and _can_read(project, 'tests')


def _live(project, summary):
    """Project a scoped scan into a catalog document during background indexing."""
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
    """Select authorized projects. Project mode may need adjacent language evidence."""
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


def _permitted(project, doc):
    """Reject a wrong or broader projection, including during an update."""
    layer = doc['layer']
    if (doc['project'] != project['id'] or doc['branch'] != project['base']
            or layer not in ('code', 'tests') or not _can_read(project, layer)
            or doc['service'] != f"@{project['id']}/{layer}"):
        return False
    if _can_read_publication(project):
        return True
    tests_only = layer == 'tests'
    if '_scopes' in doc:
        return all(layer == tests_only for layer in doc['_scopes'])
    return all(node['testOnly'] == tests_only for node in doc['nodes'])


def _indexed(projects, read):
    """Read one consistent set of projections and count projects before pagination."""
    index = dict.fromkeys(INDEX_STATES, 0)
    index.update(total=len(projects), oldest=None)
    docs = []
    try:
        entries = read(projects) if projects else {}
    except SOURCE_ERRORS:
        # A failed read must not make an unavailable project look empty.
        index['failed'] = len(projects)
        return docs, index
    for project in projects:
        pid = project['id']
        entry = entries.get(pid, {})
        state = entry.get('state', 'building')
        if state in ('building', 'waiting'):
            index[state] += 1
            continue
        rows = entry.get('docs', [])
        if state not in INDEX_STATES or not all(_permitted(project, doc) for doc in rows):
            index['failed'] += 1
            continue
        index[state] += 1
        stale = state in ('updating', 'failed')
        updated = entry.get('updated')
        if stale and updated and (index['oldest'] is None or updated < index['oldest']):
            index['oldest'] = updated
        # Keep the indexed revision, but use today's authorized project name.
        docs.extend((dict(doc, title=project['title']), None, stale) for doc in rows)
    return docs, index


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


def search(state, projects, read, kind, query, *, indexed=False):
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

    stale_publications = any(stale for _, _, stale in docs)
    def select(records):
        return read(records, options=opts, kind=kind) if indexed else read(records)

    documents, index = _indexed(live, select)
    for doc, _, _ in documents:
        config['services'][doc['service']] = {'owner': None}
    docs.extend(documents)

    grant = {'sources': {doc['service'] for doc, _, _ in docs}}
    # A missing match on an incomplete index cannot rule out a dependency.
    analysis_partial = partial or any(doc['partial'] for doc, _, _ in docs)
    partial = analysis_partial or stale_publications or index['ready'] != index['total']
    result = query_page(config, docs, grant, kind, opts, partial=partial)
    result.update(index=index, analysisPartial=analysis_partial, stalePublications=stale_publications)
    if kind in ('services', 'packages'):
        result['projects'] = [{k: p[k] for k in ('id', 'title')} for p in allowed.values()]
    return result
