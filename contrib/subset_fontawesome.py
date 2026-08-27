#!/usr/bin/env python3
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

"""Subset the bundled Font Awesome webfonts to the glyphs Tautulli uses.

The full solid webfont is ~60KB (woff2) but Tautulli references only around
a hundred icons, so the shipped fonts are regenerated as subsets containing
just those glyphs. Run this after adding new icon classes (or updating Font
Awesome) to regenerate the woff2/woff/ttf files from full upstream TTFs:

    python3 contrib/subset_fontawesome.py path/to/full/fa-solid-900.ttf \
        path/to/full/fa-brands-400.ttf path/to/full/fa-regular-400.ttf

Requires: pip install fonttools brotli
"""

import glob
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INTERFACES = os.path.join(ROOT, 'data', 'interfaces')
CSS_DIR = os.path.join(INTERFACES, 'default', 'css')
FONT_DIR = os.path.join(INTERFACES, 'default', 'fonts', 'font-awesome')


def used_codepoints():
    """Every Font Awesome codepoint referenced by templates, JS, python or CSS."""
    used_names = set()
    for pattern in (os.path.join(INTERFACES, '**', '*.html'),
                    os.path.join(INTERFACES, '**', '*.js'),
                    os.path.join(ROOT, 'plexpy', '**', '*.py')):
        for path in glob.glob(pattern, recursive=True):
            with open(path, encoding='utf-8', errors='ignore') as f:
                used_names.update(re.findall(r'fa-[a-z0-9-]+', f.read()))

    codepoints = set()
    name_map = {}
    for css_name in ('font-awesome.all.min.css', 'font-awesome.v4-shims.min.css'):
        with open(os.path.join(CSS_DIR, css_name), encoding='utf-8') as f:
            css = f.read()
        for m in re.finditer(r'\.((?:fa|fab|far|fas)[.\w-]*?)(?::before|::before)\s*\{\s*content:\s*"\\([0-9a-fA-F]+)"', css):
            for name in re.findall(r'fa-[a-z0-9-]+', m.group(1)):
                name_map.setdefault(name, set()).add(int(m.group(2), 16))
    for name in used_names:
        codepoints.update(name_map.get(name, ()))

    # Glyphs referenced directly from other stylesheets.
    for path in glob.glob(os.path.join(CSS_DIR, '*.css')):
        if 'font-awesome' in os.path.basename(path):
            continue
        with open(path, encoding='utf-8', errors='ignore') as f:
            css = f.read()
        for m in re.finditer(r'content:\s*["\']\\([0-9a-fA-F]{4,6})["\']', css):
            codepoints.add(int(m.group(1), 16))

    return codepoints


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    unicodes = ','.join('U+%04X' % cp for cp in sorted(used_codepoints()))
    print('Subsetting to %d codepoints' % len(unicodes.split(',')))

    for source in sys.argv[1:]:
        base = os.path.splitext(os.path.basename(source))[0]
        for flavor, ext in ((None, '.ttf'), ('woff', '.woff'), ('woff2', '.woff2')):
            out = os.path.join(FONT_DIR, base + ext)
            cmd = ['pyftsubset', source, '--unicodes=' + unicodes, '--output-file=' + out]
            if flavor:
                cmd.append('--flavor=' + flavor)
            subprocess.check_call(cmd)
            print('wrote %s (%d bytes)' % (out, os.path.getsize(out)))


if __name__ == '__main__':
    main()
