"""The action surface: three lenses over the one todos table (rev 3 §2.9).

  - now      : cross-area, the most urgent open todos (the landing view)
  - pipeline : one area, ranked by priority (Operations, R&D)
  - calendar : one area, laid out by due_date (Sales, Distribution)

This is deterministic prioritisation — filter, sort, and a join to show the
linked company — not inference, so it lives in Python (CLAUDE.md rule 2
governs *predictive* logic; ordering a worklist by priority and due-date
proximity is formatting). The Aito layer over todos is a future addition:
once done/slipped history accrues, `_predict` slip-risk per todo is the
natural dogfood query, and it would *re-rank* the Now view. Until then the
ranking is honest and rule-based. See docs/12-todos-and-now.md.
"""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timezone

from . import clock
from . import schema
from . import aitowhy, history
from .aito import AitoClient, read_all

# the open worklist excludes terminal todos: done (completed) and archived
# (abandoned). Both drop out of every lens; archived also advances nothing.
OPEN_STATUSES_EXCLUDED = schema.TERMINAL_STATUSES
# how far past/future a due date can be before it stops affecting urgency
_FAR = 9999


@dataclass
class Result:
    calls: list[tuple[str, dict, dict]] = field(default_factory=list)
    derived: dict | None = None


# The open rnd lane on internal passed Aito's 10 MB answer limit in one read on
# 25.12.2026 (about 2190 rows, 8.8 MB of detail; td-20261225025811391391), so
# every read here pages by the table's id (aito.read_all).
_PAGE = 500
_ORDER = {"todos": "todo_id", "contacts": "contact_id", "deals": "deal_id",
          "changelog": "change_id"}


def _fetch(client: AitoClient, result: Result, table: str, where: dict | None = None,
           select: list[str] | None = None) -> list[dict]:
    """Every row matching `where`, in pages, each page recorded in `result`."""
    return read_all(client, table, _ORDER[table], where, select, _PAGE, result.calls)


def _any_of(field: str, values) -> dict | None:
    values = sorted(v for v in values if v)
    if not values:
        return None
    return {field: values[0]} if len(values) == 1 else {"$or": [{field: v} for v in values]}


def _company_names(client: AitoClient, result: Result, todos: list[dict] | None = None) -> dict:
    """Lookup maps for the entities a todo references: `company` (id -> company,
    for both contacts and deals; their id namespaces don't collide) and
    `person` (contact_id -> name, for the stakeholder). Only the id/name/company
    columns are projected. Given `todos`, only the contacts and deals THEY
    reference are read (td-20261014123607349120); without, the whole tables."""
    if todos is None:
        c_where = d_where = {}
    else:
        ids = {t.get("stakeholder_id") for t in todos} | {
            t.get("linked_id") for t in todos if t.get("linked_type") in ("contact", "deal")}
        c_where, d_where = _any_of("contact_id", ids), _any_of("deal_id", ids)
    contacts = ([] if c_where is None else
                _fetch(client, result, "contacts", c_where, select=["contact_id", "company", "name"]))
    company = {c["contact_id"]: c["company"] for c in contacts}
    if d_where is not None:
        company.update({d["deal_id"]: d["company"] for d in
                        _fetch(client, result, "deals", d_where, select=["deal_id", "company"])})
    person = {c["contact_id"]: c["name"] for c in contacts}
    return {"company": company, "person": person}


_OPEN = {"$and": [{"status": {"$not": s}} for s in sorted(schema.TERMINAL_STATUSES)]}


def one(client: AitoClient, todo_id: str) -> dict:
    """One todo with its detail, whatever its area or status. An unknown id raises."""
    hits = client.query({"from": "todos", "where": {"todo_id": todo_id}, "limit": 1})["hits"]
    if not hits:
        raise AssertionError(f"unknown todo_id {todo_id!r}")
    return {k: hits[0].get(k) for k in schema.TODOS["columns"] if k not in ("rev", "revs")}


