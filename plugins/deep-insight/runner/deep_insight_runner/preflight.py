"""Pre-flight (spec 5.2): which account pays, and does the CLI still sign in as the runner expects.

Run by `plan`, `run` and `rerun` before any analytic call, in the exact child environment every
later call gets. Three steps: `claude --version` against the tested range, `claude auth status`,
then one tiny isolated call through the full flag set and stdin, read as stream-json so its init
message shows the key source. Any failure exits 4, says which step failed and the CLI version, and
never tells a subscription user to get an API key. The runner never reads or prints a credential's
value; it only notes which variables were set.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from typing import Dict, List, Mapping, Optional, Tuple

from . import model_gateway
from .contracts import Engine, EnvironmentMissing, call_id

MIN_VERSION = (2, 1, 329)        # the build LAB tested
TESTED_MAX = (2, 1, 329)         # raised only after the pre-flight passes on a newer build
BASE_ALLOW = ('HOME', 'PATH', 'USER', 'LOGNAME', 'TERM', 'LANG')
OPTIONAL_ALLOW = ('CLAUDE_CONFIG_DIR', 'TMPDIR')
# W10 (native Windows): the variables a Windows process needs to start at all (SYSTEMROOT, COMSPEC,
# PATHEXT) and to find the user's own Claude Code sign-in (USERPROFILE, APPDATA, LOCALAPPDATA). Never
# a credential. Added only on Windows, so the Mac allowlist is unchanged.
WINDOWS_ALLOW = ('SYSTEMROOT', 'SYSTEMDRIVE', 'WINDIR', 'COMSPEC', 'PATHEXT', 'TEMP', 'TMP', 'USERPROFILE',
                 'USERNAME', 'HOMEDRIVE', 'HOMEPATH', 'APPDATA', 'LOCALAPPDATA', 'PROGRAMDATA', 'PROGRAMFILES',
                 'PROGRAMFILES(X86)', 'COMMONPROGRAMFILES', 'NUMBER_OF_PROCESSORS', 'PROCESSOR_ARCHITECTURE')
# Credential and provider variables a mode drops; each one set in the parent is named in a notice.
CREDENTIAL_VARS = ('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'CLAUDE_CODE_OAUTH_TOKEN',
                   'CLAUDE_CODE_USE_BEDROCK', 'CLAUDE_CODE_USE_VERTEX', 'CLAUDE_CODE_USE_FOUNDRY')
PREFLIGHT_MODEL = 'haiku'
PREFLIGHT_PROMPT = 'Reply with the single word: ok'
STEP_TIMEOUT = 180


def _fmt(v: Tuple[int, ...]) -> str:
    return '.'.join(map(str, v))


def child_environment(parent: Mapping[str, str], use_api_key: bool) -> Dict[str, str]:
    env = {k: parent[k] for k in BASE_ALLOW + OPTIONAL_ALLOW if k in parent}
    if os.name == 'nt':   # Windows names are case-blind: match them so
        upper = {k.upper(): v for k, v in parent.items()}
        env.update({k: upper[k] for k in WINDOWS_ALLOW + BASE_ALLOW if k in upper and k not in env})
    if use_api_key and parent.get('ANTHROPIC_API_KEY'):
        env['ANTHROPIC_API_KEY'] = parent['ANTHROPIC_API_KEY']
    return env


def ignored_vars(parent: Mapping[str, str], use_api_key: bool) -> List[str]:
    return [k for k in CREDENTIAL_VARS if parent.get(k) and not (use_api_key and k == 'ANTHROPIC_API_KEY')]


def _run(argv: List[str], env: Dict[str, str], stdin: bytes = b'') -> Tuple[int, str]:
    try:
        p = subprocess.run(argv, input=stdin, capture_output=True, env=env, timeout=STEP_TIMEOUT)
    except subprocess.TimeoutExpired:
        return 124, ''
    except OSError:
        return 127, ''
    return p.returncode, (p.stdout + p.stderr).decode('utf-8', errors='replace')


def _first_json(text: str) -> Optional[dict]:
    try:
        data = json.loads(text)
        return data if isinstance(data, dict) else None
    except ValueError:
        m = re.search(r'\{.*\}', text, re.S)
        if m:
            try:
                data = json.loads(m.group(0))
                return data if isinstance(data, dict) else None
            except ValueError:
                return None
    return None


def run(use_api_key: bool, parent_env: Optional[Mapping[str, str]] = None, out=None) -> Engine:
    """Run the three pre-flight steps; print notices; configure the gateway; return the Engine."""
    parent = dict(os.environ if parent_env is None else parent_env)
    out = out or sys.stderr
    claude = shutil.which('claude', path=parent.get('PATH', ''))
    if not claude:
        raise EnvironmentMissing('pre-flight: the `claude` command was not found on your PATH. '
                                 'Install Claude Code, then sign in with `claude auth login`.')
    claude = os.path.abspath(claude)
    if use_api_key and not parent.get('ANTHROPIC_API_KEY'):
        raise EnvironmentMissing('pre-flight: --use-api-key was given, but ANTHROPIC_API_KEY is not set.')
    notices = [f"{k} ignored; this run doesn't use it" for k in ignored_vars(parent, use_api_key)]
    for n in notices:
        print(f'notice: {n}', file=out)
    env = child_environment(parent, use_api_key)
    had_key = bool(parent.get('ANTHROPIC_API_KEY'))

    # 1. version
    code, text = _run([claude, '--version'], env)
    m = re.search(r'(\d+)\.(\d+)\.(\d+)', text)
    if code != 0 or not m:
        raise EnvironmentMissing(f'pre-flight failed at `claude --version` (exit {code}); the CLI version '
                                 'could not be read. Reinstall or update Claude Code.')
    version = tuple(int(x) for x in m.groups())
    vtext = _fmt(version)
    if version < MIN_VERSION:
        raise EnvironmentMissing(f'pre-flight failed at `claude --version`: claude CLI version {vtext} is older '
                                 f'than the minimum {_fmt(MIN_VERSION)}. Update Claude Code and try again.')
    if version > TESTED_MAX:
        n = (f'claude CLI version {vtext} is newer than the tested {_fmt(TESTED_MAX)}; '
             'continuing, and the pre-flight call below checks sign-in')
        notices.append(n)
        print(f'notice: {n}', file=out)

    def no_login(step: str) -> EnvironmentMissing:
        lines = []
        if had_key and not use_api_key:
            lines.append('to bill that key instead, pass `--use-api-key`')
        return EnvironmentMissing(f'pre-flight failed at {step} (claude CLI version {vtext}): no subscription '
                                  'login found; run `claude auth login`', lines)

    # 2. auth status
    code, text = _run([claude, 'auth', 'status'], env)
    status = _first_json(text) or {}
    logged_in = code == 0 and status.get('loggedIn', True) is not False and status.get('authMethod') not in (None, 'none')
    auth_method = str(status.get('authMethod') or '')
    if use_api_key:
        if not logged_in:
            raise EnvironmentMissing(f'pre-flight failed at `claude auth status` (claude CLI version {vtext}): '
                                     'the CLI does not see the key from ANTHROPIC_API_KEY.')
    else:
        if not logged_in:
            raise no_login('`claude auth status`')
        if auth_method != 'claude.ai':
            raise EnvironmentMissing(f'pre-flight failed at `claude auth status` (claude CLI version {vtext}): '
                                     f'signed in with {auth_method or "an unknown method"}, not a subscription '
                                     'login; run `claude auth login`')

    # 3. one tiny isolated call, stdin transport, stream-json
    probe = Engine(claude=claude, env=env, mode='api_key' if use_api_key else 'subscription', payer='',
                   version=vtext, auth_method=auth_method)
    argv = model_gateway.argv_for(probe, PREFLIGHT_MODEL, None, output_format='stream-json')
    penv = model_gateway.child_env(probe, call_id('preflight'))
    try:
        p = subprocess.run(argv, input=PREFLIGHT_PROMPT.encode(), capture_output=True, env=penv,
                           timeout=STEP_TIMEOUT)
        pcode, ptext = p.returncode, p.stdout.decode('utf-8', errors='replace')
    except (OSError, subprocess.TimeoutExpired):
        pcode, ptext = 1, ''
    key_source: Optional[str] = None
    result, is_error = None, pcode != 0
    for line in ptext.splitlines():
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if not isinstance(msg, dict):
            continue
        if msg.get('type') == 'system' and msg.get('subtype') == 'init':
            src = msg.get('apiKeySource')
            key_source = src.strip() if isinstance(src, str) and src.strip() else None
        if msg.get('type') == 'result':
            result = str(msg.get('result') or '')
            is_error = is_error or bool(msg.get('is_error'))
    if is_error or result is None:
        why = (result or 'no reply').strip()[:120]
        if 'not logged in' in why.lower() and not use_api_key:
            raise no_login('the pre-flight call')
        raise EnvironmentMissing(f'pre-flight call failed (claude CLI version {vtext}): {why}. The CLI no longer '
                                 'signs in the way this runner expects from an isolated call.')
    if key_source is None:
        # Never assume who pays: without the init message's own key source, the billing check has
        # nothing to check, so stop before any analytic call.
        raise EnvironmentMissing(f'pre-flight call (claude CLI version {vtext}): the CLI did not say which '
                                 'credential it used (no init message with a key source), so this runner '
                                 'cannot confirm who pays. Update Claude Code, or report this CLI version.')
    if use_api_key:
        if key_source != 'ANTHROPIC_API_KEY':
            raise EnvironmentMissing(f'pre-flight call (claude CLI version {vtext}): --use-api-key was given, but the '
                                     f'CLI took its key from {key_source}, not ANTHROPIC_API_KEY.')
        payer = 'API key from the environment'
    else:
        if key_source != 'none':
            raise EnvironmentMissing(f'pre-flight call (claude CLI version {vtext}): the CLI used a key from '
                                     f'{key_source} instead of your subscription login.')
        payer = 'subscription'
    engine = Engine(claude=claude, env=env, mode=probe.mode, payer=payer, version=vtext,
                    auth_method=auth_method, key_source=key_source, notices=notices)
    model_gateway.configure(engine)
    return engine


def select(args, planned=None):
    """Bind this process to the explicitly selected provider before any model call."""
    import sys
    from .contracts import PlanRefused, UsageError

    provider = getattr(args, 'engine', 'claude')
    if planned is not None and provider != planned:
        raise PlanRefused(f'This plan requires --engine {planned} before the command. '
                          'Create a new plan to change engines.')
    if provider == 'codex':
        if args.use_api_key:
            raise UsageError('--use-api-key is incompatible with Codex. Use ChatGPT sign-in.')
        from . import codex_engine
        engine = codex_engine.preflight()
        if engine.provider != provider or engine.mode != 'subscription' or engine.auth_method != 'chatgpt':
            raise EnvironmentMissing('Codex requires a verified ChatGPT sign-in.')
        model_gateway.configure(engine)
        return engine
    if provider != 'claude':
        raise UsageError('Unknown engine')
    return run(args.use_api_key, os.environ, sys.stderr)
