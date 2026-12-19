"""Catalog projections shared by the Atlas session, version summary and graph."""
import copy
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tools.lens import catalog_store, organization


SHA = 'a' * 40
PROJECT_REVISION = 'b' * 40
TEAM = 'orders'
SECRET = 'audit-internal'
UPDATED = '2026-03-23T12:05:00+00:00'


def project(pid=TEAM, code='read', tests='read'):
    return {'id': pid, 'title': pid.title(), 'base': 'main',
            'rights': {'analysis': 'read', 'code': code, 'tests': tests}}


def summary(layer='code', package='db-access'):
    code_file = {'kind': 'file', 'id': 'app', 'path': 'src/Client.scala', 'language': 'scala'}
    test_file = {'kind': 'file', 'id': 'qa', 'path': 'qa/check.py', 'language': 'python', 'testOnly': True}
    code_pkg = {'kind': 'package', 'id': 'lib', 'name': package, 'path': 'pom.xml', 'line': 7,
                'ecosystem': 'maven', 'version': '2.1', 'scope': 'compile', 'direct': True}
    test_pkg = {'kind': 'package', 'id': 'dev', 'name': 'test-tools', 'path': 'qa/dev.txt', 'testOnly': True,
                'ecosystem': 'pypi', 'version': '0.5', 'scope': 'test', 'direct': True}
    tests = [test_file, test_pkg, dict(id='test', kind='test', name='test_private', path='qa/check.py')]
    sources = [code_file, code_pkg, dict(id='data', kind='technology', name='mysql', path=code_file['path'])]
    nodes = tests if layer == 'tests' else sources + tests
    roots = sorted({n['path'] for n in nodes})
    # An out-of-scope node and its edge must never reach the response.
    nodes.append(dict(code_pkg, id='other', name='neighbor', path='private/pom.xml'))
    edges = [dict(source='app', target='lib', kind='imports'), dict(source='app', target='data', kind='uses'),
             dict(source='qa', target='dev', kind='imports'), dict(source='app', target='other', kind='imports')]
    doc = dict(schema='atlas-scan/1', profile='default', repo='shop', roots=roots, revision=SHA,
               analyzer='1', nodes=nodes, edges=edges, partial=False)
    return dict(layer=layer, snapshot=doc, revision=PROJECT_REVISION, branch='main')


def indexed(record, *snapshots, state='ready', updated=UPDATED):
    return dict(state=state, updated=updated,
                docs=[organization._live(record, item) for item in snapshots
                      if record['rights'][item['layer']] in ('read', 'edit')])


class OrganizationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.state = SimpleNamespace(home=Path(folder.name))
        self.config = self.state.home / 'catalog.json'
        self.database = self.state.home / 'catalog.sqlite3'
        self.calls = []
        self.default = summary()
        self.actors = [project()]

    def read(self, records):
        self.calls.append([p['id'] for p in records])
        return {p['id']: indexed(p, self.default) for p in records}

    def query(self, kind='services', read=None, **options):
        return organization.search(self.state, self.actors, read or self.read, kind, options)

    def publish(self):
        services = {}
        publishers = {}
        for pid in (TEAM, SECRET):
            services[pid] = dict(project=pid, repo=pid, branch='main', roots=['.'], profile='default',
                                 owner=pid + '-team')
            publishers[sha256((pid * 8).encode()).hexdigest()] = pid
        config = dict(schema='atlas-catalog/1', groups={}, readers={}, publishers=publishers, services=services,
                      aliases={'mysql': ['maven:db-access']},
                      contracts=[dict(consumer=TEAM, provider=SECRET, name='audit.create',
                                      version='v2', confirmed=True)],
                      publicContracts=[dict(name='new.order', version='v3', owner='public-team')])
        self.config.write_text(json.dumps(config), encoding='utf-8')
        for pid in (TEAM, SECRET):
            descriptor = dict(project=pid, service=pid, repo=pid, branch='main', roots=['.'],
                              profile='default', layers={'code': SHA, 'tests': 'c' * 40},
                              configuration='prod', build='tracked-' + pid, sequence=24)
            doc = catalog_store.preview(summary()['snapshot'], descriptor)
            catalog_store.publish(config, self.database, pid * 8, doc)

    def test_access(self):
        self.actors = [project(code='none', tests='none')]
        self.assertEqual(self.query()['items'], [])
        self.assertEqual(self.query('map')['nodes'], [])
        self.assertEqual(self.query('packages')['projects'], [])
        self.assertFalse(self.calls)
        self.assertFalse(self.database.exists())
        self.actors = [project()]
        self.assertNotIn('test_private', json.dumps(self.query('map', scope='runtime')))
        self.assertIn('test_private', json.dumps(self.query('map', scope='tests')))
        self.assertNotIn('src/Client.scala', json.dumps(self.query('map', scope='tests')))
        old_grants = {TEAM: indexed(project(), self.default, state='updating')}
        self.actors = [project(tests='none')]
        original = copy.deepcopy(self.default)
        for kind in ('services', 'packages', 'map'):
            rejected = self.query(kind, read=lambda _: old_grants, scope='all')
            self.assertTrue(rejected['partial'])
            self.assertEqual(1, rejected['index']['failed'])
            self.assertNotIn('test_private', json.dumps(rejected))
            self.assertNotIn(PROJECT_REVISION, json.dumps(rejected))
            result = self.query(kind, scope='all')
            text = json.dumps(result)
            for hidden in ('test_private', 'qa/check.py', 'test-tools', 'neighbor'):
                self.assertNotIn(hidden, text)
            self.assertIn('db-access', text)
        self.assertEqual(original, self.default)
        self.actors = [project(code='none')]
        entries = lambda projects: {p['id']: indexed(p, self.default, summary('tests'), state='updating')
                                    for p in projects}
        rows = self.query(read=entries, scope='all')
        self.assertEqual(['@orders/tests'], [r['service'] for r in rows['items']])
        self.assertTrue(rows['items'][0]['stale'])
        self.assertIn('test_private', json.dumps(rows))
        self.assertNotIn('src/Client.scala', json.dumps(rows))
        self.assertNotIn('db-access', json.dumps(self.query('map', read=entries, scope='all')))

    def test_mixed(self):
        self.publish()
        rows = self.query(language='scala', uses='mysql')
        self.assertEqual(rows['total'], 2)
        live, ci = sorted(rows['items'], key=lambda row: row['origin'])
        self.assertEqual(('live', '@orders/code', SHA, PROJECT_REVISION),
                         (live['origin'], live['service'], live['revision'], live['projectRevision']))
        self.assertEqual(('publication', 'orders', None), (ci['origin'], ci['service'], ci['projectRevision']))
        self.assertEqual('path', live['packages'][0]['evidence'])
        versions = self.query('packages', package='db-access')['items']
        self.assertEqual([(2, '2.1')], [(v['count'], v['version']) for v in versions])
        self.assertEqual({None, PROJECT_REVISION}, {s['projectRevision'] for s in versions[0]['services']})
        self.assertNotIn(SECRET, json.dumps(self.query('map')))
        self.assertFalse(self.query(service='orders')['partial'])
        with closing(sqlite3.connect(self.database)) as db, db:
            db.execute("UPDATE catalog SET published='2001-01-01T00:00:00+00:00' WHERE service=?", (TEAM,))
        for kind in ('services', 'packages', 'map'):
            old = self.query(kind)
            self.assertTrue(old['stalePublications'])
            self.assertTrue(old['partial'])
            self.assertFalse(old['analysisPartial'])
            self.assertIsNone(old['index']['oldest'])
            self.assertFalse(self.query(kind, service='@orders/code')['stalePublications'])
        for pid, layer in [('foreign', 'read'), (TEAM, 'none')]:
            self.actors = [dict(project(pid, tests=layer), title=TEAM.title())]
            self.assertEqual(0, self.query(service='orders')['total'])
            self.assertFalse(self.query()['stalePublications'])
            self.assertNotIn('tracked-orders', json.dumps(self.query('map')))

    def test_contracts(self):
        self.publish()
        self.actors.append(project(SECRET))
        with patch.dict(os.environ, {'ATLAS_CATALOG_PUBLIC_PROJECT': ''}):
            self.assertEqual(0, self.query('contracts')['total'])
        with patch.dict(os.environ, {'ATLAS_CATALOG_PUBLIC_PROJECT': TEAM}):
            self.assertEqual('new.order', self.query('contracts')['items'][0]['name'])
            self.assertFalse(self.calls)
            self.assertEqual('audit.create', self.query()['contracts'][0]['name'])
            self.assertTrue(any(e['kind'] == 'consumes' for e in self.query('map')['edges']))
            self.assertEqual([], self.query(service=TEAM)['contracts'])
            self.actors.pop()
            self.assertEqual([], self.query()['contracts'])
            self.assertNotIn('audit.create', json.dumps(self.query('map')))
            self.actors = [project(tests='none')]
            self.assertEqual([], self.query('contracts')['items'])

    def test_partial(self):
        previous = '2026-03-20T12:05:00+00:00'
        self.actors.extend(project(pid) for pid in ('other', 'offline', 'waiting', 'first', 'empty'))
        entries = {
            TEAM: indexed(self.actors[0], self.default, state='updating'),
            'other': indexed(self.actors[1], self.default, state='failed', updated=previous),
            'offline': indexed(self.actors[2], state='failed', updated=None),
            'waiting': indexed(self.actors[3], state='waiting', updated=None),
            'empty': indexed(self.actors[5]),
        }
        for kind in ('services', 'packages', 'map'):
            result = self.query(kind, read=lambda _: entries)
            self.assertTrue(result['partial'])
            self.assertFalse(result['analysisPartial'])
            self.assertFalse(result['stalePublications'])
            self.assertEqual(result['index'], dict(total=6, ready=1, updating=1, failed=2,
                                                   waiting=1, building=1, oldest=previous))
            if kind == 'services':
                rows = result['items']
            elif kind == 'packages':
                rows = result['items'][0]['services']
            else:
                rows = [n for n in result['nodes'] if n['kind'] == 'service']
            self.assertEqual(2, len(rows))
            for row in rows:
                self.assertEqual((True, SHA, PROJECT_REVISION, None),
                                 (row['stale'], row['revision'], row['projectRevision'], row['published']))
        self.actors = [project()]
        broken = Mock(side_effect=sqlite3.OperationalError('database-secret'))
        result = self.query(read=broken)
        self.assertTrue(result['partial'])
        self.assertFalse(result['items'])
        self.assertEqual(1, result['index']['failed'])
        self.assertNotIn('database-secret', json.dumps(result))
        self.default['snapshot']['partial'] = True
        missing = self.query(package='unknown')
        self.assertTrue(missing['partial'])
        self.assertTrue(missing['analysisPartial'])
        self.assertEqual(1, missing['index']['ready'])
        self.assertFalse(missing['items'])
        self.default['snapshot']['partial'] = False
        self.config.write_text('{invalid-secret', encoding='utf-8')
        result = self.query('packages')
        self.assertTrue(result['partial'])
        self.assertTrue(result['analysisPartial'])
        self.assertEqual(1, result['total'])
        self.assertNotIn('invalid-secret', json.dumps(result))

    def test_boundaries(self):
        self.publish()
        self.actors.append(project(SECRET))
        self.assertEqual(1, self.query(owner='orders-team')['total'])
        self.assertEqual(0, self.query(project='absent')['total'])
        self.assertEqual(1, self.query(service=TEAM)['total'])
        self.assertFalse(self.query(environment='test')['items'])
        with self.assertRaises(catalog_store.CatalogError):
            self.query(key='unrecognized')
        self.assertFalse(self.calls)
        self.assertEqual(2, self.query(project=TEAM)['total'])
        self.assertEqual(self.calls, [[TEAM]])
        self.assertEqual(1, self.query(service='@orders/code')['total'])
        self.assertEqual(self.calls, [[TEAM], [TEAM]])
        self.actors.pop()
        for kind in ('services', 'packages', 'map'):
            self.assertNotIn(SECRET, json.dumps(self.query(kind, scope='all')))

    def test_indexed_pages(self):
        records = [project(f'orders-{i}') for i in range(31)]
        entries = {p['id']: indexed(p, summary(package=p['id'])) for p in records}
        records[-1]['title'] = 'Renamed project'
        self.actors = [*records, project(SECRET, 'none', 'none')]
        read = Mock(return_value=entries)
        with patch.object(organization, '_live', side_effect=AssertionError('unexpected projection')):
            result = self.query(read=read, package='orders-30')
            read.assert_called_once_with(records)
            self.assertEqual(1, result['total'])
            self.assertEqual('Renamed project', result['items'][0]['title'])
            self.assertEqual('Orders-30', entries['orders-30']['docs'][0]['title'])
            for kind in ('services', 'packages', 'map'):
                read.reset_mock()
                page = self.query(kind, read=read, limit=1, offset=1)
                read.assert_called_once_with(records)
                self.assertEqual(31, page['index']['ready'])
                self.assertEqual(31, page['index']['total'])
                self.assertTrue(page['truncated'])
                self.assertFalse(page['partial'])
                self.assertFalse(page['analysisPartial'])
                self.assertNotIn(SECRET, json.dumps(page))
                if kind == 'map':
                    self.assertFalse(page['issues'])
                else:
                    self.assertEqual((31, 2), (page['total'], page['next_offset']))
