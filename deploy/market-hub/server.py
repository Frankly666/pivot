#!/usr/bin/env python3
"""Standalone Registry v1 Marketplace Hub (Python 3.12 standard library)."""
from __future__ import annotations

import errno
import hashlib
import hmac
import importlib.util
import json
import logging
import os
import re
import stat
import threading
from datetime import datetime, timezone
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

# Also support loading this standalone script by file location, without changing sys.path.
_spec = importlib.util.spec_from_file_location('hub_store', Path(__file__).with_name('hub_store.py'))
store = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(store)
_load_yaml = store._load_yaml
_parse_yaml_subset = store._parse_yaml_subset
_LOCK = threading.Lock()
_CACHE = None
LOG = logging.getLogger(__name__)
INVALID = (OSError, ValueError, TypeError, RecursionError)


def _normalize(raw, publisher):
    kind, slug = store.identity(raw.get('kind'), raw.get('slug') or raw.get('name'))
    item = dict(kind=kind, slug=slug, id=str(raw.get('id') or f'{publisher}/{slug}'),
                name=str(raw.get('name') or slug)[:60], version=str(raw.get('version') or '1.0.0')[:32],
                publisher=str(raw.get('publisher') or publisher)[:40], verified=bool(raw.get('verified', True)),
                category=str(raw.get('category') or 'integration')[:32], featured=bool(raw.get('featured', False)),
                summary=str(raw.get('summary') or '')[:200], access_tier=str(raw.get('access_tier') or 'readonly'),
                permissions=list(raw.get('permissions') or []), env_keys=list(raw.get('env_keys') or []),
                source_url=str(raw.get('source_url') or ''), added_at=str(raw.get('added_at') or ''))
    # Disk-managed metadata must also be representable in UTF-8 registry responses.
    json.dumps(item, ensure_ascii=False, allow_nan=False).encode()
    if kind == 'skill':
        payload = item['content'] = raw.get('content')
        if not isinstance(payload, str) or not payload.strip():
            raise ValueError('empty_skill')
    elif kind == 'mcp':
        payload = item['mcp'] = raw.get('mcp') or raw.get('mcpServers')
        if not isinstance(payload, dict) or not payload:
            raise ValueError('empty_mcp')
    else:
        manifest, files = raw.get('plugin_yaml'), raw.get('files', {})
        if not isinstance(manifest, dict) or manifest.get('apiVersion') != 'pivot.plugin/v1' or manifest.get('name') != slug:
            raise ValueError('invalid_plugin')
        if not isinstance(files, dict) or any(store.safe_path(k).parts[0].casefold() == 'plugin.yaml'
                                              or not isinstance(v, str) for k, v in files.items()):
            raise ValueError('invalid_files')
        payload = {'plugin_yaml': manifest, 'files': files}
        item.update(payload)
    data = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    item['sha256'] = raw.get('sha256') or hashlib.sha256(data).hexdigest()
    if not re.fullmatch(r'[a-f0-9]{64}', item['sha256']):
        raise ValueError('invalid_digest')
    return item


def _read_item(root, kind, slug, *, public_base):
    return _normalize(store.read_record(root, kind, slug, public_base), 'pivot-hub')


def _catalog_rows(root, public_base):
    for kind in store.MANIFEST:
        try:
            with store.directory(root, (kind + 's',)) as fd:
                slugs = sorted(os.listdir(fd))
        except OSError:
            continue
        for slug in slugs:
            if store.SLUG_RE.fullmatch(slug):
                try:
                    yield _read_item(root, kind, slug, public_base=public_base)
                except INVALID:
                    LOG.debug('Skipping unreadable %s catalog entry', kind)
    try:
        data = json.loads(store.read_file(root, ('extra-index.json',), None))
        rows = data.get('items') if isinstance(data, dict) else data
        for raw in rows or []:
            if isinstance(raw, dict):
                try:
                    yield _normalize(raw, 'community')
                except INVALID:
                    LOG.debug('Skipping invalid extra-index item')
    except FileNotFoundError:
        return
    except INVALID:
        LOG.debug('Skipping unreadable extra-index')


def _scan_catalog(data_dir, hub_name, public_base):
    items = {}
    try:
        with store.directory(data_dir) as root:
            for item in _catalog_rows(root, public_base):
                items[item['kind'], item['id']] = item
    except (FileNotFoundError, NotADirectoryError):
        LOG.debug('Catalog directory unavailable')
    return dict(registry_version='registry/v1', schema_version=1, hub_name=hub_name,
                generated_at=datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                items=sorted(items.values(), key=lambda it: it['id']))


