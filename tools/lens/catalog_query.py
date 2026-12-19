"""Permission-first search, version summaries and export of a visible catalog page."""
from __future__ import annotations

from collections import defaultdict
from pathlib import PurePosixPath

from .catalog_store import authorize, fingerprint, label, require, visible


FILTERS = ('language', 'uses', 'owner', 'project', 'service', 'profile', 'package', 'version',
           'environment', 'evidence', 'scope', 'mode', 'offset', 'limit')
PROOF = {'candidate': 0, 'path': 1, 'observed': 2}


def _matches(options, **values):
    return all(not options.get(k) or options[k].casefold() == str(v).casefold()
               for k, v in values.items())


def _scope(node, scope):
    return scope == 'all' or node['testOnly'] == (scope == 'tests')


def _address(node):
    details = {'path': node['path'], 'line': node['line']}
    if node.get('language'):
        details['language'] = node['language']
    if node.get('name'):
        details['name'] = node['name']
    return details


def _packages(doc, opts, allowed, aliases, files):
    """A declaration is a candidate. A path needs both an import and a technology use."""
    nodes = doc['nodes']
    scope = opts['scope']
    tech = opts.get('uses', '').casefold()
    names = {tech, *(name.casefold() for name in aliases.get(tech, []))}
    imports, uses = defaultdict(set), defaultdict(dict)
    for edge in doc['edges']:
        src, dest = edge['source'], edge['target']
        if src in files and _scope(nodes[dest], scope):
            if edge['kind'] == 'imports' and nodes[dest]['kind'] == 'package':
                imports[dest].add(src)
            if edge['kind'] == 'uses' and nodes[dest]['kind'] == 'technology':
                uses[src][dest] = edge.get('line', nodes[dest]['line'])
    observations = defaultdict(list)
    for obs in doc['observations']:
        if obs['source'] in files and _scope(nodes[obs['technology']], scope):
            observations[obs['package']].append(obs)
    for pid, pkg in enumerate(nodes):
        if pkg['kind'] != 'package' or not _scope(pkg, scope):
            continue
        name = pkg['name'].casefold()
        if not _matches(opts, package=name, version=pkg['version'] or 'unknown'):
            continue
        ecosystem = pkg['ecosystem'].casefold()
        candidates = {name, ecosystem + ':' + name}
        if pkg.get('group'):
            candidates.add(':'.join((ecosystem, pkg['group'].casefold(), name)))
        evidence, src, data = 'candidate', None, None
        for obs in observations[pid]:
            target = nodes[obs['technology']]['name']
            if _matches(opts, uses=target, environment=obs['environment']):
                evidence, src, data = 'observed', obs['source'], target
                break
        if evidence != 'observed':
            if opts.get('environment') or (tech and not candidates.intersection(names)):
                continue
            for source in sorted(imports[pid]):
                for index in sorted(uses[source]):
                    matched = nodes[index]['name'].casefold()
                    if _matches(opts, uses=matched) and candidates.intersection(aliases.get(matched, set()) | {matched}):
                        evidence, src, data = 'path', source, nodes[index]['name']
                        usage_line = uses[source][index]
                        break
                if src is not None:
                    break
        if opts.get('evidence') and evidence != opts['evidence']:
            continue
        row = {k: pkg[k] for k in ('name', 'ecosystem', 'requested', 'version', 'scope', 'direct')}
        row.update({k: pkg[k] for k in ('group', 'classifier', 'scalaBinary') if k in pkg})
        row['evidence'] = evidence
        if src is not None:
            row.update(language=nodes[src]['language'], technology=data)
        if evidence == 'observed':
            row.update({k: obs[k] for k in ('environment', 'audience', 'artifact', 'deployment')})
        if allowed:
            row['declaration'] = _address(pkg)
            if src is not None:
                row['source'] = _address(nodes[src])
                if evidence == 'path':
                    row['source']['line'] = usage_line
            elif imports[pid]:
                row['import'] = _address(nodes[min(imports[pid])])
            if evidence == 'observed':
                row['trace'] = obs['trace']
        yield row


