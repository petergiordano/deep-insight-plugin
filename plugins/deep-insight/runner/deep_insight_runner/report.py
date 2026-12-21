"""report.md: the Run record, the opening counts, flags, synthesis and comparison (SPEC-DI-08 r5).

Seam 4 (C -> B):

- `write(run_dir, package) -> Path` finishes a run. It runs the synthesis (with its guards and one
  retry) and, when the baseline ran, the comparison, through `package['submit']`; then writes
  `report.md`. A failure to write raises `InfraFailure` (exit 1). A synthesis or comparison that
  can't be written is reported inside the report, and the run still ends 0.
- `append_rerun(run_dir, package)` appends one labelled section for a `deep-insight rerun`. It never
  changes a byte of what is already there.

Order (SKILL.md "Report the counts first"): the Run record, then counts from the final ledger and
the grid, flags, miss checks, baseline status and the re-run offers; then the synthesis; then the
comparison; then run details (models, cap, time, usage). The opening part never uses the word the
synthesis heading uses, so a reader (or a test) can cut the report there.

`package` keys (B fills them): plan, engine, submit, baseline_status ('off' | 'ok' | 'failed'),
warnings, timings, run_dir, skill_dir, cap, attempt2_batches. Missing keys fall back to
summary.json and the plan.
"""
from __future__ import annotations

import hashlib
import os
import re
import shlex
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import comparison, contracts, synthesis
from .contracts import EDGE_PASSES, CELL_STATES, HYPOTHESIS_ID, HYPOTHESIS_STATUSES, InfraFailure
from .contracts import write_json
from .synthesis import Ledger, grid_data, ledger_rows, load_json

METHODS = ('exact match', 'normalized match', 'model re-read', 'none')
RESULTS = ('VERIFIED', 'UNVERIFIED', 'NOT CHECKED')


# ---------------------------------------------------------------- small helpers

class Ctx:
    """Everything one report needs, loaded once."""

    def __init__(self, run_dir: Path, package: Dict[str, Any]):
        self.run_dir = Path(os.path.abspath(str(package.get('run_dir') or run_dir)))
        self.pkg = dict(package)
        self.plan = package.get('plan')
        self.engine = package.get('engine')
        self.summary = load_json(self.run_dir / 'summary.json', {}) or {}
        self.grid = grid_data(self.run_dir)
        self.rows = ledger_rows(self.run_dir)
        self.ledger = Ledger(self.rows)
        self.final = [r for r in self.rows if not r.get('dropped')]   # the ## Receipts table
        self.folder = Path(self.plan.folder) if self.plan is not None and getattr(self.plan, 'folder', None) else None
        edges = self.grid.get('edges') or self.summary.get('edges') or []
        self.edges = {str(e.get('pass')): e for e in edges if isinstance(e, dict)}

    def get(self, key, default=None):
        v = self.pkg.get(key)
        return v if v is not None else self.summary.get(key, default)

    def passes(self) -> List[str]:
        if self.plan is not None:
            return [p.name for p in self.plan.passes]
        seen = []
        for c in self.grid['cells']:
            if c.get('pass') not in seen:
                seen.append(c.get('pass'))
        return seen

    def doc(self, path: str) -> str:
        """A document's name as shown: relative to the folder, as a code span (readable, and nothing in it
        can link or format)."""
        if self.folder:
            try:
                return code_span(Path(path).relative_to(self.folder))
            except ValueError:
                pass
        return code_span(Path(str(path)).name)

    def cite(self, qid: str) -> str:
        r = self.ledger.rows.get(str(qid))
        if r is None:
            return f'[{plain(qid)}]'
        return (f'[{plain(qid)}] “{plain(r.get("quote", ""))}” ({self.doc(r.get("document", ""))}, '
                f'{location(r.get("location"))})')


def one_line(text: Any) -> str:
    return ' '.join(str(text or '').split())


# ---- Everything code didn't write is rendered as plain text.
# A value read from receipts.json, grid.json, summary.json, baseline/, synthesis.json, comparison.json,
# the plan or the engine, or taken from a source document, reaches report.md only through plain() (or
# prose(), for model prose). Only literals in this file and values it computes itself (counts, the ids
# and paths it builds, code spans built by code_span()) skip it.
MD_PUNCT = set('\\`[]()!*_#|~')
# The plugin versions build_plugin.py accepts (its VERSION_RE, character for character; a slice test
# holds the two equal): X.Y.Z with an optional pre-release such as 0.1.0-rc.1 (review r7.3 P3).
PLUGIN_VERSION = re.compile(r'^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?$')
NEWLINES = re.compile('[\r\n\v\f\x1c\x1d\x1e\x85  ]')
CODE_MARKS = (synthesis.QUOTE_GUARD_MARK, synthesis.SENTENCE_GUARD_MARK, synthesis.CITATION_GUARD_MARK)
ESCAPED_ID = re.compile(r'\\\[((?:[A-Za-z0-9.:-]|\\_)+)\\\]')
URL_SCHEME = re.compile(r'(?i)\b([a-z][a-z0-9+.-]*):(?=//)')
LINK_SCHEME = re.compile(r'(?i)\b(mailto|tel|callto|sms|javascript|vbscript|data|https?|ftps?|file|xmpp|irc):')
# A domain-like token (label.label..., the last label 2+ letters): GFM linkify turns attacker.com into a
# link, so every dot in one becomes [.]. Document names don't go through this: they render as code spans.
DOMAIN = re.compile(r'(?<![\w.-])(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,}(?![\w-])')
# A location is shown only when it is a coordinate: line N, lines N-M, page N, pages N-M, p. N, pp. N-M,
# section N, sections N-M, para N, paras N-M, §N, §N-M, joined by ", ". Anything else (a model could put
# an invented quotation there) is withheld.
_N = r'\d+(?:\.\d+)*'
_R = rf'{_N}\s*[-\u2013\u2014]\s*{_N}'
_COORD = (rf'(?:(?:line|page|para|paragraph|section)\s+{_N}|(?:lines|pages|paras|paragraphs|sections)\s+{_R}'
          rf'|p\.\s*{_N}|pp\.\s*{_R}|\u00a7\s*(?:{_R}|{_N}))')
LOCATION = re.compile(rf'(?i){_COORD}(?:,\s*{_COORD})*')
LOCATION_WITHHELD = 'location withheld (not a page, line or section)'
EMAIL = re.compile(r'(?<=[A-Za-z0-9._%+-])@(?=[A-Za-z0-9-]+\.[A-Za-z0-9])')


