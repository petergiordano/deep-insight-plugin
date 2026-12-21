"""`deep-insight run <plan>`: SKILL.md Mode B steps 1-8, then C's synthesis and report (spec 1.2, 2).

Order: plan check (refusals, exit 3, no call); pre-flight; run folder; plan.md, inventory and
copies; the baseline, dispatched first; one worker per pass and batch; quote checks and re-reads; the
fit filter; the miss check; the edge count; the grid files; then `report.write` (slice C). One
scheduler carries every model call under one cap. Exit 0 once report.md exists; exit 1 when the run
started but couldn't finish its records or its report.
"""
from __future__ import annotations

import os
import time
from concurrent.futures import wait as futures_wait
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, Optional

from . import baseline as baseline_mod
from . import checkers, edges, extract, fit, misses
from .contracts import RUNNER_VERSION, InfraFailure, UsageError, write_json
from .grid import RunState
from .scheduler import Scheduler


def say(text: str) -> None:
    print(text, flush=True)


def iso(t: Optional[float]) -> Optional[str]:
    return datetime.fromtimestamp(t).astimezone().isoformat(timespec='seconds') if t else None


def plan_wait(plan, start: float) -> Optional[float]:
    if not plan.written_at:
        return None
    try:
        written = datetime.fromisoformat(plan.written_at.replace('Z', '+00:00')).timestamp()
    except ValueError:
        return None
    return round(start - written, 1)


def claim_folder(candidates: Iterable[Path], exhausted: str) -> Path:
    for candidate in candidates:
        try:
            candidate.mkdir(parents=True)
        except FileExistsError:
            continue
        except OSError as error:
            raise InfraFailure(f'cannot create {candidate}: {error.strerror or error}')
        return candidate
    raise InfraFailure(exhausted)


def run_record(plan, engine, skill_dir: Path, cap: int, start: float) -> Dict[str, Any]:
    rules = plan.rules
    return {'runner_version': RUNNER_VERSION, 'command': 'run', 'plan': str(plan.path),
            'plan_sha256': plan.sha256, 'plan_written_at': plan.written_at, 'folder': str(plan.folder),
            'skill_dir': str(skill_dir), 'skill_md_sha256': rules.skill_md_sha256,
            'skill_version': rules.skill_md_sha256,   # the skill's version is its SKILL.md sha256
            'rules_digest': rules.digest,
            'rules_path': str(rules.path), 'inventory_digest': plan.inventory_digest,
            'scripts_sha256': checkers.script_hashes(skill_dir),
            **engine.account_record(), 'engine': {'provider': engine.provider, engine.provider: engine.claude, 'version': engine.version,
                                                'mode': engine.mode, 'auth_method': engine.auth_method,
                                                'key_source': engine.key_source},
            'notices': list(engine.notices), 'models': dict(plan.models), 'cap': cap, 'seed': plan.seed,
            'baseline': 'on' if plan.baseline else 'off', 'warnings': list(plan.warnings),
            'started': iso(start), 'started_epoch': start, 'plan_to_run_wait_seconds': plan_wait(plan, start),
            'finished': None}


def analyse(state: RunState, progress=say) -> None:
    """Steps 4-8 for state.passes (shared by `run` and `rerun`)."""
    extract.run_passes(state, progress)


def check_fit_miss_edges(state: RunState, progress=say) -> None:
    fit.check_all(state, progress)
    fit.fit_filter(state, progress)
    results = misses.extract_candidates(state, progress)
    if any(r.get('candidates') for r in results):
        fit.check_all(state, progress)       # candidates are checked as in step 5
    misses.judge_candidates(state, results, progress)
    fit.write_quotes(state)                   # final quotes.json (receipts.md matches it)
    edges.count(state, progress)


def execute(plan, engine, run_dir: Path, skill_dir: Path, cap: int, skill_layout: str = '--skill',
            *, default_out: bool = False) -> int:
    """Startup step 5 onward: create the run folder, print its path first, then the work. Any
    failure once the folder exists ends progress.log with `stopped: exit <code>: <reason>`."""
    from .contracts import RunnerError
    from .startup import Progress, plugin_version, stop
    start = time.time()
    if default_out:
        candidates = (run_dir if n == 1 else run_dir.with_name(f'{run_dir.name}-{n}') for n in range(1, 100))
        run_dir = claim_folder(candidates, f'no free run folder name for {run_dir} through {run_dir.name}-99')
    else:
        run_dir = claim_folder((run_dir,), f'--out {run_dir} was taken before it could be claimed')
    say = None
    try:
        say = Progress(run_dir)
        return _execute(plan, engine, run_dir, skill_dir, cap, skill_layout, plugin_version(), start, say)
    except RunnerError as error:
        stop(say, run_dir, error.code, str(error))
        raise
    except KeyboardInterrupt:
        stop(say, run_dir, 1, 'interrupted')
        raise
    except BaseException as error:
        stop(say, run_dir, 1, f'{type(error).__name__}: {error}')
        raise


