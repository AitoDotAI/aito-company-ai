"""Why a ticket waits, what caused a problem, and how it was closed (docs/12,
td-20261225184303076834). One word per wait; what the system knows it fills in.
"""

import json
import re

import booktest as bt

from book._target import guarded_client
from company_ai import log, schema, todos

NEW = ("waiting_for", "waiting_on", "found_by", "caused_by", "cause", "closed_as")


def _fresh():
    """This book empties todos and the change log: a test env only."""
    client = guarded_client()
    client.ensure_table("contacts", schema.TABLES["contacts"])
    client.ensure_table("deals", schema.TABLES["deals"])
    for table, spec in (("changelog", schema.CHANGELOG), ("todos", schema.TODOS)):
        client.delete_table(table)
        client.create_table(table, spec)
    return client


def _add(client, title, **over):
    return log.add_todo(client, area="rnd", title=title, priority=2, **over)["todo_id"]


def _refused(t, label, call):
    try:
        call()
        t.tln(f"  {label}: accepted (WRONG)")
        raise RuntimeError(f"{label} was accepted")
    except AssertionError as e:
        t.tln(f"  {label}: refused: {re.sub(r'td-[0-9]+', '<id>', str(e))}")


def test_one_word_says_what_a_ticket_waits_for(t: bt.TestCaseRun) -> None:
    client = _fresh()
    a, b = _add(client, "Pick the release day", owner="agent-1"), _add(client, "Rerun the benchmark")

    def shows(i):
        row = next(r for r in todos.pipeline(client, "rnd").derived["todos"] if r["todo_id"] == i)
        return row["waiting_for"], row["waiting_on"]

    t.h1("what the system fills in")
    t.tln(f"ready, nobody on it: {shows(b)}; ready with an owner: {shows(a)}")
    log.update_todo(client, a, {"status": "review"},
                    append_detail=schema.HANDOFF_MARKER + "\n" + "\n".join(f"{f} x" for f in schema.HANDOFF_FIELDS))
    t.tln(f"in review: {shows(a)}")

    t.h1("one word from the agent, which wins over the system's")
    log.update_todo(client, a, {"waiting_for": "operator"})
    t.tln(f"in review and waiting for the operator: {shows(a)}")
    log.update_todo(client, a, {"waiting_on": "Tuesday or Thursday?"})
    t.tln(f"with the question: {shows(a)}")
    counts = todos.waiting(client, "operator", area="rnd").derived["counts"]
    t.tln(f"counted once: {counts}")
    assert counts == {"operator": 1, "unpicked": 1}

    t.h1("two reasons need to say on what")
    log.update_todo(client, b, {"waiting_for": "other_ticket", "waiting_on": a})
    t.tln(f"other_ticket: {shows(b) == ('other_ticket', a)}")
    log.update_todo(client, b, {"waiting_for": "condition", "waiting_on": "2027-01-26"})
    t.tln(f"condition: {shows(b)}")
    log.update_todo(client, b, {"waiting_for": "machine"})
    t.tln(f"a new reason drops the old text: {shows(b)}")

    t.h1("refused")
    for label, changes in (
            ("an unknown word", {"waiting_for": "coffee"}),
            ("a word only the system sets", {"waiting_for": "unpicked"}),
            ("condition without its date or event", {"waiting_for": "condition"}),
            ("other_ticket that doesn't exist", {"waiting_for": "other_ticket", "waiting_on": "td-none"}),
            ("other_ticket pointing at itself", {"waiting_for": "other_ticket", "waiting_on": b}),
            ("closed_as by hand", {"closed_as": "dropped"})):
        _refused(t, label, lambda c=changes: log.update_todo(client, b, c))
    log.update_todo(client, b, {"waiting_for": ""})
    stored = client.query({"from": "todos", "where": {"todo_id": b}, "limit": 1})["hits"][0]
    t.tln(f'  cleared with "": stored as null: {stored.get("waiting_for") is None}')
    assert stored.get("waiting_for") is None
    _refused(t, "waiting_on with no reason", lambda: log.update_todo(client, b, {"waiting_on": "x"}))

    t.h1("a status change clears it")
    log.update_todo(client, b, {"waiting_for": "test_run"})
    log.update_todo(client, b, {"status": "prog"})
    t.tln(f"after ready -> prog: {shows(b)}")
    log.update_todo(client, b, {"status": "blocked", "waiting_for": "machine"})
    t.tln(f"set in the same call: {shows(b)}")
    log.update_todo(client, b, {"status": "blocked"})
    t.tln(f"the same status again keeps it: {shows(b)}")

    t.h1("the change log has both ends of every wait")
    rows = client.query({"from": "changelog", "where": {"entity_id": b}, "limit": 50})["hits"]
    moves = [json.loads(r["detail"]) for r in rows if r.get("detail")]
    pairs = sorted((str(d["waiting_for_from"]), str(d["waiting_for"])) for d in moves if "waiting_for_from" in d)
    for old, new in pairs:
        t.tln(f"  {old} -> {new}")
    assert ("None", "other_ticket") in pairs and ("test_run", "None") in pairs


