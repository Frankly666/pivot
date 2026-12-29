"""Filesystem transactions and manifest formats for the standalone Registry v1 hub."""
from __future__ import annotations

import errno
import json
import logging
import os
import re
import shutil
import stat
import uuid
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from typing import Any

SLUG_RE = re.compile(r"[a-z][a-z0-9-]{1,39}")
MANIFEST = {"skill": "SKILL.md", "mcp": "manifest.json", "plugin": "plugin.yaml"}
LIMIT = 1024 * 1024
META_KEYS = ("name", "version", "publisher", "category", "summary", "access_tier", "permissions", "added_at", "verified")
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
LOG = logging.getLogger(__name__)


def _scalar(raw: str) -> Any:
    val = raw.strip()
    if val.lower() in {"true", "false", "null"}:
        return json.loads(val.lower())
    if val.startswith(('"', '[', '{')) or re.fullmatch(r"-?\d+(?:\.\d+)?", val):
        try:
            return json.loads(val)
        except ValueError:
            if val.startswith(('[', '{')) and val[-1] == {'[': ']', '{': '}'}[val[0]]:
                # Accept flat flow collections of plain scalars used by Pivot manifests.
                entries = val[1:-1].split(',')
                if any(c in val[1:-1] for c in "[]{}\"'"):
                    raise ValueError("unsupported flow collection") from None
                if val[0] == '[':
                    return [_scalar(x) for x in entries]
                return {k.strip(): _scalar(v) for k, v in (_pair(x) for x in entries)}
            raise ValueError("invalid scalar") from None
    if val.startswith("'"):
        if len(val) < 2 or not val.endswith("'"):
            raise ValueError("unclosed YAML string")
        return val[1:-1].replace("''", "'")
    if val.startswith(('&', '*', '!', '|', '>')):
        raise ValueError("unsupported YAML scalar")
    return None if val in {"~", ""} else val


def _pair(text: str) -> tuple[str, str]:
    match = re.fullmatch(r"(.+?):(?:\s+(.*)|$)", text.strip())
    if not match:
        raise ValueError("invalid YAML mapping")
    return match[1], match[2] or ""


def _sequence(text: str) -> bool:
    return text == "-" or text.startswith("- ")


def _yaml_block(lines, i, indent):
    sequence = _sequence(lines[i][1])
    result = [] if sequence else {}
    while i < len(lines) and lines[i][0] == indent and _sequence(lines[i][1]) == sequence:
        _, line = lines[i]
        i += 1
        if sequence:
            value = line[1:].strip()
            if re.match(r"^[^'\"\[{].*?:(?:\s|$)", value):
                i -= 1
                child_indent = indent + line.index(value, 1)
                lines[i] = (child_indent, value)
                child, i = _yaml_block(lines, i, child_indent)
                result.append(child)
                continue
        else:
            key, value = _pair(line)
            key = str(_scalar(key))
            if key in result:
                raise ValueError("duplicate YAML key")
        child = _scalar(value)
        if not value and i < len(lines):
            ci, text = lines[i]
            if ci > indent or (not sequence and ci == indent and _sequence(text)):
                child, i = _yaml_block(lines, i, ci)
        if sequence:
            result.append(child)
        else:
            result[key] = child
    return result, i


def _parse_yaml_subset(text: str) -> dict:
    if text.lstrip().startswith("{"):
        return json.loads(text)
    lines = []
    # Consume quoted strings as units so a comment inside a string stays intact.
    tokens = re.compile(r'''"(?:\\.|[^"\\])*"|'(?:''|[^'])*'|(?<!\S)#.*''')
    for raw in text.splitlines():
        line = tokens.sub(lambda m: "" if m[0].startswith("#") else m[0], raw).rstrip()
        if line.strip() and line.strip() not in {"---", "..."}:
            lines.append((len(line) - len(line.lstrip(" ")), line.lstrip(" ")))
    result, end = _yaml_block(lines, 0, lines[0][0]) if lines else ({}, 0)
    if end != len(lines) or not isinstance(result, dict):
        raise ValueError("invalid YAML document")
    return result


def _load_yaml(text: str) -> dict:
    return _parse_yaml_subset(text)


def identity(kind, slug):
    if not isinstance(kind, str) or kind not in MANIFEST or not isinstance(slug, str) or not SLUG_RE.fullmatch(slug):
        raise ValueError("invalid_identity")
    return kind, slug


def safe_path(name: str) -> Path:
    if not isinstance(name, str) or '\\' in name or '\0' in name or PureWindowsPath(name).drive:
        raise ValueError("invalid_path")
    parts = name.split('/')
    if any(not p or p.startswith('.') or p.lower().endswith('.py') or p.casefold() == 'marketplace-tokens.json' for p in parts):
        raise ValueError("invalid_path")
    return Path(*parts)


