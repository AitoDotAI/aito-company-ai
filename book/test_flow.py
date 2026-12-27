"""The R&D flow page (docs/46), on a small board with fixed times, so every
number on it can be checked by hand."""

import json
import logging

import booktest as bt

from book.test_ticket_reasons import _fresh
from company_ai import flow, log
from company_ai.aito import AitoError

NOW = "2026-12-25T12:00:00+00:00"


def _board(client, tickets: list[dict]) -> None:
    """tickets: {id, status, log: [(at, action, detail)], ...columns}."""
    rows, log = [], []
    for i, x in enumerate(tickets):
        events = x.pop("log")
        rows.append({"todo_id": f"td-{x.pop('id')}", "area": "rnd", "priority": 2, "prep_status": "ready",
                     "rev": "rv-0", "revs": "rv-0", **x})
        log += [{"change_id": f"chg-{i:02}-{n}", "at": f"2026-12-{at}{':00' if len(at) == 5 else ''}:00+00:00", "entity": "todo",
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


def _show_inventory(t: bt.TestCaseRun, inventory: list[dict]) -> None:
    for g in inventory:
        t.tln(f"  {g['stage']}: {g['count']}, oldest {g['oldest_hours']} h")
        for r in g["reasons"]:
            t.tln(f"    {r['reason']}: {r['count']}, oldest {r['oldest_hours']} h, {[x['title'] for x in r['tickets']]}")


def test_the_board_says_where_work_waits(t: bt.TestCaseRun) -> None:
    client = _fresh()
    _example(client)
    d = flow.board(client, "rnd", now=NOW).derived

    t.h1("1. waits for the operator")
    for x in d["operator"]["tickets"]:
        t.tln(f"  {x['hours']} h | {x['title']} | {x['question']} | asks: {x['asks']}")
    assert [x["hours"] for x in d["operator"]["tickets"]] == [120.0, 7.0]

    t.h1("2. the inventory: open tickets by stage, and the reason each is held")
    _show_inventory(t, d["inventory"])
    assert {(g["stage"], r["reason"]): (r["count"], r["oldest_hours"]) for g in d["inventory"] for r in g["reasons"]} == {
        ("taken", "in_work"): (1, 24.0),
        ("assigned", "not stated"): (1, 24.0), ("assigned", "machine"): (1, None),
        ("review", "operator"): (1, 120.0), ("review", "review"): (1, 480.0),
        ("not_taken", "operator"): (1, 7.0), ("not_taken", "unpicked"): (1, 24.0)}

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
    for g in (d["operator"], *(r for stage in d["inventory"] for r in stage["reasons"])):
        for x in g["tickets"]:
            x.pop("asks", None)      # the operator group is in both places
    t.tln(f"named anywhere else: {'core-a' in json.dumps(d) or 'core-b' in json.dumps(d)}")
    assert "core-a" not in json.dumps(d) and "core-b" not in json.dumps(d)
    try:
        flow.board(client, "nowhere")
        t.tln("unknown area: accepted (WRONG)")
    except ValueError as e:
        t.tln(f"unknown area: refused: {e}")


def test_taken_to_completed_and_the_inventory(t: bt.TestCaseRun) -> None:
    """The key figure: hours from an agent taking a ticket (claimed, or set to
    prog) to completing it (handed to review, or done). What is taken and not
    completed is the inventory. A ticket routed to an agent waits in its queue:
    assigned, not taken."""
    client = _fresh()
    ready = ("created", {"status": "ready"})
    _board(client, [
        {"id": "a", "title": "Six hours", "status": "done", "owner": "core-a", "log": [
            ("10T12", *ready), ("20T12", "claimed", {"by": "core-a"}), ("20T18", "updated", {"status": "review"}), ("22T12", "done", {"status": "done"})]},
        {"id": "b", "title": "Filed to its owner, eight hours of work", "status": "done", "owner": "core-a", "log": [
            ("21T00", "created", {"status": "ready", "owner": "core-a"}), ("21T02", "updated", {"status": "prog"}), ("21T10", "done", {"status": "done"})]},
        {"id": "c", "title": "Let go, then two hours", "status": "review", "owner": "core-b", "log": [
            ("20T00", *ready), ("22T00", "claimed", {"by": "core-a"}), ("22T05", "updated", {"owner": None}),
            ("23T00", "claimed", {"by": "core-b"}), ("23T02", "updated", {"status": "review"})]},
        {"id": "d", "title": "In work a day", "status": "prog", "owner": "core-a", "log": [
            ("23T12", *ready), ("24T12", "claimed", {"by": "core-a"}), ("24T13", "updated", {"status": "prog"})]},
        {"id": "e", "title": "Owner never logged", "status": "ready", "owner": "core-a", "log": [("02T12", *ready)]},
        {"id": "k", "title": "Routed, not begun", "status": "ready", "owner": "core-b", "log": [
            ("02T12", *ready), ("22T12", "updated", {"owner": "core-b"})]},
        {"id": "q", "title": "Claimed a minute before the hand-over", "status": "review", "owner": "core-a", "log": [
            ("20T12", *ready), ("24T10", "claimed", {"by": "core-a"}), ("24T10:01", "updated", {"status": "review"})]},
        {"id": "f", "title": "Taken, waits for a machine", "status": "ready", "owner": "core-b", "waiting_for": "machine", "log": [
            ("23T10", *ready), ("23T12", "claimed", {"by": "core-b"}), ("24T12", "updated", {"waiting_for": "machine", "waiting_for_from": None})]},
        {"id": "g", "title": "Sent back from review", "status": "prog", "owner": "core-b", "log": [
            ("11T12", *ready), ("12T00", "claimed", {"by": "core-b"}), ("12T08", "updated", {"status": "review"}), ("24T00", "updated", {"status": "prog"})]},
        {"id": "h", "title": "Free", "status": "ready", "log": [("24T12", *ready)]},
        {"id": "i", "title": "Completed, never taken in the log", "status": "review", "log": [
            ("19T12", *ready), ("19T13", "updated", {"status": "review"})]},
    ])
    d = flow.board(client, "rnd", now=NOW).derived

    t.h1("taken to completed, the last 7 days")
    t.tln(f"  {json.dumps(d['lead'])}")
    assert d["lead"] == {"days": 7, "n": 4, "median_hours": 4.0, "p25_hours": 1.5, "p75_hours": 6.5,
                         "quick": 1, "untimed": 1}

    t.h1("week by week: into the inventory, completed, the median, what was left at the end")
    for w in d["weeks"]:
        t.tln(f"  to {w['to']}: in {w['taken']}, of them completed within 7 days {w['within_7_days']}, completed {w['completed']}, median {w['median_hours']} h, inventory {w['inventory']}")
    assert [w["inventory"] for w in d["weeks"][-2:]] == [0, 3]
    assert [(w["taken"], w["within_7_days"], w["completed"], w["median_hours"]) for w in d["weeks"][-2:]] == [
        (1, 1, 1, 8.0), (8, None, 4, 4.0)]      # the running week's tickets haven't had their 7 days

    t.h1("the inventory now, and what holds it")
    _show_inventory(t, d["inventory"])
    taken = d["inventory"][0]
    assigned = d["inventory"][1]
    assert (assigned["stage"], [(r["reason"], r["count"], r["oldest_hours"]) for r in assigned["reasons"]]) == (
        "assigned", [("queued", 2, 552.0)])
    assert (taken["stage"], taken["count"], taken["count"]) == ("taken", 3, d["weeks"][-1]["inventory"])

    t.h1("a ticket filed with an owner says so in the log")
    todo = log.add_todo(client, "rnd", "Filed and taken", 2, owner="core-a", role="core")
    row = client.query({"from": "changelog", "where": {"$and": [
        {"entity_id": todo["todo_id"]}, {"action": "created"}]}, "limit": 1})["hits"][0]
    t.tln(f"  {json.loads(row['detail'])}")


def test_claiming_a_routed_ticket_is_logged_once(t: bt.TestCaseRun) -> None:
    """claim_todo on a ticket the agent already owns wrote no log row, so the
    start of work on a routed ticket was lost."""
    client = _fresh()
    todo = log.add_todo(client, "rnd", "Routed to core-a", 2, owner="core-a", role="core")["todo_id"]

    def claims() -> int:
        return client.query({"from": "changelog", "where": {"$and": [
            {"entity_id": todo}, {"action": "claimed"}]}, "limit": 0})["total"]

    def stage() -> str:
        return next(g["stage"] for g in flow.board(client, "rnd").derived["inventory"] if g["count"])
    t.tln(f"filed with an owner: {stage()}, claims logged {claims()}")
    first = log.claim_todo(client, todo, "core-a")
    t.tln(f"claimed by its owner: {stage()}, claims logged {claims()}, already_mine {first.get('already_mine')}")
    assert (stage(), claims()) == ("taken", 1)
    log.claim_todo(client, todo, "core-a")
    t.tln(f"claimed again: claims logged {claims()}")
    assert claims() == 1
    log.update_todo(client, todo, {"status": "blocked"})
    log.claim_todo(client, todo, "core-a")
    t.tln(f"still held after a status change, claimed again: claims logged {claims()}")
    assert claims() == 1


def test_a_claim_is_answered_when_the_log_fails(t: bt.TestCaseRun) -> None:
    """The ticket is already the agent's, so trouble with the log must not turn
    the claim into an error. Unread, the claim is logged anyway: a second row
    changes no time, a missing one loses the start."""
    client = _fresh()
    warned: list[str] = []
    handler = logging.Handler()
    handler.emit = lambda r: warned.append(r.getMessage())
    logger = logging.getLogger("company_ai.log")
    logger.addHandler(handler)
    real = {"query": client.query, "upload_batch": client.upload_batch}

    def failing(name: str):
        def call(*args, **kwargs):
            if "changelog" in str(args[0]):
                raise AitoError(f"changelog {name} refused")
            return real[name](*args, **kwargs)
        return call
    try:
        for what, broken in (("log can't be read", ["query"]), ("log can't be read or written", ["query", "upload_batch"])):
            todo = log.add_todo(client, "rnd", f"Routed, {what}", 2, owner="core-a", role="core")["todo_id"]
            for name in broken:
                setattr(client, name, failing(name))
            answer = log.claim_todo(client, todo, "core-a")
            for name in broken:
                setattr(client, name, real[name])
            n = client.query({"from": "changelog", "where": {"$and": [
                {"entity_id": todo}, {"action": "claimed"}]}, "limit": 0})["total"]
            t.tln(f"{what}: claimed {answer['claimed']}, already_mine {answer['already_mine']}, claims logged {n}")
            for w in warned:
                t.tln(f"  warning: {w.replace(todo, '<todo>')}")
            assert (answer["claimed"], n, len(warned)) == (True, int(len(broken) == 1), len(broken))
            warned.clear()
    finally:
        logger.removeHandler(handler)
