"""One cap over every model call, rate-limit backoff, and the dispatch.jsonl writer (spec 1.5, 2 step 4).

Every model call of a run (baseline, workers, re-reads, judges, miss checks, synthesis, comparison)
goes through `Scheduler.call`, which holds one of `cap` slots while the call is in flight. Calls are
queued, never refused. A rate-limit reply is retried with growing gaps; while one call backs off,
no other call is sent. When the engine keeps refusing, the scheduler stops sending: every later
call returns at once with a 'rate_limit' failure that says it was not sent, and the run goes on to
mark what is unfinished NOT READ and write its report.
"""
from __future__ import annotations

import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Union

from . import model_gateway
from .contracts import InfraFailure, Reply

RATE_LIMIT_RETRIES = 3          # spec 1.5: three tries after the first refusal


def _backoff_base() -> float:
    try:
        return max(0.0, float(os.environ.get('DEEP_INSIGHT_BACKOFF', '1.0')))
    except ValueError:
        return 1.0


class Scheduler:
    def __init__(self, cap: int, dispatch_path: Path):
        self.cap = max(1, int(cap))
        self.dispatch_path = Path(dispatch_path)
        self._slots = threading.Semaphore(self.cap)
        self._lock = threading.Lock()
        self._open = threading.Event()   # cleared while one call backs off after a rate limit
        self._open.set()
        self._owner: Optional[int] = None
        self.stopped = False
        self.stop_detail = ''
        self.usage: Dict[str, float] = {}
        self.calls = 0
        self.pool = ThreadPoolExecutor(max_workers=max(16, self.cap * 4))

    # ------------------------------------------------------------ tasks

    def task(self, fn: Callable, *args, **kwargs):
        """Run orchestration work (which itself calls `call`) on the pool; returns a Future."""
        return self.pool.submit(fn, *args, **kwargs)

    def close(self) -> None:
        self.pool.shutdown(wait=True)

    # ------------------------------------------------------------ calls

    def _refused(self, call_id: str, model: str) -> Reply:
        now = time.time()
        return Reply(ok=False, structured=None, stop_reason=None, usage={}, seconds=0.0,
                     failure_kind='rate_limit', call_id=call_id, model=model, start=now, end=now, exit=None,
                     detail='not sent: ' + (self.stop_detail or 'the engine kept refusing with rate limits'))

    def _record(self, reply: Reply, meta: Dict[str, Any]) -> None:
        line = json.dumps(reply.dispatch_record(**meta), ensure_ascii=False, default=str)
        with self._lock:
            self.calls += 1
            for k, v in (reply.usage or {}).items():
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    self.usage[k] = self.usage.get(k, 0) + v
            try:
                with open(self.dispatch_path, 'a', encoding='utf-8', newline='') as f:
                    f.write(line + '\n')
            except OSError as error:
                raise InfraFailure(f'could not write {self.dispatch_path}: {error.strerror or error}')

    def call(self, call_id: str, model: str, prompt: Union[str, bytes], schema: Optional[dict] = None,
             on_start: Optional[Callable[[], None]] = None, **meta) -> Reply:
        """Send one call under the cap. Blocks until it is done; never raises for a model failure."""
        parts = call_id.split(':')
        meta = dict({'role': parts[0], 'pass': parts[1] if len(parts) > 1 else '-',
                     'batch': parts[2] if len(parts) > 2 else '-',
                     'attempt': parts[3] if len(parts) > 3 else '-'}, **meta)
        me = threading.get_ident()
        try:
            return self._call(call_id, model, prompt, schema, on_start, meta, me)
        except BaseException as error:
            # Never leave the gate closed behind an exception: wake every waiting caller. A record
            # that can't be written ends the run (exit 1), so nothing more is sent either.
            with self._lock:
                if isinstance(error, InfraFailure):
                    self.stopped = True
                    self.stop_detail = self.stop_detail or f'the run stopped: {error}'
                if self._owner == me or self.stopped:
                    if self._owner == me:
                        self._owner = None
                    self._open.set()
            raise

    def _call(self, call_id, model, prompt, schema, on_start, meta, me) -> Reply:
        tries = 0
        while True:
            if self._owner != me:
                self._open.wait()
            self._slots.acquire()
            # Re-check inside the slot: a call that was queued for it must not go out while another
            # call backs off, or after the engine stopped.
            if self.stopped or (self._owner not in (None, me)):
                self._slots.release()
                if self.stopped:
                    return self._refused(call_id, model)
                continue
            try:
                if on_start is not None:
                    on_start()
                    on_start = None
                reply = model_gateway.call_model(call_id, model, prompt, schema)
                limited = reply.failure_kind == 'rate_limit'
                with self._lock:
                    if limited and self._owner is None:
                        self._owner = me          # close the gate before the slot is released
                        self._open.clear()
                    owner = self._owner == me
                    if not limited and owner:
                        self._owner = None
                        self._open.set()
            finally:
                self._slots.release()
            self._record(reply, dict(meta, tries=tries + 1))
            if not limited:
                return reply
            if not owner:
                continue        # wait until the backing-off call settles, then try again
            tries += 1
            if tries > RATE_LIMIT_RETRIES:
                with self._lock:
                    self.stopped = True
                    self.stop_detail = (f'the engine refused {call_id} with a rate limit {tries} times; '
                                        'no further calls were sent')
                    self._owner = None
                    self._open.set()
                reply.detail = (reply.detail + '; ' if reply.detail else '') + self.stop_detail
                return reply
            time.sleep(_backoff_base() * (2 ** (tries - 1)))