def _rows(config, documents, grant, opts):
    aliases = {k.casefold(): {v.casefold() for v in values}
               for k, values in config.get('aliases', {}).items()}
    visible_docs = []
    project_langs = defaultdict(set)
    for doc, published, stale in documents:
        sid = doc['service']
        settings = config['services'][sid]
        if not _matches(opts, project=doc['project'], profile=doc['profile']):
            continue
        if 'origin' in doc and opts['scope'] != 'all':
            # SQL may omit all packages and sample only a few files. Visibility
            # must reflect the original service even for a sparse result.
            if '_scopes' in doc:
                if doc['_scopes'] and (opts['scope'] == 'tests') not in doc['_scopes']:
                    continue
            elif doc['nodes'] and not any(_scope(node, opts['scope']) for node in doc['nodes']):
                continue
        files = {idx for idx, n in enumerate(doc['nodes'])
                 if n['kind'] == 'file' and _scope(n, opts['scope'])}
        languages = {doc['nodes'][i]['language'] for i in files}
        project_langs[doc['project'], doc['profile']].update(languages)
        visible_docs.append((doc, settings, published, stale, files, languages))
    for doc, settings, published, stale, files, languages in visible_docs:
        sid = doc['service']
        if not _matches(opts, service=sid, owner=settings['owner']):
            continue
        selected = {i for i in files if _matches(opts, language=doc['nodes'][i]['language'])}
        neighbor = bool(opts.get('language') and not selected)
        if neighbor and (opts['mode'] != 'project' or opts['language'].casefold()
                         not in project_langs[doc['project'], doc['profile']]):
            continue
        allowed = sid in grant['sources']
        packages = sorted(_packages(doc, opts, allowed, aliases, selected),
                          key=lambda p: (-PROOF[p['evidence']], p['ecosystem'], p['name'], str(p['version'])))
        if not packages and any(opts.get(k) for k in ('package', 'uses', 'environment', 'version', 'evidence')):
            continue
        entry = {k: doc[k] for k in ('service', 'project', 'profile', 'revision', 'build', 'partial')}
        entry.update(owner=settings['owner'], contact=settings.get('contact'), published=published,
                     stale=stale, languages=sorted(languages), packages=packages, adjacent=neighbor)
        if 'origin' in doc:
            entry.update({key: doc[key] for key in ('origin', 'title', 'layer', 'projectRevision')})
        if '_packageCount' in doc:
            entry['packageCount'] = doc['_packageCount']
        if allowed:
            entry.update(repo=doc['repo'], branch=doc['branch'], layers=doc['layers'])
            if doc.get('origin') == 'live':
                entry.update(files=[_address(doc['nodes'][i]) for i in sorted(selected)[:5]],
                             moreFiles=len(selected) > 5)
            examples = [_address(n) for n in doc['nodes'] if n['kind'] == 'test'
                        and ('origin' not in doc or _scope(n, opts['scope']))]
            entry['tests'] = examples[:5]
            entry['moreTests'] = len(examples) > 5
        yield entry


def _contracts(config, rows):
    # Only link two authorized services returned by this query. Neither endpoint
    # can add an unrequested intermediate service to the exported page.
    ids = {r['service'] for r in rows}
    return [c for c in config.get('contracts', []) if c['confirmed']
            and c['consumer'] in ids and c['provider'] in ids]


def _versions(rows):
    groups = defaultdict(dict)
    for row in rows:
        for pkg in row['packages']:
            key = tuple(pkg.get(k) for k in ('ecosystem', 'name', 'version', 'group', 'classifier', 'scalaBinary'))
            groups[key].setdefault(row['service'], {
                k: row[k] for k in ('service', 'owner', 'project', 'profile', 'revision', 'published', 'stale',
                                    'origin', 'title', 'branch', 'layer', 'projectRevision', 'partial')
                if k in row and (k not in ('branch', 'partial') or 'origin' in row)})
    return [{'ecosystem': k[0], 'name': k[1], 'version': k[2], 'count': len(group),
             'group': k[3], 'classifier': k[4], 'scalaBinary': k[5],
             'services': list(group.values())[:50], 'moreServices': len(group) > 50}
            for k, group in sorted(groups.items(), key=lambda kv: tuple(map(str, kv[0])))]


def search(config, db, token, kind, options):
    """Filter after authorization, before counts, pagination, aggregation and export."""
    grant = authorize(config, token)
    opts = validate_options(kind, options)
    return query_page(config, visible(config, db, grant), grant, kind, opts)


def validate_options(kind, options):
    require(kind in ('services', 'packages', 'map', 'contracts') and set(options) <= set(FILTERS))
    opts = {'scope': 'runtime', 'mode': 'service', 'limit': '25', 'offset': '0', **options}
    require(all(label(str(v)) for v in opts.values()))
    require(opts['scope'] in ('runtime', 'tests', 'all') and opts['mode'] in ('service', 'project')
            and opts.get('evidence', 'candidate') in PROOF)
    require(str(opts['limit']).isdecimal() and str(opts['offset']).isdecimal())
    limit, offset = int(opts['limit']), int(opts['offset'])
    require(0 < limit <= 100 and 0 <= offset <= 10**9)
    if kind == 'contracts':
        require(set(options) <= {'owner', 'version', 'limit', 'offset'})
    return opts