def test_the_list_of_what_waits_for_the_operator(t: bt.TestCaseRun) -> None:
    client = _fresh()
    old, new = _add(client, "Approve the restore drill"), _add(client, "Choose the logo")
    done, silent = _add(client, "Already closed"), _add(client, "Set before the log knew")
    log.update_todo(client, new, {"waiting_for": "operator"})
    log.update_todo(client, old, {"waiting_for": "operator", "waiting_on": "May we run it on Friday?"})
    log.update_todo(client, old, {"waiting_on": "May we run it on Saturday?"})
    log.update_todo(client, done, {"waiting_for": "operator"})
    log.archive_todo(client, done, "overtaken")
    client.update_entries("todos", {"todo_id": silent}, {"waiting_for": "operator"})
    # make the first wait older: the log's own times are seconds apart here
    for r in client.query({"from": "changelog", "where": {"entity_id": old, "action": "updated"}, "limit": 9})["hits"]:
        first = "waiting_for_from" in json.loads(r["detail"])
        client.update_entries("changelog", {"change_id": r["change_id"]},
                              {"at": "2026-12-20T08:00:00+00:00" if first else "2026-12-24T08:00:00+00:00"})

    out = todos.waiting(client, "operator", now="2026-12-25T08:00:00+00:00").derived
    t.h1("oldest first; a reworded question doesn't restart the clock; closed tickets are gone")
    for r in out["todos"]:
        hours = r["hours"] if r["todo_id"] != new else "(just now)"
        t.tln(f"  {r['title']} | {r['question']} | hours {hours}")
    t.tln(f"counts: {out['counts']}")
    assert [r["todo_id"] for r in out["todos"]] == [old, new, silent]
    assert out["todos"][0]["hours"] == 120.0 and out["todos"][2]["hours"] is None


def test_a_problem_ticket_names_what_caused_it(t: bt.TestCaseRun) -> None:
    client = _fresh()
    source = _add(client, "Cache the link targets")
    p = _add(client, "Lookup returns a deleted row", found_by="review", caused_by=source)
    row = client.query({"from": "todos", "where": {"todo_id": p}, "limit": 1})["hits"][0]
    t.h1("filed")
    t.tln(f"found_by {row['found_by']}, caused_by the ticket: {row['caused_by'] == source}, cause {row.get('cause')}")
    t.h1("other ways to name the change")
    for value in ("unknown", "original", "aito-core#2149", "AitoDotAI/aito-core#2149"):
        log.update_todo(client, p, {"caused_by": value})
        t.tln(f"  {value}: ok")
    t.h1("the cause, at closing")
    log.update_todo(client, p, {"cause": "missed_case"})
    closed = log.complete_todo(client, p)["todo"]
    t.tln(f"cause {closed['cause']}, closed_as {closed['closed_as']}")
    t.h1("refused")
    q = _add(client, "Wrong total")
    for label, changes in (
            ("found_by without caused_by", {"found_by": "customer"}),
            ("a cause on a ticket that isn't a problem", {"cause": "missed_case"}),
            ("caused_by a ticket that doesn't exist", {"found_by": "test", "caused_by": "td-none"}),
            ("caused_by free text", {"found_by": "test", "caused_by": "the big refactoring"}),
            ("an unknown finder", {"found_by": "luck", "caused_by": "unknown"}),
            ("an unknown cause", {"found_by": "test", "caused_by": "unknown", "cause": "performance"})):
        _refused(t, label, lambda c=changes: log.update_todo(client, q, c))


def test_closing_says_how(t: bt.TestCaseRun) -> None:
    client = _fresh()
    ids = [_add(client, f"Ticket {n}") for n in "abcd"]
    log.update_todo(client, ids[0], {"waiting_for": "machine"})
    a = log.complete_todo(client, ids[0])["todo"]
    b = log.archive_todo(client, ids[1], "duplicate")["todo"]
    c = log.archive_todo(client, ids[2])["todo"]
    d = log.update_todo(client, ids[3], {"status": "done"})
    for label, r in (("completed", a), ("archived as duplicate", b), ("archived, no reason", c), ("status set to done", d)):
        t.tln(f"{label}: {r['status']}, closed_as {r.get('closed_as')}, waiting_for {r.get('waiting_for')}")
    reopened = log.update_todo(client, ids[3], {"status": "ready"})
    t.tln(f"reopened: {reopened['status']}, closed_as {reopened.get('closed_as')}")
    _refused(t, "archiving as done", lambda: log.archive_todo(client, ids[3], "done"))


def test_sessions_on_the_old_code_leave_the_new_columns_alone(t: bt.TestCaseRun) -> None:
    """The columns go live before every session has restarted. These are the old
    code's three writes, as it sends them, against the new table."""
    client = _fresh()
    a = _add(client, "Held by a new session")
    log.update_todo(client, a, {"waiting_for": "operator", "waiting_on": "Which one?"})
    row = client.query({"from": "todos", "where": {"todo_id": a}, "limit": 1})["hits"][0]

    t.h1("an edit: a _modify with the changed fields only")
    client.update_entries("todos", {"todo_id": a, "rev": row["rev"]},
                          {"priority": 1, "rev": "rv-old", "revs": f"{row['rev']} rv-old"})
    row = client.query({"from": "todos", "where": {"todo_id": a}, "limit": 1})["hits"][0]
    t.tln(f"priority {row['priority']}, waiting_for {row['waiting_for']}, waiting_on {row['waiting_on']}")
    assert (row["waiting_for"], row["waiting_on"]) == ("operator", "Which one?")

    t.h1("a new ticket: a row without the new columns")
    old_row = {k: None for k in schema.TODOS["columns"] if k not in NEW} | {
        "todo_id": "td-old", "area": "rnd", "title": "From an old session", "status": "ready",
        "priority": 2, "prep_status": "ready", "rev": "rv-0", "revs": "rv-0"}
    client.upload_batch("todos", [old_row])
    row = client.query({"from": "todos", "where": {"todo_id": "td-old"}, "limit": 1})["hits"][0]
    t.tln(f"new columns empty: {all(row.get(k) is None for k in NEW)}")

    t.h1("closing: the old code doesn't clear the reason, and the lists don't count it")
    client.update_entries("todos", {"todo_id": a}, {"status": "done"})
    out = todos.waiting(client, "operator").derived
    t.tln(f"waiting for the operator: {len(out['todos'])}, counts {out['counts']}")
    assert not out["todos"]
