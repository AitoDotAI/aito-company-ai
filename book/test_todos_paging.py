"""An area listing never hits Aito's response limit, and an agent can find its
own tickets (td-20261225025811391391, td-20261225025811871352).

On internal, 25.12.2026, the open rnd lane was about 2190 rows with about 8.8 MB
of detail, and todos_area('rnd') read it in ONE _query: Aito refused the answer
with a 413 (response_too_large, 10 MB limit). These books put a stub in front of
the client that enforces a small byte limit on the seed data, so the same
failure shows at seed size.

my_work resolves a USER (the assignments table), while claim_todo writes the
agent's instance id into `owner`; an agent asking my_work for its own id got
nothing back.
"""

import json
import tempfile
from datetime import date
from pathlib import Path
from unittest import mock

import booktest as bt

from company_ai import loaders, log, server, todos, users
from company_ai.aito import AitoClient, AitoError
from company_ai.config import SEED_DIR, Config

AS_OF = date(2026, 6, 14)


def _client() -> AitoClient:
    config = Config.from_env()
    return AitoClient(config.instance_url, config.api_key)


def _load(client: AitoClient) -> None:
    loaders.create_schema(client)
    loaders.load_rolodex(client, SEED_DIR)
    loaders.load_deals(client, SEED_DIR)
    loaders.load_todos(client, SEED_DIR)
    loaders.load_users(client, SEED_DIR)


class LimitedClient:
    """The real client, with Aito's response-size refusal at `limit` bytes."""

    def __init__(self, client: AitoClient, limit: int):
        self._client, self.limit, self.todo_reads = client, limit, []

    def __getattr__(self, name):
        return getattr(self._client, name)

    def query(self, body: dict) -> dict:
        response = self._client.query(body)
        size = len(json.dumps(response).encode())
        if body.get("from") == "todos":
            self.todo_reads.append((body.get("limit"), body.get("offset", 0), size))
        if size > self.limit:
            raise AitoError(
                'POST /api/v2/_query -> 413: {"kind":"error","data":{"code":"response_too_large",'
                f'"message":"The response is {size} bytes, over the {self.limit}-byte response limit."}}}}')
        return response


def test_area_read_pages_under_the_response_limit(t: bt.TestCaseRun) -> None:
    client = _client()
    _load(client)
    rows = client.query({"from": "todos", "limit": 10000})["hits"]
    # room for about two of the largest rows: every lane of any size is over it
    limit = 2 * max(len(json.dumps(r).encode()) for r in rows) + 600
    expected = [r["todo_id"] for r in todos.pipeline(client, "rnd", as_of=AS_OF).derived["todos"]]
    for area in ("rnd", "sales"):
        lane = client.query({"from": "todos", "where": {"area": area}, "limit": 10000})
        t.tln(f"{area}: {lane['total']} rows, one read is over the limit: "
              f"{len(json.dumps(lane).encode()) > limit}")

    limited = LimitedClient(client, limit)
    t.h1("rnd through a client that refuses any answer over about two rows")
    try:
        got = [r["todo_id"] for r in todos.pipeline(limited, "rnd", as_of=AS_OF).derived["todos"]]
    except AitoError as e:
        t.tln(f"REFUSED: {str(e)[:60]}")
        got = None
    t.tln(f"same todos, same order as the unlimited read: {got == expected} ({len(expected)} todos)")

    t.h1("the calendar lens and the Now lens through the same client")
    limited.todo_reads.clear()
    cal = todos.calendar(limited, "sales", as_of=AS_OF).derived["todos"]
    t.tln(f"sales calendar: {len(cal)} todos, matches unlimited: "
          f"{[r['todo_id'] for r in cal] == [r['todo_id'] for r in todos.calendar(client, 'sales', as_of=AS_OF).derived['todos']]}")
    refused = [(lim, off) for lim, off, size in limited.todo_reads if size > limit]
    served = [(lim, off) for lim, off, size in limited.todo_reads if size <= limit]
    t.tln(f"refused reads (limit, offset): {refused}")
    t.tln(f"served reads (limit, offset): {served}")
    now = todos.now(limited, as_of=AS_OF, with_slip_risk=False).derived["todos"]
    t.tln(f"now: {[r['todo_id'] for r in now] == [r['todo_id'] for r in todos.now(client, as_of=AS_OF, with_slip_risk=False).derived['todos']]}")