def _md_escape(t: str) -> str:
    """Backslash-escape Markdown punctuation. An underscore between two letters or digits (input_tokens)
    can't open or close emphasis, so it stays as written."""
    out = []
    for i, c in enumerate(t):
        if c == '_' and 0 < i < len(t) - 1 and t[i - 1].isalnum() and t[i + 1].isalnum():
            out.append(c)
        elif c in MD_PUNCT:
            out.append('\\' + c)
        else:
            out.append(c)
    return ''.join(out)


def plain(value: Any) -> str:
    r"""Any value code didn't write, as inert text on one line.

    1. Line breaks become spaces (other spacing is kept, so a quote renders verbatim), so nothing can
       start a new block or heading.
    2. Links are broken before escaping: a scheme's colon becomes [:] (mailto:, tel:, javascript:,
       data:, http(s):, ftp:, any scheme before //), www. becomes www[.], an email's @ becomes [at], and
       the dots of a domain-like token (attacker.com) become [.].
    3. & < > become entities, so no HTML element or entity is active.
    4. Markdown punctuation \ ` [ ] ( ) ! * _ # | ~ is backslash-escaped, so no link, image, emphasis,
       code span, table or heading can form. Every plain() value sits after a code-written prefix on its
       line, so it never starts a block; > is already an entity.
    """
    t = NEWLINES.sub(' ', '' if value is None else str(value))
    t = URL_SCHEME.sub(r'\1[:]', t)
    t = LINK_SCHEME.sub(r'\1[:]', t)
    t = re.sub(r'(?i)\bwww\.', 'www[.]', t)
    t = EMAIL.sub('[at]', t)
    t = DOMAIN.sub(lambda m: m.group(0).replace('.', '[.]'), t)
    t = t.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    return _md_escape(t)


def _line_start(t: str) -> str:
    """A leading - + or 1. escaped, for text that could stand at the start of a line."""
    t = re.sub(r'^(\s*)([-+])', r'\1\\\2', t)
    return re.sub(r'^(\s*\d+)([.)])', r'\1\\\2', t)


def prose(ctx: 'Ctx', text: Any) -> str:
    """Model-written prose: plain() on one line, then code puts back what code made. Each inline [ID] the
    ledger holds (the guard already checked it against the entry's own cells) shows as the bracketed id
    the receipts use, and the guard's notices show as written. A model-written link never survives:
    `[Q1](url)` keeps its escaped parentheses, so it is not a link."""
    t = _line_start(plain(one_line(text)))
    for mark in CODE_MARKS:
        t = t.replace(_md_escape(mark), mark)

    def cite(m):
        qid = m.group(1).replace('\\_', '_')
        return f'[{qid}]' if qid in ctx.ledger.rows else m.group(0)
    return ESCAPED_ID.sub(cite, t)


def location(value: Any) -> str:
    """A receipt's location, shown only when it is a page, line or section coordinate."""
    v = ' '.join(str(value or '').split())
    if not v:
        return 'no location'
    return plain(v) if LOCATION.fullmatch(v) else LOCATION_WITHHELD


def code_span(text: str) -> str:
    """A code span around text code built (a command, a path): fenced with more backticks than any run
    inside, on one line, so its content can't close it early."""
    t = NEWLINES.sub(' ', str(text))
    fence = '`' * (max([len(r) for r in re.findall('`+', t)] or [0]) + 1)
    pad = ' ' if t.startswith('`') or t.endswith('`') else ''
    return f'{fence}{pad}{t}{pad}{fence}'


def plural(n: int, word: str) -> str:
    return f'{n} {word}' + ('' if n == 1 else 's')


def seconds_text(s: Optional[float]) -> str:
    if s is None:
        return 'not recorded'
    s = max(0.0, float(s))
    if s < 90:
        return f'{s:.0f} seconds'
    if s < 5400:
        return f'{s / 60:.1f} minutes'
    return f'{s / 3600:.1f} hours'


# A runnable example for the one broader re-run (SKILL.md step 8); the user edits the quoted text.
WIDEN_EXAMPLE = {'SURPRISES': 'anything unexpected, extreme or rare, read broadly',
                 'DISCONFIRMING': 'anything that weakens the hypothesis or offers another explanation, read broadly'}


def rerun_command(run_dir: Path, pass_name: str, widen: Optional[str] = None,
                  provider: str = 'claude') -> str:
    """A command that pastes and runs as is: no optional-syntax brackets, every argument quoted."""
    from .rules import command as runner_command
    command = runner_command(provider)
    line = f'{command} rerun {shlex.quote(str(run_dir))} --pass {pass_name}'
    return line + (f' --widen {shlex.quote(widen)}' if widen else '')


def sha256_file(path: Path) -> str:
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError:
        return 'not readable'


# ---------------------------------------------------------------- counts and flags

def state_counts(cells: List[Dict[str, Any]], pass_name: str) -> Dict[str, int]:
    out = {s: 0 for s in CELL_STATES}
    for c in cells:
        if c.get('pass') == pass_name:
            out[c.get('state')] = out.get(c.get('state'), 0) + 1
    return out


def document_totals(cells: List[Dict[str, Any]]) -> Dict[str, int]:
    """Fully read in every pass / PARTIAL if any reading occurred / NOT READ (ENG section 4)."""
    by_doc: Dict[str, List[str]] = {}
    for c in cells:
        by_doc.setdefault(str(c.get('document')), []).append(c.get('state'))
    full = partial = not_read = 0
    for states in by_doc.values():
        if all(s in ('QUOTES', 'NONE FOUND') for s in states):
            full += 1
        elif any(s in ('QUOTES', 'NONE FOUND', 'PARTIAL') for s in states):
            partial += 1
        else:
            not_read += 1
    return {'documents': len(by_doc), 'full': full, 'partial': partial, 'not_read': not_read}


def result_counts(rows: List[Dict[str, Any]]) -> Dict[str, int]:
    out = {r: 0 for r in RESULTS}
    for row in rows:
        res = str(row.get('result', ''))
        for r in ('UNVERIFIED', 'NOT CHECKED', 'VERIFIED'):
            if res.startswith(r):
                out[r] += 1
                break
    return out


def method_counts(rows: List[Dict[str, Any]]) -> Dict[str, int]:
    out: Dict[str, int] = {}
    for row in rows:
        m = str(row.get('method', '')).split(' (')[0] or 'none'
        out[m] = out.get(m, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: (METHODS.index(kv[0]) if kv[0] in METHODS else 9, kv[0])))


def confirmed_misses(ctx: Ctx) -> Dict[str, List[str]]:
    out: Dict[str, List[str]] = {}
    for c in ctx.grid['cells']:
        if c.get('found_by') == 'miss check':   # the code-owned field only, never a note's words (review R3b)
            ids = [i for i in c.get('quote_ids', []) if str(i) in ctx.ledger.rows] or \
                  [str(r['id']) for r in ctx.final if r.get('source') == 'miss check'
                   and r.get('pass') == c.get('pass') and r.get('document') == c.get('document')]
            out.setdefault(str(c.get('pass')), []).extend(ids)
    return out


