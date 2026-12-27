"""The R&D flow page (docs/46): how long a ticket takes from an agent taking it
to completing it, the inventory in between and what holds it, what causes
problems, and how fast tickets close. Read-only: Aito's rows, grouped and timed here. Nothing is
predicted, and nothing is counted per agent or session."""

import json
import statistics
from datetime import datetime, timedelta, timezone

from . import changelog, schema
from .aito import AitoClient
from .todos import _OPEN, _fetch, Result, waiting, waits_for

SHOWN = 10                    # rows per list; the rest is a number
PROBLEM_DAYS, SPEED_DAYS = 30, 7
WEEKS = 8
COMPLETED = ("review", "done")   # an agent's work ends at the hand-over
FEW_PROBLEMS = 20             # under this the page says it can't show a pattern
REACHED = ("our_cloud", "customer")
_COLUMNS = ["todo_id", "area", "title", "role", "owner", "status", "waiting_for", "waiting_on",
            "found_by", "caused_by", "cause"]


def mark_log_complete(client: AitoClient, area: str, day: str) -> dict:
    """Record, by hand, the day from which every session writes the full status
    history. The log can't tell which code wrote a row, so a person says it."""
    datetime.fromisoformat(day)
    return changelog.record(client, "flow", area, "log_complete",
                            f"{area}: status history complete from {day}", detail={"from": day})


def _status_moves(client: AitoClient, result: Result) -> dict[str, list[dict]]:
    """Per todo, its logged status and owner events, oldest first. `summary`
    names the edited fields, so Aito leaves out the updates that touched
    neither. An event carries `owner` only when it set or cleared one."""
    select = ["change_id", "at", "entity_id", "action", "detail"]
    rows = _fetch(client, result, "changelog", {"$and": [
        {"entity": "todo"}, {"$or": [{"action": a} for a in ("created", "done", "archived", "claimed")]}]}, select=select)
    rows += _fetch(client, result, "changelog", {"$and": [
        {"entity": "todo"}, {"action": "updated"},
        {"$or": [{"summary": {"$match": f}} for f in ("status", "owner")]}]}, select=select)
    moves: dict[str, list[dict]] = {}
    for r in sorted(rows, key=lambda r: (r["at"], r["action"] != "created", r["change_id"])):
        detail = json.loads(r.get("detail") or "{}")
        status = detail.get("status")
        if r["action"] in schema.TERMINAL_STATUSES:
            status = r["action"]
        owner = ({"owner": detail.get("by") or "unnamed"} if r["action"] == "claimed" else
                 {"owner": detail["owner"]} if "owner" in detail else {})
        if status or owner or r["action"] == "created":
            moves.setdefault(r["entity_id"], []).append({"at": r["at"], "created": r["action"] == "created",
                                                         "status": status, **owner})
    return moves


def _stays(todo: dict, moves: list[dict]) -> tuple[list[tuple], str | None]:
    """(finished stays as (status, start, end), start of the current one). A
    ticket created before the log kept the starting status began as `ready`, or
    as what it is today if it never moved. The start is None when the log's last
    status isn't the ticket's: something closed or moved it without a row."""
    if not moves or not moves[0]["created"]:
        return [], None
    changes = [m for m in moves[1:] if m["status"]]
    now, start = moves[0]["status"] or ("ready" if changes else todo["status"]), moves[0]["at"]
    stays = []
    for m in changes:
        if m["status"] != now:
            stays.append((now, start, m["at"]))
            now, start = m["status"], m["at"]
    return stays, (start if now == todo["status"] else None)


def _held(status: str | None, owner: str | None) -> bool:
    """In the inventory: an agent has it (owner set, or in work), not completed."""
    return status not in (*COMPLETED, "archived") and (bool(owner) or status == "prog")


def _spans(moves: list[dict]) -> tuple[list[tuple], str | None, list[str]]:
    """When an agent held the ticket: (finished spans as (start, end, whether it
    was completed), start of the open one, completions with no start logged). A
    ticket sent back from review, or let go and taken again, starts a new span."""
    spans, untimed, start, status, owner = [], [], None, None, None
    for m in moves:
        was, status, owner = status, m["status"] or status, m.get("owner", owner)
        held = _held(status, owner)
        completed = status in COMPLETED and was not in (*COMPLETED, "archived")
        if held and start is None:
            start = m["at"]
        elif not held and start is not None:
            spans.append((start, m["at"], completed))
            start = None
        elif completed and not m["created"]:
            untimed.append(m["at"])
    return spans, start, untimed