def test_area_filters_and_lean_rows(t: bt.TestCaseRun) -> None:
    client = _client()
    _load(client)
    rnd = todos.pipeline(client, "rnd", as_of=AS_OF).derived["todos"]
    first, second = rnd[0]["todo_id"], rnd[1]["todo_id"]
    log.update_todo(client, first, {"role": "lane-a"})
    log.update_todo(client, second, {"role": "lane-a"})
    log.claim_todo(client, second, "agent-1")

    t.h1("filters go to Aito's where, so only the matching rows are read")
    by_role = todos.pipeline(client, "rnd", as_of=AS_OF, role="lane-a").derived["todos"]
    t.tln(f"role=lane-a: {[r['todo_id'] == first or r['todo_id'] == second for r in by_role]}")
    by_owner = todos.pipeline(client, "rnd", as_of=AS_OF, owner="agent-1").derived["todos"]
    t.tln(f"owner=agent-1: {[(r['todo_id'] == second, r['owner']) for r in by_owner]}")
    statuses = sorted({r["status"] for r in rnd})
    for s in statuses:
        got = todos.pipeline(client, "rnd", as_of=AS_OF, status=s).derived["todos"]
        t.tln(f"status={s}: {len(got)} of {len(rnd)}, all {s}: {all(r['status'] == s for r in got)}")
    try:
        todos.pipeline(client, "rnd", as_of=AS_OF, status="finished")
        t.tln("status=finished: accepted (WRONG)")
    except ValueError as e:
        t.tln(f"status=finished: refused: {e}")

    t.h1("detail=False: the same rows without the detail text")
    lean = todos.pipeline(client, "rnd", as_of=AS_OF, detail=False).derived["todos"]
    t.tln(f"same ids and order: {[r['todo_id'] for r in lean] == [r['todo_id'] for r in rnd]}")
    t.tln(f"no detail key: {all('detail' not in r for r in lean)}; "
          f"other keys unchanged: {all(set(r) == set(rnd[0]) - {'detail'} for r in lean)}")

    t.h1("limit and offset slice the ordered list; total counts all matches")
    page = todos.pipeline(client, "rnd", as_of=AS_OF, limit=3, offset=2).derived
    t.tln(f"ids: {[r['todo_id'] for r in page['todos']] == [r['todo_id'] for r in rnd[2:5]]}, "
          f"total: {page['total']} (of {len(rnd)})")
    full = todos.pipeline(client, "rnd", as_of=AS_OF).derived
    t.tln(f"no limit: {len(full['todos'])} todos, total {full['total']}")


