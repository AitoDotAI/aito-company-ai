"""Thin HTTP client for one Aito instance.

Transport and loud errors only; every piece of predictive logic is the
query body passed through, never anything computed here.
"""

import contextvars
import json
import logging
import threading
import time
from typing import Any
from urllib.parse import urlparse

import requests

from .net import patiently

# A gateway in front of an instance can answer 502/503/504 for a request the
# engine never saw, or saw and finished. Only requests that are safe to apply
# twice are retried: `_modify` updates (setting the same values again) and
# deletes (deleting what is already gone). Inserts are never retried here; a
# duplicate insert is a duplicate row (the 2026-10-13 log_touch incident).
_TRANSIENT = {502, 503, 504}

# How hard one process may push the engine (td-20261014123607349120). The
# internal instance has two API threads. Core measured a 44 ms write turning
# into ~1 s when predict reads ran beside it, because each write invalidates
# the predict caches the readers then rebuild. So this process sends at most
# INFERENCE_SLOTS inference calls at a time, and one write at a time; the rest
# wait here instead of queueing inside the engine. Plain reads are not limited.
INFERENCE_SLOTS = 2
_INFERENCE = threading.BoundedSemaphore(INFERENCE_SLOTS)
_WRITE = threading.Lock()
_INFERENCE_PATHS = ("/api/v2/_predict", "/api/v2/_relate", "/api/v2/_recommend",
                    "/api/v2/_similarity", "/api/v2/_match", "/api/v2/_batch")


# One HTTP session per process, so calls reuse kept-alive connections. Each
# call used to open its own connection (DNS, TCP and TLS to the instance):
# the first page load after a quiet night spent ~6 s before Aito saw a request
# (td-20261014123607349120). The pool is sized above the in-flight limits.
_SESSION = requests.Session()
_SESSION.mount("https://", requests.adapters.HTTPAdapter(pool_connections=4, pool_maxsize=16))
_SESSION.mount("http://", requests.adapters.HTTPAdapter(pool_connections=4, pool_maxsize=16))
# Azure drops a TCP flow idle for ~4 min (the instance's public IP, and App
# Service's outbound SNAT) without telling either end, and a request on such a
# dead pooled connection can hang for seconds before it fails. So connections
# idle longer than IDLE_RETIRE_S are closed first and the request opens a
# fresh one, a cheap TLS resumption (nginx keeps sessions for a day).
IDLE_RETIRE_S = 180
_last_used = [0.0]
_pool_lock = threading.Lock()


def _fresh_pool() -> None:
    with _pool_lock:
        now = time.monotonic()
        if _last_used[0] and now - _last_used[0] > IDLE_RETIRE_S:
            for adapter in _SESSION.adapters.values():
                adapter.close()          # drops pooled connections; the adapter stays usable
        _last_used[0] = now


# Writes per table seen by THIS process: a cache of something derived from a
# table stays valid while the table's count is unchanged (see deals.pwin_many).
WRITES: dict[str, int] = {}


def _count_write(method: str, path: str, body) -> None:
    if method == "GET" or not path.startswith("/api/v2/data/"):
        return
    if path == "/api/v2/data/_modify" and isinstance(body, dict):
        table = body.get("update") or body.get("from")
    else:
        table = path.removeprefix("/api/v2/data/").split("/")[0]
    if table:
        with _pool_lock:
            WRITES[table] = WRITES.get(table, 0) + 1


def _gate(method: str, path: str):
    if path.startswith(_INFERENCE_PATHS):
        return _INFERENCE
    if method != "GET" and path.startswith("/api/v2/data/"):
        return _WRITE
    return None


# Per-request accounting of Aito round trips (td-20261014122004215297): when a
# list is set here, every call appends {method, path, ms, sent, received,
# status}. The API middleware sets one per HTTP request and logs the totals;
# the benchmark uses it to split a tool's time into Aito vs everything else.
TRACE: contextvars.ContextVar = contextvars.ContextVar("aito_trace", default=None)
_RETRIES = 3
_BACKOFF_S = 0.5


# Aito refuses a _query answer over 10 MB (413 response_too_large). A read that
# comes near it is logged, so a growing table is heard of before it fails.
WARN_ANSWER_BYTES = 8_000_000
_LOG = logging.getLogger(__name__)