def find(client: AitoClient, text: str, area: str | None = None,
         status: str | None = None, top_n: int = 10) -> Result:
    """The todos with any of the words of `text` in the title or the detail,
    closed ones too, best match first. Aito matches and orders (`$similarity`
    to both texts); Python only splits the string, as in search.py (rule 2)."""
    assert len(text) <= 1000, f"{len(text)} characters; use the few words that matter (1000 at most)"
    # the text index keeps `jobs.py`, `update_todo` and `2.14.3` as one word, so
    # look for such names whole as well as in pieces
    words = list(dict.fromkeys(re.findall(r"\w+(?:\.\w+)*", text.lower()) + re.findall(r"[^\W_]+", text.lower())))
    assert words, f"no words to look for in {text!r}"
    assert len(words) <= 40, f"{len(words)} different words; use the few that matter (40 at most)"
    assert area is None or area in schema.TODO_AREAS, f"unknown area {area!r}; have {sorted(schema.TODO_AREAS)}"
    assert status is None or status in schema.TODO_STATUS, \
        f"unknown status {status!r}; have {sorted(schema.TODO_STATUS)}"
    assert 1 <= top_n <= 50, f"top_n must be 1-50, got {top_n}"
    where = [{"$or": [{field: {"$match": w}} for field in ("title", "detail") for w in words]}]
    where += [{k: v} for k, v in (("area", area), ("status", status)) if v is not None]
    request = {"from": "todos", "where": {"$and": where},
               "orderBy": {"$similarity": {"title": text, "detail": text}},
               "limit": top_n, "select": ["todo_id", "title", "status", "owner"]}
    response = client.query(request)
    result = Result()
    result.calls.append(("_query", request, response))
    result.derived = {"text": text, "total": response["total"],
                      "todos": [{k: h.get(k) for k in request["select"]} for h in response["hits"]]}
    return result


def waits_for(todo: dict) -> str | None:
    """What an open todo waits for: the agent's own word first, else `review`
    or `unpicked` (ready, nobody on it) from the row itself. None = in work, or
    not stated. A closed todo waits for nothing, whatever an older session left."""
    if todo["status"] in schema.TERMINAL_STATUSES:
        return None
    if todo.get("waiting_for"):
        return todo["waiting_for"]
    if todo["status"] == "review":
        return "review"
    return "unpicked" if todo["status"] == "ready" and not todo.get("owner") else None


def waiting(client: AitoClient, reason: str, area: str | None = None,
            now: str | None = None) -> Result:
    """The open todos that wait for `reason`, longest wait first, and how many
    wait for each reason. The start of a wait is the change-log row that set the
    reason; rewording `waiting_on` doesn't restart it. For `review`, `unpicked`
    or a wait the log doesn't know, `hours` is null and the row comes last."""
    if reason not in (*schema.WAITING_FOR, *schema.WAITING_SYSTEM):
        raise ValueError(f"unknown reason {reason!r}; "
                         f"have {', '.join((*schema.WAITING_FOR, *schema.WAITING_SYSTEM))}")
    if area is not None and area not in schema.TODO_AREAS:
        raise ValueError(f"unknown area {area!r}")
    result = Result()
    rows = _fetch(client, result, "todos", {"$and": [{"area": area}, _OPEN]} if area else _OPEN,
                  select=["todo_id", "area", "title", "role", "status", "owner", "waiting_for", "waiting_on"])
    counts: dict[str, int] = {}
    for r in rows:
        if waits_for(r):
            counts[waits_for(r)] = counts.get(waits_for(r), 0) + 1
    mine = [r for r in rows if waits_for(r) == reason]
    since: dict[str, str] = {}
    for start in range(0, len(mine) if reason in schema.WAITING_FOR else 0, 100):
        ids = _any_of("entity_id", [r["todo_id"] for r in mine[start:start + 100]])
        for c in _fetch(client, result, "changelog", {"$and": [{"entity": "todo"}, ids]},
                        select=["at", "entity_id", "detail"]):
            moved = json.loads(c.get("detail") or "{}")
            if moved.get("waiting_for") == reason and "waiting_for_from" in moved:
                since[c["entity_id"]] = max(since.get(c["entity_id"], ""), c["at"])
    at = datetime.fromisoformat(now) if now else datetime.now(timezone.utc)
    todos = [{"todo_id": r["todo_id"], "area": r["area"], "title": r["title"],
              # where to answer: the session holding it, else its lane
              "asks": r.get("owner") or r.get("role"),
              "question" if reason == "operator" else "waiting_on":
                  r.get("waiting_on") or ("no question written" if reason == "operator" else None),
              "since": since.get(r["todo_id"]),
              "hours": round((at - datetime.fromisoformat(since[r["todo_id"]])).total_seconds() / 3600, 1)
              if r["todo_id"] in since else None} for r in mine]
    todos.sort(key=lambda r: (r["since"] is None, r["since"] or "", r["todo_id"]))
    result.derived = {"reason": reason, "total": len(todos), "counts": dict(sorted(counts.items())),
                      "todos": todos}
    return result


def _days_until(due: str | None, as_of: date) -> int | None:
    if not due:
        return None
    return (date.fromisoformat(due) - as_of).days


