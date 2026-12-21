"""Route each call through the provider selected at preflight.

`call_model(call_id, model, prompt, schema)` sends the prompt on stdin, in the allowlisted child
environment the pre-flight built, with DEEP_INSIGHT_CALL_ID set, and returns a `Reply`. It never
raises for a model or transport failure; the caller decides about retries. The schema goes in an
argument (a few KB); document text never does.
"""
from __future__ import annotations

import json
import os
import subprocess
import time
from typing import Any, Dict, Optional, Union

from .contracts import Engine, Reply

# LAB's isolation flags. Never `--bare`: it drops subscription sign-in.
ISOLATION_FLAGS = ('--setting-sources', '', '--strict-mcp-config', '--disable-slash-commands',
                   '--no-session-persistence', '--tools', '')
MAX_ARG_BYTES = 64 * 1024
DEFAULT_TIMEOUT = 1800.0   # seconds; override with DEEP_INSIGHT_CALL_TIMEOUT in the runner's env

_ENGINE: Optional[Engine] = None


def configure(engine: Engine) -> None:
    """Set the engine every later call uses (once, after the pre-flight)."""
    global _ENGINE
    _ENGINE = engine


def current_engine() -> Optional[Engine]:
    return _ENGINE


def argv_for(engine: Engine, model: str, schema: Optional[Dict[str, Any]],
             output_format: str = 'json') -> list:
    argv = [engine.claude, '-p', '--model', model, '--output-format', output_format]
    if output_format == 'stream-json':
        argv.append('--verbose')   # the CLI requires it for stream-json with -p
    if schema is not None:
        argv += ['--json-schema', json.dumps(schema, separators=(',', ':'))]
    argv += list(ISOLATION_FLAGS)
    for a in argv:
        if len(a.encode()) > MAX_ARG_BYTES:
            raise ValueError('an argument to claude exceeds 64 KB')
    return argv


def child_env(engine: Engine, call_id: str) -> Dict[str, str]:
    env = dict(engine.env)
    env['DEEP_INSIGHT_CALL_ID'] = call_id
    return env


def _timeout() -> float:
    try:
        return float(os.environ.get('DEEP_INSIGHT_CALL_TIMEOUT', DEFAULT_TIMEOUT))
    except ValueError:
        return DEFAULT_TIMEOUT


def _rate_limited(envelope: Dict[str, Any]) -> bool:
    status = envelope.get('api_error_status')
    text = str(envelope.get('result') or '').lower()
    return status in (429, 529) or 'rate limit' in text or 'rate_limit' in text or 'overloaded' in text


def _number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _malformed(envelope: Dict[str, Any]) -> str:
    """The first envelope field with the wrong type, or ''. A malformed envelope is a failed reply,
    never an exception that escapes retry and salvage."""
    usage = envelope.get('usage')
    if usage is not None:
        if not isinstance(usage, dict):
            return 'usage is not an object'
        for k, v in usage.items():
            if k.endswith('_tokens') and v is not None and not _number(v):
                return f'usage.{k} is not a number'
    cost = envelope.get('total_cost_usd')
    if cost is not None and not _number(cost):
        return 'total_cost_usd is not a number'
    stop = envelope.get('stop_reason')
    if stop is not None and not isinstance(stop, str):
        return 'stop_reason is not a string'
    status = envelope.get('api_error_status')
    if status is not None and not _number(status) and not isinstance(status, str):
        return 'api_error_status is not a number'
    return ''


