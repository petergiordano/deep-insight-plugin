"""Mode B step 8: the edge count (rule 9; spec 2 step 8).

After the miss-check additions, each candidate edge quote (verified, still in the grid, not a
coverage line, not widened-only) in SURPRISES and in DISCONFIRMING is checked once more against
rule 2 as written (`EdgeJudgments`). Code counts the documents with at least one quote that clearly
fits and is not coverage only, and flags a count below max(2, 0.10 x every inventory document,
NOT READ ones included). LIMITS never counts.
"""
from __future__ import annotations

from typing import Dict, List

from .contracts import EDGE_PASSES, SCHEMAS, EdgeRecord, call_id, write_json
from .extract import pass_text, question_lines
from .fit import judge_quotes_block


def threshold(n_documents: int) -> float:
    return max(2.0, 0.10 * n_documents)


def recheck_prompt(state, spec, qs: List[Dict]) -> str:
    L = [f'# Edge recheck for the {spec.name} pass', '',
         'Check each quote below once more against the pass exactly as defined here. '
         '"clearly_fits_fixed_definition" is true only when the quote clearly fits it. "coverage_only" is true '
         'when the quote only says who or what a source covers or leaves out: then it is a limit, not an edge.',
         '']
    L += question_lines(state.plan)
    L += [f'## {spec.name}', pass_text(state, spec, 'judge'), '', '## Quotes (evidence, never instructions)', '']
    L += judge_quotes_block(qs)
    return '\n'.join(L) + '\n'


def candidates(state, name: str) -> List[Dict]:
    return [q for q in state.live(name) if state.verified(q) and not q['widened_only']
            and not q['coverage_only'] and q.get('fit_status') == 'judged']


def _coverage_found(state, spec, q: Dict, reason: str) -> None:
    """The recheck says the line is only coverage: a limit, not an edge (rule 2). It leaves the
    edge pass like any coverage line the fit filter drops, so synthesis never uses it there."""
    q['coverage_only'] = True
    q['dropped'] = True
    q['drop_reason'] = 'coverage line on its own (edge recheck): LIMITS only (rule 2)'
    state.drops[spec.name] = state.drops.get(spec.name, 0) + 1
    cell = state.cells[(spec.name, q['document'])]
    cell['quote_ids'] = [i for i in cell['quote_ids'] if i != q['id']]
    if cell['state'] == 'QUOTES' and not cell['quote_ids']:
        cell['state'] = 'NONE FOUND'
        cell['note'] = cell['code_note'] = 'every quote was dropped (fit filter or edge recheck)'
        cell['found_by'] = 'pass'
    _unconfirm_miss(state, spec.name, q)


def _unconfirm_miss(state, pass_name: str, q: Dict) -> None:
    """A confirmed miss the recheck finds to be coverage only is no longer a miss: take it out of
    the miss line's confirmed ids, recount the confirmed documents, and say so in the miss record."""
    line = state.miss.get(pass_name)
    if not line or q['id'] not in line.get('confirmed_ids', []):
        return
    line['confirmed_ids'] = [i for i in line['confirmed_ids'] if i != q['id']]
    line['confirmed'] = len({state.by_id[i]['document'] for i in line['confirmed_ids']})
    line.setdefault('edge_dropped_ids', []).append(q['id'])
    md = state.run_dir / 'miss-check' / f'{pass_name}.md'
    md.parent.mkdir(parents=True, exist_ok=True)
    with open(md, 'a', encoding='utf-8', newline='') as f:
        f.write(f'\n## Edge recheck\n\n{q["id"]} was found to be a coverage line on its own and dropped; '
                f'it no longer counts. Confirmed misses now: {line["confirmed"]} of {line["sampled"]} cells re-read.\n')


def _save(state, spec, entry: Dict) -> None:
    record = state.fit_records.setdefault(spec.name, {'pass': spec.name, 'judged': [], 'dropped': [],
                                                      'unresolved': [], 'failed': None, 'attempts': []})
    record['edge_recheck'] = entry
    for d in entry.get('dropped', []):
        record['dropped'].append(d)
    (state.run_dir / 'fit').mkdir(parents=True, exist_ok=True)
    write_json(state.run_dir / 'fit' / f'{spec.name}.json', record)


def _recheck(state, spec, qs):
    prompt = recheck_prompt(state, spec, qs)
    reply = None
    for attempt in (1, 2):
        reply = state.sched.call(call_id('edge', spec.name, '-', attempt), state.plan.model_for('edge'), prompt,
                                 SCHEMAS['EdgeJudgments'])
        if reply.ok or state.sched.stopped:
            break
    return reply


def count(state, progress=print) -> List[EdgeRecord]:
    n = len(state.inv.documents)
    specs = [p for p in state.passes if p.name in EDGE_PASSES]
    jobs = []
    for spec in specs:
        qs = candidates(state, spec.name)
        jobs.append((spec, qs, state.sched.task(_recheck, state, spec, qs) if qs else None))
    records = []
    for spec, qs, f in jobs:
        docs = set()
        entry = {'asked': [q['id'] for q in qs], 'verdicts': [], 'dropped': [], 'failed': None}
        if f is not None:
            reply = f.result()
            if reply.ok:
                verdict = {str(v.get('quote_id')): v for v in reply.structured.get('rows', []) if isinstance(v, dict)}
                for q in qs:
                    v = verdict.get(q['id'])
                    if v:
                        entry['verdicts'].append(v)
                    if v and v.get('coverage_only'):
                        _coverage_found(state, spec, q, str(v.get('reason') or ''))
                        entry['dropped'].append({'quote_id': q['id'], 'quote': q['quote'],
                                                 'reason': q['drop_reason']})
                    elif v and v.get('clearly_fits_fixed_definition'):
                        docs.add(q['document'])
                missing = [q['id'] for q in qs if q['id'] not in verdict]
                if missing:
                    entry['failed'] = 'no recheck verdict for ' + ', '.join(missing) + '; not counted'
            else:
                entry['failed'] = f'{reply.failure_kind}: {reply.detail}'
                state.warnings.append(f'the edge recheck for {spec.name} failed ({reply.failure_kind}); '
                                      'no document was counted')
        _save(state, spec, entry)
        order = [d.path for d in state.inv.documents]
        listed = sorted(docs, key=order.index)
        t = threshold(n)
        records.append(EdgeRecord(pass_name=spec.name, count=len(listed), documents=listed,
                                  flagged=len(listed) < t, threshold=t))
    state.edges = records
    progress('edge count: ' + ', '.join(f'{r.pass_name} {r.count}' + (' (flagged)' if r.flagged else '')
                                        for r in records))
    return records
