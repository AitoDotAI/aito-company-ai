"""Where the app's slow work runs, so that nobody waits for it on the event loop.

Reading runs in the shared worker threads, many at a time. Writing takes turns:
one at a time, in the order the requests came. Much of log.py looks first and
writes then (is this company there already? is this a retry?), and two of those at
once would both find nothing and both write. And a delete must not overtake the
save that waits before it, or what was deleted comes back.

Not covered: other processes; rebuilding the search index and running a routine,
which take no turn because they are long.
"""

import asyncio
import contextvars
import functools
import sys
from concurrent.futures import ThreadPoolExecutor

from starlette.concurrency import run_in_threadpool

_WRITER = ThreadPoolExecutor(1, thread_name_prefix="writer")


async def read(fn, *args, **kwargs):
    return await run_in_threadpool(fn, *args, **kwargs)


async def write(fn, *args, **kwargs):
    """Never for something that asks a language model: it would hold up every
    other write for as long as the model takes."""
    call = functools.partial(contextvars.copy_context().run, fn, *args, **kwargs)
    done = asyncio.get_running_loop().run_in_executor(_WRITER, call)
    try:
        # shielded: a write that waits its turn still happens when its caller goes away
        return await asyncio.shield(done)
    except asyncio.CancelledError:
        done.add_done_callback(_log_failure)       # nobody is left to be told
        raise


def _log_failure(done) -> None:
    if not done.cancelled() and done.exception() is not None:
        e = done.exception()
        print(f"[turns] a write failed after its caller had gone: {type(e).__name__}: "
              f"{getattr(e, 'detail', e)}", file=sys.stderr, flush=True)
