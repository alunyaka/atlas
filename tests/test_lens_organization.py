"""Catalog projections shared by the Atlas session, version summary and graph."""
import copy
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tools.lens import catalog_store, organization
from tools.repo import RepoError
from tools.service import Problem


SHA = 'a' * 40
PROJECT_REVISION = 'b' * 40
TEAM = 'orders'
SECRET = 'audit-internal'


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

    def read(self, record):
        self.calls.append(record['id'])
        return [self.default]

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
        self.actors = [project(tests='none')]
        original = copy.deepcopy(self.default)
        for kind in ('services', 'packages', 'map'):
            result = self.query(kind, scope='all')
            text = json.dumps(result)
            for hidden in ('test_private', 'qa/check.py', 'test-tools', 'neighbor'):
                self.assertNotIn(hidden, text)
            self.assertIn('db-access', text)
        self.assertEqual(original, self.default)
        self.actors = [project(code='none')]
        entries = lambda _: [self.default, summary('tests')]
        rows = self.query(read=entries, scope='all')
        self.assertEqual(['@orders/tests'], [r['service'] for r in rows['items']])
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
        self.assertFalse(self.query(read=lambda _: [], service='orders')['partial'])
        for pid, layer in [('foreign', 'read'), (TEAM, 'none')]:
            self.actors = [dict(project(pid, tests=layer), title=TEAM.title())]
            self.assertEqual(0, self.query(service='orders')['total'])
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
        self.actors.append(project('other'))

        def read(p):
            if p['id'] == 'other':
                raise Problem(409, 'pending-hidden-branch')
            return [self.default]

        result = self.query(read=read)
        self.assertTrue(result['partial'])
        self.assertEqual(1, result['total'])
        self.assertNotIn('pending-hidden-branch', json.dumps(result))
        self.assertTrue(self.query('map', read=read)['partial'])
        with patch.object(organization, 'monotonic', side_effect=[10, 10.1, 21]):
            result = self.query()
            self.assertTrue(result['partial'])
            self.assertEqual(self.calls, [TEAM])
        self.actors = [project()]
        self.default['snapshot']['partial'] = True
        missing = self.query(package='unknown')
        self.assertTrue(missing['partial'])
        self.assertFalse(missing['items'])
        self.default['snapshot']['partial'] = False
        self.config.write_text('{invalid-secret', encoding='utf-8')
        result = self.query('packages')
        self.assertTrue(result['partial'])
        self.assertEqual(1, result['total'])
        self.assertNotIn('invalid-secret', json.dumps(result))
        broken = Mock(side_effect=RepoError('transport-secret'))
        result = self.query(read=broken)
        self.assertTrue(result['partial'])
        self.assertFalse(result['items'])
        self.assertNotIn('transport-secret', json.dumps(result))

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
        self.assertEqual(self.calls, [TEAM])
        self.assertEqual(1, self.query(service='@orders/code')['total'])
        self.assertEqual(self.calls, [TEAM, TEAM])
        self.actors.pop()
        for kind in ('services', 'packages', 'map'):
            self.assertNotIn(SECRET, json.dumps(self.query(kind, scope='all')))
