"""R3.7. An isolated organization with a monorepo, disjoint scopes and closed metadata."""

import argparse
from copy import deepcopy
from hashlib import sha256
from http.client import HTTPConnection
import json
from pathlib import Path
import sqlite3
import tempfile
from threading import Thread
import unittest

from tools.lens import catalog
from tools.lens.core import scan
from tools.lens.catalog_store import CatalogError, preview


SHA = 'a' * 40
ARTIFACT = 'sha256:' + 'd' * 64
READER = 'reader-' * 7
LIMITED = 'limited-' * 7
WRITERS = {sid: ('publish-' + sid) * 4 for sid in ('orders', 'ship', 'inbox', 'metrics')}


def digest(value):
    return sha256(value.encode()).hexdigest()


def fixture(sid, language='scala', version='8.3', mysql=True, proof=True, test=False):
    nodes = [
        dict(id='input', kind='file', path=f'{sid}/Pool.scala', line=1, language=language,
             secret='raw-file-content'),
        dict(id='driver', kind='package', path=f'{sid}/pom.xml', line=4, ecosystem='maven',
             requested='https://password@localhost', name='mysql-connector-j' if mysql else 'postgresql',
             version=version, scope='test' if test else 'runtime'),
        dict(id='data', kind='technology', name='mysql' if mysql else 'postgresql',
             path=f'{sid}/Pool.scala', line=12, secret='private-jdbc-string'),
        dict(id='test', kind='test', name='test_pool', path=f'{sid}/tests/test_pool.py', line=17),
        dict(id='neighbor', kind='file', path='unrelated/Secret.scala', line=1, language='scala'),
        dict(id='wrong', kind='package', path=f'{sid}/extra.txt', name='debug-only', profiles=['local']),
    ]
    edges = [dict(source='input', target='driver', kind='imports'),
             dict(source='input', target='data', kind='uses', certainty='explicit' if proof else 'candidate')]
    return dict(schema='atlas-scan/1', revision=SHA, repo='repo', profile='runtime', analyzer='1',
                roots=['.'], nodes=nodes, edges=edges, partial=False)


def source(sid):
    return dict(repo='repo', project='shop', roots=[sid], profile='runtime', branch='main')


def descriptor(sid):
    return dict(service=sid, configuration='ci', sequence=4, layers={'code': SHA}, build='b1', **source(sid))


class CatalogTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.db = self.folder / 'catalog.db'
        self.config = self.folder / 'config.json'
        self.settings = {
            'schema': 'atlas-catalog/1',
            'services': {sid: dict(owner=sid + '-team', **source(sid)) for sid in WRITERS},
            'aliases': {'mysql': ['maven:mysql-connector-j']},
            'contracts': [{'consumer': 'orders', 'provider': 'ship', 'name': 'dispatch',
                           'version': 'v2', 'confirmed': True}],
            'groups': {'operator': {'services': list(WRITERS), 'sources': list(WRITERS)},
                       'limited': {'services': ['orders']}},
            'readers': {digest(READER): ['operator'], digest(LIMITED): ['limited']},
            'publishers': {digest(key): sid for sid, key in WRITERS.items()}}
        self.write_config()

    def write_config(self):
        self.config.write_text(json.dumps(self.settings))

    def submit(self, sid, doc=None, **options):
        payload = doc or preview(fixture(sid, **options), descriptor(sid))
        return catalog.dispatch(self.config, self.db, WRITERS[sid], 'publish', doc=payload)

    def find(self, action='services', reader=READER, **filters):
        return catalog.dispatch(self.config, self.db, reader, action, filters)

    def cli(self, *args):
        parser = argparse.ArgumentParser()
        catalog.register(parser.add_subparsers())
        parsed = parser.parse_args(args)
        return parsed.run(parsed)

    def test_preview(self):
        doc = preview(fixture('orders'), descriptor('orders'))
        self.assertEqual({node['kind'] for node in doc['nodes']}, {'file', 'test', 'package', 'technology'})
        self.assertEqual(4, len(doc['nodes']))
        self.assertEqual(2, len(doc['edges']))
        for secret in ('raw-file-content', 'password', 'private-jdbc-string', 'unrelated', 'debug-only'):
            self.assertNotIn(secret, json.dumps(doc))
        data = fixture('orders')
        data['schema'] = 'atlas-scan/2'
        with self.assertRaises(ValueError):
            preview(data, descriptor('orders'))

    def test_publish(self):
        doc = preview(fixture('orders'), descriptor('orders'))
        original = self.submit('orders', doc)
        self.assertEqual('published', original['status'])
        again = self.submit('orders', doc)
        self.assertEqual(dict(original, status='unchanged'), again)
        for number in [4, 2]:
            with self.assertRaises(CatalogError) as exc:
                self.submit('orders', dict(doc, sequence=number, build='b2'))
            self.assertEqual(409, exc.exception.status)
        self.assertEqual('b1', self.find()['items'][0]['build'])
        self.submit('orders', dict(doc, sequence=5, build='b2'))
        with sqlite3.connect(self.db) as conn:
            conn.execute("UPDATE catalog SET published='2020-01-01T00:00:00+00:00'")
        conn.close()
        service = self.find()['items'][0]
        self.assertEqual('b2', service['build'])
        self.assertTrue(service['stale'])
        self.assertTrue(service['published'].startswith('2020'))

    def test_scope(self):
        doc = preview(fixture('orders'), descriptor('orders'))
        self.submit('orders', doc)
        outside = deepcopy(doc)
        outside['nodes'][0]['path'] = 'orders/../ship/password.env'
        for change in [dict(schema='old'), dict(profile='test'), dict(extra={'path': 'text'}),
                       dict(nodes=outside['nodes']), dict(service='ship'), dict(branch='other'),
                       dict(roots=['.']), dict(layers={'tests': 'bad-sha'}), dict(roots=['ship'])]:
            with self.assertRaises(CatalogError):
                self.submit('orders', dict(doc, sequence=5, **change))
        with self.assertRaises(CatalogError):
            self.submit('ship', doc)
        with self.assertRaises(CatalogError):
            catalog.dispatch(self.config, self.db, READER, 'publish', doc=doc)
        with self.assertRaises(CatalogError):
            self.find(reader=WRITERS['orders'])
        self.assertEqual(1, self.find()['total'])
        self.settings['services']['orders']['roots'] = ['other']
        self.write_config()
        self.assertEqual(0, self.find()['total'])

    def test_search(self):
        self.submit('orders')
        self.submit('ship', language='java')
        self.submit('inbox', mysql=False)
        self.submit('metrics', test=True)
        matches = self.find(language='SCALA', uses='mysql')
        self.assertEqual(1, matches['total'])
        self.assertEqual('orders', matches['items'][0]['service'])
        self.assertEqual('path', matches['items'][0]['packages'][0]['evidence'])
        self.assertEqual('orders/Pool.scala', matches['items'][0]['packages'][0]['source']['path'])
        self.assertEqual('inbox', self.find(package='postgresql')['items'][0]['service'])
        self.assertEqual('metrics', self.find(scope='tests', uses='mysql')['items'][0]['service'])
        broader = self.find(language='scala', uses='mysql', mode='project')
        self.assertEqual(['ship'], [s['service'] for s in broader['items'] if s['adjacent']])
        self.assertEqual('candidate', broader['items'][1]['packages'][0]['evidence'])
        changed = preview(fixture('orders', proof=False), dict(descriptor('orders'), sequence=5))
        self.submit('orders', changed)
        self.assertEqual(0, self.find(language='scala', uses='mysql', evidence='path')['total'])
        self.assertEqual(1, self.find(language='scala', uses='mysql', evidence='candidate')['total'])

        project = self.folder / 'repo'
        code = project / 'orders'
        code.mkdir(parents=True)
        (code / 'pom.xml').write_text(
            '<project><dependencies><dependency><groupId>com.zaxxer</groupId>'
            '<artifactId>HikariCP</artifactId><version>5.1.0</version>'
            '</dependency></dependencies></project>')
        (code / 'Pool.scala').write_text(
            'import com.zaxxer.hikari.HikariConfig\n'
            'object Pool { def config(): HikariConfig = { val cfg = new HikariConfig()\n'
            'cfg.setJdbcUrl("jdbc:mysql://db/shop"); cfg } }')
        self.settings['aliases']['mysql'].append('maven:com.zaxxer:HikariCP')
        self.write_config()
        current = scan(project, profile='runtime', worktree=True, cache=False)
        payload = preview(current, dict(descriptor('orders'), sequence=6, layers={'code': current['revision']}))
        self.submit('orders', payload)
        item = self.find(language='scala', uses='mysql', evidence='path')['items'][0]['packages'][0]
        self.assertEqual(('HikariCP', '5.1.0', None), (item['name'], item['requested'], item['version']))
        self.assertEqual(3, item['source']['line'])
        self.assertNotIn('jdbc:', json.dumps(payload))

    def test_versions(self):
        self.submit('orders')
        self.submit('ship', version='8.1')
        grouped = self.find('packages', package='mysql-connector-j')
        self.assertEqual(['8.1', '8.3'], [v['version'] for v in grouped['items']])
        self.assertEqual('ship-team', grouped['items'][0]['services'][0]['owner'])
        self.assertTrue(all(v['count'] == 1 for v in grouped['items']))
        self.assertEqual(1, self.find('packages', limit='1')['next_offset'])
        graph = self.find('map')
        self.assertEqual('atlas-scan/1', graph['schema'])
        ids = {n['id'] for n in graph['nodes']}
        self.assertTrue({'project:shop', 'service:orders', 'service:ship'} <= ids)
        self.assertTrue(all(e['source'] in ids and e['target'] in ids for e in graph['edges']))
        self.assertTrue({'declares', 'imports', 'uses', 'consumes'} <= {e['kind'] for e in graph['edges']})
        self.assertEqual(1, self.find(version='8.3')['total'])

    def test_permissions(self):
        self.submit('orders')
        self.submit('ship')
        self.assertEqual(2, self.find('packages')['items'][0]['count'])
        self.assertEqual(1, self.find('packages', reader=LIMITED)['items'][0]['count'])
        self.assertEqual(0, self.find(reader=LIMITED, owner='ship-team')['total'])
        for action in ('map', 'packages', 'services'):
            result = json.dumps(self.find(action, reader=LIMITED))
            for hidden in ('ship', 'dispatch', 'Pool.scala', 'test_pool', 'pom.xml', '"repo": "repo"'):
                self.assertNotIn(hidden, result)
        self.settings['groups']['operator'] = {'services': ['orders']}
        self.write_config()
        self.assertEqual(self.find('map', reader=LIMITED), self.find('map'))
        self.settings['contracts'][0]['confirmed'] = False
        self.settings['groups']['operator'] = {'services': ['orders', 'ship']}
        self.write_config()
        self.assertFalse(self.find()['contracts'])
        self.settings['publicContracts'] = [{'name': 'orders.created', 'version': 'v1', 'owner': 'events'}]
        self.write_config()
        public = self.find('contracts', reader=LIMITED)
        self.assertEqual(self.settings['publicContracts'], public['items'])
        self.assertNotIn('ship', json.dumps(public))

    def test_observation(self):
        event = dict(source='input', package='driver', technology='data', trace='span-12',
                     artifact=ARTIFACT, deployment='d1', environment='production', audience='canary')
        deploy = dict(id='d1', revision=SHA, artifact=ARTIFACT, build='b1', environment='production',
                      audience='canary', enabled=True, created='2026-01-12T01:00:00Z')
        evidence = dict(schema='atlas-evidence/1', project='shop', runs=[], migrations=[],
                        builds=[dict(id='b1', revision=SHA, artifact=ARTIFACT, created='2026-01-12T00:00:00Z')],
                        deployments=[deploy])
        info = dict(descriptor('orders'), observations=[event])
        self.submit('orders', preview(fixture('orders'), info, evidence))
        self.assertFalse(self.find(environment='test')['items'])
        packages = self.find(environment='production')['items'][0]['packages']
        self.assertEqual('observed', packages[0]['evidence'])
        self.assertEqual('span-12', packages[0]['trace'])
        self.assertNotIn('span-12', json.dumps(self.find(environment='production', reader=LIMITED)))
        with self.assertRaises(ValueError):
            preview(fixture('orders'), info)
        for change in [dict(artifact='sha256:' + 'e' * 64), dict(enabled=False), dict(build='b2')]:
            with self.assertRaises(ValueError):
                preview(fixture('orders'), info, dict(evidence, deployments=[dict(deploy, **change)]))

    def test_api(self):
        reader, writer = self.folder / 'reader.key', self.folder / 'writer.key'
        reader.write_text(READER)
        writer.write_text(WRITERS['orders'])
        scan, settings, payload = (self.folder / f'{name}.json' for name in ('scan', 'settings', 'payload'))
        scan.write_text(json.dumps(fixture('orders')))
        settings.write_text(json.dumps(descriptor('orders')))
        self.cli('catalog', 'preview', str(scan), '--descriptor', str(settings), '-o', str(payload))
        self.assertFalse(self.db.exists())
        with catalog.server(self.config, self.db, 0) as http:
            thread = Thread(target=http.serve_forever, daemon=True)
            thread.start()
            try:
                url = f'http://127.0.0.1:{http.server_port}'
                post = ['catalog', 'publish', str(payload), '--url', url, '--token-file']
                self.assertEqual('published', self.cli(*post, str(writer))['status'])
                with self.assertRaisesRegex(ValueError, '403'):
                    self.cli(*post, str(reader))
                query = ['find', 'services', '--token-file', str(reader), '--language', 'scala', '--uses', 'mysql']
                remote = self.cli(*query, '--url', url)
                self.assertEqual(remote, self.cli(*query, '--config', str(self.config), '--db', str(self.db)))
                self.assertEqual(1, remote['total'])
                target = self.folder / 'map.json'
                self.cli(*query, '--url', url, '-o', str(target))
                self.assertEqual(self.find('map', uses='mysql', language='scala'), json.loads(target.read_text()))
                anon = HTTPConnection('127.0.0.1', http.server_port)
                anon.request('GET', catalog.API + 'services')
                response = anon.getresponse()
                self.assertEqual(401, response.status)
                self.assertNotIn(b'orders', response.read())
                self.assertIn('no-store', response.getheader('Cache-Control'))
                anon.close()
                self.settings['readers'].pop(digest(READER))
                self.write_config()
                with self.assertRaisesRegex(ValueError, '403'):
                    self.cli(*query, '--url', url)
            finally:
                http.shutdown()
                thread.join(timeout=5)