def _decorate(todo: dict, names: dict, as_of: date) -> dict:
    days = _days_until(todo.get("due_date"), as_of)
    co = names["company"]
    stakeholder_id = todo.get("stakeholder_id")
    # company derived (never stored): the stakeholder's company first, else the
    # linked deal/contact's
    company = co.get(stakeholder_id)
    if not company and todo.get("linked_type") in ("contact", "deal"):
        company = co.get(todo.get("linked_id"))
    return {
        "todo_id": todo["todo_id"],
        "area": todo["area"],
        "title": todo["title"],
        "detail": todo.get("detail"),
        "action_type": todo.get("action_type"),
        "status": todo["status"],
        "priority": todo["priority"],
        "due_date": todo.get("due_date"),
        "window": todo.get("window"),
        "slot": todo.get("slot"),
        "sort_order": todo.get("sort_order"),
        "prep_status": todo["prep_status"],
        "days_until_due": days,
        "overdue": days is not None and days < 0,
        # the linked record, surfaced so the action shows what it advances
        "linked_id": todo.get("linked_id"),
        "linked_type": todo.get("linked_type"),
        # the stakeholder (a contact) and the company, joined for display
        "stakeholder_id": stakeholder_id,
        "stakeholder": names["person"].get(stakeholder_id),
        "company": company,
        # work routing: which lane owns it, and which agent instance is holding
        # it (null = the lane's shared queue). Surfaced on every lens so the
        # operator can see who is on what without opening a row.
        "role": todo.get("role"),
        "owner": todo.get("owner"),
        # why it isn't moving (docs/12): the agent's word, else the system's
        "waiting_for": waits_for(todo),
        "waiting_on": todo.get("waiting_on"),
    }


def _slip_key(todo: dict) -> tuple:
    """The features the slip prediction conditions on. The prediction is a pure
    function of these, so two todos with the same key share one Aito call."""
    return (todo["area"], todo["priority"], todo["prep_status"])


def _slip_request(key: tuple) -> dict:
    area, priority, prep_status = key
    # learned from done todos only (history.finished): an open todo has not
    # slipped or kept its date yet, whatever its `slipped` column reads
    return {
        "from": history.finished("todos"),
        "where": {"area": area, "priority": priority, "prep_status": prep_status},
        "predict": "slipped",
        "select": ["$p", "$value", "$why"],
    }


def _slip_from_response(response: dict | None) -> dict | None:
    """Aito's P(this todo slips) + the feature driving it, from a predict
    response. None when there's no history to learn from (honest cold start)."""
    if response is None:
        return None
    hit = next((h for h in response.get("hits", []) if h["$value"] is True), None)
    if hit is None:
        return None
    factors = [
        {"label": _why_label(f["proposition"]), "lift": f["value"]}
        for f in aitowhy.lift_factors(hit)
    ]
    factors.sort(key=lambda w: -abs(w["lift"] - 1.0))
    return {"p": hit["$p"], "top_factor": factors[0]["label"] if factors else None}


def _annotate_slip_risk(client: AitoClient, result: Result, todos: list[dict]) -> None:
    """Attach Aito's slip-risk to each todo. The predictions are Aito's; this
    only changes how they're fetched — one call per *distinct* feature key
    (predictions are pure in the key), issued concurrently since they're
    independent. Serial per-todo round-trips to a remote instance were the Now
    view's whole latency (docs/12). `result.calls` is appended in sorted-key
    order so the fan-out stays deterministic for the booktest snapshot."""
    keys = sorted({_slip_key(t) for t in todos})
    if not keys:
        return

    def fetch(key: tuple):
        # None only for an empty history (no todo done yet); any other error raises
        return key, history.predict(client, _slip_request(key))

    with ThreadPoolExecutor(max_workers=len(keys)) as pool:
        fetched = dict(pool.map(fetch, keys))

    risk_by_key = {}
    for key in keys:  # deterministic order, not thread-completion order
        response = fetched[key]
        if response is not None:
            result.calls.append(("_predict", _slip_request(key), response))
        risk_by_key[key] = _slip_from_response(response)
    for todo in todos:
        todo["slip_risk"] = risk_by_key[_slip_key(todo)]


def _why_label(prop: dict) -> str:
    (key,) = prop.keys()
    if key == "$and":
        return " & ".join(_why_label(p) for p in prop[key])
    inner = prop[key]
    value = inner.get("$has") if isinstance(inner, dict) else inner
    return f"{key}={value}"


def _urgency_key(t: dict):
    """Lower sorts first. Overdue and due-soon high-priority work floats up;
    undated todos fall back to priority. A function of priority and due-date
    proximity, exactly as the spec frames Now."""
    days = t["days_until_due"]
    proximity = _FAR if days is None else max(days, -1)  # overdue clamps to most-urgent
    return (0 if t["overdue"] else 1, t["priority"], proximity, t["todo_id"])