def _execute(plan, engine, run_dir: Path, skill_dir: Path, cap: int, skill_layout: str, plugin_version: str,
             start: float, say) -> int:
    from . import report   # slice C
    (run_dir / 'plan.md').write_bytes(Path(plan.path).read_bytes())
    plan.inventory.write(run_dir)
    record = run_record(plan, engine, skill_dir, cap, start)
    record.update(plugin_version=plugin_version, skill_path=str(skill_dir), skill_layout=skill_layout)
    write_json(run_dir / 'run.json.partial', record)
    sched = Scheduler(cap, run_dir / 'dispatch.jsonl')
    (run_dir / 'dispatch.jsonl').touch()
    state = RunState(plan, run_dir, skill_dir, sched)
    say(f'plan accepted: {plan.path}')
    if engine.provider == 'codex':
        say('engine: Codex, ChatGPT sign-in (billing unverified)')
    else:
        say(f'billed to: {engine.payer}')                                    # L-1, never the key itself
    from .inventory import pdftotext_used
    used = pdftotext_used()                                                # L-2, R5b: only if a PDF was read
    if used:
        say(used)
    for w in plan.warnings:
        say(w)
    try:
        base = None
        if plan.baseline:
            base = baseline_mod.BaselineRun(state)
            base.start()
            say('baseline dispatched')
            # Spec §2 step 2 (D6): the baseline runs first, before any worker. Workers start once
            # its reply is back, so the call log's first analytic call is always the baseline (S-69).
            futures_wait([base.future])
        else:
            baseline_mod.write_off(run_dir)
        analyse(state, say)
        baseline_status = 'off'
        if base is not None:
            baseline_status = base.finish()
            say(f'baseline {baseline_status}')
        check_fit_miss_edges(state, say)
        timings = {'start': start, 'end': None, 'seconds': None,
                   'plan_to_run_wait_seconds': record['plan_to_run_wait_seconds']}
        usage = dict(sched.usage, calls=sched.calls)
        if sched.stopped:
            state.warnings.append(f'the engine stopped accepting calls: {sched.stop_detail}')
        state.write(baseline_status=baseline_status, cap=cap, timings=timings, usage=usage,
                    extra_warnings=list(plan.warnings))
        say('grid written: ' + str(run_dir / 'multi-pass-grid.md'))
        record.update(baseline_status=baseline_status, attempt2_batches=state.attempt2, usage=usage)
        write_json(run_dir / 'run.json.partial', record)
        package = {'plan': plan, 'engine': engine, 'submit': sched.call, 'baseline_status': baseline_status,
                   'warnings': list(plan.warnings) + list(state.warnings), 'timings': timings,
                   'run_dir': run_dir, 'skill_dir': skill_dir, 'cap': cap, 'attempt2_batches': list(state.attempt2),
                   'skill_layout': skill_layout, 'plugin_version': plugin_version,
                   'runner_version': RUNNER_VERSION,
                   # called by the report after synthesis/comparison, so its totals include them
                   'usage': lambda: dict(sched.usage, calls=sched.calls)}
        path = report.write(run_dir, package)
        end = time.time()
        record.update(finished=iso(end), finished_epoch=end, seconds=round(end - start, 1), report=str(path),
                      usage=dict(sched.usage, calls=sched.calls))
        write_json(run_dir / 'run.json', record)
        (run_dir / 'run.json.partial').unlink()
    except OSError as error:
        raise InfraFailure(f'the run could not write its records in {run_dir}: {error.strerror or error}')
    finally:
        sched.close()
    say(f'report: {path}')
    counts = state.state_counts()
    total = {}
    for per in counts.values():
        for s, n in per.items():
            total[s] = total.get(s, 0) + n
    say('cells: ' + ', '.join(f'{s} {n}' for s, n in total.items()))
    say.done(Path(path).resolve())
    return 0


def main(args) -> int:
    """Startup order (spec §1.2): arguments, skill check, plan check, pre-flight,
    then the run folder (its path is stdout's first line), then the first analytic call."""
    from . import planfile, preflight
    from .startup import layout, load_rules, skill_check
    default_out = args.out is None
    if not default_out:
        out = Path(args.out).expanduser()
        # Resolve the parent so an existing or racing symlink at the final name counts as taken.
        run_dir = out.parent.resolve() / out.name
        if os.path.lexists(run_dir):
            raise UsageError(f'--out {run_dir} already exists; choose a new folder')
    skill_dir = skill_check(args.skill)                                     # 2. exit 4, no call
    load_rules(skill_dir)
    plan = planfile.load(Path(args.plan).expanduser().resolve(), skill_dir)  # 3. exit 3, no call
    if default_out:
        run_dir = Path(plan.path).resolve().parent / f'deep-insight-run-{time.strftime("%Y%m%d-%H%M%S")}'
    folder = Path(plan.folder).resolve()
    if run_dir == folder or folder in run_dir.parents:
        raise UsageError(f'--out {run_dir} is inside the evidence folder {folder}; choose a folder outside it')
    cap = args.cap or plan.cap
    engine = preflight.select(args, getattr(plan, 'provider', 'claude'))         # 4. exit 4
    return execute(plan, engine, run_dir, skill_dir, cap, layout(skill_dir, bool(args.skill)),
                   default_out=default_out)                                # 5, 6