def _fingerprint(data_dir):
    entries = []
    try:
        with store.directory(data_dir) as root:
            for path, dirs, files, fd in os.fwalk('.', dir_fd=root):
                dirs[:] = [n for n in dirs if not n.startswith('.') or (path == '.' and n == '.meta')]
                for name in dirs + files:
                    if name.startswith('.') and (path != '.' or name != '.meta'):
                        continue
                    try:
                        st = os.stat(name, dir_fd=fd, follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    if not stat.S_ISDIR(st.st_mode):
                        entries.append((path, name, st.st_mtime_ns, st.st_ctime_ns, st.st_size, st.st_ino))
    except (FileNotFoundError, NotADirectoryError):
        LOG.debug('Catalog directory unavailable')
    return tuple(sorted(entries))


def get_catalog(data_dir, hub_name, public_base):
    global _CACHE
    with _LOCK:
        fp = (data_dir, hub_name, public_base, _fingerprint(data_dir))
        if _CACHE is None or _CACHE[0] != fp:
            index = _scan_catalog(data_dir, hub_name, public_base)
            body = json.dumps(index, ensure_ascii=False, indent=2).encode()
            etag = '"' + hashlib.sha256(body).hexdigest()[:24] + '"'
            _CACHE = (fp, index, body, etag)
        return _CACHE[1:]


def _publish_key():
    creds = os.getenv('CREDENTIALS_DIRECTORY')
    for path in (Path(creds) / 'publish_key' if creds else None, os.getenv('HUB_PUBLISH_TOKEN_FILE')):
        if path:
            try:
                value = Path(path).read_text(encoding='utf-8').strip()
                if value:
                    return value
            except FileNotFoundError:
                continue
            except (OSError, UnicodeError):
                LOG.warning('Publish credential is unreadable')
                return ''
    return os.getenv('HUB_PUBLISH_TOKEN', '').strip()


def _invalid_number(value):
    raise ValueError('invalid_json_number')


def _search(items, query):
    qs = parse_qs(query)
    q, kind, category = (qs.get(k, [''])[0].strip().lower() for k in ('q', 'kind', 'category'))
    return [it for it in items if kind in {'', 'all', it['kind']}
            and category in {'', 'all', it['category'].lower()}
            and q in f"{it['name']} {it['slug']} {it['summary']} {it['publisher']}".lower()]


class HubHandler(BaseHTTPRequestHandler):
    def _send_bytes(self, status, body, content_type, etag=None):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        if status != 304:
            self.send_header('Content-Length', str(len(body)))
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('X-Content-Type-Options', 'nosniff')
        cache = 'public, no-cache' if self.command == 'GET' and status in {200, 304} else 'no-store'
        self.send_header('Cache-Control', cache)
        if etag:
            self.send_header('ETag', etag)
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _json(self, status, payload):
        self._send_bytes(status, json.dumps(payload, ensure_ascii=False).encode(), 'application/json; charset=utf-8')

    def _error(self, status, message):
        self._json(status, {'error': message})

    def do_OPTIONS(self):  # noqa: N802
        self.send_response(204)
        self.send_header('Access-Control-Allow-Origin', '*')
        self.send_header('Access-Control-Allow-Methods', 'GET, POST, DELETE, OPTIONS')
        self.send_header('Access-Control-Allow-Headers', 'Authorization, Content-Type')
        self.end_headers()

    def _raw(self, path):
        try:
            kind, slug, name = unquote(path).split('/', 2)
            store.identity(kind, slug)
            rel = store.safe_path(name)
        except ValueError:
            return self._error(400, 'invalid_path')
        try:
            with _LOCK:
                data = store.read_file(self.data_dir, (kind + 's', slug, *rel.parts))
        except (OSError, ValueError):
            return self._error(404, 'not_found')
        ctype = 'application/json' if rel.suffix == '.json' else 'text/plain'
        self._send_bytes(200, data, ctype + '; charset=utf-8')

    def do_GET(self):  # noqa: N802
        parsed = urlsplit(self.path)
        path = parsed.path
        if path.startswith('/v1/raw/'):
            return self._raw(path.removeprefix('/v1/raw/'))
        index, body, etag = get_catalog(self.data_dir, self.hub_name, self.public_base)
        if path in {'/', '/v1/health'}:
            return self._json(200, dict(ok=True, service='pivot-market-hub', registry_version='registry/v1',
                                        schema_version=1, hub_name=self.hub_name, items=len(index['items']), etag=etag))
        if path == '/v1/index.json':
            cached = self.headers.get('If-None-Match') == etag
            return self._send_bytes(304 if cached else 200, b'' if cached else body, 'application/json; charset=utf-8', etag)
        if path == '/v1/search':
            return self._json(200, dict(registry_version='registry/v1', items=_search(index['items'], parsed.query)))
        if path.startswith('/v1/items/'):
            slug = unquote(path.removeprefix('/v1/items/')).strip('/')
            for item in index['items']:
                if item['slug'] == slug:
                    return self._json(200, item)
        self._error(404, 'not_found')

    def _authorized(self):
        key = _publish_key() if self.publish_token is None else self.publish_token.strip()
        if not key:
            self._error(403, 'publish_disabled')
            return False
        values = self.headers.get_all('Authorization', [])
        scheme, _, value = values[0].partition(' ') if len(values) == 1 else ('', '', '')
        if scheme.lower() != 'bearer' or not hmac.compare_digest(value.encode(), key.encode()):
            self._error(401, 'unauthorized')
            return False
        return True

    def do_POST(self):  # noqa: N802
        if urlsplit(self.path).path != '/v1/publish':
            return self._error(404, 'not_found')
        if not self._authorized():
            return
        lengths = self.headers.get_all('Content-Length', [])
        if self.headers.get('Transfer-Encoding') or len(lengths) != 1 or not re.fullmatch('[0-9]+', lengths[0]):
            return self._error(400, 'invalid_length')
        length = lengths[0].lstrip('0') or '0'
        if len(length) > 7 or int(length) > store.LIMIT:
            return self._error(413, 'body_too_large')
        try:
            data = self.rfile.read(int(length))
            if len(data) != int(length):
                raise ValueError('incomplete_body')
            body = json.loads(data.decode(), parse_constant=_invalid_number)
        except (ValueError, RecursionError):
            return self._error(400, 'invalid_json')
        try:
            args = store.package(body)
        except (TypeError, ValueError, RecursionError) as exc:
            if str(exc) == 'content_too_large':
                return self._error(413, 'content_too_large')
            return self._error(422, 'invalid_payload')
        self._change(*args)

    def do_DELETE(self):  # noqa: N802
        path = urlsplit(self.path).path
        if not path.startswith('/v1/items/'):
            return self._error(404, 'not_found')
        if not self._authorized():
            return
        try:
            kind, slug = unquote(path.removeprefix('/v1/items/')).split('/')
            store.identity(kind, slug)
        except ValueError:
            return self._error(422, 'invalid_identity')
        self._change(kind, slug)

    def _change(self, kind, slug, assets=None, meta=None):
        global _CACHE
        try:
            with _LOCK:
                result = store.change(self.data_dir, kind, slug, assets, meta, partial(_read_item, public_base=self.public_base))
                _CACHE = None
        except (ValueError, TypeError, RecursionError):
            return self._error(422, 'invalid_entry')
        except OSError as exc:
            if exc.errno in {errno.ENOTDIR, errno.ELOOP, errno.EEXIST, errno.EISDIR, errno.ENAMETOOLONG}:
                return self._error(422, 'invalid_path')
            LOG.error('Catalog transaction failed (errno %s)', exc.errno)
            return self._error(500, 'storage_error')
        if assets is not None:
            return self._json(201, dict(ok=True, item=result))
        self._json(200, dict(ok=True, kind=kind, slug=slug, deleted=result))

    def log_message(self, fmt, *args):
        # Never log client-controlled request lines, URLs, headers or exception text.
        LOG.debug('Handled registry HTTP request')


def make_handler(data_dir, hub_name, public_base, *, publish_token=None):
    class Handler(HubHandler):
        pass

    Handler.data_dir = Path(data_dir)
    Handler.hub_name = hub_name
    Handler.public_base = public_base
    Handler.publish_token = publish_token
    return Handler


def main() -> int:
    bind = os.getenv('HUB_BIND', '127.0.0.1')
    port = int(os.getenv('HUB_PORT', '18790'))
    data_dir = Path(os.getenv('HUB_DATA_DIR', '/srv/pivot-market-hub/catalog'))
    handler = make_handler(data_dir, os.getenv('HUB_NAME', 'Pivot 独立商城 Hub'), os.getenv('HUB_PUBLIC_BASE', ''))
    with ThreadingHTTPServer((bind, port), handler) as server:
        print(f'[market-hub] listening on {bind}:{port}', flush=True)
        server.serve_forever()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
