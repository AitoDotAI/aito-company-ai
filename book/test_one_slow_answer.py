"""One slow answer must not hold up everybody else (docs/11).

The app is one process with one event loop. Whatever waits there (Aito, the
language model) makes every other request wait too, so it belongs in a worker
thread. Writes still take turns there: many look first and write then, and two at
once would both find nothing. Offline: the slow parts are stubs.
"""

import asyncio
import contextlib
import dataclasses
import inspect
import io
import time
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

import booktest as bt
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from book.test_remote_mcp_oauth import MASTER, _ACC, _INIT, _cfg
from company_ai import assistant, changelog, search, turns
from company_ai import log as logbook
from company_ai.aito import AitoClient
from company_ai.api import create_app
from company_ai.remotemcp import READS
from company_ai.server import mcp

SLOW = 0.6
# async routes that wait for nothing outside the process. The two about
# connectors must stay on the event loop: the sign-in's stores have no lock.
ON_THE_LOOP = {"health", "connectors_list", "connectors_disconnect"}
# plain routes that write and take no turn, because they are long
NO_TURN = {"search_reindex", "routines_run"}


def _slowly(answer):
    def wait(*args, **kwargs):
        time.sleep(SLOW)
        return answer
    return wait


def test_others_are_answered_meanwhile(t: bt.TestCaseRun) -> None:
    auth = {"Authorization": f"Bearer {MASTER}", "Accept": _ACC}
    out = {}
    with TestClient(create_app(_cfg())) as c, ThreadPoolExecutor(1) as pool:
        def meanwhile(label, send):
            slow = pool.submit(send)
            time.sleep(SLOW / 4)
            started = time.perf_counter()
            health = c.get("/api/health").status_code
            quick = time.perf_counter() - started < SLOW / 3
            out[label] = (slow.result().status_code, health, quick)
            t.tln(f"  {label:34} -> {out[label][0]}; another request at once: {quick}")

        t.h1("while this one is slow")
        turn = assistant.Turn(reply="hello", trace=[], rounds=1)
        with mock.patch.object(assistant, "run_turn", _slowly(turn)):
            meanwhile("the assistant writes an answer", lambda: c.post("/api/assistant/chat", json={"messages": []}))
        with mock.patch.object(logbook, "add_todo", _slowly({"todo_id": "td-1"})):
            meanwhile("a todo is saved", lambda: c.post("/api/todos", json={"title": "x"}))

        session = {**auth, "mcp-session-id": c.post("/mcp", json=_INIT, headers=auth).headers["mcp-session-id"]}
        c.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"}, headers=session)
        with mock.patch.object(AitoClient, "_request", _slowly({"hits": [], "total": 0})):
            meanwhile("a remote MCP tool asks Aito", lambda: c.post("/mcp", headers=session, json={
                "jsonrpc": "2.0", "id": 2, "method": "tools/call",
                "params": {"name": "list_channels", "arguments": {}}}))
    assert set(out.values()) == {(200, 200, True)}, out


def test_every_async_route_and_tool_is_off_the_event_loop(t: bt.TestCaseRun) -> None:
    """Taken from the app itself, so a new one can't be forgotten. A plain `def`
    route is run in a thread by FastAPI. What takes no turn is listed here to be
    looked at: it must write nothing that an earlier write could change."""
    app = create_app(dataclasses.replace(_cfg(), mcp_token=""))
    how = {}
    for r in app.routes:
        if isinstance(r, APIRoute) and inspect.iscoroutinefunction(r.endpoint):
            source = inspect.getsource(r.endpoint)
            how[r.endpoint.__name__] = ("turns" if "await _write(" in source else
                                        "reads" if "await _read(" in source else "loop")
    plain_writes = {r.endpoint.__name__ for r in app.routes if isinstance(r, APIRoute)
                    and r.methods - {"GET", "HEAD"} and not inspect.iscoroutinefunction(r.endpoint)}
    names = lambda kind: sorted(n for n, k in how.items() if k == kind)
    create_app(_cfg())
    create_app(_cfg())          # building twice must not wrap a tool twice
    tools = mcp._tool_manager.list_tools()
    plain = [x.name for x in tools if not x.is_async]
    twice = [x.name for x in tools if inspect.iscoroutinefunction(getattr(x.fn, "__wrapped__", None))]
    t.h1("async routes")
    t.tln(f"on the event loop: {names('loop')}")
    t.tln(f"take no turn: {names('reads')}")
    t.tln(f"take turns: {len(names('turns'))}")
    t.tln(f"plain routes that write, without a turn: {sorted(plain_writes)}")
    t.h1("remote MCP tools")
    t.tln(f"on the event loop: {plain}; wrapped twice: {twice}")
    t.tln(f"take turns: {sorted(x.name for x in tools if x.name not in READS)}")
    unknown = sorted(READS - {x.name for x in tools})
    t.tln(f"listed as reading, but not a tool: {unknown}")
    assert plain_writes == NO_TURN
    assert set(names("loop")) == ON_THE_LOOP and len(names("turns")) > 20
    assert tools and not plain and not twice and not unknown


