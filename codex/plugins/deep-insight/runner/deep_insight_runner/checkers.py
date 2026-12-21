"""The skill's own checkers, run unchanged as subprocesses, and the receipts.md adapter (spec 2 steps 4-5).

`check_batch.py` merges a batch's attempts; exit 1 means "no attempt accepted" only when the merged
file exists, otherwise it is an infrastructure failure (spec 1.5). `check_quotes.py` prints the
Receipts table; receipts.md keeps that output unchanged, and `parse_receipts` reads it back
(escaped `\\|` inside cells, quotes trimmed to 160 characters for display), joined to the full
quotes by id.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, List

from .contracts import InfraFailure

COLUMNS = ('quote id', 'pass', 'document', 'quote', 'link', 'check method', 'result', 'checked at')


def script(skill_dir: Path, name: str) -> Path:
    return Path(skill_dir) / 'scripts' / name


def sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def script_hashes(skill_dir: Path) -> Dict[str, str]:
    return {name: sha256(script(skill_dir, name)) for name in ('check_batch.py', 'check_quotes.py')}


def check_batch(skill_dir: Path, pass_name: str, batch: int, docs_file: Path, out: Path,
                attempts: List[Path]) -> Dict:
    """Run check_batch.py; return {'accepted': bool, 'merged': dict, 'output': str}."""
    argv = [sys.executable, '-I', '-B', '-X', 'utf8', str(script(skill_dir, 'check_batch.py')), '--pass', pass_name,
            '--batch', str(batch), '--docs', str(docs_file), '--out', str(out)] + [str(a) for a in attempts]
    proc = subprocess.run(argv, capture_output=True, text=True, encoding='utf-8', errors='replace')
    output = (proc.stdout + proc.stderr).strip()
    if proc.returncode not in (0, 1):
        raise InfraFailure(f'check_batch.py refused its arguments for {out.name} (exit {proc.returncode}): {output}')
    if not out.is_file():
        raise InfraFailure(f'check_batch.py could not write the merged file {out}: {output}')
    try:
        merged = json.loads(out.read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise InfraFailure(f'the merged file {out} could not be read back: {error}')
    return {'accepted': proc.returncode == 0, 'merged': merged, 'output': output}


def check_quotes(skill_dir: Path, quotes_file: Path, cwd: Path) -> str:
    """Run check_quotes.py on quotes.json; return its stdout unchanged."""
    # -X utf8: the checker's own reads and its stdout are UTF-8 on every OS (-I ignores PYTHONUTF8), so a
    # Windows code page never decides how a quote is read or printed (W10, W-5).
    proc = subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', str(script(skill_dir, 'check_quotes.py')),
                           str(quotes_file)], capture_output=True, text=True, encoding='utf-8', errors='replace',
                          cwd=str(cwd))
    if proc.returncode != 0:
        raise InfraFailure(f'check_quotes.py failed on {quotes_file} (exit {proc.returncode}): '
                           f'{proc.stderr.strip()[:500]}')
    return proc.stdout


_SPLIT = re.compile(r'(?<!\\)\|')


def parse_receipts(text: str) -> Dict[str, Dict[str, str]]:
    """receipts.md -> {quote id: {column: value}} (the escaped `\\|` restored)."""
    rows: Dict[str, Dict[str, str]] = {}
    for line in text.splitlines():
        if not line.startswith('|'):
            continue
        cells = [c.strip().replace('\\|', '|') for c in _SPLIT.split(line.strip()[1:-1])]
        if len(cells) != len(COLUMNS) or cells[0] in ('quote id', '---'):
            continue
        rows[cells[0]] = dict(zip(COLUMNS, cells))
    return rows


def needs_reread(row: Dict[str, str]) -> bool:
    """Spec 2 step 5: every `model re-read` row, and NOT CHECKED rows (re-readable is decided by the caller)."""
    return row.get('check method') == 'model re-read' or row.get('result', '').startswith('NOT CHECKED')


def escape_cell(text: str) -> str:
    """One table cell, kept raw except for what the table needs: no line breaks, and every `|`
    escaped. Backslashes right before a `|` are doubled so `a\\|b` cannot end the cell early."""
    text = str(text).replace('\r', ' ').replace('\n', ' ')
    return re.sub(r'(\\*)\|', lambda m: m.group(1) * 2 + '\\|', text)


def failure_kind(reply) -> str:
    """The code-made name of a failed call (`bad_json`, `rate_limit`, ...), safe to write into
    Markdown outside a fence. The engine's own detail text never goes there."""
    return re.sub(r'[^a-z0-9_]', '', str(getattr(reply, 'failure_kind', '') or '').lower()) or 'unknown'


def fence(content: str, info: str = '') -> str:
    """A fenced block one backtick longer than the longest backtick run in `content`, never shorter
    than 3 (CommonMark), so nothing inside can close it. The content is left unchanged."""
    content = str(content)
    n = max([3] + [len(r) + 1 for r in re.findall(r'`+', content)])
    tick = '`' * n
    return f'{tick}{info}\n{content}' + ('' if content.endswith('\n') else '\n') + f'{tick}\n'
