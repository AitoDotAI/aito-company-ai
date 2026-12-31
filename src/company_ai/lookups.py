"""Questions to Aito asked from the server's own thread (docs/29).

Each runs in a worker thread, so a slow answer doesn't stop the server. A set of
lookups has its own few threads: when Aito is slow they fill up, and the pages
that share the default pool still get theirs.
"""

import asyncio
import contextvars
import hmac
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from .aito import AitoError

LIMIT = 8            # lookups of one set at a time
TIMEOUT = 5          # seconds, waiting for a free thread included
STORE_TIMEOUT = 4    # seconds the Aito client waits, when it asks for a lookup
KEEP_FAILURE = 3     # seconds a failure is given to the next who ask the same
MAX_FAILURES = 1000  # failures remembered; the oldest goes first
RETRY_AFTER = {"Retry-After": "5"}     # for the 503; longer than KEEP_FAILURE


class StoreUnavailable(RuntimeError):
    """Aito didn't answer the question: too slow, unreachable or broken. It says
    nothing about who is asking, so it must become "try again" (503), never a
    refusal: a connector that is refused can drop its sign-in."""


def is_master(presented: str, master: str) -> bool:
    """The env master token (docs/28) needs no question to Aito, so it works even
    when every lookup is taken. Compared in constant time; empty never matches."""
    return bool(master) and hmac.compare_digest(presented.encode(), master.encode())


class Lookups:
    """`ask(fn, *args)` -> (when it was asked, the answer). With a `key`, those who
    ask the same thing at once share one question, and StoreUnavailable is repeated
    from memory for a few seconds. An answer is never remembered here."""

    def __init__(self, limit=LIMIT, timeout=TIMEOUT, now=time.time):
        self._threads = ThreadPoolExecutor(limit, thread_name_prefix="lookup")
        self._timeout = timeout
        self._now = now
        self._running: dict = {}   # key -> the question under way
        self._failed: dict = {}    # key -> (until, the error's text)

    async def ask(self, fn, *args, key=None):
        if key is None:
            return await self._ask(fn, args)
        now = self._now()
        self._failed = {k: f for k, f in self._failed.items() if 0 < f[0] - now <= KEEP_FAILURE}
        if key in self._failed:
            raise StoreUnavailable(f"asked a moment ago: {self._failed[key][1]}")
        task = self._running.get(key)
        if task is None:
            task = self._running[key] = asyncio.create_task(self._ask(fn, args))
            task.add_done_callback(lambda done: self._done(key, done))
        # shielded: one caller going away must not end it for the others
        return await asyncio.shield(task)

    def forget(self, key):
        """Whoever asks from now on gets a new question, not the one under way."""
        self._running.pop(key, None)
        self._failed.pop(key, None)

    def _done(self, key, task):
        current = self._running.get(key) is task
        if current:
            del self._running[key]
        error = None if task.cancelled() else task.exception()
        if isinstance(error, StoreUnavailable) and current:
            self._failed[key] = (self._now() + KEEP_FAILURE, str(error))
            while len(self._failed) > MAX_FAILURES:
                del self._failed[next(iter(self._failed))]

    async def _ask(self, fn, args):
        asked = self._now()
        # A thread can't be stopped. After a timeout it keeps its place until it
        # ends, so there are never more than `limit`; the client's own
        # STORE_TIMEOUT sees to it that it ends soon.
        context = contextvars.copy_context()
        answer = asyncio.get_running_loop().run_in_executor(self._threads, context.run, fn, *args)
        try:
            return asked, await asyncio.wait_for(answer, self._timeout)
        except (OSError, AitoError) as e:      # OSError: also a timeout, and all of requests' errors
            # the kind only: the text can hold an address or the database's words
            kind = type(e).__name__ + (f" {e.status}" if getattr(e, "status", None) else "")
            print(f"[lookups] {getattr(fn, '__name__', 'a question')}: Aito couldn't be asked ({kind})",
                  file=sys.stderr, flush=True)
            raise StoreUnavailable(kind) from e