def flags(ctx: Ctx, for_model: bool = False) -> List[str]:
    """`for_model`: the version the synthesis brief carries. It leaves out the quote-level lines, so an
    id the synthesis may not cite (UNVERIFIED, NOT CHECKED, unjudged) never reaches its prompt."""
    """The opening list: gaps, confirmed misses and flagged edge passes (SKILL.md step 9, first bullet)."""
    out = []
    for p in EDGE_PASSES:
        e = ctx.edges.get(p)
        if e and e.get('flagged'):
            docs = ', '.join(ctx.doc(d) for d in e.get('documents', [])) or 'none'
            out.append(f'{p} is a thin edge pass: {plural(int(e.get("count", 0)), "document")} ({docs}) against '
                       f'a threshold of {plain(e.get("threshold"))}. This is a warning, not a result.')
    for p, ids in confirmed_misses(ctx).items():
        out.append(f'{plain(p)} has {plural(len(ids), "confirmed miss")} (found by the miss check).')
    gaps: Dict[tuple, List[str]] = {}
    for c in ctx.grid['cells']:
        if c.get('state') in ('PARTIAL', 'NOT READ'):
            # A cell's note can be the worker model's own words. The synthesis brief lists these flags outside
            # its evidence fence, so its version carries only what code wrote (`code_note`: part counts and
            # failure reasons; review R3, R3b); the report keeps the whole note, as plain text.
            note = plain(one_line(c.get('code_note') if for_model else c.get('note')))
            key = (plain(c.get('state')), ctx.doc(c.get('document', '')), note)
            gaps.setdefault(key, []).append(plain(c.get('pass')))
    every = set(ctx.passes())
    for (state, doc, note), ps in gaps.items():
        where = 'in every pass' if set(ps) >= {plain(x) for x in every} else 'in ' + ', '.join(ps)
        out.append(f'{state}: {doc} {where}' + (f' ({note})' if note else ''))
    for r in [] if for_model else ctx.final:
        res = str(r.get('result', ''))
        if not res.startswith('VERIFIED'):
            out.append(f'{plain(res.split(" (")[0])} quote: {plain(r["id"])} ({plain(r.get("pass"))} / '
                       f'{ctx.doc(r.get("document", ""))})')
        elif not r.get('eligible', True) and r.get('source') != 'baseline':
            out.append(f'Unjudged quote (the fit check never ruled on it, so it is not cited): {plain(r["id"])} '
                       f'({plain(r.get("pass"))} / {ctx.doc(r.get("document", ""))})')
    return out


def miss_line(p: str, m: Optional[Dict[str, Any]]) -> str:
    p = plain(p)
    if not m:
        return f'- {p}: no miss-check record'
    if m.get('failed'):
        detail = f' ({plain(one_line(m.get("detail")))})' if m.get('detail') else ''
        return f'- {p}: the miss check failed{detail}; the run went on without it'
    available = m.get('available')
    sampled = int(m.get('sampled') or 0)
    if sampled == 0 or available == 0:
        return f'- {p}: 0/0, none available (no NONE FOUND cells to re-read)'
    indep = m.get('independent')
    indep_text = ('independent: a fresh call that saw only the pass definition and the sampled documents'
                  if indep in (True, None) else f'independence: {plain(one_line(indep))}')
    reread = int(m['reread']) if m.get('reread') is not None else sampled
    of = f' (of {sampled} sampled)' if reread != sampled else ''
    return (f'- {p}: misses confirmed {int(m.get("confirmed") or 0)}/{reread} NONE FOUND cells re-read{of} · '
            f'possible misses {int(m.get("possible") or 0)} (borderline, not counted) · {indep_text}')


# ---------------------------------------------------------------- sections

def run_record(ctx: Ctx) -> List[str]:
    plan, rules = ctx.plan, getattr(ctx.plan, 'rules', None)
    info = load_json(ctx.run_dir / 'run.json', {}) or {}   # the orchestrator's record, when already written
    info = info if isinstance(info, dict) else {}
    skill = (ctx.pkg.get('skill_path') or ctx.pkg.get('skill_dir') or info.get('skill_path')
             or (rules.skill_dir if rules else None))
    skill = os.path.abspath(str(skill)) if skill else 'not recorded'
    # CONTRACT item 21 (S-39b, S-64, S-68): the layout is plugin, checkout or --skill; the plugin version
    # is plugin.json's version (any the builder accepts, pre-releases included) or "not installed as
    # plugin". Anything else is shown as not recorded.
    layout = str(ctx.pkg.get('skill_layout') or info.get('skill_layout') or '')
    layout = layout if layout in ('plugin', 'checkout', '--skill') else 'not recorded'
    pv = str(ctx.pkg.get('plugin_version') or info.get('plugin_version') or '')
    pv = pv if pv == 'not installed as plugin' or PLUGIN_VERSION.fullmatch(pv) else 'not recorded'
    skill_sha = (rules.skill_md_sha256 if rules else '') or sha256_file(Path(skill) / 'SKILL.md')
    digest = (rules.digest if rules else '') or getattr(plan, 'rules_digest', '') or 'not recorded'
    eng = ctx.engine
    lines = ['## Run record', '',
             f'- Skill folder: {code_span(skill)} (layout {code_span(layout)})',
             f'- Skill version (SKILL.md sha256): {plain(skill_sha)}',
             f'- Rules digest (rules.json sha256): {plain(digest)}',
             f'- Runner version: deep-insight-runner {plain(contracts.RUNNER_VERSION)}',
             f'- Plugin version: {plain(pv)}',
             f'- Run folder: {code_span(ctx.run_dir)}',
             f'- Plan as run: plan.md, sha256 {plain(getattr(plan, "sha256", "") or sha256_file(ctx.run_dir / "plan.md"))}']
    if eng is not None:
        if getattr(eng, 'provider', None) == 'codex':
            lines.append('- Account: ChatGPT sign-in (billing unverified)')
        else:
            lines.append(f'- Account: {plain(eng.payer)}' +
                         (f' (sign-in method {plain(eng.auth_method)})' if eng.auth_method else ''))
        label = 'Codex' if getattr(eng, 'provider', 'claude') == 'codex' else 'Claude'
        lines.append(f'- {label} CLI version: {plain(eng.version)}')
        lines += [f'- Notice: {plain(n)}' for n in eng.notices]
    return lines + ['']