def test_the_tool_shows_50_titles_unless_asked_for_more(t: bt.TestCaseRun) -> None:
    """A bare todos_area('rnd') on internal put about 10 MB into the caller's
    context. Antti, 25.12.2026: 50 titles at a time by default."""
    client = _client()
    _load(client)
    rows = client.query({"from": "todos", "where": {"area": "rnd"}, "limit": 100})["hits"]
    columns = set(todos.schema.TODOS["columns"])
    client.upload_batch("todos", [
        {k: v for k, v in r.items() if k in columns} | {"todo_id": f"{r['todo_id']}-copy{n}", "status": "ready"}
        for n in range(4) for r in rows])
    whole = [r["todo_id"] for r in todos.pipeline(client, "rnd").derived["todos"]]

    with mock.patch.object(server, "_client", lambda: client):
        t.h1("a bare call")
        first = server.todos_area("rnd")
        t.tln(f"{len(first['todos'])} todos of {first['total']}, "
              f"with detail: {any('detail' in r for r in first['todos'])}")
        t.tln(f"more: {first['more']}")
        t.tln(f"the answer starts with: {list(first)[:3]}")

        t.h1("following the line it gives reaches every row once, in order")
        ids, offset, calls = [], 0, 0
        while offset is not None:
            page = server.todos_area("rnd", offset=offset)
            ids += [r["todo_id"] for r in page["todos"]]
            offset, calls = page["next_offset"], calls + 1
        t.tln(f"same as the whole list: {ids == whole}, calls: {calls}")
        t.tln(f"the last page says: {page['more']}")

        t.h1("one ticket's detail, by id: still the right one after another is put ahead of it")
        listed = server.todos_area("rnd", limit=4)["todos"][3]
        client.update_entries("todos", {"todo_id": listed["todo_id"]}, {"detail": "the brief that was asked for"})
        expected = client.query({"from": "todos", "where": {"todo_id": listed["todo_id"]}, "limit": 1})["hits"][0]
        client.upload_batch("todos", [
            {k: v for k, v in expected.items() if k in columns}
            | {"todo_id": "td-put-ahead", "title": "Put ahead", "detail": "another brief", "priority": 0}])
        moved = server.todos_area("rnd", limit=4)["todos"][3]["todo_id"] != listed["todo_id"]
        read = server.todo_read(listed["todo_id"])
        t.tln(f"its position now holds another ticket: {moved}")
        t.tln(f"todo_read returns the one asked for: {read['todo_id'] == listed['todo_id']}, "
              f"with its own detail: {bool(read['detail']) and read['detail'] == expected['detail']}")
        assert moved and read["todo_id"] == listed["todo_id"] and read["detail"] == expected["detail"]
        log.complete_todo(client, listed["todo_id"])
        t.tln(f"a closed ticket can be read too: {server.todo_read(listed['todo_id'])['status']}")
        try:
            server.todo_read("td-none")
            t.tln("unknown id: accepted (WRONG)")
        except AssertionError as e:
            t.tln(f"unknown id: refused: {e}")
        client.delete_entries("todos", {"todo_id": "td-put-ahead"})
        client.update_entries("todos", {"todo_id": listed["todo_id"]}, {"status": expected["status"]})

        t.h1("asking for more")
        one = server.todos_area("rnd", detail=True, limit=1, offset=3)
        t.tln(f"detail=True, limit=1, offset=3: one row {[r['todo_id'] for r in one['todos']] == whole[3:4]}, "
              f"with detail: {'detail' in one['todos'][0]}")
        everything = server.todos_area("rnd", detail=True, limit=None)
        t.tln(f"limit=None, detail=True: {len(everything['todos'])} of {everything['total']}, "
              f"with detail: {all('detail' in r for r in everything['todos'])}, more: {everything['more']}")
        beyond = server.todos_area("rnd", offset=10_000)
        t.tln(f"past the end: {len(beyond['todos'])} todos, more: {beyond['more']}")
        calendar = server.todos_area("sales")
        t.tln(f"sales (by date): {len(calendar['todos'])} of {calendar['total']}, more: {calendar['more']}")
    loaders.load_todos(client, SEED_DIR)
    assert len(first["todos"]) == 50 and ids == whole and len(whole) > 50
    assert not any("detail" in r for r in first["todos"])


def test_my_work_takes_an_agent_owner_id(t: bt.TestCaseRun) -> None:
    client = _client()
    _load(client)
    rnd = todos.pipeline(client, "rnd", as_of=AS_OF).derived["todos"]
    a, b = rnd[0]["todo_id"], rnd[1]["todo_id"]
    log.claim_todo(client, a, "agent-7")
    log.claim_todo(client, b, "agent-7")
    log.update_todo(client, b, {"status": "done"})

    t.h1("an id that is not a user is read as an owner: the tickets claim_todo gave it")
    mine = users.my_work(client, "agent-7").derived
    t.tln(f"lens: {mine['lens']}, todos: {[r['todo_id'] == a for r in mine['todos']]} "
          f"(the done one is left out), contacts {len(mine['contacts'])}, deals {len(mine['deals'])}")
    t.tln(f"unknown and unclaimed: {users.my_work(client, 'agent-none').derived['count']} items")

    t.h1("a user still gets the assignments lens, reading only the assigned rows")
    # assignments outlive a reseed: start from none, and leave none behind
    # (test_users counts its own)
    client.delete_entries("assignments", {"entity": "todos"})
    log.set_assignment(client, "todos", a, "u_sdr")
    limited = LimitedClient(client, 10**9)
    sdr = users.my_work(limited, "u_sdr").derived
    t.tln(f"lens: {sdr['lens']}, {len(sdr['todos'])} todos, the newly assigned one among them: "
          f"{a in [r['todo_id'] for r in sdr['todos']]}")
    t.tln(f"todos reads: {[(lim, off) for lim, off, _ in limited.todo_reads]}")
    log.set_assignment(client, "todos", a, None)


