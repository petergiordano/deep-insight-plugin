"""Mode B step 1, the inventory (spec 2 step 1, 5.1).

Lists every non-hidden file under the evidence folder, extracts text the same way the skill's
`check_quotes.py` does (its own `read_source`, loaded from the skill folder), so a worker's line,
page and section numbers are the checker's. Unsupported types, files with no extractable text and
expected-but-missing files are NOT READ with a reason. `plan` builds this in memory to compute the
digest; `run` rebuilds it, compares the digest, and writes the copies into the run folder.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Union

from .contracts import Document, Inventory, Part, UsageError, write_json

SUPPORTED = {'.md': 'md', '.markdown': 'md', '.txt': 'txt', '.html': 'html', '.htm': 'html', '.pdf': 'pdf'}
SECTION_BREAK = ' '   # check_quotes.py's HTML section separator
UNIT_FOR = {'md': 'line', 'txt': 'line', 'html': 'section', 'pdf': 'page'}

NOT_SUPPORTED = 'type not supported in v1'
NO_TEXT = 'no text could be extracted'
NO_PDFTOTEXT = 'pdftotext not installed, so PDFs cannot be read'   # only when the tool is missing from PATH
PDF_UNREADABLE = 'pdftotext could not read this file'               # the tool ran and failed (SPEC-DI-10d §4)
MISSING = 'expected but not found'
UNREADABLE = 'could not be read'

_CHECKERS = {}


def checker(skill_dir: Optional[Path] = None):
    """The skill's check_quotes.py as a module (loaded once per skill folder)."""
    if skill_dir is None:
        from .rules import default_skill_dir
        skill_dir = default_skill_dir()
    path = Path(skill_dir) / 'scripts' / 'check_quotes.py'
    key = str(path)
    if key not in _CHECKERS:
        spec = importlib.util.spec_from_file_location('deep_insight_check_quotes', path)
        mod = importlib.util.module_from_spec(spec)
        # Never leave a __pycache__ in the user's skill folder.
        old = sys.dont_write_bytecode
        sys.dont_write_bytecode = True
        try:
            spec.loader.exec_module(mod)
        finally:
            sys.dont_write_bytecode = old
        _CHECKERS[key] = mod
    return _CHECKERS[key]


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def walk(folder: Path) -> List[Path]:
    """Every non-hidden file, recursively, sorted by relative path. Hidden folders are skipped.

    A folder that can't be listed is never skipped quietly: the inventory would then certify a
    smaller corpus than the user's. It raises UsageError naming every folder it couldn't list.
    """
    out = []
    failed: List[str] = []

    def onerror(error: OSError) -> None:
        name = error.filename or str(folder)
        try:
            name = Path(name).relative_to(folder).as_posix() or '.'
        except ValueError:
            pass
        failed.append(f'{name}: {error.strerror or error}')

    for root, dirs, files in os.walk(folder, onerror=onerror):
        dirs[:] = sorted(d for d in dirs if not d.startswith('.'))
        for f in sorted(files):
            if not f.startswith('.'):
                out.append(Path(root) / f)
    if failed:
        raise UsageError(f'the evidence folder {folder} could not be fully listed, so its inventory would be '
                         'incomplete; fix the permissions or remove these folders, then try again:',
                         [f'- {f}' for f in failed])
    return sorted(out, key=lambda p: p.relative_to(folder).as_posix())


def _units_of(kind: str, text: str) -> List[str]:
    if kind == 'pdf':
        units = text.split('\f')
    elif kind == 'html':
        units = text.split(SECTION_BREAK)
    else:
        units = text.split('\n')
    if len(units) > 1 and units[-1] == '':
        units.pop()   # a trailing separator ends the last unit; it doesn't start a new one
    return units


def split_units(doc: Document) -> List[str]:
    return _units_of(doc.type, doc.text) if doc.read else []


# R5b: the absolute path of the pdftotext that extracted a PDF in the last build(), or None when no PDF was read.
EXTRACTOR: Optional[str] = None


