"""Waiting out a lost network, for the scheduled jobs only (docs/21).

The laptop's name lookup fails now and then for a minute or more, and a job
that meets it used to lose its whole run (the snapshot of 29.12.2026). A job
sets COMPANY_AI_CONNECT_WAIT_S (ops/job.sh); without it nothing here waits, so
the app and the MCP server fail at once as before. The seconds are a budget for
the whole process, not per request: a job with many requests would otherwise
wait many times over, some of them holding a lock (the web pull).
"""

import os
import sys
import threading
import time
from typing import Callable, TypeVar

import requests
from urllib3.exceptions import NewConnectionError

T = TypeVar("T")
WAIT_ENV = "COMPANY_AI_CONNECT_WAIT_S"
_FIRST_S, _MAX_S = 5.0, 60.0


def _never_sent(e: requests.ConnectionError) -> bool:
    """No connection was made (name lookup, refused, connect timeout), so the
    request can't have arrived and any request, an insert too, may be sent
    again. A connection lost later says nothing of the kind."""
    return isinstance(e, requests.ConnectTimeout) or any(
        isinstance(getattr(a, "reason", None), NewConnectionError) for a in e.args)


class _Budget:
    """Seconds spent without a connection, by the clock: two threads that wait
    out the same outage spend it once. The failing attempts count as well."""

    def __init__(self) -> None:
        self._lock, self._spent, self._waiting, self._since = threading.Lock(), 0.0, 0, 0.0

    def enter(self) -> None:
        with self._lock:
            if not self._waiting:
                self._since = time.monotonic()
            self._waiting += 1

    def leave(self) -> None:
        with self._lock:
            self._waiting -= 1
            if not self._waiting:
                self._spent += time.monotonic() - self._since

    def spent(self) -> float:
        with self._lock:
            return self._spent + (time.monotonic() - self._since if self._waiting else 0.0)


_BUDGET = _Budget()


def patiently(send: Callable[[], T]) -> T:
    """`send()`, tried again while no connection can be made, until this
    process has spent COMPANY_AI_CONNECT_WAIT_S seconds on that; then the last
    error. The clock starts when a request's first attempt has failed, no
    attempt is cut short, and once the budget is spent every later request still
    gets one try. So a job with several slow requests (the web pull) can end
    some minutes after its budget, not just one timeout after it."""
    budget, pause, waiting = float(os.environ.get(WAIT_ENV) or 0), _FIRST_S, False
    try:
        while True:
            try:
                return send()
            except requests.ConnectionError as e:
                if not budget or not _never_sent(e):
                    raise
                if not waiting:
                    _BUDGET.enter()
                    waiting = True
                if _BUDGET.spent() + pause > budget:
                    raise
                print(f"no connection, trying again in {pause:.0f} s: {type(e).__name__}",
                      file=sys.stderr, flush=True)
                time.sleep(pause)
                pause = min(pause * 2, _MAX_S)
    finally:
        if waiting:
            _BUDGET.leave()