def opening(ctx: Ctx) -> List[str]:
    cells = ctx.grid['cells']
    passes = ctx.passes()
    t = document_totals(cells)
    lines = ['## Counts', '',
             f'- Documents: {t["documents"]} in the inventory · fully read in every pass {t["full"]} · '
             f'PARTIAL {t["partial"]} · NOT READ {t["not_read"]}']
    if ctx.plan is not None and getattr(ctx.plan, 'expected', None) is not None:
        lines.append(f'- Expected documents: {plain(ctx.plan.expected)}')
    lines.append(f'- Passes: {len(passes)} ({", ".join(plain(p) for p in passes)})')
    warnings = list(dict.fromkeys(list(ctx.pkg.get('warnings') or []) + list(ctx.summary.get('warnings') or [])
                                  + list(getattr(ctx.plan, 'warnings', []) or [])))
    lines += [f'- Warning: {plain(one_line(w))}' for w in warnings]
    lines += ['', 'Cells in each state, by pass:']
    for p in passes:
        s = state_counts(cells, p)
        lines.append(f'- {plain(p)}: ' + ' · '.join(f'{k} {s.get(k, 0)}' for k in CELL_STATES))
    res, meth = result_counts(ctx.final), method_counts(ctx.final)
    script = sum(1 for r in ctx.final if str(r.get('result', '')).startswith('VERIFIED')
                 and str(r.get('method', '')).split(' (')[0] in ('exact match', 'normalized match'))
    model = sum(1 for r in ctx.final if str(r.get('result', '')).startswith('VERIFIED')
                and str(r.get('method', '')).startswith('model re-read'))
    lines += ['', f'Quote checks (the final Receipts table in multi-pass-grid.md: '
                  f'{plural(len(ctx.final), "row")}, pass, miss-check and baseline quotes included):',
              f'- By result: VERIFIED {res["VERIFIED"]} · UNVERIFIED {res["UNVERIFIED"]} · '
              f'NOT CHECKED {res["NOT CHECKED"]}',
              '- By check method: ' + (' · '.join(f'{plain(m)} {n}' for m, n in meth.items()) or 'no quotes'),
              f'- Verified by script {script} · verified by model re-read {model}']
    drops = ctx.summary.get('drops') or {}
    dropped = [(p, int(n)) for p, n in drops.items() if int(n or 0)]
    lines += ['', 'Fit filter:']
    lines += [f'- {plain(p)}: {plural(n, "quote")} dropped by the fit filter' for p, n in dropped] or \
             ['- nothing dropped by the fit filter']
    misses = ctx.summary.get('miss_lines') or {}
    lines += ['', 'Miss check (misses confirmed / NONE FOUND cells re-read):']
    lines += [miss_line(p, misses.get(p)) for p in passes]
    found = confirmed_misses(ctx)
    if found:
        lines += ['', 'Confirmed misses, now in the grid marked "found by miss check":']
        for p, ids in found.items():
            lines += [f'- {plain(p)}: {ctx.cite(i)}' for i in ids]
    lines += ['', 'Edge passes (documents with a verified quote that clearly fits rule 2, after the miss check):']
    for p in EDGE_PASSES:
        e = ctx.edges.get(p)
        if not e:
            lines.append(f'- {p}: no edge count recorded')
            continue
        docs = ', '.join(ctx.doc(d) for d in e.get('documents', [])) or 'none'
        state = 'FLAGGED, thin: a warning, not a result' if e.get('flagged') else 'not flagged'
        lines.append(f'- {p}: {plural(int(e.get("count", 0)), "document")} ({docs}); threshold '
                     f'{plain(e.get("threshold"))}; {state}')
    status = ctx.get('baseline_status', 'off')
    base = {'ok': 'Baseline: ran (isolated from the plan; compared at the end of this report)',
            'off': 'Baseline: baseline off for this run, so there is no comparison',
            'failed': 'Baseline: baseline failed, so there is no comparison'}.get(status, f'Baseline: {plain(status)}')
    if status == 'failed':
        rec = comparison.baseline_record(ctx.run_dir)
        why = plain(one_line(rec.get('detail') or rec.get('failure_kind') or ''))
        base += f' ({why})' if why else ''
    lines += ['', f'- {base}']
    batches = list(ctx.pkg.get('attempt2_batches') or ctx.summary.get('attempt2_batches') or [])
    lines.append(f'- Batches that needed attempt 2: {", ".join(plain(b) for b in batches)}' if batches
                 else '- No batch needed a second try.')
    fl = flags(ctx)
    lines += ['', 'Open items (carried forward into the opening list below):']
    lines += [f'- {f}' for f in fl] or ['- none: no gaps, confirmed misses or flagged edge passes']
    lines += ['', '## Re-run offers', '',
              'Each command re-runs one pass over every document into `reruns/`, and adds a labelled section '
              'here. The grid and the counts above never change. `--widen` works on SURPRISES and '
              'DISCONFIRMING only; quotes that only the wider text admits never lift a thin-edge flag.', '']
    reasons = {}
    for p in EDGE_PASSES:
        if ctx.edges.get(p, {}).get('flagged'):
            reasons[p] = 'thin edge pass; one broader re-run is offered'
    for p in found:
        reasons.setdefault(p, 'the miss check confirmed a miss')
    for p, m in misses.items():
        if m and m.get('failed'):
            reasons.setdefault(p, 'its miss check failed')
    provider = getattr(ctx.engine, 'provider', 'claude')
    for p in passes:
        why = reasons.get(p, 'on request')
        if not re.fullmatch(r'[A-Za-z0-9_-]+', str(p)):   # a pass name code can't put in a command safely
            lines.append(f'- pass {plain(p)}: no command offered (its name is not letters, digits, - or _)')
            continue
        lines.append(f'- {code_span(rerun_command(ctx.run_dir, p, provider=provider))} ({why})')
        if p in EDGE_PASSES:
            lines.append(f'  - widened, an example to edit: {code_span(rerun_command(ctx.run_dir, p, WIDEN_EXAMPLE[p], provider))}')
    return lines + ['']


def question_block(ctx: Ctx) -> List[str]:
    plan = ctx.plan
    if plan is None:
        return []
    mark = lambda given: '(given)' if given else '(derived)'
    lines = ['## Goal, question and hypothesis', '',
             f'- Goal: {plain(one_line(plan.goal)) if plan.goal else "none, just the question"}']
    lines += [f'- Goal part {plain(g.id)} ({plain(g.kind)}): {plain(one_line(g.text))}' for g in plan.goal_parts or []]
    lines.append(f'- Question: {plain(one_line(plan.question)) or "none"} {mark(plan.question_given)}')
    lines.append(f'- Hypothesis {HYPOTHESIS_ID}: {plain(one_line(plan.hypothesis)) or "none, exploratory"} '
                 f'{mark(plan.hypothesis_given)}')
    return lines + ['']


