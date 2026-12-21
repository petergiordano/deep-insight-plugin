"""`deep-insight rerun <run folder> --pass PASS [--widen "..."]` (spec 1.2a, D5; AC-19).

Re-runs one pass over every document (extraction, checks, fit filter, miss check, edge recount) into
`<run folder>/reruns/<PASS>-<n>/` and appends a labelled section to report.md through slice C. The
original grid, receipts and counts never change. Refused (exit 3, no analytic call) unless the
folder is a finished run whose plan.md, rules digest, SKILL.md sha256 and inventory still match its
run.json. `--widen` is for SURPRISES or DISCONFIRMING only (exit 2 otherwise); widened results are
labelled, and quotes only the wider text admits never count toward the edge count.
"""
from __future__ import annotations

import hashlib
import shlex
import json
import os
import time
from pathlib import Path

from . import checkers
from .contracts import (EDGE_PASSES, RUNNER_VERSION, InfraFailure, PlanRefused, RunnerError, UsageError,
                        write_json)
from .grid import RunState
from .run import check_fit_miss_edges, claim_folder, iso
from .scheduler import Scheduler
from . import extract


def _refuse(run_dir: Path, why: str):
    raise PlanRefused(f'{run_dir} cannot be re-run: {why}')


def _read_record(run_dir: Path) -> dict:
    record_path = run_dir / 'run.json'
    if not run_dir.is_dir() or not record_path.is_file():
        _refuse(run_dir, 'it is not a finished run folder (no run.json)')
    try:
        record = json.loads(record_path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        _refuse(run_dir, 'its run.json cannot be read')
    if not isinstance(record, dict):
        _refuse(run_dir, 'its run.json cannot be read')
    return record


def main(args) -> int:
    """Startup order (spec r7.3 §1.2): arguments, skill check, run-folder check, pre-flight, then
    reruns/<PASS>-<n>/ (its path is stdout's first line), then the first analytic call. Nothing
    before that touches the run folder."""
    from . import planfile, preflight, report, rules
    from .startup import Progress, load_rules, skill_check, stop
    name = args.pass_name
    if args.widen is not None and name not in EDGE_PASSES:
        raise UsageError(f'--widen is only for SURPRISES or DISCONFIRMING, not {name}; '
                         'a custom pass or LIMITS is re-run as written')
    if args.widen is not None and not args.widen.strip():
        raise UsageError('--widen needs the broader reading, in words')

    run_dir = Path(os.path.realpath(Path(args.run_folder).expanduser()))
    # The skill to check is --skill, else the one the run recorded; reading run.json makes no call.
    skill_arg = getattr(args, 'skill', None)
    record = None
    if not skill_arg:
        record = _read_record(run_dir)
        skill_arg = record.get('skill_path') or record.get('skill_dir') or ''
        if not skill_arg:
            _refuse(run_dir, 'its run.json does not name the skill folder')
    skill_dir = skill_check(skill_arg)                                   # exit 4, no call
    loaded = load_rules(skill_dir)

    if record is None:
        record = _read_record(run_dir)                                   # exit 3, no call
    if not record.get('finished') or not (run_dir / 'plan.md').is_file():
        _refuse(run_dir, 'the run never finished')
    plan_md = run_dir / 'plan.md'
    if hashlib.sha256(plan_md.read_bytes()).hexdigest() != record.get('plan_sha256'):
        _refuse(run_dir, 'plan.md changed since the run')
    command = rules.command(getattr(args, 'engine', 'claude'))
    made_with = (f'. It was made with the skill at {record.get("skill_dir") or "an unrecorded folder"} '
                 f'(SKILL.md sha256 {str(record.get("skill_md_sha256") or "unrecorded")[:12]}, '
                 f'{record.get("runner_version") or "an unrecorded runner"}). To re-run it, point --skill at a '
                 f'copy of that skill: {command} rerun {shlex.quote(str(run_dir))} --pass {name} --skill <that '
                 f'folder>; or '
                 f'start a new run of its plan with the current skill')   # review final sweep #5
    if loaded.digest != record.get('rules_digest'):
        _refuse(run_dir, f'the rules in {loaded.path} changed since the run (rules digest differs){made_with}')
    if loaded.skill_md_sha256 != record.get('skill_md_sha256'):
        _refuse(run_dir, f'{skill_dir / "SKILL.md"} changed since the run (sha256 differs){made_with}')
    plan = planfile.load(plan_md, skill_dir)    # refuses when the documents changed (refusal 7)
    if plan.inventory.digest != record.get('inventory_digest'):
        _refuse(run_dir, 'the evidence folder changed since the run')
    try:
        spec = plan.pass_named(name)
    except StopIteration:
        raise UsageError(f'the run has no pass named {name}; its passes are '
                         + ', '.join(p.name for p in plan.passes))

    # The original grid is input too: read it now, so a missing or broken grid.json refuses before
    # the pre-flight calls Claude, not after the re-run's calls (review r7.3 P2).
    try:
        grid = json.loads((run_dir / 'grid.json').read_text(encoding='utf-8'))
        original_edges = list(grid.get('edges', []))
    except (OSError, ValueError, AttributeError, TypeError):
        _refuse(run_dir, 'its grid.json cannot be read')

    provider = getattr(plan, 'provider', 'claude')
    previous = record.get('engine', {})
    if not isinstance(previous, dict) or previous.get('provider', 'claude') != provider:
        _refuse(run_dir, 'the recorded engine differs from the plan')
    engine = preflight.select(args, provider)
    if provider == 'codex' and (record.get('account') != engine.account_record()['account']
                                     or previous.get('auth_method') != engine.auth_method
                                     or previous.get('mode') != engine.mode):
        _refuse(run_dir, 'the Codex sign-in method or billing mode changed')

    cap = args.cap or record.get('cap') or plan.cap
    start = time.time()
    reruns = run_dir / 'reruns'
    out = claim_folder((reruns / f'{name}-{n}' for n in range(1, 100)),
                       f'no free rerun folder name for {name} in {reruns} through {name}-99')
    label = out.name
    n = int(label.rsplit('-', 1)[1])
    say = None
    try:
        say = Progress(out)
        return _rerun(run_dir, out, label, name, n, spec, plan, engine, skill_dir, cap, start, args, say, report,
                      original_edges)
    except RunnerError as error:
        stop(say, out, error.code, str(error))
        raise
    except BaseException as error:
        stop(say, out, 1, f'{type(error).__name__}: {error}')
        raise


def _rerun(run_dir, out, label, name, n, spec, plan, engine, skill_dir, cap, start, args, say, report,
           original_edges) -> int:
    try:
        (out / 'dispatch.jsonl').touch()
        sched = Scheduler(cap, out / 'dispatch.jsonl')
        state = RunState(plan, out, skill_dir, sched, passes=[spec], id_prefix=f'R{n}-', widen=args.widen)
        try:
            say(f're-running {name} into {out}' + (' (widened)' if args.widen else ''))
            extract.run_passes(state, say)
            check_fit_miss_edges(state, say)
            end = time.time()
            timings = {'start': start, 'end': end, 'seconds': round(end - start, 1),
                       'plan_to_run_wait_seconds': None}
            usage = dict(sched.usage, calls=sched.calls)
            if sched.stopped:
                state.warnings.append(f'the engine stopped accepting calls: {sched.stop_detail}')
            state.write(baseline_status='off', cap=cap, timings=timings, usage=usage)
        finally:
            sched.close()
        original = {}
        for e in original_edges:
            if isinstance(e, dict):
                original[e.get('pass')] = e
        flag_lifted = False
        if name in EDGE_PASSES and not args.widen and state.edges:
            was = original.get(name, {}).get('flagged')
            flag_lifted = bool(was) and not state.edges[0].flagged
        write_json(out / 'rerun.json', {'runner_version': RUNNER_VERSION, 'command': 'rerun', 'pass': name,
                                        'label': label, 'widen': args.widen, 'cap': cap, 'started': iso(start),
                                        'finished': iso(time.time()), **engine.account_record(),
                                        'engine': {'provider': engine.provider, 'version': engine.version,
                                                   'mode': engine.mode, 'auth_method': engine.auth_method},
                                        'skill_path': str(skill_dir),
                                        'scripts_sha256': checkers.script_hashes(skill_dir)})
        pkg = {'name': label, 'dir': out, 'pass': name, 'widen': args.widen,
               'flag_lifted_by_unwidened': flag_lifted,
               'widened_only': [q['id'] for q in state.quotes if q['widened_only']]}
        report.append_rerun(run_dir, pkg)
    except OSError as error:
        raise InfraFailure(f'the re-run could not write its records in {out}: {error.strerror or error}')
    say(f're-run {label} written to {out}; report.md has a new section')
    say.done((run_dir / 'report.md').resolve())
    return 0
