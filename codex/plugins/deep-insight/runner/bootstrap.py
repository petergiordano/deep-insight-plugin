"""Deep Insight bootstrap (SPEC-DI-08 6A.1): run the runner package that sits beside this file.

bin/deep-insight starts this with `python3 -I -B` (or `py -3` or `python` on Windows, W10), so sys.path
holds only the standard library. This puts this file's own folder (<plugin>/runner) first and calls the
CLI. Standard library only.
"""
import sys

if sys.version_info < (3, 9):
    if sys.platform == 'win32':
        hint = 'Install Python 3.9 or newer from python.org and tick "Add python.exe to PATH".'
    elif sys.platform == 'darwin':
        hint = 'Install Apple\'s Command Line Tools (xcode-select --install).'
    else:
        hint = 'Install Python 3.9 or newer with your package manager.'
    sys.stderr.write('deep-insight needs Python 3.9 or newer; this python3 is %d.%d. %s\n'
                     % (sys.version_info[0], sys.version_info[1], hint))
    sys.exit(4)

import os  # noqa: E402  (standard library; safe under -I)

# W10: -I ignores PYTHONIOENCODING, and a Windows console may be cp1252; print UTF-8 so a path or a
# quote outside the code page can't crash a print. A stream that is already UTF-8 is left alone.
for _stream in (sys.stdout, sys.stderr):
    if (getattr(_stream, 'encoding', None) or '').lower().replace('-', '') != 'utf8' and hasattr(_stream, 'reconfigure'):
        try:
            _stream.reconfigure(encoding='utf-8', errors='replace')
        except (ValueError, OSError):
            pass

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import deep_insight_runner  # noqa: E402

from deep_insight_runner import cli
sys.exit(cli.main(codex_only=True))