def _hours(a: str, b: str) -> float:
    return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() / 3600


def _median(hours: list[float]) -> float | None:
    return round(statistics.median(hours), 1) if hours else None


def _lead(spans: dict[str, tuple], held_now: int, at: datetime) -> tuple[dict, list[dict]]:
    """(taken to completed over the last week, the weeks before it). A week's
    closing inventory is counted back from today's rows with the logged spans,
    because some tickets have an owner whose start was never logged."""
    done = [(end, _hours(start, end)) for finished, _, _ in spans.values() for start, end, ok in finished if ok]
    starts = [s for finished, open_, _ in spans.values() for s in [*(x[0] for x in finished), open_] if s]
    lasting = [(s, e) for finished, open_, _ in spans.values()
               for s, e in [*((x[0], x[1]) for x in finished), *([(open_, None)] if open_ else [])]]

    def when(iso: str) -> datetime:
        return datetime.fromisoformat(iso)

    def holding(t: datetime) -> int:
        return sum(when(s) <= t and (e is None or when(e) > t) for s, e in lasting)
    weeks = []
    for w in reversed(range(WEEKS)):
        to = at - timedelta(weeks=w)
        since = to - timedelta(weeks=1)
        hours = [h for end, h in done if since < when(end) <= to]
        weeks.append({"to": to.date().isoformat(), "taken": sum(since < when(s) <= to for s in starts),
                      "completed": len(hours), "median_hours": _median(hours),
                      "inventory": held_now + holding(to) - holding(at)})
    last = [h for end, h in done if at - timedelta(days=SPEED_DAYS) < when(end) <= at]
    low, _, high = statistics.quantiles(last, n=4, method="inclusive") if len(last) > 1 else (None, None, None)
    return {"days": SPEED_DAYS, "n": len(last), "median_hours": _median(last),
            "p25_hours": None if low is None else round(low, 1),
            "p75_hours": None if high is None else round(high, 1),
            "untimed": sum(at - timedelta(days=SPEED_DAYS) < when(x) <= at
                           for _, _, missing in spans.values() for x in missing)}, weeks


