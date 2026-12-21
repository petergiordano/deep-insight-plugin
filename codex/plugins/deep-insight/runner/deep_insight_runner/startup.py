"""Startup pieces shared by `plan`, `run` and `rerun` (spec r7.3 §1.0, §1.2 "Startup order", §5.2).

Order: arguments, the skill check (no call), the input check (no call), the pre-flight, then the
output folder, whose absolute path is the first line on stdout (flushed), then the first analytic
call. A failure before the folder exists writes nothing to disk and prints only to stderr.

`Progress` is the screen plus `<folder>/progress.log`: every step line goes to both, in the same
order; the log ends `done: <report path>` or `stopped: exit <code>: <reason>`.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Optional

from . import rules as rules_mod
from .contracts import EnvironmentMissing, InfraFailure, Rules

REINSTALL = 'reinstall the plugin, or pass `--skill`'
SCRIPTS = ('check_batch.py', 'check_quotes.py')
NOT_A_PLUGIN = 'not installed as plugin'


def skill_check(arg: Optional[str]) -> Path:
    """§1.0's check with no call: the folder resolves, SKILL.md is there, rules.json matches its
    markers, and both checker scripts are there. Any failure: exit 4, naming the file."""
    try:
        skill = rules_mod.resolve_skill(arg)
    except EnvironmentMissing:
        raise
    except Exception as error:   # UsageError from resolve_skill: no SKILL.md
        folder = Path(arg).expanduser().resolve() if arg else None
        where = f' in {folder}' if folder else ''
        raise EnvironmentMissing(f'skill check failed: SKILL.md is missing{where}; {REINSTALL}') from error
    missing = [name for name in SCRIPTS if not (skill / 'scripts' / name).is_file()]
    if missing:
        raise EnvironmentMissing(f'skill check failed: scripts/{missing[0]} is missing in {skill}; {REINSTALL}')
    if not (skill / 'rules.json').is_file():
        raise EnvironmentMissing(f'skill check failed: rules.json is missing in {skill}; {REINSTALL}')
    problems = rules_mod.check(skill)
    if problems:
        raise EnvironmentMissing(f'skill check failed: rules.json does not match SKILL.md in {skill}; {REINSTALL}',
                                 problems)
    return skill


def load_rules(skill: Path) -> Rules:
    try:
        return rules_mod.load(skill)
    except EnvironmentMissing as error:
        raise EnvironmentMissing(f'skill check failed: {error.text()}; {REINSTALL}')


def layout(skill: Path, from_flag: bool) -> str:
    """CONTRACT.md item 21: `--skill` whenever the flag gave the folder, else the default's layout."""
    return '--skill' if from_flag else rules_mod.skill_layout(None)


def plugin_version() -> str:
    """plugin.json's version when this runner sits in a plugin tree (<root>/.claude-plugin/plugin.json,
    <root> two folders above the package), whatever the skill layout; else `not installed as plugin`."""
    return rules_mod.plugin_version()


class Progress:
    """Record the claiming PID, then send step lines to stdout and `<folder>/progress.log`.

    The log exists before stdout's first line, so a screen that closes at once (BrokenPipeError)
    still leaves a log the caller's failure handling can end with `stopped: ...` (review r7.3 P2).
    A closed screen becomes an InfraFailure (exit 1) with a plain reason, never a traceback."""

    def __init__(self, folder: Path):
        self.folder = Path(folder)
        self.log = self.folder / 'progress.log'
        self.ended = False
        pid_file = self.folder / 'runner.pid'
        try:
            pid_file.write_bytes((f'{os.getpid()}\n').encode('utf-8'))
            self.log.touch()
        except OSError as error:
            raise InfraFailure(f'cannot start progress in {self.folder}: {error.strerror or error}') from error
        self._print(str(self.folder))                # stdout line 1: the folder's absolute path

    @staticmethod
    def _print(text: str) -> None:
        try:
            print(text, flush=True)
        except (BrokenPipeError, ValueError) as error:   # ValueError: print to a closed file
            silence_stdout()
            raise InfraFailure('the screen output (stdout) closed, so the run stopped') from error

    def _append(self, line: str) -> None:
        try:
            with open(self.log, 'a', encoding='utf-8', newline='') as f:
                f.write(line + '\n')
        except OSError:
            pass   # the folder went unwritable; the screen still has the line

    def __call__(self, text: str) -> None:
        for line in str(text).splitlines() or ['']:
            self._append(line)
        self._print(text)

    def done(self, report: Path) -> None:
        self.ended = True
        self._append(f'done: {report}')

    def stopped(self, code: int, reason: str) -> None:
        if self.ended:
            return
        self.ended = True
        reason = ' '.join(str(reason).split()) or 'stopped'
        self._append(f'stopped: exit {code}: {reason}')


def stop(progress: Optional[Progress], folder: Path, code: int, reason: str) -> None:
    """End `<folder>/progress.log` with `stopped: ...`, also when Progress itself never finished
    starting (its first print failed); a log nobody created is created here."""
    if progress is None:
        progress = Progress.__new__(Progress)
        progress.folder, progress.log, progress.ended = Path(folder), Path(folder) / 'progress.log', False
    progress.stopped(code, reason)


def silence_stdout() -> None:
    """Point stdout at /dev/null after the reader closed it, so the interpreter's exit flush doesn't
    print `Exception ignored ... BrokenPipeError`."""
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        os.close(devnull)
    except (OSError, ValueError, AttributeError):
        pass
