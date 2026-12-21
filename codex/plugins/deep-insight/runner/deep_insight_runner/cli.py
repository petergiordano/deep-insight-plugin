"""Command line: `python3 -m deep_insight_runner plan|run|rerun|rules ...` (spec 1.1, 1.2, 1.2a, 6).

Each command lives in its own module, imported only when that command runs, so a command whose
module isn't built yet fails cleanly instead of breaking the others. A command module exposes
`main(args: argparse.Namespace) -> int` and may raise any `contracts.RunnerError`; this file turns
that into the error's exit code and message.
"""
from __future__ import annotations

import argparse
import importlib
import sys
from typing import List, Optional

from .contracts import EXIT_INFRA, EXIT_USAGE, RUNNER_VERSION, RunnerError

COMMANDS = {'plan': 'plan', 'run': 'run', 'rerun': 'rerun', 'rules': 'rules'}


def _cap(value: str) -> int:
    try:
        n = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f'--cap must be a whole number of 1 or more, not {value!r}')
    if n < 1:
        raise argparse.ArgumentTypeError(f'--cap must be 1 or more, not {n}')
    return n


def _count(value: str) -> int:
    try:
        n = int(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f'--expected must be a whole number, not {value!r}')
    if n < 0:
        raise argparse.ArgumentTypeError('--expected must be 0 or more')
    return n


def build_parser(*, codex_only=False) -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(
        prog='deep-insight',
        description='Deep Insight runner: plan narrow passes over a folder of documents, then run them '
                    'with Claude or Codex. Code runs the loop; the model only extracts and writes.')
    top.add_argument('--engine', choices=('codex',) if codex_only else ('claude', 'codex'),
                     default='codex' if codex_only else 'claude',
                     help='model provider for plan, run and rerun (default: %(default)s)')
    top.add_argument('--version', action='store_true',
                     help='print the runner version, the skill folder in use, its SKILL.md sha256 and '
                          'rules digest (no model call), then exit')
    sub = top.add_subparsers(dest='command', metavar='{plan,run,rerun,rules}')

    p = sub.add_parser('plan', help='inventory a folder and write an editable plan',
                       description='Inventory a folder, draft the passes and write an editable plan file. '
                                   'Running the plan is the approval.')
    p.add_argument('folder', help='the evidence folder, read recursively; hidden files are skipped')
    p.add_argument('--goal', help='what you want to show or understand')
    p.add_argument('--question', help='the question to answer (needed when there is no goal)')
    p.add_argument('--hypothesis', help='optional; derived from the goal when left out')
    exp = p.add_mutually_exclusive_group()
    exp.add_argument('--expected', type=_count, metavar='N', help='how many documents you expect')
    exp.add_argument('--expected-list', metavar='FILE', help='a file naming the expected documents, one per line')
    p.add_argument('--out', help='where to write the plan (default: ./deep-insight-plan.md); never inside the folder')
    p.add_argument('--no-baseline', action='store_true', help='turn the one-question baseline off')
    p.add_argument('--skill', help='the Deep Insight skill folder (default: the copy installed with the runner)')
    p.add_argument('--use-api-key', action='store_true',
                   help='bill ANTHROPIC_API_KEY from your environment instead of your subscription login')

    r = sub.add_parser('run', help='run a plan and write the report',
                       description='Check the plan, run every pass, check every quote and write report.md.')
    r.add_argument('plan', help='the plan file written by `plan` (and edited by you)')
    r.add_argument('--out', help='the run folder (default: beside the plan, deep-insight-run-<stamp>)')
    r.add_argument('--cap', type=_cap, metavar='N', help="most model calls at once (overrides the plan's cap)")
    r.add_argument('--skill', help='the Deep Insight skill folder (default: the copy installed with the runner)')
    r.add_argument('--use-api-key', action='store_true',
                   help='bill ANTHROPIC_API_KEY from your environment instead of your subscription login')

    rr = sub.add_parser('rerun', help='re-run one pass of a finished run',
                        description='Re-run one pass of a finished run into reruns/<PASS>-<n>/ and append '
                                    'a labelled section to its report. The original grid never changes.')
    rr.add_argument('run_folder', help='a finished run folder')
    rr.add_argument('--pass', dest='pass_name', required=True, metavar='PASS', help='the pass to re-run')
    rr.add_argument('--widen', help='a broader reading, for SURPRISES or DISCONFIRMING only')
    rr.add_argument('--cap', type=_cap, metavar='N', help='most model calls at once')
    rr.add_argument('--skill', help='the Deep Insight skill folder (default: the one the run recorded)')
    rr.add_argument('--use-api-key', action='store_true',
                    help='bill ANTHROPIC_API_KEY from your environment instead of your subscription login')

    ru = sub.add_parser('rules', help="write or check the skill's rules.json",
                        description="Write <skill>/rules.json from SKILL.md's rule markers, or with --check "
                                    'fail when they differ.')
    ru.add_argument('--skill', help='the Deep Insight skill folder (default: the copy installed with the runner)')
    ru.add_argument('--check', action='store_true', help='compare instead of writing; non-zero on any drift')
    ru.add_argument('--deployed', action='append', default=[], metavar='DIR',
                    help='with --check: also compare a deployed copy of the skill')
    return top


