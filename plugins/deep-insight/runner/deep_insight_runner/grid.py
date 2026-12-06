"""The run's state, and the grid files B hands to C (spec 1.4, 2 step 7; FOUNDATION seam 3).

`RunState` holds every cell (pass x document) and every quote, with what each step did to it. At the
end `write` renders `grid.json`, `multi-pass-grid.md` (ending with `## Receipts`), `receipts.json`
and `summary.json`. The `## Receipts` table lists exactly the receipts.json rows not dropped, in the
same order, so the report's counts and the table agree row for row.
"""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from .checkers import escape_cell
from .contracts import (CELL_STATES, EDGE_PASSES, EdgeRecord, GridCell, PassSpec, Plan, ReceiptRow, Summary,
                        write_json)


class RunState:
    def __init__(self, plan: Plan, run_dir: Path, skill_dir: Path, sched, *, passes: Optional[List[PassSpec]] = None,
                 id_prefix: str = '', widen: Optional[str] = None):
        self.plan = plan
        self.inv = plan.inventory
        self.rules = plan.rules
        self.run_dir = Path(run_dir)
        self.skill_dir = Path(skill_dir)
        self.sched = sched
        self.passes: List[PassSpec] = list(passes if passes is not None else plan.passes)
        self.id_prefix = id_prefix
        self.widen = widen
        self.lock = threading.Lock()
        self.cells: Dict[tuple, Dict[str, Any]] = {}
        self.quotes: List[Dict[str, Any]] = []
        self.by_id: Dict[str, Dict[str, Any]] = {}
        self.attempt2: List[str] = []
        self.drops: Dict[str, int] = {p.name: 0 for p in self.passes}
        self.miss: Dict[str, Dict[str, Any]] = {}
        self.fit_records: Dict[str, Dict[str, Any]] = {}   # fit/<PASS>.json, plus the edge recheck
        self.edges: List[EdgeRecord] = []
        self.warnings: List[str] = []
        self.counters: Dict[str, int] = {}
        for p in self.passes:
            for d in self.inv.documents:
                self.cells[(p.name, d.path)] = {
                    'state': 'NOT READ', 'note': '' if d.read else f'NOT READ: {d.reason}', 'quote_ids': [],
                    'found_by': 'pass', 'code_note': '' if d.read else f'NOT READ: {d.reason}'}

    def doc(self, path: str):
        return next((d for d in self.inv.documents if d.path == path), None)

    def new_id(self, kind: str) -> str:
        with self.lock:
            self.counters[kind] = self.counters.get(kind, 0) + 1
            return f'{self.id_prefix}{kind}{self.counters[kind]}'

    def add_quote(self, pass_name: str, document: str, quote: str, location: str, source: str = 'pass',
                  kind: Optional[str] = None) -> Dict[str, Any]:
        qid = self.new_id(kind or f'{pass_name}-')
        q = {'id': qid, 'pass': pass_name, 'document': document, 'quote': quote, 'location': location,
             'source': source, 'method': '', 'result': '', 'link': '', 'checked_at': '', 'fits': True,
             'coverage_only': False, 'dropped': False, 'drop_reason': '', 'widened_only': False,
             'fit_status': 'pending'}
        with self.lock:
            self.quotes.append(q)
            self.by_id[qid] = q
        return q

    def verified(self, q: Dict[str, Any]) -> bool:
        return q['result'].startswith('VERIFIED')

    def live(self, pass_name: str) -> List[Dict[str, Any]]:
        """The pass's quotes still in the grid."""
        return [q for q in self.quotes if q['pass'] == pass_name and not q['dropped'] and q['source'] != 'miss candidate']

    # ------------------------------------------------------------ writing

    def grid_cells(self) -> List[GridCell]:
        out = []
        for p in self.passes:
            for d in self.inv.documents:
                c = self.cells[(p.name, d.path)]
                out.append(GridCell(pass_name=p.name, document=d.path, state=c['state'], note=c['note'],
                                    quote_ids=list(c['quote_ids']), found_by=c['found_by'],
                                    code_note=c.get('code_note', '')))
        return out

    def receipt_rows(self) -> List[ReceiptRow]:
        rows = []
        for q in self.quotes:
            # Unconfirmed miss candidates stay in the ledger as dropped rows (misses.py marks them).
            # Eligible for synthesis: verified, still in the grid, ruled on by a judge (the fit judge,
            # or the miss-check judge for a confirmed miss), not widened-only, not an edge-pass coverage line.
            eligible = (self.verified(q) and not q['dropped'] and not q['widened_only']
                        and (q['source'] == 'baseline' or q.get('fit_status') == 'judged')
                        and not (q['coverage_only'] and q['pass'] in EDGE_PASSES))
            rows.append(ReceiptRow(id=q['id'], pass_name=q['pass'], document=q['document'], quote=q['quote'],
                                   location=q['location'], link=q['link'], method=q['method'], result=q['result'],
                                   fits=q['fits'], coverage_only=q['coverage_only'], eligible=eligible,
                                   dropped=q['dropped'], source=q['source'], checked_at=q['checked_at']))
        return rows

    def state_counts(self) -> Dict[str, Dict[str, int]]:
        out: Dict[str, Dict[str, int]] = {}
        for c in self.grid_cells():
            out.setdefault(c.pass_name, {s: 0 for s in CELL_STATES})[c.state] += 1
        return out

    def method_counts(self, rows: List[ReceiptRow]) -> Dict[str, int]:
        counts = {'script verified': 0, 'model verified': 0, 'UNVERIFIED': 0, 'NOT CHECKED': 0}
        for r in rows:
            if r.dropped:
                continue
            if r.result.startswith('VERIFIED'):
                counts['model verified' if r.method == 'model re-read' else 'script verified'] += 1
            elif r.result.startswith('UNVERIFIED'):
                counts['UNVERIFIED'] += 1
            else:
                counts['NOT CHECKED'] += 1
        return counts

    def write(self, *, baseline_status: str, cap: int, timings: Dict[str, Any], usage: Dict[str, Any],
              extra_warnings: List[str] = ()) -> Summary:
        cells = self.grid_cells()
        rows = self.receipt_rows()
        write_json(self.run_dir / 'grid.json', {'cells': [c.to_json() for c in cells],
                                                'edges': [e.to_json() for e in self.edges]})
        write_json(self.run_dir / 'receipts.json', {'quotes': [r.to_json() for r in rows]})
        summary = Summary(state_counts=self.state_counts(), method_counts=self.method_counts(rows),
                          drops=dict(self.drops), miss_lines=dict(self.miss), attempt2_batches=list(self.attempt2),
                          baseline_status=baseline_status, cap=cap, timings=timings, usage=usage,
                          warnings=list(extra_warnings) + list(self.warnings),
                          edges=[e.to_json() for e in self.edges])
        write_json(self.run_dir / 'summary.json', summary)
        (self.run_dir / 'multi-pass-grid.md').write_bytes((self.markdown(cells, rows, summary)).encode('utf-8'))
        return summary

    def markdown(self, cells: List[GridCell], rows: List[ReceiptRow], summary: Summary) -> str:
        from .extract import pass_text   # local import: extract imports this module
        title = 'Multi-pass grid' + (f' (re-run{", widened" if self.widen else ""})' if self.id_prefix else '')
        L = [f'# {title}', '']
        if self.widen:
            L += [f'Widened reading for this re-run: {self.widen}. Quotes only the wider reading admits are '
                  'labelled widened and never count toward the edge count.', '']
        L += ['## Passes', '']
        for p in self.passes:
            L += [f'### {p.name}' + (' (fixed)' if p.fixed else ''), '', pass_text(self, p, 'judge'), '']
        for p in self.passes:
            L += [f'## {p.name}', '', '| document | state | quotes | note |', '| --- | --- | --- | --- |']
            for c in cells:
                if c.pass_name != p.name:
                    continue
                qs = '; '.join(f'{qid}: "{self.by_id[qid]["quote"]}" ({self.by_id[qid]["location"]})'
                               for qid in c.quote_ids if qid in self.by_id)
                note = c.note + (' (found by miss check)' if c.found_by == 'miss check' and 'miss check' not in c.note
                                 else '')
                L.append(f'| {escape_cell(c.document)} | {c.state} | {escape_cell(qs)} | {escape_cell(note)} |')
            sc = summary.state_counts.get(p.name, {})
            L += ['', 'Cells: ' + ', '.join(f'{s} {sc.get(s, 0)}' for s in CELL_STATES) +
                  f'. Dropped by the fit filter: {self.drops.get(p.name, 0)}.']
            m = self.miss.get(p.name)
            if m:
                L.append(miss_line(p.name, m))
            L.append('')
        L += ['## Quote checks', '']
        L += [f'- {k}: {v}' for k, v in summary.method_counts.items()]
        if self.edges:
            L += ['', '## Edge count', '']
            for e in self.edges:
                L.append(f'- {e.pass_name}: {e.count} documents (threshold {e.threshold:g})'
                         + (', FLAGGED: thin edge pass' if e.flagged else '') +
                         (': ' + ', '.join(e.documents) if e.documents else ''))
        L += ['', '## Receipts', '', '| ' + ' | '.join(
            ('quote id', 'pass', 'document', 'quote', 'link', 'check method', 'result', 'checked at')) + ' |',
              '| ' + ' | '.join(['---'] * 8) + ' |']
        for r in rows:
            if r.dropped:
                continue
            L.append('| ' + ' | '.join(escape_cell(x) for x in (r.id, r.pass_name, r.document, r.quote, r.link,
                                                                 r.method, r.result, r.checked_at)) + ' |')
        return '\n'.join(L) + '\n'


def miss_line(pass_name: str, m: Dict[str, Any]) -> str:
    if m.get('available', 0) == 0:
        return f'Miss check {pass_name}: 0/0, none available.'
    if m.get('failed'):
        return f'Miss check {pass_name}: failed ({m.get("detail", "")}); {m.get("sampled", 0)} cells were to be re-read.'
    return (f'Miss check {pass_name}: {m["confirmed"]}/{m["sampled"]} confirmed misses '
            f'(possible misses: {m.get("possible", 0)}; independent re-read).')