def final_changes(ctx: Ctx, synth: Dict[str, Any]) -> Dict[str, str]:
    """Finding id -> 'added' or 'changed', for every finding the final synthesis added or changed against v1
    (synthesis-v1.json). Empty when there was no final synthesis."""
    if not synth.get('final'):
        return {}
    v1 = load_json(ctx.run_dir / 'synthesis-v1.json', {}) or {}
    key = lambda f: (f.get('section'), f.get('text'), bool(f.get('inference')), list(f.get('evidence') or []),
                     list(f.get('limits') or []), list(f.get('expected_documents') or []))
    before = {str(f.get('id')): key(f) for f in v1.get('findings', []) or [] if isinstance(f, dict)}
    out = {}
    for f in synth.get('findings', []) or []:
        fid = str(f.get('id'))
        if fid not in before:
            out[fid] = 'added'
        elif before[fid] != key(f):
            out[fid] = 'changed'
    return out


def finding_lines(ctx: Ctx, f: Dict[str, Any], notes: Dict[str, List[str]], flagged: List[str],
                  changes: Optional[Dict[str, str]] = None) -> List[str]:
    text = prose(ctx, f.get('text'))
    if f.get('inference') and not text.upper().startswith('INFERENCE'):
        text = 'INFERENCE: ' + text
    added = [str(i) for k in ('evidence', 'limits') for i in f.get(k) or []
             if ctx.ledger.rows.get(str(i), {}).get('source') == 'baseline']
    for i in added:
        if f'(added from {i})' not in text:
            text += f' (added from {i})'
    # SPEC-DI-10a §3 / A4: every finding the final synthesis added or changed carries its attribution; one that
    # names no BASELINE source is labelled by what happened to it (review final sweep #10).
    what = (changes or {}).get(str(f.get('id')))
    if what and '(added from ' not in text:
        text += f' ({what} in the final synthesis)'
    out = [f'- **{plain(f.get("id"))}** {text}']
    out += [f'  - cell {ctx.cite(i)}' for i in f.get('evidence') or []]
    out += [f'  - limit beside it: {ctx.cite(i)}' for i in f.get('limits') or []]
    if f.get('expected_documents'):
        out.append('  - expected in: ' + ', '.join(ctx.doc(d) for d in f['expected_documents']))
    out += [f'  - Method guard: {plain(n)}' for n in notes.get(f'finding {f.get("id")}', [])]
    return out


def hypothesis_part_lines(ctx: Ctx, pid: str, text: str, h: Optional[Dict[str, Any]]) -> List[str]:
    """One hypothesis part (SPEC-DI-10d §3.4): its id and status, then `INFERENCE:` with the status and its
    explanation, then the Supporting, Contradicting and Limits lists, as goal parts show theirs."""
    status = (h or {}).get('status')
    status = status if status in HYPOTHESIS_STATUSES else 'no status'
    out = [f'- {plain(pid)} ({plain(one_line(text))}): {status}']
    if h is None:
        return out
    if 'evidence' in h and not any(k in h for k in ('supporting', 'contradicting', 'limits', 'explanation')):
        # A run saved by 0.1.2 (the old evidence shape): rendered as 0.1.2 did (review final sweep #7).
        return out + [f'  - cell {ctx.cite(i)}' for i in h.get('evidence') or []]
    said = re.sub(r'^\s*INFERENCE\s*:?\s*', '', prose(ctx, h.get('explanation')), flags=re.I)
    if status != 'not tested' or said:
        out.append(f'  - INFERENCE: {status}. {said}'.rstrip())
    for label, key in (('Supporting', 'supporting'), ('Contradicting', 'contradicting'), ('Limits beside it', 'limits')):
        out.append(f'  - {label}:')
        out += [f'    - {ctx.cite(i)}' for i in h.get(key) or []] or ['    - none']
    return out


def synthesis_section(ctx: Ctx, synth: Optional[Dict[str, Any]], fl: List[str]) -> List[str]:
    lines = ['## Synthesis', '']
    if not synth or synth.get('status') != 'ok':
        why = (synth or {}).get('failure', 'it was not run')
        return lines + [f'The synthesis was not written ({plain(one_line(why))}). The counts, grid and receipts above '
                        f'stand on their own.', '']
    notes: Dict[str, List[str]] = {}
    for m in synth.get('method_guard', []):
        notes.setdefault(m.get('target', ''), []).append(m.get('message', ''))
    flagged = [p for p in EDGE_PASSES if ctx.edges.get(p, {}).get('flagged')]
    changes = final_changes(ctx, synth)
    lines += ['### Opening list', '']
    lines += [f'- {f}' for f in fl] or ['- No gaps, confirmed misses or flagged edge passes.']
    lines.append('')
    by_section: Dict[str, List[Dict[str, Any]]] = {}
    for f in synth.get('findings', []):
        by_section.setdefault(f.get('section', 'patterns'), []).append(f)

    def block(title, section, extra=()):
        out = [f'### {title}', '']
        for f in by_section.get(section, []):
            out += finding_lines(ctx, f, notes, flagged, changes)
        out += list(extra)
        if len(out) == 2:
            out.append('- none')
        return out + ['']

    lines += block('Opening summary', 'opening summary')
    parts = {str(g.get('part_id')): g for g in synth.get('goal_parts', [])}
    plan_parts = list(getattr(ctx.plan, 'goal_parts', []) or [])
    if plan_parts or parts:
        lines += ['### Goal, part by part', '']
        thin = synth.get('thin', {})
        ids = [g.id for g in plan_parts] + [p for p in parts if p not in {g.id for g in plan_parts}]
        texts = {g.id: f'({plain(g.kind)}) {plain(one_line(g.text))}' for g in plan_parts}
        for pid in ids:
            g = parts.get(pid)
            lines.append(f'**{plain(pid)}** {texts.get(pid, "")}'.rstrip())
            if g is None:
                lines.append('- not covered')
            else:
                t = thin.get(pid, {})
                n = len(t.get('documents', []))
                if not g.get('supporting'):
                    label = 'insufficient evidence'
                else:
                    label = f'{plural(n, "document")}; ' + ('thin (support from fewer than 2 documents)'
                                                            if t.get('thin') else 'not thin')
                lines.append(f'- Supporting ({label}):')
                lines += [f'  - {ctx.cite(i)}' for i in g.get('supporting') or []] or ['  - none']
                lines.append('- Contradicting:')
                lines += [f'  - {ctx.cite(i)}' for i in g.get('contradicting') or []] or ['  - none']
                if g.get('limits'):
                    lines.append('- Limits beside it:')
                    lines += [f'  - {ctx.cite(i)}' for i in g['limits']]
                said = prose(ctx, g.get('assessment'))
                if g.get('inference') and not said.upper().startswith('INFERENCE'):
                    said = 'INFERENCE: ' + said
                lines.append(f'- Assessment: {said}')
            lines += [f'- Method guard: {plain(n)}' for n in notes.get(f'part {pid}', [])]
            lines.append('')
    lines += block('Patterns', 'patterns')
    thin_edges = [f'- {plain(p)} is a thin edge pass (flagged): {plural(int(ctx.edges[p].get("count", 0)), "document")}. '
                  f'This is a warning, not a finding about the corpus.' for p in flagged]
    lines += block('Edges', 'edges', thin_edges)
    lines += block('Contradictions', 'contradictions')
    lines += block('Silences', 'silences')
    lines += block('Limits and ruled-out causes', 'limits')
    lines += ['### Hypothesis', '']
    hyp = {str(h.get('part_id')): h for h in synth.get('hypothesis', [])}
    hparts = list(getattr(ctx.plan, 'hypothesis_parts', None) or [])
    hyp_texts = {p.id: p.text for p in hparts} or {HYPOTHESIS_ID: getattr(ctx.plan, 'hypothesis', '') or ''}
    hyp_ids = list(hyp_texts) + [p for p in hyp if p not in hyp_texts]
    for pid in hyp_ids:
        lines += hypothesis_part_lines(ctx, pid, hyp_texts.get(pid, ''), hyp.get(pid))
        lines += [f'- Method guard: {plain(n)}' for n in notes.get(f'hypothesis {pid}', [])]
    lines.append('')
    if synth.get('not_used') or notes.get('disconfirming'):
        lines += ['### Quotes not used', '']
        lines += [f'- {ctx.cite(n.get("quote_id"))}: {prose(ctx, n.get("reason"))}' for n in synth.get('not_used', [])]
        lines += [f'- Method guard: {plain(n)}' for n in notes.get('disconfirming', [])]
        lines.append('')
    placed = {f'finding {f.get("id")}' for f in synth.get('findings', [])}
    placed |= {f'part {g.id}' for g in plan_parts} | {f'part {p}' for p in parts}
    placed |= {f'hypothesis {p}' for p in hyp_ids} | {'disconfirming'}
    rest = [m for t, ms in notes.items() if t not in placed for m in ms]
    if rest:
        lines += ['### Other method guard notes', ''] + [f'- Method guard: {plain(m)}' for m in rest] + ['']
    if synth.get('quote_guard'):
        lines += ['### Removed by the quote guard', '',
                  'These citations were still wrong after the synthesis was asked again once, and were struck:', '']
        for q in synth['quote_guard']:
            what = q.get('what') or q.get('quote_id') or 'a quotation'   # code-made; never the model's words
            lines.append(f'- {plain(one_line(what))} in {plain(one_line(q.get("where")))}: '
                         f'{plain(one_line(q.get("reason")))}')
        lines.append('')
    return lines