def read_document(path: Path, rel: str, skill_dir: Optional[Path], index: int) -> Document:
    global EXTRACTOR
    kind = SUPPORTED.get(path.suffix.lower())
    doc = Document(id=f'D{index:02d}', path=str(path), rel=rel, type=kind or path.suffix.lower().lstrip('.') or 'none',
                   sha256='', read=False)
    try:
        data = path.read_bytes()
    except OSError as error:
        # One unreadable file (no permission, a dangling link) is NOT READ; the rest still run.
        doc.reason = f'{UNREADABLE}: {error.strerror or type(error).__name__}'
        return doc
    doc.sha256 = _sha(data)
    if kind is None:
        doc.reason = NOT_SUPPORTED
        return doc
    doc.unit = UNIT_FOR[kind]
    if kind == 'pdf' and not shutil.which('pdftotext'):
        doc.reason = NO_PDFTOTEXT
        return doc
    tool = shutil.which('pdftotext') if kind == 'pdf' else None   # what check_quotes runs, on this PATH
    source = checker(skill_dir).read_source(str(path))
    text = source.get('text') or ''
    if source.get('reason') and not text:
        if source['reason'].startswith('pdftotext failed every try'):
            doc.reason = source['reason']     # check_quotes' own words, every try's outcome (review R6b)
        elif 'pdftotext' in source['reason']:
            doc.reason = PDF_UNREADABLE if shutil.which('pdftotext') else NO_PDFTOTEXT
        else:
            doc.reason = source['reason']
        return doc
    if not text.strip():
        doc.reason = NO_TEXT
        return doc
    doc.text = text
    doc.read = True
    if tool:
        EXTRACTOR = os.path.abspath(tool)
    doc.units = len(_units_of(kind, text))
    doc.chars = len(text)
    return doc


def pdftotext_used() -> Optional[str]:
    """L-2, R5, R5b: the run log names the pdftotext that extracted a PDF (recorded at extraction): its absolute
    path, and the version parsed from a `-v` probe that exits 0, else "version unknown". None when no PDF was
    read. The probe's raw text is never logged."""
    path = EXTRACTOR
    if not path:
        return None
    version = 'version unknown'
    try:
        r = subprocess.run([path, '-v'], stdin=subprocess.DEVNULL, capture_output=True, timeout=10,
                           text=True, encoding='utf-8', errors='replace')
        m = re.search(r'\bversion\s+(\d+(?:\.\d+)+)\b', r.stderr + r.stdout, re.I) if r.returncode == 0 else None
        if m:
            version = m.group(1)
    except (OSError, subprocess.SubprocessError):
        pass
    return f'pdftotext used: {path} ({version})'


def digest_of(docs: Iterable[Document]) -> str:
    """Binds the plan to the folder's contents: every present file's relative path and sha256
    (an unreadable file counts by its path, so making it readable or removing it changes the digest)."""
    rows = sorted((d.rel, d.sha256 or 'unreadable') for d in docs if d.reason != MISSING)
    return _sha(json.dumps(rows, separators=(',', ':')).encode())


def _matches(name: str, rel: str) -> bool:
    name = name.strip().lstrip('./')
    return rel == name or rel.split('/')[-1] == name


def build(folder: Union[str, Path], expected: Union[int, Sequence[str], None] = None,
          expected_missing: Sequence[str] = (), skill_dir: Optional[Path] = None) -> Inventory:
    """The inventory. `expected`: a count, or a list of expected names (from --expected-list).
    `expected_missing`: names the plan already lists as expected but not found (used by `run`)."""
    global EXTRACTOR
    EXTRACTOR = None
    folder = Path(folder).resolve()
    docs: List[Document] = []
    for i, path in enumerate(walk(folder), 1):
        docs.append(read_document(path, path.relative_to(folder).as_posix(), skill_dir, i))
    names: List[str] = list(expected_missing)
    count: Optional[int] = None
    if isinstance(expected, int):
        count = expected
    elif expected is not None:
        names += [n for n in expected if n.strip()]
    seen = set()
    for name in names:
        name = name.strip()
        if not name or name in seen or any(_matches(name, d.rel) for d in docs):
            continue
        seen.add(name)
        kind = SUPPORTED.get(Path(name).suffix.lower(), Path(name).suffix.lower().lstrip('.') or 'none')
        docs.append(Document(id=f'D{len(docs) + 1:02d}', path=str(folder / name), rel=name, type=kind,
                             sha256='', read=False, reason=MISSING))
    if expected is not None and not isinstance(expected, int):
        count = len([n for n in expected if n.strip()])
    return Inventory(folder=folder, documents=docs, digest=digest_of(docs), expected=count,
                     pdftotext=bool(shutil.which('pdftotext')))


def read_expected_list(path: Union[str, Path]) -> List[str]:
    lines = Path(path).read_text(encoding='utf-8', errors='replace').splitlines()
    return [l.strip() for l in lines if l.strip() and not l.strip().startswith('#')]


# ---------------------------------------------------------------- prompt text and parts

