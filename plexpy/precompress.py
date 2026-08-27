# -*- coding: utf-8 -*-

#  This file is part of Tautulli.
#
#  Tautulli is free software: you can redistribute it and/or modify
#  it under the terms of the GNU General Public License as published by
#  the Free Software Foundation, either version 3 of the License, or
#  (at your option) any later version.
#
#  Tautulli is distributed in the hope that it will be useful,
#  but WITHOUT ANY WARRANTY; without even the implied warranty of
#  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#  GNU General Public License for more details.
#
#  You should have received a copy of the GNU General Public License
#  along with Tautulli.  If not, see <http://www.gnu.org/licenses/>.

"""Precompressed static asset support.

At web server start, compressible static assets (css/js/svg) are compressed
once at maximum compression level into an asset cache under the data
directory: Brotli (quality 11) when the optional ``brotli`` package is
available, and gzip (level 9) always. A CherryPy ``before_finalize`` tool then
serves the precompressed sibling instead of the plain file whenever the
client accepts the encoding, replacing per-request gzip compression of static
files with better-compressed, zero-CPU responses.
"""

import gzip as gzip_module
import os

import cherrypy

try:
    import brotli
except ImportError:
    brotli = None

import plexpy
from plexpy import logger

COMPRESSIBLE_EXTENSIONS = ('.css', '.js', '.svg', '.json', '.map')
ASSET_CACHE_DIR = 'asset_cache'


def _cache_root():
    return os.path.join(plexpy.DATA_DIR, ASSET_CACHE_DIR)


def precompress_static_assets(static_dirs):
    """Generate .br/.gz siblings for compressible assets in the given dirs.

    ``static_dirs`` is a mapping of url section -> absolute source directory.
    Siblings are only (re)generated when missing or older than the source.
    """
    count = 0
    for section, source_dir in static_dirs.items():
        for dirpath, __, filenames in os.walk(source_dir):
            for filename in filenames:
                if not filename.lower().endswith(COMPRESSIBLE_EXTENSIONS):
                    continue
                source = os.path.join(dirpath, filename)
                rel = os.path.relpath(source, source_dir)
                cache_base = os.path.join(_cache_root(), section.strip('/'), rel)
                try:
                    count += _compress_file(source, cache_base)
                except OSError as e:
                    logger.warn("Tautulli WebStart :: Failed to precompress asset %s: %s", source, e)
    if count:
        logger.info("Tautulli WebStart :: Precompressed %d static assets into the asset cache%s.",
                    count, '' if brotli else ' (brotli not available, gzip only)')


def _compress_file(source, cache_base):
    source_mtime = os.path.getmtime(source)
    targets = [('.gz', lambda data: gzip_module.compress(data, compresslevel=9, mtime=0))]
    if brotli:
        targets.append(('.br', lambda data: brotli.compress(data, quality=11)))

    data = None
    count = 0
    for suffix, compressor in targets:
        target = cache_base + suffix
        if os.path.isfile(target) and os.path.getmtime(target) >= source_mtime:
            continue
        if data is None:
            with open(source, 'rb') as f:
                data = f.read()
        compressed = compressor(data)
        if len(compressed) >= len(data):
            continue
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, 'wb') as f:
            f.write(compressed)
        os.utime(target, (source_mtime, source_mtime))
        count += 1
    return count


def build_js_bundle(source_dir, files, name='bundle.js'):
    """Concatenate small always-loaded scripts into one cached bundle.

    The bundle (and its precompressed siblings) live in the asset cache and
    are rebuilt at startup whenever any source file is newer.
    """
    sources = [os.path.join(source_dir, f) for f in files]
    target = os.path.join(_cache_root(), 'js', name)
    try:
        newest = max(os.path.getmtime(s) for s in sources)
        if not os.path.isfile(target) or os.path.getmtime(target) < newest:
            parts = []
            for source in sources:
                with open(source, 'rb') as f:
                    parts.append(f.read())
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, 'wb') as f:
                f.write(b'\n;\n'.join(parts))
            os.utime(target, (newest, newest))
            logger.info("Tautulli WebStart :: Bundled %d scripts into %s.", len(sources), name)
        _compress_file(target, target)
    except OSError as e:
        logger.warn("Tautulli WebStart :: Failed to build script bundle: %s", e)
        return False
    return True


def _accepted_encodings():
    """The precompressed encodings the client accepts, best first."""
    try:
        acceptable = cherrypy.serving.request.headers.elements('Accept-Encoding')
    except ValueError:
        return []
    encodings = []
    for coding in acceptable:
        if coding.qvalue > 0:
            if coding.value == 'br':
                encodings.append(('br', '.br'))
            elif coding.value in ('gzip', 'x-gzip'):
                encodings.append(('gzip', '.gz'))
    # Prefer brotli when both are acceptable.
    encodings.sort(key=lambda e: e[0] != 'br')
    return encodings


def serve_precompressed(root='', dir=''):
    """``before_finalize`` tool: swap a static response for its precompressed sibling."""
    request = cherrypy.serving.request
    response = cherrypy.serving.response

    if request.method != 'GET':
        return
    status = str(response.status or '200')
    if not status.startswith('200'):
        return

    path_info = request.path_info
    # path_info is '/<section>/<rel path>' for a staticdir-served route.
    parts = path_info.lstrip('/').split('/', 1)
    if len(parts) != 2 or not parts[1]:
        return
    section, rel = parts
    rel = os.path.normpath(rel)
    if rel.startswith(('..', os.sep)) or os.path.isabs(rel):
        return
    if not rel.lower().endswith(COMPRESSIBLE_EXTENSIONS):
        return

    source = os.path.join(root, dir, rel)
    if not os.path.isfile(source):
        return
    source_mtime = os.path.getmtime(source)

    response.headers['Vary'] = 'Accept-Encoding'

    for encoding, suffix in _accepted_encodings():
        target = os.path.join(_cache_root(), section, rel) + suffix
        if not os.path.isfile(target) or os.path.getmtime(target) < source_mtime:
            continue
        response.body = open(target, 'rb')
        response.headers['Content-Encoding'] = encoding
        response.headers['Content-Length'] = os.path.getsize(target)
        return