def test_whole_table_reads_stay_under_the_response_limit(t: bt.TestCaseRun) -> None:
    """The reads that need every ticket: drag-reorder, the CSV export and the
    rev migration. Each took the whole table with its bodies in one _query, and
    on internal (26.12.2026: 3174 todos, 13.6 MB) that one read gets a 413."""
    client = _client()
    _load(client)
    rows = client.query({"from": "todos", "limit": 10000})["hits"]
    limit = 2 * max(len(json.dumps(r).encode()) for r in rows) + 600
    limited = LimitedClient(client, limit)
    t.tln(f"{len(rows)} todos, one whole read is over the limit: "
          f"{len(json.dumps(rows).encode()) > limit}")

    def attempt(label: str, fn):
        try:
            return fn()
        except AitoError as e:
            t.tln(f"{label} REFUSED: {str(e)[:60]}")

    t.h1("drag-reorder: the first two of the rnd lane swapped")
    lane = [r["todo_id"] for r in todos.pipeline(client, "rnd", as_of=AS_OF).derived["todos"]]
    wanted = [lane[1], lane[0], *lane[2:]]
    attempt("reorder", lambda: log.reorder_todos(limited, wanted))
    got = [r["todo_id"] for r in todos.pipeline(client, "rnd", as_of=AS_OF).derived["todos"]]
    t.tln(f"the lane is in the new order: {got == wanted}")
    try:
        log.reorder_todos(client, ["td-none"])
        t.tln("an unknown id was accepted (WRONG)")
    except AssertionError as e:
        t.tln(f"an unknown id still raises: {e}")

    t.h1("CSV export: every ticket once, the same file as an unlimited read")
    with tempfile.TemporaryDirectory() as tmp:
        out = attempt("export", lambda: loaders.export_table(limited, "todos", Path(tmp) / "a"))
        whole, _ = loaders.export_table(client, "todos", Path(tmp) / "b")
        if out:
            t.tln(f"rows: {out[1] == len(rows)}, same bytes: {out[0].read_bytes() == whole.read_bytes()}")

    t.h1("rev migration: reads through the limit, and finds nothing left to do")
    log.migrate_todo_revs(client)
    report = attempt("migration", lambda: log.migrate_todo_revs(limited))
    t.tln(f"all rows seen: {bool(report) and report['todos'] == len(rows)}, "
          f"versioned now: {report and report['versioned']}")


def test_a_read_near_the_limit_warns(t: bt.TestCaseRun) -> None:
    """Aito refuses an answer over 10 MB. A read that comes near it logs a
    warning, so the next growing table is heard of before it fails."""
    class Reply:
        status_code = 200

        def __init__(self, size):
            self.content = b"x" * size

        def json(self):
            return {"hits": [], "total": 0}

    client = AitoClient("http://stub")
    for size in (7_900_000, 8_100_000):
        with mock.patch("company_ai.aito._SESSION.request", return_value=Reply(size)), \
                mock.patch("company_ai.aito._LOG.warning", create=True) as warning:
            client.query({"from": "todos", "where": {"title": "a made-up title"}, "limit": 5})
        said = [c.args[0] % c.args[1:] for c in warning.call_args_list]
        t.tln(f"{size} bytes: {said or 'no warning'}")
        t.tln(f"  the filter's text is left out: {'made-up' not in str(said)}")