def query_page(config, documents, grant, kind, opts, *, partial=None):
    """Page only pre-authorized services. A session can also report unavailable sources."""
    limit, offset = int(opts['limit']), int(opts['offset'])
    if kind == 'contracts':
        rows = [c for c in config.get('publicContracts', [])
                if _matches(opts, owner=c['owner'], version=c['version'])]
    else:
        rows = list(_rows(config, documents, grant, opts))
    if kind == 'packages':
        rows = _versions(rows)
    items = rows[offset:offset + limit]
    contracts = []
    if kind in ('services', 'map'):
        for row in items:
            row.setdefault('packageCount', len(row['packages']))
            row['morePackages'] = row['packageCount'] > 50
            row['packages'] = row['packages'][:50]
        contracts = _contracts(config, items)
    next_offset = offset + limit if offset + limit < len(rows) else None
    result = dict(items=items, total=len(rows), offset=offset, next_offset=next_offset,
                  truncated=bool(next_offset or offset or any(
                      r.get('morePackages') or r.get('moreTests') or r.get('moreFiles') or r.get('moreServices') for r in items)))
    if partial is not None:
        result['partial'] = partial
    if kind in ('services', 'map'):
        result['contracts'] = contracts
    if kind == 'map':
        return catalog_map(result)
    return result


def catalog_map(result):
    """Build a self-contained scan using only the same restricted page as the list."""
    nodes, edges = {}, []

    def add(key, kind, name, path='', line=1, **extra):
        nodes[key] = dict(id=key, kind=kind, name=name, path=path, line=line, end=line,
                          digest=fingerprint([key, name, extra]), **extra)

    def connect(source, target, kind, **extra):
        edges.append(dict(source=source, target=target, kind=kind, **extra))

    for row in result['items']:
        project, service = 'project:' + row['project'], 'service:' + row['service']
        add(project, 'project', row.get('title') or row['project'])
        add(service, 'service', row['service'], **{k: row[k] for k in
            ('owner', 'contact', 'revision', 'profile', 'published', 'stale', 'partial', 'build',
             'origin', 'layer', 'projectRevision') if k in row})
        connect(project, service, 'contains')
        for f in row.get('files', []):
            key = f"{service}/file:{f['path']}"
            add(key, 'file', PurePosixPath(f['path']).name, f['path'], f['line'], language=f['language'])
            connect(service, key, 'contains')
        for i, p in enumerate(row['packages']):
            node = f"{service}/package:{i}"
            info = p.get('declaration', {})
            add(node, 'package', p['name'], info.get('path', ''), info.get('line', 1),
                **{k: v for k, v in p.items() if k not in ('name', 'declaration', 'source', 'import', 'trace')})
            connect(service, node, 'declares')
            source = p.get('source') or p.get('import')
            if source:
                file = f"{service}/file:{source['path']}"
                if file not in nodes:
                    add(file, 'file', PurePosixPath(source['path']).name, source['path'], source['line'],
                        language=source['language'])
                    connect(service, file, 'contains')
                connect(file, node, 'imports' if p['evidence'] != 'observed' else 'observes')
            if p.get('technology'):
                tech = f"{service}/technology:{p['technology']}"
                add(tech, 'technology', p['technology'])
                connect(file if source else service, tech, 'uses', evidence=p['evidence'])
        for i, t in enumerate(row.get('tests', [])):
            key = f'{service}/test:{i}'
            add(key, 'test', t['name'], t['path'], t['line'])
            connect(service, key, 'contains')
    for c in result['contracts']:
        connect('service:' + c['consumer'], 'service:' + c['provider'], 'consumes',
                name=c['name'], version=c['version'])
    # Sessions report index status separately from the visible page size.
    # Keep the existing combined indicator for standalone catalog exports.
    if 'partial' in result:
        partial = result['partial']
    else:
        partial = result['truncated'] or any(row['partial'] or row['stale'] for row in result['items'])
    scan = dict(schema='atlas-scan/1', repo='catalog', revision=fingerprint(result), profile='catalog',
                roots=['.'], mode='catalog', analyzer='catalog-1', nodes=list(nodes.values()), edges=edges,
                partial=partial, issues=[{'code': 'partial', 'path': '',
                    'reason': 'Выборка ограничена или содержит неполные либо устаревшие данные.'}] if partial else [])
    if 'partial' in result:
        scan['truncated'] = result['truncated']
    return scan