class _Store:
    """Rows in memory, for conditions of plain equality; every answer takes a while."""
    def __init__(self):
        self.rows: dict = {}

    def query(self, q):
        time.sleep(0.05)
        hits = [r for r in self.rows.get(q["from"], [])
                if all(r.get(k) == v for k, v in (q.get("where") or {}).items())]
        return {"total": len(hits), "hits": [dict(r) for r in hits[:q.get("limit", 10)]]}

    def upload_batch(self, table, rows):
        time.sleep(0.05)
        self.rows.setdefault(table, []).extend(dict(r) for r in rows)

    def delete_entries(self, table, where):
        time.sleep(0.05)
        self.rows[table] = [r for r in self.rows.get(table, [])
                            if not all(r.get(k) == v for k, v in where.items())]


def test_two_writes_at_once_take_turns(t: bt.TestCaseRun) -> None:
    store = _Store()
    auth = {"Authorization": f"Bearer {MASTER}", "Accept": _ACC}
    todo = {"area": "rnd", "title": "The same todo", "priority": 3}
    question = [{"role": "user", "content": "q"}]
    answer = question + [{"role": "assistant", "content": "a"}]
    stub = lambda name: mock.patch.object(AitoClient, name, lambda self, *a, **k: getattr(store, name)(*a, **k))
    with stub("query"), stub("upload_batch"), stub("delete_entries"), \
            mock.patch.object(AitoClient, "ensure_table", lambda *a, **k: None), \
            mock.patch.object(changelog, "record"), mock.patch.object(search, "refresh"), \
            mock.patch.object(logbook, "_ensure_rev_column"), \
            TestClient(create_app(_cfg())) as c, ThreadPoolExecutor(3) as pool:
        def both(label, *sends):
            waiting = []
            for send in sends:
                waiting.append(pool.submit(send))
                time.sleep(0.02)              # the second starts while the first runs
            done = [w.result() for w in waiting]
            t.tln(f"{label}: {[r.status_code for r in done]}")
            assert not any('"isError":true' in r.text for r in done)

        def chat(msgs, updated):
            return lambda: c.put("/api/chats/c1", json={"title": "t", "msgs": msgs, "updated": updated})
        both("one conversation is saved twice", chat(question, 1), chat(question, 1))
        twice = [r["content"] for r in store.rows["chat_messages"]]
        t.tln(f"  stored: {twice}")
        both("the question, then the answer", chat(question, 2), chat(answer, 3))
        last = [r["content"] for r in store.rows["chat_messages"]]
        t.tln(f"  stored: {last}")

        busy = lambda: c.post("/api/companies", json={"name": "Another Company"})
        both("a write, a save behind it, then the delete", busy, chat(answer, 4), lambda: c.delete("/api/chats/c1"))
        gone = [r["content"] for r in store.rows["chat_messages"]]
        t.tln(f"  stored: {gone}")

        company = lambda: c.post("/api/companies", json={"name": "New Company"})
        both("two calls name the same new company", company, company)
        companies = sum(r["name"] == "New Company" for r in store.rows["companies"])
        t.tln(f"  rows: {companies}")

        session = {**auth, "mcp-session-id": c.post("/mcp", json=_INIT, headers=auth).headers["mcp-session-id"]}
        c.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"}, headers=session)
        tool = lambda: c.post("/mcp", headers=session, json={
            "jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "add_todo", "arguments": todo}})
        both("a todo, and the same again from an agent", lambda: c.post("/api/todos", json=todo), tool)
        todos = len(store.rows["todos"])
        t.tln(f"  rows: {todos}")
    assert twice == ["q"] and last == ["q", "a"] and gone == [] and companies == 1 and todos == 1


async def test_a_failure_nobody_waits_for_is_logged(t: bt.TestCaseRun) -> None:
    def fails():
        time.sleep(0.1)
        raise AssertionError("the store said no")

    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        waiting = asyncio.create_task(turns.write(fails))
        await asyncio.sleep(0.03)
        waiting.cancel()                     # the caller goes away
        await asyncio.sleep(0.2)
    t.tln(err.getvalue().strip())
    assert "the store said no" in err.getvalue()


def test_two_searches_at_once_build_the_index_once(t: bt.TestCaseRun) -> None:
    built = []

    class Client:
        def get_schema(self):
            time.sleep(0.05)
            return {"schema": {"search_items": {}} if built else {}}

    def build(client):
        time.sleep(0.1)
        built.append(1)
    with mock.patch.object(search, "build_index", build), ThreadPoolExecutor(2) as pool:
        list(pool.map(search.ensure_index, [Client(), Client()]))
    t.tln(f"built: {len(built)}")
    assert len(built) == 1
