"""Projection of scan metadata and durable, scoped publication for Lens."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3


SCHEMA = 'atlas-catalog-snapshot/1'
MAX_BYTES = 8 * 1024 * 1024
IDENTIFIER = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9_.+-]{0,119}')
REVISION = re.compile(r'[a-f0-9]{40}(?:[a-f0-9]{24})?')
HASH = re.compile(r'[a-f0-9]{64}')
SOURCE = {'project', 'repo', 'branch', 'roots', 'profile'}
HEADER = SOURCE | {'service', 'sequence', 'build', 'configuration', 'layers'}
RELATIONS = {'imports', 'uses', 'depends', 'verifies'}
EXTENSIONS = {'.py': 'python', '.js': 'javascript', '.ts': 'typescript', '.java': 'java',
              '.scala': 'scala', '.kt': 'kotlin', '.go': 'go', '.rs': 'rust'}


class CatalogError(ValueError):
    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


def require(condition, message='Неверный формат данных каталога.'):
    if not condition:
        raise CatalogError(400, message)


def keys(obj, fields, optional=()):
    require(isinstance(obj, dict) and set(fields) <= obj.keys() <= set(fields) | set(optional),
            'Проверьте обязательные и неизвестные поля каталога.')


def canonical(data):
    return json.dumps(data, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


def fingerprint(data):
    return hashlib.sha256(canonical(data).encode()).hexdigest()


def parse_json(raw):
    def unique(pairs):
        data = dict(pairs)
        require(len(data) == len(pairs), 'Повторяются поля JSON.')
        return data

    try:
        data = json.loads(raw, object_pairs_hook=unique, parse_constant=lambda _: require(False))
        require(isinstance(data, dict))
        canonical(data).encode()
        return data
    except (RecursionError, UnicodeError, ValueError) as exc:
        raise CatalogError(400, 'Ожидается корректный объект JSON без дублирования полей.') from exc


def identifier(val):
    return isinstance(val, str) and bool(IDENTIFIER.fullmatch(val))


def label(val, size=180):
    return (isinstance(val, str) and 0 < len(val) <= size and val.isprintable()
            and '://' not in val and '?' not in val and '\\' not in val)


def path_ok(path):
    return label(path, 480) and ':' not in path and all(
        segment and not segment.startswith('.') for segment in path.split('/'))


def under(path, roots):
    return any(root == '.' or root == path or path.startswith(root + '/') for root in roots)


def source_settings(data):
    require(all(identifier(data[k]) for k in ('project', 'repo', 'profile')))
    require(path_ok(data['branch']))
    roots = data['roots']
    require(isinstance(roots, list) and 0 < len(roots) <= 128
            and all(r == '.' or path_ok(r) for r in roots) and len(set(roots)) == len(roots))


def registry(path):
    """Reload grants on every operation. A malformed replacement never restores old rights."""
    data = parse_json(Path(path).read_bytes())
    keys(data, {'schema', 'services', 'groups', 'readers', 'publishers'},
         {'aliases', 'contracts', 'publicContracts', 'staleAfterDays'})
    require(data['schema'] == 'atlas-catalog/1')
    require(all(isinstance(data[k], dict) for k in ('services', 'groups', 'readers', 'publishers')))
    services = data['services']
    for sid, opts in services.items():
        keys(opts, SOURCE | {'owner'}, {'contact'})
        source_settings(opts)
        require(identifier(sid) and label(opts['owner']) and label(opts.get('contact', '-')))
        for other, prev in services.items():
            if other >= sid or prev.get('repo') != opts['repo'] or prev.get('branch') != opts['branch']:
                continue
            require(not any(under(root, prev['roots']) for root in opts['roots'])
                    and not any(under(root, opts['roots']) for root in prev['roots']),
                    'Корни сервисов одной ветки пересекаются.')
    for name, grant in data['groups'].items():
        keys(grant, {'services'}, {'sources'})
        require(identifier(name))
        for key in ('services', 'sources'):
            require(isinstance(grant.get(key, []), list)
                    and all(identifier(v) and v in services for v in grant.get(key, [])))
        require(set(grant.get('sources', [])) <= set(grant['services']))
    require(not (data['readers'].keys() & data['publishers'].keys()),
            'Ключи чтения и публикации должны различаться.')
    for token, groups in data['readers'].items():
        require(HASH.fullmatch(token) and isinstance(groups, list)
                and all(identifier(g) and g in data['groups'] for g in groups))
    for token, sid in data['publishers'].items():
        require(HASH.fullmatch(token) and identifier(sid) and sid in services)
    require(isinstance(data.get('aliases', {}), dict))
    for tech, aliases in data.get('aliases', {}).items():
        require(identifier(tech) and isinstance(aliases, list) and all(label(a) for a in aliases))
    require(isinstance(data.get('contracts', []), list))
    for contract in data.get('contracts', []):
        keys(contract, {'provider', 'consumer', 'name', 'version', 'confirmed'})
        require(all(identifier(contract[k]) and contract[k] in services for k in ('provider', 'consumer'))
                and label(contract['name']) and label(contract['version'])
                and type(contract['confirmed']) is bool)
    require(isinstance(data.get('publicContracts', []), list))
    for contract in data.get('publicContracts', []):
        keys(contract, {'name', 'version', 'owner'})
        require(all(label(val) for val in contract.values()))
    days = data.get('staleAfterDays', 30)
    require(type(days) is int and 0 < days <= 3650)
    return data


def authorize(config, token, *, write=False):
    if not isinstance(token, str) or not re.fullmatch(r'[A-Za-z0-9_-]{32,160}', token):
        raise CatalogError(401, 'Требуется ключ каталога.')
    digest = hashlib.sha256(token.encode()).hexdigest()
    grant = config['publishers' if write else 'readers'].get(digest)
    if grant is None:
        raise CatalogError(403, 'Доступ к каталогу запрещён.')
    if write:
        return grant
    return {key: {sid for group in grant for sid in config['groups'][group].get(key, [])}
            for key in ('services', 'sources')}


def _test_only(node):
    path = node['path'].lower().split('/')
    return (node.get('testOnly') is True or node.get('kind') == 'test'
            or node.get('scope') in ('test', 'tests', 'dev', 'development', 'testOnly')
            or bool({'tests', 'test', 'spec', '__tests__'} & set(path[:-1]))
            or path[-1].startswith(('test_', 'requirements-dev.'))
            or path[-1].endswith(('_test.py', '.test.ts', '.spec.ts', 'test.scala', 'test.java')))


def _project_node(node, descriptor):
    path = node.get('path')
    if not path_ok(path) or not under(path, descriptor['roots']):
        return None
    if node.get('service') and node['service'] != descriptor['service']:
        return None
    if node.get('profiles') and descriptor['profile'] not in node['profiles']:
        return None
    kind = node.get('kind')
    item = {'kind': kind, 'path': path, 'line': node.get('line') or 1, 'testOnly': _test_only(node)}
    if kind == 'file':
        lang = node.get('language') or EXTENSIONS.get(Path(path).suffix.lower())
        if not lang:
            return None
        item['language'] = lang.lower()
    elif kind in ('package', 'technology', 'test'):
        item['name'] = node.get('name')
        if kind == 'package':
            item.update(ecosystem=node.get('ecosystem', 'unknown'),
                        version=node.get('resolved') or node.get('version') or None,
                        scope=node.get('scope') or 'unknown',
                        direct=node.get('direct'))
            for key in ('group', 'classifier', 'scalaBinary'):
                if node.get(key):
                    item[key] = node[key]
            # Never forward a requirement containing a URL, token or path.
            req = node.get('requested')
            item['requested'] = req if isinstance(req, str) and re.fullmatch(
                r'[\w. ,+*|^<>=!~()\[\]-]{1,120}', req) else None
    else:
        return None
    return item


def _observations(descriptor, evidence, snapshot, indexes):
    if not descriptor.get('observations'):
        return []
    from .delivery_release import release
    require(evidence and evidence.get('schema') == 'atlas-evidence/1'
            and evidence.get('project') == descriptor['project'],
            'Для наблюдения нужны сведения о развёртывании проекта.')
    result = []
    for obs in descriptor['observations']:
        keys(obs, {'source', 'package', 'technology', 'trace', 'artifact', 'deployment',
                   'environment', 'audience'})
        selected = release(evidence, revision=snapshot['revision'], environment=obs['environment'],
                           audience=obs['audience'])
        require(selected.get('available') is True and selected.get('status') == 'deployed'
                and selected.get('revision') == snapshot['revision']
                and selected.get('build') == descriptor['build']
                and selected.get('profile') in (None, descriptor['profile'])
                and all(descriptor['layers'].get(k) == v for k, v in selected.get('sources', {}).items())
                and all(selected.get(k) == obs[k] for k in ('artifact', 'deployment', 'environment', 'audience')),
                'Наблюдение не соответствует действующему развёртыванию.')
        row = dict(obs)
        for field in ('source', 'package', 'technology'):
            require(isinstance(row[field], str) and row[field] in indexes)
            row[field] = indexes[row[field]]
        result.append(row)
    return result


def preview(scan, descriptor, evidence=None):
    """Create exactly what the publisher may transmit, including only allowlisted fields."""
    require(scan.get('schema') == 'atlas-scan/1', 'Неизвестная версия снимка анализа.')
    keys(descriptor, HEADER, {'observations'})
    source_settings(descriptor)
    require(descriptor['profile'] == scan.get('profile'), 'Профиль отличается от снимка.')
    require(isinstance(descriptor.get('observations', []), list))
    result = {k: descriptor[k] for k in HEADER}
    result.update(schema=SCHEMA, revision=scan.get('revision'), analyzer=scan.get('analyzer'),
                  partial=scan.get('partial'), nodes=[], edges=[])
    indexes = {}
    for node in scan.get('nodes', []):
        item = _project_node(node, descriptor)
        if item:
            require(isinstance(node.get('id'), str) and node['id'] not in indexes)
            indexes[node['id']] = len(result['nodes'])
            result['nodes'].append(item)
    for edge in scan.get('edges', []):
        source, target = indexes.get(edge.get('source')), indexes.get(edge.get('target'))
        if (source is not None and target is not None and edge.get('kind') in RELATIONS
                and edge.get('certainty', 'explicit') in ('explicit', 'confirmed')
                and not edge.get('candidate') and edge.get('confidence') not in ('possible', 'candidate')):
            relation = {'source': source, 'target': target, 'kind': edge['kind']}
            if edge.get('line'):
                relation['line'] = edge['line']
            result['edges'].append(relation)
    result['observations'] = _observations(descriptor, evidence, result, indexes)
    validate_snapshot(result)
    return result


def validate_snapshot(doc):
    """The server repeats validation independently of the sender."""
    keys(doc, HEADER | {'schema', 'revision', 'analyzer', 'partial', 'nodes', 'edges', 'observations'})
    require(doc['schema'] == SCHEMA, 'Неизвестная версия публикации.')
    source_settings(doc)
    require(all(identifier(doc[k]) for k in ('service', 'analyzer', 'configuration', 'build')))
    require(type(doc['sequence']) is int and 0 < doc['sequence'] < 2**63 and type(doc['partial']) is bool)
    require(isinstance(doc['revision'], str) and REVISION.fullmatch(doc['revision']))
    layers = doc['layers']
    require(isinstance(layers, dict) and 0 < len(layers) <= 64
            and all(identifier(key) and isinstance(value, str) and REVISION.fullmatch(value)
                    for key, value in layers.items()))
    nodes = doc['nodes']
    require(isinstance(nodes, list) and len(nodes) <= 25000 and isinstance(doc['edges'], list)
            and len(doc['edges']) <= 100000 and isinstance(doc['observations'], list)
            and len(doc['observations']) <= 5000)
    fields = {'file': {'language'}, 'test': {'name'}, 'technology': {'name'},
              'package': {'name', 'ecosystem', 'version', 'requested', 'direct', 'scope'}}
    for item in nodes:
        require(isinstance(item, dict) and identifier(item.get('kind')) and item['kind'] in fields)
        coords = ('group', 'classifier', 'scalaBinary') if item['kind'] == 'package' else ()
        keys(item, {'kind', 'path', 'line', 'testOnly'} | fields[item['kind']], coords)
        require(all(label(item[k]) for k in coords if k in item))
        require(path_ok(item['path']) and under(item['path'], doc['roots']),
                'Файл за пределами области сервиса.')
        require(type(item['line']) is int and item['line'] > 0 and type(item['testOnly']) is bool)
        require(not _test_only(item) or item['testOnly'])
        if item['kind'] == 'file':
            require(identifier(item['language']))
        else:
            require(label(item['name']))
        if item['kind'] == 'package':
            require(identifier(item['ecosystem']) and identifier(item['scope'])
                    and (item['direct'] is None or type(item['direct']) is bool)
                    and all(item[k] is None or label(item[k]) for k in ('requested', 'version')))
    def reference(index):
        return type(index) is int and 0 <= index < len(nodes)
    for edge in doc['edges']:
        keys(edge, {'source', 'target', 'kind'}, {'line'})
        require(type(edge.get('line', 1)) is int and edge.get('line', 1) > 0)
        require(reference(edge['source']) and reference(edge['target'])
                and identifier(edge['kind']) and edge['kind'] in RELATIONS)
    for obs in doc['observations']:
        keys(obs, {'source', 'package', 'technology', 'trace', 'artifact', 'deployment',
                   'environment', 'audience'})
        require(all(reference(obs[k]) and nodes[obs[k]]['kind'] == t
                    for k, t in (('source', 'file'), ('package', 'package'), ('technology', 'technology'))))
        require(all(identifier(obs[k]) for k in ('trace', 'deployment', 'environment', 'audience'))
                and isinstance(obs['artifact'], str) and re.fullmatch(r'sha256:[0-9a-f]{64}', obs['artifact']))
    require(len(canonical(doc).encode()) <= MAX_BYTES, 'Превышен размер публикации.')


def _boundary(opts):
    return fingerprint({k: opts[k] for k in SOURCE})


def _open(db):
    if str(db) != ':memory:':
        try:
            os.close(os.open(db, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
        except FileExistsError:
            require(Path(db).is_file() and not Path(db).is_symlink(), 'Нужен обычный файл БД.')
    con = sqlite3.connect(db, timeout=10)
    con.execute('''CREATE TABLE IF NOT EXISTS catalog (
        service TEXT PRIMARY KEY, boundary TEXT NOT NULL, sequence INTEGER NOT NULL,
        digest TEXT NOT NULL, published TEXT NOT NULL, snapshot TEXT NOT NULL)''')
    return con


def publish(config, db, token, doc):
    sid = authorize(config, token, write=True)
    opts = config['services'][sid]
    validate_snapshot(doc)
    if sid != doc['service'] or _boundary(opts) != _boundary(doc):
        raise CatalogError(403, 'Публикация выходит за границы ключа.')
    digest = fingerprint(doc)
    now = datetime.now(timezone.utc).isoformat()
    with closing(_open(db)) as con, con:
        con.execute('BEGIN IMMEDIATE')
        old = con.execute('SELECT sequence, digest, published FROM catalog WHERE service=?', (sid,)).fetchone()
        if old and old[1] == digest:
            return {'status': 'unchanged', 'sequence': old[0], 'published': old[2]}
        if old and doc['sequence'] <= old[0]:
            raise CatalogError(409, 'Номер публикации уже занят или устарел.')
        con.execute('INSERT OR REPLACE INTO catalog VALUES (?, ?, ?, ?, ?, ?)',
                    (sid, _boundary(opts), doc['sequence'], digest, now, canonical(doc)))
    return {'status': 'published', 'sequence': doc['sequence'], 'published': now}


def visible(config, db, grant):
    """Read only authorized rows and discard any imported under previous source boundaries."""
    with closing(_open(db)) as con:
        con.execute('BEGIN')
        for sid in sorted(grant['services']):
            opts = config['services'][sid]
            row = con.execute('SELECT published, snapshot FROM catalog WHERE service=? AND boundary=?',
                              (sid, _boundary(opts))).fetchone()
            if row:
                age = datetime.now(timezone.utc) - datetime.fromisoformat(row[0])
                yield json.loads(row[1]), row[0], age.days >= config.get('staleAfterDays', 30)