def comparison_section(ctx: Ctx, comp: Optional[Dict[str, Any]], status: str,
                       synth: Optional[Dict[str, Any]] = None) -> List[str]:
    lines = ["## What the passes found that one question didn't", '']
    if status != 'ok':
        return lines + [f'Left out: {"baseline failed" if status == "failed" else "baseline off"}.', '']
    if not comp:
        return lines + ['Left out: the synthesis was not written, so there is nothing to compare.', '']
    if comp.get('status') != 'ok':
        return lines + [f'The comparison failed ({plain(one_line(comp.get("failure")))}).', '']
    if comp.get('agree'):
        lines += ['The baseline and the synthesis agree.', '']
    lines.append('Synthesis findings the baseline missed:')
    lines += [f'- {plain(s.get("finding_id"))}: {prose(ctx, s.get("explanation"))}' +
              ''.join(f'\n  - cell {ctx.cite(i)}' for i in s.get('cells') or []) for s in comp.get('synthesis_only', [])] \
        or ['- none']
    lines += ['', 'Baseline findings the passes missed (each a pass-design gap):']
    texts = comp.get('baseline_findings', {})
    # The rows the guard checks (synthesis.step10_rows, review R1b): each row id once, with its validated
    # receipts; the row's own line is written as step 10 wrote it.
    # Only validated rows print (review R1c): a saved row whose receipts are all UNVERIFIED or dropped is not
    # a pass-design gap and never reaches the guard, so it doesn't print here either.
    rows = synthesis.step10_rows(comp, ctx.ledger.rows)
    first = {}
    for b in comp.get('baseline_only', []) or []:
        first.setdefault(str(b.get('baseline_finding_id')), b)
    for fid, cells in rows.items():
        b = first[fid]
        lines.append(f'- {plain(fid)} (pass-design gap): {prose(ctx, texts.get(str(fid), ""))} {prose(ctx, b.get("explanation"))}')
        for i in cells:
            r = ctx.ledger.rows.get(str(i), {})
            lines.append(f'  - BASELINE | {ctx.doc(r.get("document", ""))} | “{plain(r.get("quote", ""))}” | '
                         f'{location(r.get("location"))} [{plain(i)}]')
        lines += final_answer(ctx, synth, str(fid), cells, comp)
    if not rows:
        lines.append('- none')
    lines += ['', 'Baseline claims dropped under rule 8 (no checked quote):']
    lines += [f'- {plain(d.get("baseline_finding_id"))}: {prose(ctx, texts.get(str(d.get("baseline_finding_id")), ""))} '
              f'({plain(one_line(d.get("reason")))})' for d in comp.get('dropped_baseline_claims', [])] or ['- none']
    if comp.get('removed'):
        lines += ['', 'References removed because they did not check out:'] + [f'- {plain(r)}' for r in comp['removed']]
    return lines + ['']


def final_answer(ctx: Ctx, synth: Optional[Dict[str, Any]], row: str, ids: List[str],
                 comp: Dict[str, Any]) -> List[str]:
    """Beside a step 10 row: what the final synthesis did with it (SPEC-DI-10d §4a.2), by the same rule the
    guard applies (synthesis.row_disposition, review N3). The row itself stays as step 10 wrote it from v1."""
    if not synth or not synth.get('final'):
        return []
    rows = synthesis.step10_rows(comp, ctx.ledger.rows)   # the guard's own row list (review R1)
    got = synthesis.row_disposition(synth, ctx.ledger.rows, row, rows)
    if got is None:
        return []
    kind, value = got
    if kind == 'used':
        return [f'  - final synthesis: used in {", ".join(plain(u) for u in value)}']
    return [f'  - final synthesis, not used: {prose(ctx, value)}']