def version_line() -> int:
    """Spec 1.0: one line, no model call, no sign-in. A missing or drifted skill still prints the
    version line, puts the problem on stderr, and exits with that problem's code (4)."""
    from . import rules
    head = f'deep-insight runner {RUNNER_VERSION}'
    try:
        skill = rules.resolve_skill(None)
        loaded = rules.load(skill)
    except RunnerError as error:
        print(f'{head} | skill: not usable')
        print(f'deep-insight --version: {error.text()}', file=sys.stderr)
        return error.code
    print(f'{head} | skill: {skill} ({rules.skill_layout(None)}) | SKILL.md sha256: '
          f'{loaded.skill_md_sha256[:12]} | rules digest: {loaded.digest}')
    return 0


def utf8_console() -> None:
    """W10: a Windows console may be cp1252, and `python -I` ignores PYTHONIOENCODING, so a path or quote
    outside the code page would crash a print. Write UTF-8 instead; a stream already UTF-8 (a Mac) is left
    as it is."""
    for stream in (sys.stdout, sys.stderr):
        enc = (getattr(stream, 'encoding', None) or '').lower().replace('-', '')
        if enc != 'utf8' and hasattr(stream, 'reconfigure'):
            try:
                stream.reconfigure(encoding='utf-8', errors='replace')
            except (ValueError, OSError):
                pass


def main(argv: Optional[List[str]] = None, *, codex_only=False) -> int:
    utf8_console()
    parser = build_parser(codex_only=codex_only)
    args = parser.parse_args(argv)
    if args.version:
        return version_line()
    if not args.command:
        parser.print_help()
        return EXIT_USAGE
    module_name = f'{__package__}.{COMMANDS[args.command]}'
    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError as error:
        if error.name != module_name:
            raise
        print(f'deep-insight: the `{args.command}` command is not available in this build', file=sys.stderr)
        return EXIT_INFRA
    try:
        return int(module.main(args) or 0)
    except RunnerError as error:
        print(f'deep-insight {args.command}: {error.text()}', file=sys.stderr)
        return error.code
    except KeyboardInterrupt:
        print('deep-insight: interrupted', file=sys.stderr)
        return EXIT_INFRA
    except BrokenPipeError:
        # The screen's reader closed stdout: say so once on stderr, never a traceback (review r7.3 P2).
        from .startup import silence_stdout
        silence_stdout()
        print(f'deep-insight {args.command}: the screen output (stdout) closed, so the command stopped',
              file=sys.stderr)
        return EXIT_INFRA