@contextmanager
def directory(root, parts=(), *, create=False):
    """Pin each traversed directory and refuse links, including the catalog root itself."""
    if isinstance(root, int):
        fd = os.dup(root)
    else:
        path = Path(root)
        fd = os.open(path.anchor or '.', DIR_FLAGS)
        components = path.parts[1:] if path.anchor else path.parts
        parts = (*components, *parts)
    try:
        for part in parts:
            try:
                child = os.open(part, DIR_FLAGS, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                try:
                    os.mkdir(part, dir_fd=fd)
                except FileExistsError:
                    pass  # Reopen the competing entry with O_NOFOLLOW.
                child = os.open(part, DIR_FLAGS, dir_fd=fd)
            except OSError as exc:
                if exc.errno == errno.ELOOP:
                    raise NotADirectoryError(errno.ENOTDIR, 'directory symlink refused') from exc
                raise
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def read_file(root, parts, limit: int | None = LIMIT) -> bytes:
    with directory(root, parts[:-1]) as parent:
        fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or (limit is not None and info.st_size > limit):
                raise ValueError("invalid_file")
            with os.fdopen(fd, 'rb', closefd=False) as stream:
                if limit is None:
                    return stream.read()
                data = stream.read(limit + 1)
                if len(data) > limit:
                    raise ValueError("content_too_large")
                return data
        finally:
            os.close(fd)


def metadata(root, kind, slug):
    try:
        raw = json.loads(read_file(root, ('.meta', kind, slug + '.json')))
    except FileNotFoundError:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("invalid_metadata")
    return {k: raw[k] for k in META_KEYS if k in raw}


def _parse_frontmatter(text):
    values = {}
    if text.startswith('---'):
        for line in text.splitlines()[1:40]:
            if line.strip() == '---':
                break
            key, sep, val = line.partition(':')
            if sep and key.strip() in {'name', 'description'}:
                values[key.strip()] = val.strip().strip("\"'")
    return values.get('name', ''), values.get('description', '')


def _plugin_files(folder, remaining):
    files = {}
    for path, dirs, names, fd in os.fwalk('.', dir_fd=folder, onerror=_raise_oserror):
        for name in dirs:
            safe_path(name)
            if stat.S_ISLNK(os.stat(name, dir_fd=fd, follow_symlinks=False).st_mode):
                raise ValueError('symlink_in_plugin')
        for name in names:
            safe_path(name)
            rel = (Path(path) / name).as_posix()
            if rel != 'plugin.yaml':
                data = read_file(fd, (name,), remaining)
                remaining -= len(data)
                files[rel] = data.decode()
    return files


def read_record(root, kind, slug, public_base):
    name = MANIFEST[kind]
    with directory(root, (kind + 's', slug)) as folder:
        data = read_file(folder, (name,))
        if kind == 'skill':
            text = data.decode()
            title, summary = _parse_frontmatter(text)
            raw = dict(name=title or slug, summary=summary, content=text, category='coding')
        elif kind == 'mcp':
            raw = json.loads(data)
            if not isinstance(raw, dict):
                raise ValueError('invalid_mcp')
        else:
            manifest = _load_yaml(data.decode())
            if not isinstance(manifest, dict):
                raise ValueError('invalid_plugin')
            raw = dict(name=slug, version=manifest.get('version'), summary=manifest.get('summary'),
                       access_tier=manifest.get('access'), plugin_yaml=manifest, category='coding',
                       files=_plugin_files(folder, LIMIT - len(data)))
    base = public_base.rstrip('/')
    raw.setdefault('source_url', f'{base}/v1/raw/{kind}/{slug}/{name}' if base else '')
    return dict(raw, **metadata(root, kind, slug), kind=kind, slug=slug)


def _json_text(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + '\n'


def package(body):
    if not isinstance(body, dict):
        raise ValueError("invalid_payload")
    kind, slug = identity(body.get('kind'), body.get('slug'))
    meta = {k: body[k] for k in META_KEYS if k in body}
    for key, value in meta.items():
        if key == 'permissions' and isinstance(value, list) and all(isinstance(v, str) for v in value):
            continue
        if key == 'verified' and isinstance(value, bool):
            continue
        if key in {'verified', 'permissions'} or not isinstance(value, str):
            raise ValueError("invalid_metadata")
    meta.setdefault('added_at', datetime.now(timezone.utc).isoformat())
    meta.setdefault('verified', False)
    files = body.get('files', {})
    if not isinstance(files, dict) or (files and kind != 'plugin'):
        raise ValueError("invalid_files")
    assets = {}
    for name, value in files.items():
        path = safe_path(name)
        if path.parts[0].casefold() == 'plugin.yaml' or not isinstance(value, str):
            raise ValueError("invalid_plugin_file")
        assets[path] = value
    if kind == 'skill':
        content = body.get('content')
        if not isinstance(content, str) or not content.strip():
            raise ValueError("empty_skill")
    elif kind == 'mcp':
        spec = body.get('mcp') or body.get('mcpServers')
        if not isinstance(spec, dict) or not spec:
            raise ValueError("empty_mcp")
        fields = dict(name=slug, version='1.0.0', publisher='pivot-hub', category='integration',
                      summary='', access_tier='readonly', permissions=[])
        fields.update({key: meta[key] for key in fields if key in meta})
        keys = {k for s in spec.values() if isinstance(s, dict) for tag in ('env', 'headers')
                if isinstance(s.get(tag), dict) for k in s[tag]}
        for server in spec.values():
            if isinstance(server, dict):
                for field in ('env', 'headers'):
                    if isinstance(server.get(field), dict):
                        server[field] = dict.fromkeys(server[field], '')
        content = _json_text(dict(fields, kind=kind, slug=slug, mcp=spec, env_keys=sorted(keys)))
    else:
        manifest = body.get('plugin_yaml')
        if isinstance(manifest, str):
            manifest = _load_yaml(manifest)
        if not isinstance(manifest, dict) or manifest.get('apiVersion') != 'pivot.plugin/v1' or manifest.get('name') != slug:
            raise ValueError("invalid_plugin")
        content = _json_text(manifest)
    assets[Path(MANIFEST[kind])] = content
    if sum(len(v.encode()) for v in assets.values()) > LIMIT:
        raise ValueError("content_too_large")
    return kind, slug, assets, meta


def _write_file(root, path, text):
    with directory(root, path.parts[:-1], create=True) as parent:
        fd = os.open(path.name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644, dir_fd=parent)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(text.encode())


def _raise_oserror(error):
    raise error


def _existing(parent, name, *, folder):
    if parent is None:
        return False
    try:
        mode = os.stat(name, dir_fd=parent, follow_symlinks=False).st_mode
    except FileNotFoundError:
        return False
    if not (stat.S_ISDIR(mode) if folder else stat.S_ISREG(mode)):
        raise ValueError("unsafe_existing_entry")
    if folder:
        with directory(parent, (name,)) as fd:
            for _, dirs, files, parent_fd in os.fwalk('.', dir_fd=fd, onerror=_raise_oserror):
                if any(stat.S_ISLNK(os.stat(n, dir_fd=parent_fd, follow_symlinks=False).st_mode) for n in dirs + files):
                    raise ValueError("unsafe_existing_entry")
    return True


def _move(stack, src, dst, src_fd, dst_fd):
    os.replace(src, dst, src_dir_fd=src_fd, dst_dir_fd=dst_fd)
    stack.callback(os.replace, dst, src, src_dir_fd=dst_fd, dst_dir_fd=src_fd)


def change(data_dir, kind, slug, assets=None, meta=None, read_item=None):
    """Replace or retire an asset and sidecar together while the HTTP catalog lock is held."""
    identity(kind, slug)
    put = assets is not None
    with ExitStack() as opened:
        try:
            root = opened.enter_context(directory(data_dir, create=put))
        except FileNotFoundError:
            if put:
                raise
            return False
        parents = []
        for parts in ((kind + 's',), ('.meta', kind)):
            try:
                parents.append(opened.enter_context(directory(root, parts, create=put)))
            except FileNotFoundError:
                parents.append(None)
        parent, side = parents
        side_name = slug + '.json'
        old = _existing(parent, slug, folder=True)
        old_meta = _existing(side, side_name, folder=False)
        if not (put or old or old_meta):
            return False
        work_parent = parent if parent is not None else side
        tmp = '.hub-' + uuid.uuid4().hex
        os.mkdir(tmp, 0o700, dir_fd=work_parent)
        with directory(work_parent, (tmp,)) as stage:
            cleanup = False
            try:
                if put:
                    for path, text in assets.items():
                        _write_file(stage, Path('new') / path, text)
                    _write_file(stage, Path('meta'), _json_text(meta))
                with ExitStack() as undo:
                    if old:
                        _move(undo, slug, 'old', parent, stage)
                    if old_meta:
                        _move(undo, side_name, 'old-meta', side, stage)
                    if put:
                        _move(undo, 'new', slug, stage, parent)
                        _move(undo, 'meta', side_name, stage, side)
                    result = read_item(root, kind, slug) if put and read_item else True
                    undo.pop_all()
                cleanup = True
                return result
            finally:
                # Preserve the last good copy if even the rollback rename failed.
                if cleanup or not {'old', 'old-meta'}.intersection(os.listdir(stage)):
                    try:
                        shutil.rmtree(tmp, dir_fd=work_parent)
                    except OSError:
                        LOG.warning('Could not remove a retired catalog staging directory')
                else:
                    LOG.error('Catalog rollback needs operator recovery in %s', tmp)