def numbered(doc: Document, first: int = 1, last: Optional[int] = None) -> str:
    """Units first..last with check_quotes.py's numbers: `12| text` for lines, a `[page N]` or
    `[section N]` header before each PDF page or HTML section."""
    from .synthesis import fenced   # local import: keeps the inventory loadable on its own
    units = split_units(doc)
    last = len(units) if last is None else min(last, len(units))
    out = []
    for n in range(first, last + 1):
        u = units[n - 1]
        u = fenced(u, keep_lines=True)   # a page or section may hold a fence marker (hardening path 2)
        if doc.unit == 'line':
            out.append(f'{n}| {u}')
        else:
            out.append(f'[{doc.unit} {n}]\n{u.strip(chr(10))}')
    return '\n'.join(out)


HEADING = re.compile(r'^#{1,6}\s')


def _sections(doc: Document, units: List[str]) -> List[List[int]]:
    """Unit numbers grouped into the document's own sections: Markdown headings, paragraphs of
    plain text, one PDF page or one HTML section each."""
    if doc.unit != 'line':
        return [[n] for n in range(1, len(units) + 1)]
    groups: List[List[int]] = []
    for n, u in enumerate(units, 1):
        if doc.type == 'md':
            start = HEADING.match(u) is not None
        else:
            start = n > 1 and not units[n - 2].strip() and bool(u.strip())
        if start or not groups:
            groups.append([])
        groups[-1].append(n)
    return groups


def split_parts(doc: Document, max_chars: int) -> List[Part]:
    """Parts of at most max_chars characters, cut at section or page boundaries (a section larger
    than the budget is cut at unit boundaries; a single unit larger than it is a part of its own)."""
    units = split_units(doc)
    if not units:
        return []
    size = [len(u) + 1 for u in units]
    if sum(size) <= max_chars:
        return [Part(index=1, first=1, last=len(units), chars=doc.chars)]
    pieces: List[List[int]] = []
    for group in _sections(doc, units):
        if sum(size[n - 1] for n in group) <= max_chars:
            pieces.append(group)
            continue
        cur: List[int] = []
        for n in group:
            if cur and sum(size[k - 1] for k in cur) + size[n - 1] > max_chars:
                pieces.append(cur)
                cur = []
            cur.append(n)
        if cur:
            pieces.append(cur)
    parts: List[List[int]] = []
    for piece in pieces:
        if parts and sum(size[k - 1] for k in parts[-1]) + sum(size[k - 1] for k in piece) <= max_chars:
            parts[-1].extend(piece)
        else:
            parts.append(list(piece))
    return [Part(index=i, first=p[0], last=p[-1], chars=sum(size[k - 1] for k in p))
            for i, p in enumerate(parts, 1)]


# ---------------------------------------------------------------- run-folder files

def copy_name(doc: Document) -> str:
    return f'copies/{doc.rel}.txt'


def write_run_files(inv: Inventory, run_dir: Path) -> None:
    for d in inv.documents:
        if d.read:
            target = run_dir / copy_name(d)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((d.text).encode('utf-8'))
    docs = []
    for d in inv.documents:
        row = {'id': d.id, 'path': d.path, 'rel': d.rel, 'type': d.type, 'sha256': d.sha256,
               'state': 'read' if d.read else 'NOT READ', 'reason': d.reason, 'unit': d.unit,
               'units': d.units, 'chars': d.chars, 'copy': str(run_dir / copy_name(d)) if d.read else None}
        docs.append(row)
    write_json(run_dir / 'inventory.json', {'folder': str(inv.folder), 'digest': inv.digest,
                                            'expected': inv.expected, 'documents': docs})
    lines = ['# Inventory', '', f'folder: {inv.folder}', f'digest: {inv.digest}',
             f'expected: {inv.expected if inv.expected is not None else "this folder defines the corpus"}', '',
             '| id | document | type | size | read state |', '| --- | --- | --- | --- | --- |']
    for d in inv.documents:
        size = f'{d.units} {d.unit}s' if d.read else ''
        state = 'read' if d.read else f'NOT READ: {d.reason}'
        lines.append(f'| {d.id} | {d.rel.replace("|", chr(92) + "|")} | {d.type} | {size} | {state} |')
    (run_dir / 'inventory.md').write_bytes(('\n'.join(lines) + '\n').encode('utf-8'))


def describe(doc: Document) -> str:
    """The plan file's line for a document: `- rel | type | 41 lines` or `| NOT READ: reason`."""
    if doc.read:
        unit = doc.unit if doc.units == 1 else doc.unit + 's'
        return f'- {doc.rel} | {doc.type} | {doc.units} {unit}'
    return f'- {doc.rel} | {doc.type} | NOT READ: {doc.reason}'
