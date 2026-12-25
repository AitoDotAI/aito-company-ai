"""The R&D flow page (docs/46): where work waits, what causes problems, and how
fast tickets close. Read-only: Aito's rows, grouped and timed here. Nothing is
predicted, and nothing is counted per agent or session."""

import json
import statistics
from datetime import datetime, timedelta, timezone

from . import changelog, schema
from .aito import AitoClient
from .todos import _OPEN, _fetch, Result, waiting, waits_for

SHOWN = 10                    # rows per list; the rest is a number
PROBLEM_DAYS, SPEED_DAYS = 30, 7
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
    """Per todo, its logged status events, oldest first. `summary` names the
    edited fields, so Aito leaves out the updates that touched no status."""
    select = ["change_id", "at", "entity_id", "action", "detail"]
    rows = _fetch(client, result, "changelog", {"$and": [
        {"entity": "todo"}, {"$or": [{"action": a} for a in ("created", "done", "archived")]}]}, select=select)
    rows += _fetch(client, result, "changelog", {"$and": [
        {"entity": "todo"}, {"action": "updated"}, {"summary": {"$match": "status"}}]}, select=select)
    moves: dict[str, list[dict]] = {}
    for r in sorted(rows, key=lambda r: (r["at"], r["action"] != "created", r["change_id"])):
        status = json.loads(r.get("detail") or "{}").get("status")
        if r["action"] in schema.TERMINAL_STATUSES:
            status = r["action"]
        if status or r["action"] == "created":
            moves.setdefault(r["entity_id"], []).append({"at": r["at"], "created": r["action"] == "created",
                                                         "status": status})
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

    # 1 + 2: what waits, by reason, longest first
    groups: dict[str, list[dict]] = {}
    for r in rows:
        if r["status"] in schema.TERMINAL_STATUSES:
            continue
        # in work is not a wait; open, not in work and unexplained is a gap to show
        reason = waits_for(r) or (None if r["status"] == "prog" else "not stated")
        if reason:
            groups.setdefault(reason, []).append(r)
    reasons = []
    for reason, members in groups.items():
        if reason in schema.WAITING_FOR:
            tickets = waiting(client, reason, area=area, now=at.isoformat()).derived["todos"]
        else:
            tickets = [{"todo_id": r["todo_id"], "title": r["title"], "asks": r.get("owner") or r.get("role"),
                        "waiting_on": None, "since": stays[r["todo_id"]][1],
                        "hours": round(ago(stays[r["todo_id"]][1]), 1) if stays[r["todo_id"]][1] else None}
                       for r in members]
            tickets.sort(key=lambda x: (x["since"] is None, x["since"] or "", x["todo_id"]))
        known = [x["hours"] for x in tickets if x["hours"] is not None]
        reasons.append({"reason": reason, "count": len(members), "oldest_hours": max(known, default=None),
                        "tickets": tickets[:SHOWN]})
    reasons.sort(key=lambda g: (-g["count"], g["reason"]))
    operator = next((g for g in reasons if g["reason"] == "operator"),
                    {"reason": "operator", "count": 0, "oldest_hours": None, "tickets": []})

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
        hours = [(datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds() / 3600
                 for s, a, b in ended if s == status]
        medians.append({"status": status, "n": len(hours),
                        "median_hours": round(statistics.median(hours), 1) if hours else None})
    marks = _fetch(client, result, "changelog", {"$and": [
        {"entity": "flow"}, {"entity_id": area}, {"action": "log_complete"}]})
    result.derived = {
        "area": area, "at": at.isoformat(timespec="minutes"),
        "log_complete_from": json.loads(max(marks, key=lambda r: r["at"])["detail"])["from"] if marks else None,
        "operator": operator, "reasons": reasons,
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