def board(client: AitoClient, area: str = "rnd", now: str | None = None) -> Result:
    if area not in schema.TODO_AREAS:
        raise ValueError(f"unknown area {area!r}; have {sorted(schema.TODO_AREAS)}")
    at = datetime.fromisoformat(now) if now else datetime.now(timezone.utc)
    result = Result()
    rows = _fetch(client, result, "todos", {"area": area}, select=_COLUMNS)
    moves = _status_moves(client, result)
    stays = {r["todo_id"]: _stays(r, moves.get(r["todo_id"], [])) for r in rows}

    def ago(iso: str) -> float:
        return (at - datetime.fromisoformat(iso)).total_seconds() / 3600

    # 1 + 2: the open tickets by stage, and the reason each is held
    spans = {r["todo_id"]: _spans(moves.get(r["todo_id"], [])) for r in rows}
    waits: dict[str, dict] = {}       # reason -> {todo_id: ticket}, longest wait first

    def reason_of(r: dict) -> str:
        # open, not in work and unexplained is a gap to show
        return waits_for(r) or ("in_work" if r["status"] == "prog" else "not stated")

    def ticket(r: dict, stage: str, reason: str) -> dict:
        if reason in schema.WAITING_FOR:
            if reason not in waits:
                waits[reason] = {x["todo_id"]: x for x in
                                 waiting(client, reason, area=area, now=at.isoformat()).derived["todos"]}
            return waits[reason][r["todo_id"]]
        # a taken ticket is timed from when it was taken, the others from their status
        since = spans[r["todo_id"]][1] if stage == "taken" else stays[r["todo_id"]][1]
        return {"todo_id": r["todo_id"], "title": r["title"], "asks": r.get("owner") or r.get("role"),
                "waiting_on": None, "since": since, "hours": round(ago(since), 1) if since else None}

    def oldest(items) -> float | None:
        return max((h for h in items if h is not None), default=None)
    stages: dict[str, dict[str, list[dict]]] = {"taken": {}, "review": {}, "not_taken": {}}
    for r in rows:
        if r["status"] in schema.TERMINAL_STATUSES:
            continue
        stage = ("review" if r["status"] == "review" else
                 "taken" if _held(r["status"], r.get("owner")) else "not_taken")
        reason = reason_of(r)
        stages[stage].setdefault(reason, []).append(ticket(r, stage, reason))
    inventory = []
    for stage, by_reason in stages.items():
        reasons = []
        for reason, tickets in by_reason.items():
            tickets.sort(key=lambda x: (x["since"] is None, x["since"] or "", x["todo_id"]))
            reasons.append({"reason": reason, "count": len(tickets), "oldest_hours": oldest(x["hours"] for x in tickets),
                            "tickets": tickets[:SHOWN]})
        reasons.sort(key=lambda g: (-g["count"], g["reason"]))
        inventory.append({"stage": stage, "count": sum(g["count"] for g in reasons),
                          "oldest_hours": oldest(g["oldest_hours"] for g in reasons), "reasons": reasons})
    asked = sorted(waits.get("operator", {}).values(), key=lambda x: (x["since"] is None, x["since"] or "", x["todo_id"]))
    operator = {"reason": "operator", "count": len(asked), "oldest_hours": oldest(x["hours"] for x in asked),
                "tickets": asked[:SHOWN]}
    lead, weeks = _lead(spans, inventory[0]["count"], at)

    # 3: problems filed lately, always with how many they are out of
    def filed(r: dict) -> str | None:
        m = moves.get(r["todo_id"], [])
        return m[0]["at"] if m and m[0]["created"] else None
    problems = [r for r in rows if r.get("found_by")]
    recent = [r for r in problems if filed(r) and ago(filed(r)) <= PROBLEM_DAYS * 24]

    def tally(values) -> list[dict]:
        counts: dict[str, int] = {}
        for v in values:
            counts[v] = counts.get(v, 0) + 1
        return [{"name": k, "count": n} for k, n in sorted(counts.items(), key=lambda x: (-x[1], x[0]))]
    origin = {"original": "always there", "unknown": "unknown"}

    # 4: speed, next to the problems that got out
    ended = [s for finished, _ in stays.values() for s in finished if 0 <= ago(s[2]) <= SPEED_DAYS * 24]
    closed = [r for r in rows if r["status"] in schema.TERMINAL_STATUSES]
    timed = [r for r in closed if stays[r["todo_id"]][1]]
    medians = []
    for status in ("ready", "prog", "review"):
        hours = [_hours(a, b) for s, a, b in ended if s == status]
        medians.append({"status": status, "n": len(hours), "median_hours": _median(hours)})
    marks = _fetch(client, result, "changelog", {"$and": [
        {"entity": "flow"}, {"entity_id": area}, {"action": "log_complete"}]})
    result.derived = {
        "area": area, "at": at.isoformat(timespec="minutes"),
        "log_complete_from": json.loads(max(marks, key=lambda r: r["at"])["detail"])["from"] if marks else None,
        "lead": lead, "weeks": weeks, "inventory": inventory, "operator": operator,
        "problems": {"days": PROBLEM_DAYS, "total": len(recent), "few": len(recent) < FEW_PROBLEMS,
                     "undated": sum(filed(r) is None for r in problems),
                     "causes": tally(r.get("cause") or "not stated" for r in recent),
                     "origins": tally(origin.get(r["caused_by"], "a change of ours") for r in recent)},
        "speed": {"days": SPEED_DAYS,
                  "closed": sum(ago(stays[r["todo_id"]][1]) <= SPEED_DAYS * 24 for r in timed),
                  "medians": medians,
                  "reached": sum(r["found_by"] in REACHED and ago(filed(r)) <= SPEED_DAYS * 24 for r in recent),
                  "closed_without_time": len(closed) - len(timed)},
    }
    return result
