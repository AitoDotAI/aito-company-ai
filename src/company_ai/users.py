"""Users & assignments — a small team over a shared CRM (docs/27).

Read surface: the roster, resolving the signed-in identity (email → user), the
assignment map (who owns which item), and "my work" (the entities assigned to a
user). Assignment lives in its own `assignments` collection, so reads join it
back onto contacts/todos/deals; the write path (log.set_assignment) never
touches the big tables. No prediction here — plumbing (rule 2).
"""

from dataclasses import dataclass, field

import requests

from .aito import AitoClient

ID_COL = {"contacts": "contact_id", "todos": "todo_id", "deals": "deal_id"}


@dataclass
class Result:
    calls: list = field(default_factory=list)
    derived: dict | None = None


def list_users(client: AitoClient, active_only: bool = True) -> list[dict]:
    """The roster, operator(s) first then by name. An unprovisioned instance
    (no `users` table yet) yields an empty roster rather than raising."""
    try:
        rows = client.query({"from": "users", "limit": 10000})["hits"]
    except Exception:
        return []
    if active_only:
        rows = [r for r in rows if r.get("active")]
    rows.sort(key=lambda u: (u.get("role") != "operator", u.get("name", "")))
    return rows


def find_active(client: AitoClient, email: str) -> dict | None:
    """The active user with this email, or None. An Aito error is raised: the
    connector's tokens depend on the answer (docs/29), and "could not ask" must
    not read as "no longer a user"."""
    hits = client.query({"from": "users", "where": {"email": email.strip().lower()},
                         "limit": 1})["hits"]
    return hits[0] if hits and hits[0].get("active") else None


def resolve(client: AitoClient, email: str | None, slow_is_error: bool = False) -> dict | None:
    """The active user whose email matches the signed-in identity (case-folded).
    Returns None (guest) if the email is empty or the `users` table isn't
    provisioned yet — identity resolution must never 500 the app, and failing to
    a guest is the safe (least-privilege) direction. With `slow_is_error` a slow
    answer is a TimeoutError instead, for a caller that can say "try again"."""
    if not email:
        return None
    try:
        return find_active(client, email)
    except requests.Timeout as e:
        if slow_is_error:
            raise TimeoutError("Aito was too slow") from e
        return None
    except Exception:
        return None


def assignment_map(client: AitoClient, entity: str | None = None) -> dict:
    """{(entity, entity_id): user_id} — one owner per item (the write dedupes)."""
    request = {"from": "assignments", "limit": 100000}
    if entity:
        request["where"] = {"entity": entity}
    rows = client.query(request)["hits"]
    return {(r["entity"], r["entity_id"]): r["user_id"] for r in rows}


def _assigned_ids(client: AitoClient, user_id: str) -> dict:
    """{entity: {entity_id, ...}} assigned to this user."""
    rows = client.query({"from": "assignments", "where": {"user_id": user_id},
                         "limit": 100000})["hits"]
    out: dict = {e: set() for e in ID_COL}
    for r in rows:
        if r["entity"] in out:
            out[r["entity"]].add(r["entity_id"])
    return out


_FIELDS = {"contacts": ["name", "company", "segment", "tier"],
           "todos": ["title", "area", "status", "priority", "due_date"],
           "deals": ["company", "stage", "value_eur", "probability"]}
_TERMINAL = ("done", "archived")


def _rows(client: AitoClient, entity: str, where: dict, fields: list[str]) -> list[dict]:
    """The rows matching `where`, projected to `fields`, in pages of 500 (a
    whole-table read of todos passes Aito's 10 MB answer limit on internal,
    td-20261225025811391391)."""
    id_col = ID_COL[entity]
    rows: list[dict] = []
    while True:
        response = client.query({"from": entity, "where": where, "select": [id_col] + fields,
                                 "orderBy": id_col, "offset": len(rows), "limit": 500})
        rows += response["hits"]
        if not response["hits"] or len(rows) >= response["total"]:
            return rows


def _is_user(client: AitoClient, user_id: str) -> bool:
    return bool(client.query({"from": "users", "where": {"user_id": user_id},
                              "limit": 1})["hits"])


def my_work(client: AitoClient, user_id: str) -> Result:
    """The contacts, todos, and deals assigned to `user_id` — one focused lane
    across the shared CRM. Returns lightweight display rows per entity.

    An id that isn't a user is read as an agent instance id, the `owner` that
    claim_todo writes: its open todos come back (lens "owner"; an agent holds
    no contacts or deals). A user gets lens "user", the assignments table.
    td-20261225025811871352."""
    result = Result()
    if not _is_user(client, user_id):
        where = {"$and": [{"owner": user_id}] + [{"status": {"$not": s}} for s in _TERMINAL]}
        result.derived = {"user_id": user_id, "lens": "owner", "contacts": [], "deals": [],
                          "todos": _rows(client, "todos", where, _FIELDS["todos"])}
        result.derived["count"] = len(result.derived["todos"])
        return result
    ids = _assigned_ids(client, user_id)

    def pick(entity):
        wanted = sorted(ids[entity])
        if not wanted:
            return []
        id_col = ID_COL[entity]
        where = {id_col: wanted[0]} if len(wanted) == 1 else {"$or": [{id_col: i} for i in wanted]}
        return _rows(client, entity, where, _FIELDS[entity])

    result.derived = {"user_id": user_id, "lens": "user",
                      "contacts": pick("contacts"), "todos": pick("todos"), "deals": pick("deals")}
    result.derived["count"] = sum(len(result.derived[e]) for e in ID_COL)
    return result