class AitoError(RuntimeError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def no_such_table(e: Exception, table: str) -> bool:
    """Aito answered, and the answer is that `table` doesn't exist: 404 with
    "<table> not found" (seen on v2.14.3). Any other error says nothing about it."""
    return isinstance(e, AitoError) and e.status == 404 and f'"{table} not found"' in str(e)


def read_all(client, table: str, key: str, where: dict | None = None,
             select: list[str] | None = None, page: int = 500,
             calls: list | None = None) -> list[dict]:
    """Every row matching `where`, in pages ordered by `key` (the table's id),
    so pages neither overlap nor skip; a page Aito refuses as too large is
    halved. Known limit: offset paging can skip or repeat a row if rows are
    inserted or deleted mid-read. `calls` collects (kind, request, response)."""
    rows: list[dict] = []
    while True:
        request = {"from": table, "where": where or {}, "orderBy": key, "limit": page}
        if rows:
            request["offset"] = len(rows)
        if select:
            request["select"] = select
        try:
            response = client.query(request)
        except AitoError as e:
            # TODO: match a status or code field once AitoError carries one;
            # today it is only the message text
            if "response_too_large" in str(e) and page > 1:
                page //= 2
                continue
            raise
        if calls is not None:
            calls.append(("_query", request, response))
        rows += response["hits"]
        if not response["hits"] or len(rows) >= response["total"]:
            return rows


class AitoClient:
    def __init__(self, base_url: str, api_key: str = "", timeout: int = 60):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout

    def _request(self, method: str, path: str, body: Any = None,
                 base: str | None = None) -> Any:
        headers = {"content-type": "application/json"}
        if self.api_key:
            headers["x-api-key"] = self.api_key
        started = time.perf_counter()
        idempotent = path == "/api/v2/data/_modify" and isinstance(body, dict) and (
            "update" in body or "delete" in body)
        _fresh_pool()
        _count_write(method, path, body)
        gate = _gate(method, path)
        for attempt in range(_RETRIES + 1 if idempotent else 1):
            def send():
                # the gate is taken per try, so a job waiting for the network holds nobody up
                if gate is not None:
                    gate.acquire()
                try:
                    return _SESSION.request(
                        method, f"{base or self.base_url}{path}", json=body, headers=headers,
                        timeout=self.timeout
                    )
                finally:
                    if gate is not None:
                        gate.release()
            response = patiently(send)
            if response.status_code not in _TRANSIENT or attempt == _RETRIES or not idempotent:
                break
            time.sleep(_BACKOFF_S * (attempt + 1))
        trace = TRACE.get()
        if trace is not None:
            trace.append({"method": method, "path": path,
                          "ms": round((time.perf_counter() - started) * 1000, 1),
                          "sent": len(json.dumps(body)) if body is not None else 0,
                          "received": len(getattr(response, "content", b"") or b""),
                          "status": response.status_code,
                          "body": body if isinstance(body, dict) else None})
        if response.status_code >= 400:
            raise AitoError(f"{method} {path} -> {response.status_code}: {response.text}",
                            response.status_code)
        size = len(getattr(response, "content", b"") or b"")
        if path == "/api/v2/_query" and size > WARN_ANSWER_BYTES:
            # table and shape only: a `where` can carry ticket or customer text
            shape = body if isinstance(body, dict) else {}
            _LOG.warning("Aito answer of %.1f MB is near the 10 MB limit: from=%s limit=%s select=%s; "
                         "read it in pages (aito.read_all)", size / 1e6, shape.get("from")
                         if isinstance(shape.get("from"), str) else "(nested)",
                         shape.get("limit"), shape.get("select"))
        return response.json()

    def version(self) -> dict:
        """Build info for the instance (read-only, best effort). `/version` is
        served at the host root, not under the db path — try the db-scoped URL
        first, then fall back to the host root. Returns {"reachable": False} if
        neither answers rather than raising; a diagnosis should report an
        unreachable instance, not crash on it."""
        root = f"{urlparse(self.base_url).scheme}://{urlparse(self.base_url).netloc}"
        headers = {"x-api-key": self.api_key} if self.api_key else {}
        for url in (f"{self.base_url}/version", f"{root}/version"):
            try:
                response = _SESSION.get(url, headers=headers, timeout=self.timeout)
            except requests.RequestException:
                continue
            if response.ok:
                return {"reachable": True, **response.json()}
        return {"reachable": False}

    # schema
    def get_schema(self) -> dict:
        return self._request("GET", "/api/v2/schema")

    _ensured: set = set()   # tables known to exist this process (class-wide cache)

    def create_table(self, name: str, definition: dict) -> Any:
        # v2 engine tables are "collection"s (predict/recommend/_modify need it).
        # schema.py declares "collection" too (docs/38); the override stays so a
        # definition written elsewhere as "table" still becomes a collection.
        return self._request("PUT", f"/api/v2/schema/{name}",
                             {**definition, "type": "collection"})

    def create_view(self, name: str, definition: dict) -> Any:
        """Create a v2 view (union / join) — a materialised, read-only, queryable
        collection over other tables. Passed through as-is (a view is not a
        collection). Refresh it with `refresh_view` after the sources change."""
        return self._request("PUT", f"/api/v2/schema/{name}", definition)

    def refresh_view(self, name: str) -> Any:
        """Re-materialise a view from its sources (v2 `_refresh`); idempotent."""
        return self._request("POST", f"/api/v2/schema/{name}/_refresh")

    def ensure_table(self, name: str, definition: dict) -> None:
        """Create the table if it's absent (idempotent, cached per process). App-
        state tables (chats) must materialise on an
        instance that predates them, without a separate migration step."""
        if name in AitoClient._ensured:
            return
        try:
            present = name in self.get_schema()["schema"]
        except AitoError:
            # A schema read can fail transiently (409 while the instance is
            # migrating). That is indistinguishable from "absent" here, so fall
            # through to the create and let the create decide.
            present = False
        if not present:
            try:
                self.create_table(name, definition)
            except AitoError as exc:
                # The method promises idempotence, so losing the race — or
                # having guessed "absent" from a failed read — must not be an
                # error. Anything else still raises (rule 3).
                if "already exists" not in str(exc):
                    raise
        AitoClient._ensured.add(name)

    def delete_table(self, name: str) -> Any:
        """Drop a table and its data. Missing table is fine: drop is for reload."""
        if name not in self.get_schema()["schema"]:
            return {"status": "absent"}
        return self._request("DELETE", f"/api/v2/schema/{name}")

    def add_column(self, table: str, column: str, definition: dict) -> Any:
        """Add a column to an existing table without dropping it. Existing
        rows read null for the new column until they are (re)loaded."""
        return self._request("PUT", f"/api/v2/schema/{table}/{column}", definition)

    def delete_column(self, table: str, column: str) -> Any:
        """Drop a column. v2 has no DELETE on the column endpoint (405); it uses
        declarative `_apply` — re-declare the schema without the column. The drop
        is lossy, so it needs `?confirm=true`.

        `_apply` is NOT idempotent for `link` columns: re-declaring an unchanged
        link on a POPULATED table is rejected as an incompatible type change
        (`column '…' (String -> String is a lossy or incompatible type change)`),
        an Aito limitation (.ai/tasks/05 note 9). So when the table carries a link
        and the declarative drop is refused, fall back to a row-preserving reload:
        read the rows, drop + recreate the table from the desired schema (a fresh
        empty table takes the link cleanly), and re-upload. The row count is
        preserved either way; the caller sees the column gone."""
        current = self._request("GET", f"/api/v2/schema/{table}")
        desired = {"type": current.get("type", "collection"),
                   "columns": {k: v for k, v in current["columns"].items() if k != column}}
        try:
            return self._request("POST", f"/api/v2/schema/{table}/_apply?confirm=true", desired)
        except AitoError:
            # _apply refused — only the link-idempotency case is recoverable; a
            # table without links re-raises (the failure is something else).
            if not any("link" in spec for spec in desired["columns"].values()):
                raise
            rows = self.query({"from": table, "limit": 1_000_000})["hits"]
            kept = [{k: r[k] for k in desired["columns"] if k in r} for r in rows]
            self._request("DELETE", f"/api/v2/schema/{table}")
            self.create_table(table, desired)
            if kept:
                self.upload_batch(table, kept)
            return {"reloaded_to_drop_link_table_column": True, "rows": len(kept)}

    # environments — copy-on-write snapshots of the whole database (docs/21,
    # aito.ai/docs/api/envs). A branch of master is a millisecond, ~zero-disk
    # snapshot; promoting one is an atomic swap into master (the restore). Used
    # by backups.py; the admin `_envs` endpoints need a read-write key.
    def _db_root(self) -> str:
        """The database-level URL. env-management (`_envs`) lives at the database
        level, not inside an env (aito-core v2.3.x — the env-scoped path now
        404s). base_url may point at a specific env (…/db/<db>/env/<name>); strip
        that suffix for these admin calls."""
        i = self.base_url.find("/env/")
        return self.base_url[:i] if i != -1 else self.base_url

    def list_envs(self) -> list[dict]:
        """[{isMaster, name}, …] — master plus every snapshot."""
        return self._request("GET", "/api/v2/_envs", base=self._db_root())["envs"]

    def create_env(self, name: str, source: str | None = None) -> Any:
        """Branch a new env (default from master) — a snapshot."""
        return self._request("POST", "/api/v2/_envs",
                             {"name": name, "basedOn": source or "env.master"},
                             base=self._db_root())

    def delete_env(self, name: str) -> Any:
        return self._request("DELETE", f"/api/v2/_envs/{name}", base=self._db_root())

    def promote_env(self, name: str) -> Any:
        """Atomically swap this env's state into master — the restore."""
        return self._request("POST", f"/api/v2/_envs/{name}/promote", base=self._db_root())

    def env_scoped(self, name: str) -> "AitoClient":
        """A client that targets a named env (URL /db/<db>/env/{name}/…) — e.g.
        to read a snapshot's row counts before restoring it. Envs are database-
        level siblings, so scope from the db root (never nest under an already
        env-scoped base — v2.3.x rejects /env/<a>/env/<b>)."""
        return AitoClient(f"{self._db_root()}/env/{name}", self.api_key, self.timeout)

    # data
    def upload_batch(self, table: str, rows: list[dict]) -> Any:
        return self._request("POST", f"/api/v2/data/{table}/batch", rows)

    def delete_entries(self, table: str, where: dict) -> Any:
        """Delete the entries matching a Search-like `where` (not a whole-table
        drop). Used for per-row updates of the app-state tables (chats) so they
        don't need a full-table rewrite. In v2 this is a
        `_modify` delete op: the predicate rides in the `delete` field."""
        return self._request("POST", "/api/v2/data/_modify",
                             {"from": table, "delete": where})

    def update_entries(self, table: str, where: dict, set_fields: dict) -> Any:
        """Update in place the rows matching `where` (v2 `_modify` update).

        No flush. Until 14.10.2026 every update was followed by an `optimize`,
        the workaround for docs/24 bug 5 (an update invisible to reads until
        the next write). That no longer reproduces: 0/50 stale reads on the
        test env and 0/50 on internal (2.11.6), and inserts and deletes are
        visible immediately too. The flush cost ~2.8-4 s per write on internal
        and was 66% of its engine time, and it cleared the table's caches so the
        next read paid a rebuild (td-20261014123607349120). Compaction still
        matters, just not per write: each update leaves a pending delete and a
        one-row segment, and listings slow as they pile up, so `company-ai
        compact` runs hourly from an OS timer (ops/compact.sh). Callers that must
        prove a write landed still read back and assert (rule 3), and
        book/test_modify_visibility.py re-probes the bug on each engine build."""
        return self._request("POST", "/api/v2/data/_modify",
                             {"update": table, "where": where, "set": set_fields})

    def update_many(self, table: str, updates: list[tuple[dict, dict]]) -> int:
        """Several `_modify` updates (see update_entries: no flush). Returns
        how many updates were sent."""
        for where, set_fields in updates:
            self._request("POST", "/api/v2/data/_modify",
                          {"update": table, "where": where, "set": set_fields})
        return len(updates)

    def batch(self, queries: list[dict]) -> list[dict]:
        """Several queries in ONE request (v2 `_batch`): any mix of _query-style
        and predict bodies, answered in order. One failing query fails the whole
        batch. This is how a view that needs N answers makes one round trip
        instead of N (td-20261014123607349120)."""
        if not queries:
            return []
        response = self._request("POST", "/api/v2/_batch", queries)
        data = response.get("data") if isinstance(response, dict) else None
        assert isinstance(data, list) and len(data) == len(queries), \
            f"_batch: expected {len(queries)} answers, got {response!r:.300}"
        return data

    def optimize(self, table: str) -> Any:
        """Compact a collection. Needed as a *flush* after a `_modify` update:
        on this build the update is applied but stays INVISIBLE to reads until
        the next write to the collection (docs/24 bug 5, re-probed 2026-08-15 —
        still reproduces). An optimize is that next write, so a caller that
        updates then re-reads sees its own change instead of the stale row.
        Takes an empty body; a bodyless POST is a 400."""
        return self._request("POST", f"/api/v2/data/{table}/optimize", {})

    def count(self, table: str) -> int:
        return self.query({"from": table, "limit": 0})["total"]

    # inference endpoints: bodies are composed by callers, per CLAUDE.md rule 2
    def query(self, body: dict) -> Any:
        return self._request("POST", "/api/v2/_query", body)

    def predict(self, body: dict) -> Any:
        return self._request("POST", "/api/v2/_predict", body)

    def recommend(self, body: dict) -> Any:
        return self._request("POST", "/api/v2/_recommend", body)

    def relate(self, body: dict) -> Any:
        return self._request("POST", "/api/v2/_relate", body)

    def similarity(self, body: dict) -> Any:
        return self._request("POST", "/api/v2/_similarity", body)

    def match(self, body: dict) -> Any:
        return self._request("POST", "/api/v2/_match", body)
