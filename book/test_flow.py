"""The R&D flow page (docs/46), on a small board with fixed times, so every
number on it can be checked by hand."""

import json

import booktest as bt

from book.test_ticket_reasons import _fresh
from company_ai import flow

NOW = "2026-12-25T12:00:00+00:00"


def _board(client, tickets: list[dict]) -> None:
    """tickets: {id, status, log: [(at, action, detail)], ...columns}."""
    rows, log = [], []
    for i, x in enumerate(tickets):
        events = x.pop("log")
        rows.append({"todo_id": f"td-{x.pop('id')}", "area": "rnd", "priority": 2, "prep_status": "ready",
                     "rev": "rv-0", "revs": "rv-0", **x})
        log += [{"change_id": f"chg-{i:02}-{n}", "at": f"2026-12-{at}:00:00+00:00", "entity": "todo",
                 "entity_id": rows[-1]["todo_id"], "action": action,
                 "summary": f"updated: {rows[-1]['title']} ({', '.join(sorted(detail or {}))})",
                 "detail": json.dumps(detail) if detail else None}
                for n, (at, action, detail) in enumerate(events)]
    client.upload_batch("todos", rows)
    client.upload_batch("changelog", log)


def _example(client) -> None:
    _board(client, [
        {"id": "ask", "title": "Approve the drill", "status": "review", "owner": "core-a", "role": "core",
         "waiting_for": "operator", "waiting_on": "On Saturday?",
         "log": [("10T12", "created", {"status": "ready"}), ("20T12", "updated", {"waiting_for": "operator", "waiting_for_from": None})]},
        {"id": "ask2", "title": "Pick a name", "status": "ready", "role": "website", "waiting_for": "operator",
         "log": [("25T05", "created", {"status": "ready", "waiting_for": "operator", "waiting_for_from": None})]},
        {"id": "rev", "title": "Old review", "status": "review", "role": "core",
         "log": [("01T12", "created", None), ("05T12", "updated", {"status": "review"}), ("15T12", "updated", {"status": "review", "status_from": "review"})]},
        {"id": "free", "title": "Nobody on it", "status": "ready", "role": "core", "log": [("24T12", "created", {"status": "ready"})]},
        {"id": "work", "title": "In work", "status": "prog", "owner": "core-a", "log": [("24T12", "created", {"status": "prog"})]},
        {"id": "gap", "title": "Blocked, no reason", "status": "blocked", "owner": "core-b", "log": [("24T12", "created", {"status": "blocked"})]},
        {"id": "done", "title": "Closed this week", "status": "done", "closed_as": "done", "found_by": "customer",
         "caused_by": "original", "cause": "missed_case",
         "log": [("20T00", "created", {"status": "ready"}), ("20T06", "updated", {"status": "prog", "status_from": "ready"}),
                 ("21T06", "updated", {"status": "review", "status_from": "prog"}), ("21T16", "done", {"status": "done", "status_from": "review"})]},
        {"id": "lost", "title": "Closed with no log row", "status": "done",
         "log": [("02T12", "created", None), ("03T12", "updated", {"status": "review"})]},
        {"id": "prob", "title": "Fragile", "status": "ready", "owner": "core-b", "found_by": "test", "caused_by": "core#12",
         "waiting_for": "machine", "log": [("23T12", "created", {"status": "ready"})]},
        {"id": "other", "title": "Another area", "status": "review", "area": "operations", "log": [("01T12", "created", {"status": "review"})]},
    ])


def test_the_board_says_where_work_waits(t: bt.TestCaseRun) -> None:
    client = _fresh()
    _example(client)
    d = flow.board(client, "rnd", now=NOW).derived

    t.h1("1. waits for the operator")
    for x in d["operator"]["tickets"]:
        t.tln(f"  {x['hours']} h | {x['title']} | {x['question']} | asks: {x['asks']}")
    assert [x["hours"] for x in d["operator"]["tickets"]] == [120.0, 7.0]

    t.h1("2. where work waits")
    for r in d["reasons"]:
        t.tln(f"  {r['reason']}: {r['count']}, oldest {r['oldest_hours']} h, {[x['title'] for x in r['tickets']]}")
    assert {r["reason"]: (r["count"], r["oldest_hours"]) for r in d["reasons"]} == {
        "operator": (2, 120.0), "review": (1, 480.0), "unpicked": (1, 24.0), "not stated": (1, 24.0),
        "machine": (1, None)}

    t.h1("3. problems")
    t.tln(f"  {json.dumps(d['problems'])}")
    t.h1("4. speed")
    t.tln(f"  {json.dumps(d['speed'])}")
    s = d["speed"]
    assert (s["closed"], s["reached"], s["closed_without_time"]) == (1, 1, 1)
    assert [m["median_hours"] for m in s["medians"]] == [6.0, 24.0, 10.0]

    t.h1("the day the history is complete, set by hand")
    t.tln(f"  before: {d['log_complete_from']}")
    flow.mark_log_complete(client, "rnd", "2027-01-04")
    t.tln(f"  after: {flow.board(client, 'rnd', now=NOW).derived['log_complete_from']}")
    t.tln(f"  another area: {flow.board(client, 'operations', now=NOW).derived['log_complete_from']}")


def test_an_empty_board_and_no_figures_per_agent(t: bt.TestCaseRun) -> None:
    client = _fresh()
    t.h1("no tickets at all")
    t.tln(json.dumps({k: v for k, v in flow.board(client, "rnd", now=NOW).derived.items() if k != "at"}, indent=1))
    t.h1("a session's name appears only as the place to answer")
    _example(client)
    d = flow.board(client, "rnd", now=NOW).derived
    for g in (d["operator"], *d["reasons"]):
        for x in g["tickets"]:
            x.pop("asks", None)      # the operator group is in both places
    t.tln(f"named anywhere else: {'core-a' in json.dumps(d) or 'core-b' in json.dumps(d)}")
    assert "core-a" not in json.dumps(d) and "core-b" not in json.dumps(d)
    try:
        flow.board(client, "nowhere")
        t.tln("unknown area: accepted (WRONG)")
    except ValueError as e:
        t.tln(f"unknown area: refused: {e}")