def classify(code: int, stdout: str) -> Dict[str, Any]:
    """Turn the CLI's exit code and stdout into the Reply fields (no timing)."""
    out = {'ok': False, 'structured': None, 'stop_reason': None, 'usage': {}, 'failure_kind': None,
           'detail': ''}
    try:
        envelope = json.loads(stdout) if stdout.strip() else None
    except ValueError:
        envelope = None
    if not isinstance(envelope, dict):
        out['failure_kind'] = 'transport' if code != 0 or not stdout.strip() else 'bad_json'
        out['detail'] = 'no reply from claude' if out['failure_kind'] == 'transport' else 'reply was not JSON'
        return out
    bad = _malformed(envelope)
    if bad:
        out.update(failure_kind='bad_json', detail=f'malformed reply metadata: {bad}')
        return out
    usage = dict(envelope.get('usage') or {})
    if envelope.get('total_cost_usd') is not None:
        usage['cost_usd_estimate'] = envelope['total_cost_usd']
    out['usage'] = usage
    out['stop_reason'] = envelope.get('stop_reason')
    result_text = str(envelope.get('result') or '')
    if envelope.get('is_error') or code != 0:
        low = result_text.lower()
        if _rate_limited(envelope):
            kind = 'rate_limit'
        elif 'not logged in' in low:
            kind = 'not_logged_in'
        elif 'too long' in low or 'too large' in low:
            kind = 'too_large'
        else:
            kind = 'error'
        out.update(failure_kind=kind, detail=result_text[:200])
        return out
    if out['stop_reason'] in ('max_tokens', 'model_context_window_exceeded'):
        out.update(failure_kind='max_tokens', detail='the reply hit its output limit')
        return out
    if 'structured_output' not in envelope or envelope['structured_output'] is None:
        out.update(failure_kind='no_structured', detail='the reply had no structured_output')
        return out
    structured = envelope['structured_output']
    if isinstance(structured, str):
        try:
            structured = json.loads(structured)
        except ValueError:
            out.update(failure_kind='bad_json', detail='structured_output was not valid JSON')
            return out
    if not isinstance(structured, dict):
        out.update(failure_kind='bad_json', detail='structured_output was not a JSON object')
        return out
    out.update(ok=True, structured=structured)
    return out


def call_model(call_id: str, model: str, prompt: Union[str, bytes], schema: Optional[Dict[str, Any]] = None,
               *, engine: Optional[Engine] = None) -> Reply:
    """One isolated model call. Prompts travel over stdin, never in arguments."""
    engine = engine or _ENGINE
    if engine is None:
        raise RuntimeError('model_gateway.configure() was not called after the pre-flight')
    if engine.provider == 'codex':
        from . import codex_engine
        return codex_engine.call_model(engine, call_id, model, prompt, schema, _timeout())
    if engine.provider != 'claude':
        raise ValueError('Unknown model provider')
    data = prompt.encode('utf-8') if isinstance(prompt, str) else prompt
    argv = argv_for(engine, model, schema)
    start = time.time()
    code: Optional[int] = None
    stdout = ''
    try:
        proc = subprocess.run(argv, input=data, capture_output=True, env=child_env(engine, call_id),
                              timeout=_timeout())
        code = proc.returncode
        stdout = proc.stdout.decode('utf-8', errors='replace')
        try:
            fields = classify(code, stdout)
        except (TypeError, ValueError, AttributeError, KeyError) as error:
            fields = {'ok': False, 'structured': None, 'stop_reason': None, 'usage': {},
                      'failure_kind': 'bad_json', 'detail': f'unreadable reply: {type(error).__name__}'}
    except subprocess.TimeoutExpired:
        fields = {'ok': False, 'structured': None, 'stop_reason': None, 'usage': {},
                  'failure_kind': 'transport', 'detail': 'the call timed out'}
    except OSError as error:
        fields = {'ok': False, 'structured': None, 'stop_reason': None, 'usage': {},
                  'failure_kind': 'transport', 'detail': f'claude could not start: {error.strerror or error}'}
    end = time.time()
    return Reply(ok=fields['ok'], structured=fields['structured'], stop_reason=fields['stop_reason'],
                 usage=fields['usage'], seconds=end - start, failure_kind=fields['failure_kind'],
                 call_id=call_id, model=model, start=start, end=end, exit=code, detail=fields['detail'])