def details(ctx: Ctx) -> List[str]:
    plan, eng = ctx.plan, ctx.engine
    cap = ctx.pkg.get('cap') or ctx.summary.get('cap') or getattr(plan, 'cap', None)
    timings = dict(ctx.summary.get('timings') or {})
    timings.update({k: v for k, v in (ctx.pkg.get('timings') or {}).items() if v is not None})
    start = timings.get('start')
    lines = ['## Run details', '']
    if eng is not None:
        lines.append('- Account: ChatGPT sign-in (billing unverified)' if getattr(eng, 'provider', None) == 'codex'
                     else f'- Account: {plain(eng.payer)}')
    if plan is not None:
        lines.append('- Models: ' + ', '.join(f'{plain(k)}={plain(v)}' for k, v in plan.models.items()))
        lines.append(f'- Sample seed: {plain(plan.seed)}')
    serial = ' (effectively serial: one model call at a time)' if cap == 1 else ''
    lines.append(f'- Cap: {plain(cap)} model calls in flight at once{serial}')
    lines.append(f'- Time from `run` start to report: '
                 f'{seconds_text(time.time() - float(start)) if start else "not recorded"}')
    lines.append(f'- Wait between plan and run: {seconds_text(timings.get("plan_to_run_wait_seconds"))} '
                 f'(shown, not counted in the run time)')
    batches = list(ctx.pkg.get('attempt2_batches') or ctx.summary.get('attempt2_batches') or [])
    if batches:
        lines.append(f'- Attempt 2: {", ".join(plain(b) for b in batches)}')
    usage = final_usage(ctx)
    flat = ', '.join(f'{plain(k)} {plain(v)}' for k, v in usage.items() if isinstance(v, (int, float, str)))
    pay = ('on a subscription this is plan usage, not a charge'
           if eng is None or eng.mode != 'api_key' else 'billed to the API key from the environment')
    if getattr(eng, 'provider', None) == 'codex':
        lines.append(f'- Usage: {flat or "not recorded"} (ChatGPT sign-in; charges are not measured here)')
        return lines + ['']
    lines.append(f'- Usage: {flat or "not recorded"} (an estimate at API rates, from the CLI\'s own JSON; {pay})')
    return lines + ['']


class CountingSubmit:
    """Wraps `submit` and sums the usage of the calls C makes (synthesis, its retry, comparison)."""

    def __init__(self, submit):
        self.submit, self.usage, self.calls = submit, {}, 0

    def __call__(self, *args, **kwargs):
        reply = self.submit(*args, **kwargs)
        if hasattr(reply, 'result') and callable(reply.result):
            reply = reply.result()
        self.calls += 1
        for k, v in (getattr(reply, 'usage', None) or {}).items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                self.usage[k] = self.usage.get(k, 0) + v
        return reply


def final_usage(ctx: Ctx) -> Dict[str, Any]:
    """Usage after the last model call. The scheduler's own total when B hands one over
    (`package['usage']`, a callable); otherwise summary.json's snapshot plus the calls C made."""
    hook = ctx.pkg.get('usage')
    if callable(hook):
        return dict(hook() or {})
    usage = dict(ctx.summary.get('usage') or {})
    counter = ctx.pkg.get('_counter')
    if counter is not None:
        for k, v in counter.usage.items():
            base = usage.get(k, 0)
            usage[k] = round(base + v, 6) if isinstance(base, (int, float)) and not isinstance(base, bool) else v
        if isinstance(usage.get('calls'), int):
            usage['calls'] += counter.calls
    return usage


def render(ctx: Ctx, synth, comp) -> str:
    fl = flags(ctx)
    status = ctx.get('baseline_status', 'off')
    lines = ['# Deep Insight report', ''] + run_record(ctx) + opening(ctx) + question_block(ctx)
    lines += synthesis_section(ctx, synth, fl) + comparison_section(ctx, comp, status, synth) + details(ctx)
    return '\n'.join(lines).rstrip() + '\n'


# ---------------------------------------------------------------- seam 4