def now(client: AitoClient, as_of: date | None = None, top_n: int = 8,
        with_slip_risk: bool = True) -> Result:
    """Cross-area: the most urgent open todos, for the landing view.

    Ordering is rule-based urgency; each surfaced todo is then annotated
    with Aito's slip-risk (a prediction, not part of the sort) so the
    operator sees both what's urgent and what's likely to slip."""
    as_of = as_of or clock.today()
    result = Result()
    # rank the open todos without their bodies, then read bodies and names
    # for the few that are shown (was: every todo, every field, plus the
    # whole contacts and deals tables, on every call)
    # rank on the four fields the urgency key reads, then read the whole row
    # for the few shown. Ranking on every list column moved ~540 KB per call
    # on internal and parsing it held the app's one vCPU while the page's
    # other calls queued behind it (td-20261014123607349120).
    keys = [t for t in _fetch(client, result, "todos", _OPEN,
                              select=["todo_id", "status", "priority", "due_date"])
            if t["status"] not in OPEN_STATUSES_EXCLUDED]

    def urgency(t: dict) -> tuple:
        days = _days_until(t.get("due_date"), as_of)
        return _urgency_key({"days_until_due": days, "overdue": days is not None and days < 0,
                             "priority": t["priority"], "todo_id": t["todo_id"]})
    keys.sort(key=urgency)
    top_ids = [t["todo_id"] for t in keys[:top_n]]
    row_where = _any_of("todo_id", top_ids)
    by_id = ({} if row_where is None else
             {r["todo_id"]: r for r in _fetch(client, result, "todos", row_where)})
    rows = [by_id[i] for i in top_ids if i in by_id]
    names = _company_names(client, result, rows)
    top = [_decorate(t, names, as_of) for t in rows]
    if with_slip_risk:
        _annotate_slip_risk(client, result, top)
    result.derived = {"lens": "now", "as_of": as_of.isoformat(), "todos": top}
    return result


def _area_rows(client: AitoClient, result: Result, area: str, role: str | None,
               owner: str | None, status: str | None, detail: bool) -> list[dict]:
    """One area's open rows. The filters go into Aito's where, so only the
    matching rows are read; detail=False leaves the detail text out of the read."""
    assert area in schema.TODO_AREAS, f"unknown area {area!r}"
    if status is not None and status not in schema.TODO_STATUS:
        raise ValueError(f"unknown status {status!r}; have {sorted(schema.TODO_STATUS)}")
    where = [{"area": area}, _OPEN]
    where += [{k: v} for k, v in (("role", role), ("owner", owner), ("status", status))
              if v is not None]
    select = None if detail else [c for c in schema.TODOS["columns"] if c != "detail"]
    return [t for t in _fetch(client, result, "todos", {"$and": where}, select=select)
            if t["status"] not in OPEN_STATUSES_EXCLUDED]


def _finish(result: Result, lens: str, area: str, todos: list[dict], detail: bool,
            limit: int | None, offset: int) -> Result:
    if not detail:
        for t in todos:
            del t["detail"]
    if limit is not None and limit < 0 or offset < 0:
        raise ValueError(f"limit and offset must be >= 0 (got {limit}, {offset})")
    shown = todos[offset:] if limit is None else todos[offset:offset + limit]
    result.derived = {"lens": lens, "area": area, "todos": shown, "total": len(todos)}
    return result


def pipeline(client: AitoClient, area: str, as_of: date | None = None, *,
             role: str | None = None, owner: str | None = None, status: str | None = None,
             detail: bool = True, limit: int | None = None, offset: int = 0) -> Result:
    """One area, in the operator's drag order when set, else by priority.
    sort_order (set by reorder) leads; priority stays the importance tag.
    role/owner/status filter in Aito; detail=False drops the detail text;
    limit/offset slice the ordered list, and `total` counts every match."""
    as_of = as_of or clock.today()
    result = Result()
    rows = _area_rows(client, result, area, role, owner, status, detail)
    names = _company_names(client, result, rows)
    todos = [_decorate(t, names, as_of) for t in rows]
    # null sort_order sorts last → an un-dragged list is exactly priority order
    todos.sort(key=lambda t: (t["sort_order"] if t["sort_order"] is not None else 10**9,
                              t["priority"], t["todo_id"]))
    return _finish(result, "pipeline", area, todos, detail, limit, offset)


def calendar(client: AitoClient, area: str, as_of: date | None = None, *,
             role: str | None = None, owner: str | None = None, status: str | None = None,
             detail: bool = True, limit: int | None = None, offset: int = 0) -> Result:
    """One area, laid out by due_date (the time-driven lens). The filters and
    paging work as in pipeline()."""
    as_of = as_of or clock.today()
    result = Result()
    rows = [t for t in _area_rows(client, result, area, role, owner, status, detail)
            if t.get("due_date")]
    names = _company_names(client, result, rows)
    todos = [_decorate(t, names, as_of) for t in rows]
    todos.sort(key=lambda t: (t["due_date"], t["priority"], t["todo_id"]))
    return _finish(result, "calendar", area, todos, detail, limit, offset)
