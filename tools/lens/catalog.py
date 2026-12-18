"""Standalone, loopback catalog API and CLI. No shared Atlas login or repository access."""
from __future__ import annotations

import hashlib
from http.client import HTTPConnection, HTTPSConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import secrets
import sqlite3
import sys
from urllib.parse import parse_qsl, urlencode, urlsplit

from .catalog_query import FILTERS, search
from .catalog_store import (MAX_BYTES, CatalogError, authorize, canonical, parse_json,
                            preview, publish, registry, require, validate_snapshot)
from .core import load, save


API = '/api/catalog/v1/'
MAX_RESPONSE = 32 * 1024 * 1024


def dispatch(config_path, db, token, action, params=None, doc=None):
    config = registry(config_path)
    if action == 'publish':
        require(not params)
        return publish(config, db, token, doc)
    return search(config, db, token, action, params or {})


def server(config_path, db, port):
    registry(config_path)

    class Handler(BaseHTTPRequestHandler):
        # Do not record query strings, authorization headers or submitted metadata.
        def log_message(self, *args):
            pass

        def _handle(self):
            status = 200
            try:
                parts = urlsplit(self.path)
                action = parts.path.removeprefix(API)
                if (parts.scheme or parts.netloc or parts.fragment or not parts.path.startswith(API)
                        or action not in ('publish', 'services', 'packages', 'map', 'contracts')):
                    raise CatalogError(404, 'Проверьте путь запроса.')
                if self.command != ('POST' if action == 'publish' else 'GET'):
                    raise CatalogError(405, 'Проверьте метод запроса.')
                auth = self.headers.get_all('Authorization', [])
                if len(auth) != 1 or not auth[0].startswith('Bearer '):
                    raise CatalogError(401, 'Требуется ключ каталога.')
                token = auth[0][7:]
                authorize(registry(config_path), token, write=action == 'publish')
                pairs = parse_qsl(parts.query, keep_blank_values=True, max_num_fields=32, strict_parsing=True)
                require(len(pairs) == len(dict(pairs)))
                lengths = self.headers.get_all('Content-Length', [])
                require(not self.headers.get_all('Transfer-Encoding') and len(lengths) <= 1)
                doc = None
                if action == 'publish':
                    require(self.headers.get_content_type() == 'application/json')
                    require(lengths and lengths[0].isdigit() and 0 < int(lengths[0]) <= MAX_BYTES)
                    self.connection.settimeout(10)
                    body = self.rfile.read(int(lengths[0]))
                    require(len(body) == int(lengths[0]))
                    doc = parse_json(body)
                else:
                    require(not lengths or lengths == ['0'])
                result = dispatch(config_path, db, token, action, dict(pairs), doc)
                answer = canonical(result).encode()
                require(len(answer) <= MAX_RESPONSE, 'Уменьшите размер страницы.')
            except CatalogError as exc:
                status, answer = exc.status, canonical({'error': str(exc)}).encode()
            except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
                status, answer = 400, b'{"error":"Invalid request"}'
            except (OSError, sqlite3.Error):
                status, answer = 503, b'{"error":"Catalog unavailable"}'
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(answer)))
            self.send_header('Cache-Control', 'private, no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            self.wfile.write(answer)

        do_GET = do_POST = _handle

    return ThreadingHTTPServer(('127.0.0.1', port), Handler)


def _remote(url, token, action, params, doc):
    target = urlsplit(url)
    require(target.hostname and not target.username and not target.password
            and not target.query and not target.fragment and target.path in ('', '/')
            and (target.scheme == 'https' or (target.scheme == 'http'
                 and target.hostname in ('127.0.0.1', 'localhost', '::1'))),
            'Укажите HTTPS-адрес каталога без пути. HTTP разрешён только локально.')
    transport = HTTPSConnection if target.scheme == 'https' else HTTPConnection
    connection = transport(target.hostname, target.port, timeout=20)
    try:
        path = API + action + ('?' + urlencode(params) if params else '')
        headers = {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'}
        connection.request('POST' if doc else 'GET', path, canonical(doc).encode() if doc else None, headers)
        response = connection.getresponse()
        data = response.read(MAX_RESPONSE + 1)
        if response.status != 200:
            message = {401: 'Требуется ключ.', 403: 'Доступ запрещён.',
                       409: 'Публикация устарела или номер уже занят.'}
            raise ValueError(f"Каталог HTTP {response.status}. {message.get(response.status, 'Проверьте запрос.')}")
        require(len(data) <= MAX_RESPONSE)
        result = parse_json(data)
        require('_exit' not in result)
        return result
    except HTTPException as exc:
        raise ValueError('Нет корректного ответа API каталога.') from exc
    finally:
        connection.close()


def _run(args):
    action = args.catalog_action
    if action == 'key':
        token = secrets.token_urlsafe(36)
        with os.fdopen(os.open(args.file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w') as stream:
            stream.write(token + '\n')
        return {'sha256': hashlib.sha256(token.encode()).hexdigest()}
    if action == 'serve':
        with server(args.config, args.db, args.port) as httpd:
            print(f'Atlas Catalog · http://127.0.0.1:{httpd.server_port}', file=sys.stderr, flush=True)
            return httpd.serve_forever()
    if action == 'preview':
        result = preview(load(args.scan), parse_json(Path(args.descriptor).read_bytes()),
                         load(args.evidence) if args.evidence else None)
        if args.output:
            save(args.output, result)
        return result
    token = (Path(args.token_file).read_text().strip() if args.token_file
             else os.environ.get('ATLAS_CATALOG_TOKEN'))
    require(isinstance(token, str) and 32 <= len(token) <= 160
            and token.replace('_', '').replace('-', '').isalnum() and token.isascii(),
            'Задайте --token-file или ATLAS_CATALOG_TOKEN.')
    doc = None
    params = {}
    if action == 'publish':
        doc = parse_json(Path(args.payload).read_bytes())
        validate_snapshot(doc)
    else:
        params = {k: vars(args)[k] for k in FILTERS if vars(args).get(k) is not None}
        if getattr(args, 'output', None):
            action = 'map'
    url = args.url or (None if args.config else os.environ.get('ATLAS_CATALOG_URL'))
    if url:
        require(not args.config and not args.db, 'Укажите --url либо локальные --config и --db.')
        result = _remote(url, token, action, params, doc)
    else:
        require(args.config and args.db, 'Укажите --url либо локальные --config и --db.')
        try:
            result = dispatch(args.config, args.db, token, action, params, doc)
        except sqlite3.Error as exc:
            raise ValueError('Нет доступа к хранилищу каталога.') from exc
    if action == 'map':
        save(args.output, result)
        return {'output': args.output, 'nodes': len(result['nodes']), 'partial': result['partial']}
    return result


def _connection(parser):
    parser.add_argument('--url', help='Адрес API каталога или ATLAS_CATALOG_URL')
    parser.add_argument('--token-file', help='Ключ доступа или ATLAS_CATALOG_TOKEN')
    parser.add_argument('--config', help='Локальный реестр полномочий')
    parser.add_argument('--db', help='Локальная БД SQLite')


def register(subparsers):
    catalog = subparsers.add_parser('catalog', help='Публикация разрешённых метаданных и API каталога')
    commands = catalog.add_subparsers(dest='catalog_action', required=True)
    create = commands.add_parser('key', help='Создать ключ и вывести его SHA-256')
    create.add_argument('file')
    check = commands.add_parser('preview', help='Проверить отправляемые поля без публикации')
    check.add_argument('scan')
    check.add_argument('--descriptor', required=True)
    check.add_argument('--evidence', help='atlas-evidence/1 для подтверждённого наблюдения')
    check.add_argument('--output', '-o')
    serve = commands.add_parser('serve', help='Запустить API на 127.0.0.1')
    serve.add_argument('--config', required=True)
    serve.add_argument('--db', required=True)
    serve.add_argument('--port', type=int, default=8320)
    send = commands.add_parser('publish', help='Передать проверенный снимок CI')
    send.add_argument('payload')
    _connection(send)
    catalog.set_defaults(run=_run)
    find = subparsers.add_parser('find', help='Поиск в доступных сервисах и библиотеках')
    kinds = find.add_subparsers(dest='catalog_action', required=True)
    for kind, title in (('services', 'Сервисы, команды и основания'), ('packages', 'Сводка по версиям'),
                        ('contracts', 'Публичные контракты без привязки к сервису')):
        cmd = kinds.add_parser(kind, help=title)
        _connection(cmd)
        choices = {'scope': ('runtime', 'tests', 'all'), 'mode': ('service', 'project'),
                   'evidence': ('candidate', 'path', 'observed')}
        for key in FILTERS:
            if kind != 'contracts' or key in ('owner', 'version', 'limit', 'offset'):
                cmd.add_argument('--' + key, choices=choices.get(key))
        if kind == 'services':
            cmd.add_argument('--output', '-o', help='Выгрузить карту этой страницы для atlas view')
        cmd.set_defaults(run=_run)