def baseline_items(ctx: Ctx, comp: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Every quote-checked cell of every row step 10 lists under "Baseline findings the passes missed"
    (SPEC-DI-10a §3, SPEC-DI-10d §4a.2), whether or not the grid already holds its line. Only VERIFIED baseline
    receipts qualify: an UNVERIFIED quote or a claim with no quote never enters the grid."""
    if not comp or comp.get('status') != 'ok':
        return []
    rows = {str(r['id']): r for r in ledger_rows(ctx.run_dir)}
    texts = comp.get('baseline_findings', {}) or {}
    why: Dict[str, List[str]] = {}
    for b in comp.get('baseline_only', []) or []:   # every distinct explanation a merged row's entries gave
        said = str(b.get('explanation') or '').strip()
        kept = why.setdefault(str(b.get('baseline_finding_id')), [])
        if said and said not in kept:
            kept.append(said)
    out: Dict[str, Dict[str, Any]] = {}
    # From the one validated row list (synthesis.step10_rows, review R1), so the items, the guard and the
    # report agree row for row. One item per receipt, carrying every row that cites it (review blocker 6).
    for fid, cells in synthesis.step10_rows(comp, rows).items():
        for i in cells:
            item = out.setdefault(i, {'id': i, 'finding': fid, 'findings': [], 'texts': [], 'explanations': [],
                                      'text': texts.get(fid, ''), 'document': str(rows[i].get('document', ''))})
            if fid not in item['findings']:
                item['findings'].append(fid)
                item['texts'].append(texts.get(fid, ''))
                item['explanations'].append(' / '.join(why.get(fid, [])))   # step 10's own account (sweep #9)
    return list(out.values())


def add_baseline_to_grid_md(run_dir: Path, items: List[Dict[str, Any]], rows: Dict[str, Dict[str, Any]]) -> None:
    """multi-pass-grid.md gets the BASELINE column too, as grid.json does (SPEC-DI-10a §3, review final sweep #9):
    one section before the quote checks, labelled as the baseline's, never as a pass."""
    from .grid import escape_cell
    path = run_dir / 'multi-pass-grid.md'
    if not path.is_file():
        return
    text = path.read_bytes().decode('utf-8')
    if '\n## BASELINE\n' in text:
        return
    by_doc: Dict[str, List[str]] = {}
    for i in items:
        by_doc.setdefault(i['document'], []).append(i['id'])
    L = ['## BASELINE', '', 'Lines the one-question baseline found and the passes missed (step 10), given to the final '
         'synthesis. From the baseline, not a pass.', '', '| document | state | quotes | note |', '| --- | --- | --- | --- |']
    for doc, ids in by_doc.items():
        qs = '; '.join(f'{i}: "{rows.get(i, {}).get("quote", "")}" ({rows.get(i, {}).get("location", "")})' for i in ids)
        L.append(f'| {escape_cell(doc)} | QUOTES | {escape_cell(qs)} | baseline-only (step 10) |')
    block = '\n'.join(L) + '\n\n'
    # The heading line itself, at a line start, never the same words inside a cell (REG-B).
    m = re.search(r'(?m)^## Quote checks\r?$', text)
    text = text[:m.start()] + block + text[m.start():] if m else text + '\n' + block
    path.write_bytes(text.encode('utf-8'))


def final_synthesis(ctx: Ctx, submit, v1: Dict[str, Any], items: List[Dict[str, Any]], model_flags: List[str]):
    """Put each BASELINE item in grid.json under a `BASELINE` pass column, keep v1 as synthesis-v1.json, and
    write the final synthesis (one more call, and its retry). If the final call fails, v1 stands."""
    run_dir = ctx.run_dir
    grid = load_json(run_dir / 'grid.json', {}) or {}
    # Only cells this step made before (by provenance) are replaced; nothing else is ever removed.
    cells = [c for c in grid.get('cells', []) if not (c.get('pass') == 'BASELINE' and c.get('found_by') == 'baseline')]
    by_doc: Dict[str, List[str]] = {}
    for i in items:
        by_doc.setdefault(i['document'], []).append(i['id'])
    cells += [{'pass': 'BASELINE', 'document': d, 'state': 'QUOTES', 'note': 'baseline-only (step 10)',
               'quote_ids': ids, 'found_by': 'baseline'} for d, ids in by_doc.items()]
    grid['cells'] = cells
    write_json(run_dir / 'grid.json', grid)
    add_baseline_to_grid_md(run_dir, items, {str(r['id']): r for r in ledger_rows(run_dir)})
    write_json(run_dir / 'synthesis-v1.json', v1)
    final = synthesis.run(run_dir, ctx.plan, submit, model_flags, items)
    if final.get('status') != 'ok':
        v1 = dict(v1, final_synthesis=f'failed: {final.get("failure", "no usable answer")}')
        write_json(run_dir / 'synthesis.json', v1)
        return v1
    return final


def write(run_dir: Path, package: Dict[str, Any]) -> Path:
    """Run the synthesis and comparison (when not already written), then write report.md."""
    ctx = Ctx(run_dir, package)
    submit = package.get('submit')
    if submit is not None:
        submit = ctx.pkg['_counter'] = CountingSubmit(submit)
    synth_path, comp_path = ctx.run_dir / 'synthesis.json', ctx.run_dir / 'comparison.json'
    try:
        fresh = submit is not None and not synth_path.exists() and ctx.plan is not None
        model_flags = flags(ctx, for_model=True) if fresh else []
        if fresh:
            synth = synthesis.run(ctx.run_dir, ctx.plan, submit, model_flags)
        else:
            synth = load_json(synth_path)
        comp = None
        if ctx.get('baseline_status', 'off') == 'ok' and synth and synth.get('status') == 'ok':
            if submit is not None and not comp_path.exists():
                comp = comparison.run(ctx.run_dir, ctx.plan, submit, synth)   # step 10, from v1, frozen
            else:
                comp = load_json(comp_path)
        items = None
        if fresh and synth and synth.get('status') == 'ok':
            items = baseline_items(ctx, comp)
            if items:
                synth = final_synthesis(ctx, submit, synth, items, model_flags)
            synth = synthesis.scope(ctx.run_dir, ctx.plan, submit, synth, model_flags,
                                    items if synth.get('final') else None)
        text = render(ctx, synth, comp)
        path = ctx.run_dir / 'report.md'
        tmp = path.with_name('report.md.tmp')
        tmp.write_bytes((text).encode('utf-8'))
        tmp.replace(path)
        return path
    except OSError as e:
        raise InfraFailure(f'could not write the report in {ctx.run_dir}: {e.strerror or e}')


def append_rerun(run_dir: Path, package: Dict[str, Any]) -> Path:
    """Append one labelled section for a finished `deep-insight rerun`; the rest of report.md stays as is."""
    run_dir = Path(os.path.abspath(str(run_dir)))
    rdir = Path(package['dir'])
    name, p, widen = package['name'], package['pass'], package.get('widen')
    sub = Ctx(rdir, {'plan': package.get('plan')})
    original = Ctx(run_dir, {'plan': package.get('plan')})
    rows = [r for r in sub.final if r.get('pass') == p] or sub.final
    s = state_counts(sub.grid['cells'], p)
    res = result_counts(rows)
    label = f'widened: “{plain(one_line(widen))}”' if widen else 'same definition as the plan'
    lines = ['', f'## Re-run {plain(name)}', '',
             f'- Pass {plain(p)}, re-run over every document ({label}). Files: {code_span(rdir)}.',
             '- The original grid, receipts and counts above are unchanged.']
    if widen:
        lines.append('- Results here are labelled widened: they come from the wider definition, not the plan\'s.')
    lines.append('- Cells: ' + ' · '.join(f'{k} {s.get(k, 0)}' for k in CELL_STATES))
    lines.append(f'- Quotes in this re-run\'s Receipts: {len(rows)} · VERIFIED {res["VERIFIED"]} · '
                 f'UNVERIFIED {res["UNVERIFIED"]} · NOT CHECKED {res["NOT CHECKED"]}')
    drops = (sub.summary.get('drops') or {}).get(p)
    if drops:
        lines.append(f'- {plain(p)}: {plural(int(drops), "quote")} dropped by the fit filter')
    m = (sub.summary.get('miss_lines') or {}).get(p)
    if m:
        lines.append('- Miss check: ' + miss_line(p, m)[2:])
    if p in EDGE_PASSES:
        e, before = sub.edges.get(p, {}), original.edges.get(p, {})
        only = [str(i) for i in package.get('widened_only') or []]
        lines.append(f'- Edge count in this re-run: {plural(int(e.get("count", 0)), "document")} '
                     f'({", ".join(sub.doc(d) for d in e.get("documents", [])) or "none"}).')
        if widen:
            lines.append(f'- Quotes only the widened text admits ({", ".join(plain(i) for i in only) or "none listed"}) '
                         f'never lift the thin-edge flag. The original flag on {plain(p)} stands: '
                         f'{"FLAGGED, thin" if before.get("flagged") else "not flagged"}.')
        else:
            lines.append(f'- The original edge flag on {plain(p)} is recorded above and is not changed by a re-run.')
        for i in only:
            lines.append(f'  - widened only: {sub.cite(i)}')
    else:
        lines.append(f'- No thin-edge flag applies to {plain(p)}: only SURPRISES and DISCONFIRMING are edge passes.')
    path = run_dir / 'report.md'
    try:
        text = '\n'.join(lines) + '\n'
        # A report someone saved with CRLF (a Windows editor) gets its new section in CRLF too, so the file
        # never mixes line endings (review round 3).
        if path.exists() and b'\r\n' in path.read_bytes():
            text = text.replace('\n', '\r\n')
        with open(path, 'a', encoding='utf-8', newline='') as fh:
            fh.write(text)
    except OSError as e:
        raise InfraFailure(f'could not add the re-run to {path}: {e.strerror or e}')
    return path
