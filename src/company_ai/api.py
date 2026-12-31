"""FastAPI backend: the JSON contract shared by the React UI and the agent.

This is the human-facing half of the "two faces, one contract" architecture
(docs/08): the React frontend fetches these `/api/*` endpoints, while the
agent reaches the *same* underlying functions through the MCP server
(server.py). Both are thin wrappers over the tested data layer
(analytics / funnels / scorer); nothing predictive is computed here.

Routes return the `.derived` payloads verbatim, so the API shape is exactly
what the data-layer booktests already snapshot. Errors surface as
{"error": ...} with a 500 rather than a blank panel.

  company-ai dashboard            # uvicorn on http://localhost:8770
"""

import json
import sys
import re
import traceback
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import clock
from . import catalog, deals, decisions, documents, experiments, funnels, scorer, schema, sheets, todos, turns
from . import log as logbook
from .analytics import SEGMENT_DIMENSIONS, segment_360
from .aito import AitoClient
from .config import Config
from .lookups import RETRY_AFTER, STORE_TIMEOUT, Lookups, StoreUnavailable

WEB_DIST = Path(__file__).parent / "web_dist"  # the built React app (vite build)

# selector value lists, served so the UI never hardcodes enums
SEGMENT_VALUES = {
    "segment": sorted(schema.SEGMENTS),
    "tier": sorted(schema.TIERS),
    "ai_lifecycle": ["none", "announced", "shipped", "operating"],
    "source": sorted(schema.SOURCES),
}
SCORE_OPTIONS = {
    "platform": sorted(schema.PLATFORMS),
    "tone": sorted(schema.TONES),
    "ai_made": sorted(schema.AI_MADE),
    "format": sorted(schema.POST_FORMATS),
    "link_placement": sorted(schema.LINK_PLACEMENTS),
    "lane": sorted(schema.LANES),
    "topic": sorted(schema.POST_TOPICS),
    "length_bucket": ["short", "medium", "long"],
    "weekday": list(schema.WEEKDAYS),
}


def _guarded(fn):
    """Run a data-layer call, turning any failure into a 500 {error}. The full
    traceback is printed to the server console (visible under `./do dev aito`),
    so a failure isn't only a terse {error} on the client."""
    try:
        return fn()
    except Exception as exc:  # surface the cause, never a blank panel
        print(f"[api] request failed: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        traceback.print_exc()
        return JSONResponse({"error": str(exc)}, status_code=500)


async def _write(fn):
    """`_guarded` for an `async def` route. A route has to be async to read the
    request's body, but then anything that waits would hold up every other
    request; so it runs in a thread, and writes take turns (turns.py)."""
    return await turns.write(_guarded, fn)


async def _read(fn):
    """The same for an `async def` route that writes nothing, or that asks a
    language model."""
    return await turns.read(_guarded, fn)


def request_identity(config: Config, headers, resolve) -> dict | None:
    """Who a request is (docs/27): the user mapped from the email in the ONE
    configured identity header (config.identity_header), via `resolve(email)`.
    SECURITY: an identity not in the users table is never promoted. Only a
    mapped user, or the exact configured operator email (bootstrap/recovery),
    gets a role; anything else is a guest. A request with no identity is the
    operator only with config.dev_operator AND a local Aito (local dev); it is
    never inferred from the Aito URL alone. Every other identity header is
    ignored, so a client can't pick which one the app trusts."""
    from .config import is_local_instance
    wanted = config.identity_header.lower()
    email = next((v for k, v in headers.items() if k.lower() == wanted), "") or ""
    email = email.strip().lower()
    op = (config.operator_email or "").strip().lower()
    operator = {"user_id": None, "name": op or "operator", "email": op,
                "role": "operator", "active": True}
    if email:
        try:
            user = resolve(email)
        except Exception:
            if email != op:
                raise
            user = None             # the configured operator is known without asking
        if user:
            return user
        if op and email == op:      # the configured operator, even pre-seeding
            return operator
        return None                 # authenticated but unmapped → guest
    if op and config.dev_operator and is_local_instance(config.instance_url):
        try:
            return resolve(op) or operator
        except Exception:
            return operator
    return None


def create_app(config: Config | None = None) -> FastAPI:
    config = config or Config.from_env()
    if config.public_demo:
        from .config import assert_public_demo_target
        assert_public_demo_target(config.instance_url)

    # the LLM in use per role, or why it is refused: on record at every start
    # (docs/16; Antti 23.12.2026, personal data to Azure EU only)
    from . import llm as llm_mod
    for line in llm_mod.describe(config):
        print(f"[llm] {line}", file=sys.stderr, flush=True)

    # Remote MCP (docs/26): mounted at /mcp for cloud Claude, but only when the
    # env master token is configured — otherwise it isn't mounted at all (fail
    # closed). Auth accepts that master token OR any active named token (docs/28,
    # tokens.verify). Built before the routes so it precedes the SPA catch-all,
    # and its streaming session manager is started via the app lifespan.
    # FAIL-SAFE: the /mcp mount must never take down the dashboard. Building it
    # and running its session-manager lifespan are wrapped so any error is logged
    # (to stderr → the container log) and the app still serves — /mcp just won't
    # be available. Each step logs a marker so a container that hangs/crashes on
    # startup shows exactly how far it got.
    def _log(msg: str) -> None:
        print(f"[remote-mcp] {msg}", file=sys.stderr, flush=True)

    remote_mcp = None
    lifespan = None
    if config.mcp_token:
        try:
            from . import remotemcp, tokens as tokens_mod

            def _quick() -> AitoClient:
                return AitoClient(config.instance_url, config.api_key, STORE_TIMEOUT)

            def _verify_mcp_token(presented: str) -> bool:
                return tokens_mod.verify(_quick(), presented, config.mcp_token)

            # who approves a connector, and whether they still may use it (docs/29)
            from . import changelog as changelog_mod, users as users_mod

            def _aito() -> AitoClient:
                return AitoClient(config.instance_url, config.api_key)

            def _identify(headers) -> str | None:
                who = request_identity(config, headers,
                                       lambda email: users_mod.resolve(_quick(), email, must_know=True))
                return who["email"].strip().lower() if who and who.get("email") else None

            def _is_active(email: str) -> bool:
                # the configured operator needs no user row, as everywhere else
                # (request_identity: bootstrap and recovery)
                op = (config.operator_email or "").strip().lower()
                return email == op or users_mod.find_active(_quick(), email) is not None

            def _record_approval(email: str, address: str) -> None:
                changelog_mod.record(_aito(), "connector", email, "approved",
                                     f"connector approved by {email}: {address}")

            if config.public_url:
                _log(f"building /mcp app WITH OAuth (issuer {config.public_url})…")
                remote_mcp = remotemcp.build_oauth(_verify_mcp_token, config.public_url,
                                                   state_path=config.oauth_state,
                                                   identify=_identify, is_active=_is_active,
                                                   on_approve=_record_approval,
                                                   master=config.mcp_token)
            else:
                _log("building /mcp app (bearer only; set COMPANY_AI_PUBLIC_URL for OAuth)…")
                remote_mcp = remotemcp.build(_verify_mcp_token, config.mcp_token)
            # (session_manager, app, owned_path_prefixes)
            _log("built OK; /mcp will mount")
        except Exception:
            _log("BUILD FAILED — serving the dashboard WITHOUT /mcp:")
            traceback.print_exc()
            remote_mcp = None

        if remote_mcp is not None:
            @asynccontextmanager
            async def lifespan(_app):
                try:
                    _log("starting streamable-HTTP session manager…")
                    async with remote_mcp[0].run():
                        _log("session manager RUNNING; /mcp live")
                        yield
                except Exception:
                    _log("SESSION MANAGER FAILED — dashboard stays up, /mcp unavailable:")
                    traceback.print_exc()
                    yield   # never block app startup on the MCP

    app = FastAPI(title="aito-company-ai", docs_url="/api/docs",
                  openapi_url="/api/openapi.json", lifespan=lifespan)

    def client() -> AitoClient:
        return AitoClient(config.instance_url, config.api_key)

    # the Web view's answers until the data changes (td-20261111112214567190)
    from .webanalytics import WebViewCache
    _web_cache = WebViewCache()

    # ---- Todos (the action surface): now / pipeline / calendar lenses ----
    @app.get("/api/todos")
    def todos_route(lens: str = "now", area: str = "", slip: int = 0):
        if lens == "now":
            # slip-risk is one _predict per distinct todo profile — a per-row
            # fan-out to a remote instance. Opt-in (?slip=1) while v2 lacks a
            # single-query per-row P() (docs/24); the landing view sorts by
            # urgency (due-date + priority), which needs no prediction.
            return _guarded(lambda: todos.now(client(), with_slip_risk=bool(slip)).derived)
        if lens == "pipeline":
            return _guarded(lambda: todos.pipeline(client(), area).derived)
        if lens == "calendar":
            return _guarded(lambda: todos.calendar(client(), area).derived)
        return JSONResponse({"error": f"unknown lens {lens!r}"}, status_code=400)

    # ---- Todo editing (the dashboard's one write surface: operator CRUD on
    #      its own worklist — not reasoning, so within rule 1's read-only spirit)
    @app.get("/api/todo-options")
    def todo_options():
        def go():
            c = client()
            # only the fields shown: the todos read used to carry every ticket
            # body just to list the lanes (4.6 MB per page load on internal)
            contacts = c.query({"from": "contacts", "select": ["contact_id", "name", "company"],
                                "limit": 100000})["hits"]
            dl = c.query({"from": "deals", "select": ["deal_id", "company", "stage", "won"],
                          "limit": 100000})["hits"]
            tds = c.query({"from": "todos", "select": ["role", "owner"], "limit": 100000})["hits"]
            # existing agent lanes/owners (docs/12), so the editor can suggest the
            # lanes already in use rather than making the operator recall a slug.
            return {
                "areas": sorted(schema.TODO_AREAS),
                "action_types": sorted(schema.ACTION_TYPES),
                "statuses": sorted(schema.TODO_STATUS),
                "prep_statuses": sorted(schema.PREP_STATUS),
                "calendar_areas": sorted(schema.CALENDAR_AREAS),
                "deadline_areas": sorted(schema.DEADLINE_AREAS),
                "lanes": sorted({t["role"] for t in tds if t.get("role")}),
                "owners": sorted({t["owner"] for t in tds if t.get("owner")}),
                "contacts": sorted(({"id": c["contact_id"], "name": c["name"],
                                     "company": c["company"]} for c in contacts),
                                   key=lambda x: x["name"]),
                "deals": sorted(({"id": d["deal_id"], "company": d["company"],
                                  "stage": d["stage"]} for d in dl
                                 if d.get("won") is None), key=lambda x: x["company"]),
            }
        return _guarded(go)

    @app.post("/api/todos")
    async def todos_create(request: Request):
        body = await request.json()
        return await _write(lambda: logbook.add_todo(client(), **body))

    @app.patch("/api/todos/{todo_id}")
    async def todos_update(todo_id: str, request: Request):
        changes = await request.json()
        return await _write(lambda: logbook.update_todo(client(), todo_id, changes))

    @app.post("/api/todos/{todo_id}/complete")
    async def todos_complete(todo_id: str, request: Request):
        body = await request.json() if await request.body() else {}
        return await _write(lambda: logbook.complete_todo(client(), todo_id, **body))

    @app.post("/api/todos/{todo_id}/archive")
    async def todos_archive(todo_id: str):
        return await _write(lambda: logbook.archive_todo(client(), todo_id))

    @app.post("/api/todos/reorder")
    async def todos_reorder(request: Request):
        body = await request.json()
        return await _write(lambda: {"reordered": logbook.reorder_todos(client(), body["ids"])})

    @app.post("/api/todos/classify")
    async def todos_classify(request: Request):
        from . import classify
        body = await request.json()
        return await _read(lambda: classify.classify_todo(
            client(), body.get("title", ""), body.get("given")).derived)

    # ---- Documents (the knowledge store the agent grounds on, docs/25) ----
    @app.get("/api/documents")
    def documents_list(kind: str | None = None, area: str | None = None,
                       company: str | None = None, contact: str | None = None):
        return _guarded(lambda: documents.feed(
            client(), kind=kind, area=area, company=company, contact=contact).derived)

    @app.get("/api/documents/{doc_id}")
    def documents_read(doc_id: str):
        return _guarded(lambda: documents.read(client(), doc_id))

    @app.post("/api/documents")
    async def documents_create(request: Request):
        body = await request.json()
        return await _write(lambda: logbook.add_document(client(), **body))

    @app.patch("/api/documents/{doc_id}")
    async def documents_update(doc_id: str, request: Request):
        changes = await request.json()
        return await _write(lambda: logbook.update_document(client(), doc_id, changes))

    @app.post("/api/documents/classify")
    async def documents_classify(request: Request):
        from . import classify
        body = await request.json()
        return await _read(lambda: classify.classify_document(
            client(), body.get("title", ""), body.get("given")).derived)

    @app.post("/api/documents/context")
    async def documents_context(request: Request):
        from . import classify
        body = await request.json()
        return await _read(lambda: classify.document_context(
            client(), body.get("title", ""), body.get("company")).derived)

    @app.delete("/api/documents/{doc_id}")
    async def documents_delete(doc_id: str):
        return await _write(lambda: logbook.delete_document(client(), doc_id))

    # ---- Account facts (docs/39) ----
    @app.get("/api/facts")
    def facts_list(company: str, active_only: bool = True):
        from . import facts
        return _guarded(lambda: facts.list_facts(client(), company, active_only=active_only))

    @app.get("/api/flow")
    def flow_route(area: str = "rnd"):
        """Where work waits, problems by cause, and speed (docs/46)."""
        from . import flow
        return _guarded(lambda: flow.board(client(), area).derived)

    @app.get("/api/todos/{todo_id}")
    def todo_one(todo_id: str):
        """One todo with its detail, whatever its area or status."""
        from . import todos as todos_mod
        return _guarded(lambda: todos_mod.one(client(), todo_id))

    @app.get("/api/tech-tree")
    def tech_tree_route():
        """The tech tree: every node with its prerequisites (docs/45)."""
        from . import techtree
        return _guarded(lambda: techtree.tech_tree(client()))

    @app.get("/api/facts/ledger")
    def facts_ledger(company: str = "", kind: str = "", slot: str = "", source_id: str = "",
                     status: str = ""):
        """Every fact matching the filters, with its source and status (docs/43)."""
        from . import facts
        return _guarded(lambda: facts.ledger(
            client(), company=company or None, kind=kind or None, slot=slot or None,
            source_id=source_id or None, status=status or None))

    @app.get("/api/facts/sheet")
    def facts_sheet(company: str):
        """One account's sheet: facts by slot, the streak, derived status (docs/43 §7a)."""
        from . import sheet
        return _guarded(lambda: sheet.account_sheet(client(), company))

    @app.get("/api/facts/overdue")
    def facts_overdue():
        """The commitments we owe that are past due, by the Helsinki day (docs/43 §7b)."""
        from . import sheet
        return _guarded(lambda: sheet.overdue_commitments(client()))

    @app.get("/api/facts/unanswered")
    def facts_unanswered(min_streak: int = 3):
        """The stop-chasing list: accounts with an unanswered streak (docs/43 §7b)."""
        from . import sheet
        return _guarded(lambda: sheet.unanswered_accounts(client(), min_streak=min_streak))

    @app.post("/api/facts")
    async def facts_create(request: Request):
        body = await request.json()
        return await _write(lambda: logbook.add_fact(client(), **body))

    @app.post("/api/facts/supersede")
    async def facts_supersede(request: Request):
        body = await request.json()
        return await _write(lambda: logbook.supersede_fact(client(), body["old_id"], body["new_id"]))

    # ---- Users & assignments (the small team, docs/27) ----
    def current_user(request: Request) -> dict | None:
        # the proxy in front (Easy Auth today) authenticates and passes the
        # signed-in email in config.identity_header; request_identity decides
        # (docs/27), and role_guard 403s admin/destructive actions for a guest.
        from . import users as users_mod
        c = client()
        return request_identity(config, request.headers, lambda email: users_mod.resolve(c, email))

    @app.get("/api/me")
    def me_route(request: Request):
        # `as_of` rides along with identity because the UI must SAY when this
        # instance reckons from a date other than today (clock.py); null is the
        # normal case and means the real clock. `public_demo` lets the UI say it
        # is read-only rather than offer controls that answer 403.
        def go():
            who = current_user(request) or {"role": "guest", "name": "Guest"}
            reckoning = clock.reckoning()
            return {**who, "as_of": reckoning.isoformat() if reckoning else None,
                    "public_demo": config.public_demo}
        return _guarded(go)

    # Public demo (docs/33-public-demo.md): anonymous visitors read, never write.
    # The runtime key is also the database's READ-ONLY key, so this is the
    # second of two locks; it exists to give the visitor a clear 403 instead of
    # Aito's 401 surfacing as a 500. The assistant is a POST but only reads
    # (its tools are read-only), so it is allowed through; it answers 503 with
    # a message when no model is configured (see assistant_chat).
    _PUBLIC_DEMO_READ_POSTS = {"/api/assistant/chat", "/api/pwin/batch"}

    @app.middleware("http")
    async def request_timing(request: Request, call_next):
        # one line per dashboard request: total, Aito round trips, bytes
        # (timing.py). MCP calls are timed per tool inside server.py instead,
        # because the tool runs in the MCP session's task, not this one.
        if not request.url.path.startswith("/api/"):
            return await call_next(request)
        from . import timing
        with timing.measure(f"{request.method} {request.url.path}"):
            return await call_next(request)

    @app.middleware("http")
    async def public_demo_guard(request: Request, call_next):
        if config.public_demo and request.url.path.startswith("/api/"):
            if (request.method not in ("GET", "HEAD", "OPTIONS")
                    and request.url.path not in _PUBLIC_DEMO_READ_POSTS):
                return JSONResponse(
                    {"error": "read-only public demo: changes are disabled here",
                     "public_demo": True}, status_code=403)
        return await call_next(request)


    # Role enforcement (docs/27 Phase 2): an SDR gets read + safe writes; the
    # operator-only operations are destructive (delete/remove) and admin (users,
    # routine definitions, index rebuild). One central, auditable policy — a
    # missed per-endpoint guard can't open a hole.
    _OPERATOR_ONLY = [
        ("DELETE", re.compile(r"^/api/(documents|tokens|connectors)/")),
        ("POST", re.compile(r"^/api/(users|routines|tokens)$")),
        ("PATCH", re.compile(r"^/api/(users|routines)/")),
        # listing tokens is admin; the raw Data sheets expose whole tables (incl.
        # user PII) so they're operator-only too.
        ("GET", re.compile(r"^/api/(tokens|tables?|connectors)$")),
        ("POST", re.compile(r"^/api/(search/reindex)$")),
    ]

    people = Lookups()

    def _role(request: Request) -> str | None:
        from . import users as users_mod
        quick = AitoClient(config.instance_url, config.api_key, STORE_TIMEOUT)
        who = request_identity(config, request.headers,
                               lambda email: users_mod.resolve(quick, email, must_know=True))
        return (who or {}).get("role")

    @app.middleware("http")
    async def role_guard(request: Request, call_next):
        method, path = request.method, request.url.path
        if any(m == method and rx.match(path) for m, rx in _OPERATOR_ONLY):
            try:
                role = (await people.ask(_role, request))[1]
            except StoreUnavailable:
                # the configured operator is known without asking, and must be able
                # to end connections just then
                role = (request_identity(config, request.headers, lambda email: None) or {}).get("role")
                if role != "operator":
                    return JSONResponse(
                        {"error": "can't check who you are right now, because the database "
                                  "doesn't answer. Try again in a moment."},
                        status_code=503, headers=RETRY_AFTER)
            except Exception:
                role = None
            if role != "operator":
                return JSONResponse(
                    {"error": "operator only — this action is restricted to the operator role"},
                    status_code=403)
        return await call_next(request)

    @app.get("/api/users")
    def users_route():
        from . import users as users_mod
        return _guarded(lambda: {"users": users_mod.list_users(client(), active_only=False)})

    @app.post("/api/users")
    async def users_create(request: Request):
        body = await request.json()
        return await _write(lambda: logbook.add_user(client(), **body))

    @app.patch("/api/users/{user_id}")
    async def users_update(user_id: str, request: Request):
        changes = await request.json()
        return await _write(lambda: logbook.update_user(client(), user_id, changes))

    @app.get("/api/assignments")
    def assignments_list(entity: str | None = None):
        # a flat map "entity:entity_id" -> user_id, so a list view can render the
        # owner per row without a per-row fetch.
        from . import users as users_mod
        return _guarded(lambda: {"map": {
            f"{e}:{i}": u for (e, i), u in users_mod.assignment_map(client(), entity).items()}})

    @app.post("/api/assignments")
    async def assignments_set(request: Request):
        body = await request.json()
        return await _write(lambda: logbook.set_assignment(
            client(), body["entity"], body["entity_id"], body.get("user_id")))

    @app.get("/api/my-work")
    def my_work_route(request: Request):
        from . import users as users_mod
        def go():
            user = current_user(request)
            if not user:
                return {"user_id": None, "count": 0, "contacts": [], "todos": [], "deals": []}
            return users_mod.my_work(client(), user["user_id"]).derived
        return _guarded(go)

    # ---- Connectors people approved (docs/29) — operator-only (role_guard).
    # They live in this process, so listing and disconnecting do too. `async`, so
    # they run on the event loop like the rest of the provider: it has no lock. ----
    def _connectors():
        assert remote_mcp is not None and len(remote_mcp) == 4, "the OAuth connector is not on here"
        return remote_mcp[3]

    @app.get("/api/connectors")
    async def connectors_list():
        return _guarded(lambda: {"connectors": _connectors().connections()})

    @app.delete("/api/connectors/{email}")
    async def connectors_disconnect(email: str):
        return _guarded(lambda: {"disconnected": _connectors().disconnect(email.strip().lower())})

    # ---- API tokens for the remote MCP (docs/28) — operator-only (role_guard) ----
    @app.get("/api/tokens")
    def tokens_list():
        from . import tokens as tokens_mod
        return _guarded(lambda: {"tokens": tokens_mod.list_tokens(client())})

    @app.post("/api/tokens")
    async def tokens_create(request: Request):
        body = await request.json()
        # returns the plaintext ONCE — the client must show + let the operator copy
        # it now; it is never stored and cannot be retrieved again.
        return await _write(lambda: logbook.add_token(client(), body["label"]))

    @app.delete("/api/tokens/{token_id}")
    async def tokens_revoke(token_id: str):
        return await _write(lambda: logbook.revoke_token(client(), token_id))

    # ---- Data sheets (raw rows of any table, incl. old/closed cases) ----
    @app.get("/api/tables")
    def tables_route():
        return _guarded(lambda: {"tables": sheets.list_tables(client())})

    @app.get("/api/table")
    def table_route(name: str = "deals", limit: int = sheets.SHEET_LIMIT,
                    where: str | None = None):
        scope = json.loads(where) if where else None
        return _guarded(lambda: sheets.table_sheet(client(), name, limit, scope))

    # ---- Deals (pipeline + close-likelihood) ----
    @app.get("/api/deals")
    def deals_route():
        # fast: aggregates + stalled flags, no per-deal predict. The dashboard
        # resolves each deal's close-likelihood lazily via /api/pwin.
        return _guarded(lambda: deals.pipeline(client(), predict=False).derived)

    @app.get("/api/pwin")
    def pwin_route(stage: str, blocker: str, champion_present: str, segment: str | None = None):
        # Aito's P(won) for one deal profile — cached per profile in the browser.
        return _guarded(lambda: deals.close_likelihood(
            client(), stage, blocker, champion_present, segment=segment))

    @app.post("/api/pwin/batch")
    async def pwin_batch_route(request: Request):
        # every profile a view needs in ONE request, computed serially through
        # the shared cache (deals.pwin_many), instead of one GET per profile
        body = await request.json()
        profiles = body.get("profiles") or []
        assert isinstance(profiles, list) and len(profiles) <= 500, "profiles: a list of at most 500"
        return await _read(lambda: {"results": deals.pwin_many(client(), profiles)})

    @app.get("/api/who-to-reach")
    def who_to_reach_route():
        # fast: stalled deals + their contacts, no predict — the dashboard fills
        # p_win in lazily (shared /api/pwin cache) and ranks client-side.
        return _guarded(lambda: deals.who_to_reach(client(), predict=False).derived)

    @app.get("/api/engagements")
    def engagements_route(weeks: int = 8):
        from . import engagements
        if weeks < 1:   # the caller's error, not the server's (engagements.weekly raises)
            return JSONResponse({"error": "weeks must be ≥ 1"}, status_code=400)
        return _guarded(lambda: engagements.weekly(client(), as_of=clock.today(), weeks=weeks))

    @app.get("/api/sales-trend")
    def sales_trend_route():
        from . import saleskpi
        return _guarded(lambda: saleskpi.win_trend(client()))

    @app.get("/api/graph")
    def graph_route():
        # the knowledge graph board: one Aito query per question, each returned
        # with the query that answered it (docs/31).
        from . import graph
        return _guarded(lambda: graph.board(client()))

    @app.get("/api/graph/network")
    def graph_network_route(q: str = "", kinds: str = "",
                            industry: str = "", relationship: str = "", country: str = "",
                            focus: str = ""):
        # the graph itself, nodes and links, for the explorer (docs/31); the
        # same function backs MCP graph_search
        from . import graph
        return _guarded(lambda: graph.network(
            client(), query=q or None, kinds=[k for k in kinds.split(",") if k],
            industry=industry or None, relationship=relationship or None,
            country=country or None, focus=focus or None))

    # ---- Companies (contacts rolled up by company, joined to deals) ----
    @app.get("/api/web")
    def web_route(since: str = "", until: str = "", source: str = "", campaign: str = "",
                  path: str = "", device: str = "", limit: int = 25, offset: int = 0,
                  outcome: str = "onward_click"):
        # the Web view (docs/35): one bundle per filter; the window defaults to
        # the 30 days ending today
        from datetime import date, timedelta
        from . import webanalytics
        end = until or date.today().isoformat()
        start = since or (date.fromisoformat(end) - timedelta(days=29)).isoformat()
        return _guarded(lambda: _web_cache.view(
            client(), start, end, source=source or None, campaign=campaign or None,
            path=path or None, device=device or None, limit=limit, offset=offset,
            outcome=outcome)[0])

    @app.get("/api/web/paths")
    def web_paths_route(kpi: str, since: str = "", until: str = "", platform: str = ""):
        # how visits reach one KPI, from the step graph (docs/37); aggregates
        # only, the same webanalytics.web_paths_to as MCP
        from . import webanalytics
        return _guarded(lambda: webanalytics.web_paths_to(
            client(), kpi=kpi, since=since or None, until=until or None,
            platform=platform or None))

    @app.get("/api/web/kpi")
    def web_kpi_route(kpi: str = "", event: str = "", since: str = "", until: str = "",
                      source: str = "", campaign: str = "", path: str = "", device: str = ""):
        # one KPI or event in the Web view: the same webanalytics.web_kpis as
        # MCP web_kpis. Journeys are individual browsing histories, so a
        # public demo never gets them (docs/36)
        from . import webanalytics

        def go():
            out = webanalytics.web_kpis(
                client(), kpi=kpi or None, event=event or None, since=since or None,
                until=until or None, source=source or None, campaign=campaign or None,
                path=path or None, device=device or None)
            if config.public_demo:
                out = {**out, "journeys": [], "journeys_hidden": True}
            return out
        return _guarded(go)

    @app.get("/api/companies")
    def companies_route():
        from . import companies
        return _guarded(lambda: companies.roster(client()).derived)

    @app.get("/api/companies/{company_id}")
    def company_detail_route(company_id: str):
        from . import companies
        return _guarded(lambda: companies.detail(client(), company_id).derived)

    @app.post("/api/companies")
    async def companies_create(request: Request):
        """Create a company entity (the note editor's 'new company' button).
        Idempotent on the name slug, so it doubles as ensure-exists."""
        body = await request.json()
        return await _write(lambda: logbook.add_company(client(), body["name"]))

    @app.post("/api/contacts")
    async def contacts_create(request: Request):
        """Add a person to the rolodex (the note editor's 'new person' button).
        Ensures the person's company entity exists first, so the new contact's
        company_id link never dangles."""
        body = await request.json()

        def create():
            company = body.get("company")
            if company:
                logbook.add_company(client(), company)   # ensure the link target
            row = logbook.add_contact(client(), **body)
            return {"id": row["contact_id"], "name": row["name"], "company": row["company"]}
        return await _write(create)

    # ---- Smart search (unified index over content; Aito text-match ranking,
    # learned by clicks). Serving logs impressions server-side (docs/23, A+C). ----
    @app.get("/api/search")
    def search_route(q: str, kind: str | None = None, top_n: int = 10):
        from . import search, embed
        # A public demo serves the prebuilt index and logs no impressions: a
        # read must not write, and the demo's key is read-only anyway.
        return _guarded(lambda: search.serve(
            client(), q, kind=kind, top_n=top_n, source="dashboard",
            log=not config.public_demo, embed=embed.embedder(config)))

    @app.get("/api/quickfind")
    def quickfind_route(q: str):
        from . import search
        return _guarded(lambda: search.quick_find(client(), q))

    @app.post("/api/search/click")
    async def search_click(request: Request):
        from . import search
        body = await request.json()
        return await _write(lambda: search.record_click(
            client(), body["context_id"], body["item_id"]))

    @app.post("/api/search/mark")
    async def search_mark(request: Request):
        from . import search
        body = await request.json()
        return await _write(lambda: search.mark_item(
            client(), body["context_id"], body["item_id"],
            used=body.get("used"), flagged_wrong=body.get("flagged_wrong")))

    @app.post("/api/search/reindex")
    def search_reindex():      # takes no turn: it is long, and would hold up every write
        from . import search, embed
        return _guarded(lambda: search.build_index(client(), embed=embed.embedder(config)))

    # ---- Decisions (the dogfood scorecard) ----
    @app.get("/api/decisions")
    def decisions_route():
        return _guarded(lambda: decisions.scorecard(client()).derived)

    # ---- Experiments (the Build-Measure-Learn board) ----
    @app.get("/api/experiments")
    def experiments_route():
        return _guarded(lambda: experiments.board(client()).derived)

    # ---- Assistant conversations (stored in Aito; durable across devices) ----
    @app.get("/api/chats")
    def chats_list():
        from . import chats
        if config.public_demo:
            # chats are global (not per-user) and listing them creates the
            # table; a public visitor must see neither other visitors' threads
            # nor a write
            return {"conversations": []}
        return _guarded(lambda: {"conversations": chats.list_chats(client())})

    @app.put("/api/chats/{cid}")
    async def chats_save(cid: str, request: Request):
        body = await request.json()
        from . import chats
        return await _write(lambda: chats.save_chat(client(), cid, body.get("title"),
                                                  body.get("msgs"), body.get("updated")))

    @app.delete("/api/chats/{cid}")
    async def chats_delete(cid: str):
        from . import chats
        return await _write(lambda: chats.remove_chat(client(), cid))

    # ---- Change log (audit of what was created / updated / done / won / lost) ----
    @app.get("/api/changelog")
    def changelog_route(limit: int = 100, entity: str = ""):
        from . import changelog
        return _guarded(lambda: changelog.recent(client(), limit=limit, entity=entity or None))

    # ---- Assistant (the right-side chat; bounded Aito-backed tool loop) ----
    @app.post("/api/assistant/chat")
    async def assistant_chat(request: Request):
        from . import assistant
        body = await request.json()
        history = body.get("messages", [])

        import requests
        from .llm import LLMError

        def go():
            try:
                turn = assistant.run_turn(history, client=client())
            except (LLMError, requests.RequestException) as exc:
                # No model, or the provider is down (Azure OpenAI had a regional
                # outage on 2026-09-29): a message the UI can render, not a 500.
                # The predictions elsewhere never depend on the model.
                message = ("The assistant is off in this public demo. Every number on the "
                           "other views comes from Aito, not a language model."
                           if config.public_demo else
                           f"The assistant is unavailable right now ({exc}). Aito's "
                           "predictions on the other views are unaffected.")
                return JSONResponse({"error": message, "llm_unavailable": True}, status_code=503)
            return {"reply": turn.reply, "trace": turn.trace, "rounds": turn.rounds}
        return await _read(go)

    # ---- Segment 360 ----
    @app.get("/api/dimensions")
    def dimensions():
        return {"dimensions": SEGMENT_DIMENSIONS, "values": SEGMENT_VALUES}

    @app.get("/api/360")
    def segment_360_route(segment: str = "", tier: str = "",
                          ai_lifecycle: str = "", source: str = ""):
        slice_ = {k: v for k, v in {
            "segment": segment, "tier": tier,
            "ai_lifecycle": ai_lifecycle, "source": source}.items() if v}
        return _guarded(lambda: segment_360(client(), slice_).derived)

    # ---- Funnels (slice dimensions vary per funnel, so read raw query) ----
    @app.get("/api/funnels")
    def funnel_catalog():
        return _guarded(lambda: {"funnels": [
            {"key": k, "label": f.label, "dimensions": f.dimensions,
             "values": funnels.dimension_values(client(), k)}
            for k, f in funnels.FUNNELS.items()
        ]})

    @app.get("/api/funnel")
    def funnel_route(request: Request, name: str = "website"):
        spec = funnels.FUNNELS.get(name)
        if spec is None:
            return JSONResponse({"error": f"unknown funnel {name!r}"}, status_code=404)
        q = request.query_params
        slice_ = {d: q[d] for d in spec.dimensions if q.get(d)}
        return _guarded(lambda: funnels.funnel(client(), name, slice_).derived)

    # ---- Post scorer ----
    @app.get("/api/score-options")
    def score_options():
        return {"options": SCORE_OPTIONS, "features": scorer.FEATURES}

    @app.get("/api/score")
    def score_route(request: Request, platform: str = ""):
        platform = platform or schema.default_platform()
        q = request.query_params
        feats = {f: q[f] for f in scorer.FEATURES if q.get(f)}
        return _guarded(lambda: scorer.score(client(), platform, feats).derived)

    # ---- Events to attend (the go/no-go board) ----
    @app.get("/api/events")
    def events_list():
        def go():
            rows = client().query({"from": "events", "limit": 100000})["hits"]
            rows.sort(key=lambda e: (e.get("starts", ""), e.get("event_id", "")))
            return {"events": rows}
        return _guarded(go)

    @app.post("/api/events")
    async def events_create(request: Request):
        body = await request.json()
        return await _write(lambda: logbook.add_event(client(), **body))

    @app.post("/api/events/{event_id}/decide")
    async def events_decide(event_id: str, request: Request):
        body = await request.json()
        return await _write(lambda: logbook.decide_event(client(), event_id, **body))

    # ---- Routines (recurring agentic tasks) ----
    @app.get("/api/routines")
    def routines_board():
        from . import routines
        return _guarded(lambda: routines.board(client()).derived)

    @app.post("/api/routines")
    async def routines_create(request: Request):
        body = await request.json()
        return await _write(lambda: logbook.add_routine(client(), **body))

    @app.patch("/api/routines/{routine_id}")
    async def routines_update(routine_id: str, request: Request):
        changes = await request.json()
        return await _write(lambda: logbook.update_routine(client(), routine_id, changes))

    @app.post("/api/routines/{routine_id}/tick")
    async def routines_tick(routine_id: str):
        return await _write(lambda: logbook.tick_routine(client(), routine_id))

    @app.post("/api/routines/{routine_id}/prepare")
    async def routines_prepare(routine_id: str, request: Request):
        from . import routines
        body = await request.json() if await request.body() else {}
        def go():
            c = client()
            match = [r for r in c.query({"from": "routines", "limit": 10000})["hits"]
                     if r["routine_id"] == routine_id]
            assert match, f"unknown routine_id {routine_id!r}"
            return routines.prepare(c, match[0]).derived
        return await _read(go)

    @app.post("/api/routines/{routine_id}/run")
    def routines_run(routine_id: str):
        # Execute the routine now through the assistant loop (rule-1 fence):
        # narrate to a dated document + tick. force=True — an explicit click means run
        # it even if it isn't due. Uses the LLM, so it can take a few seconds.
        from . import routines
        return _guarded(lambda: routines.run_routine(client(), routine_id))

    # ---- Marketing catalog: materials, channels, posts (go/no-go) ----
    def _catalog_read(fn):
        try:
            return fn()
        except catalog.UnknownFilter as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

    @app.get("/api/materials")
    def materials_list(title: str | None = None, type: str | None = None,
                       topic: str | None = None, lane: str | None = None):
        return _guarded(lambda: _catalog_read(lambda: {"materials": catalog.list_materials(
            client(), title=title, type=type, topic=topic, lane=lane)}))

    @app.get("/api/channels")
    def channels_list(platform: str | None = None, name: str | None = None):
        return _guarded(lambda: _catalog_read(lambda: {"channels": catalog.list_channels(
            client(), platform=platform, name=name)}))

    @app.get("/api/posts")
    def posts_list(material_id: str | None = None, channel_id: str | None = None,
                   status: str | None = None, platform: str | None = None):
        return _guarded(lambda: _catalog_read(lambda: {"posts": catalog.list_posts(
            client(), material_id=material_id, channel_id=channel_id,
            status=status, platform=platform)}))

    @app.post("/api/materials")
    async def materials_create(request: Request):
        body = await request.json()
        return await _write(lambda: logbook.add_material(client(), **body))

    @app.post("/api/channels")
    async def channels_create(request: Request):
        body = await request.json()
        return await _write(lambda: logbook.add_channel(client(), **body))

    @app.post("/api/posts")
    async def posts_create(request: Request):
        body = await request.json()
        return await _write(lambda: logbook.add_post(client(), **body))

    @app.post("/api/posts/{post_id}/result")
    async def posts_result(post_id: str, request: Request):
        body = await request.json()
        return await _write(lambda: logbook.log_post_result(client(), post_id, **body))

    # ---- liveness (container / load-balancer health probe). Deliberately does
    # NOT touch Aito: it answers whether the web process is up, not whether the
    # data layer is reachable (that's what `doctor` is for). ----
    @app.get("/api/health")
    async def health():      # on the event loop: it needs no free thread
        return {"status": "ok"}

    # ---- the React app (vite build → web_dist). SPA: unknown non-/api paths
    # fall back to index.html so client-side routing works. ----
    # index.html must never be cached — it names the content-hashed JS/CSS, so a
    # stale cached index keeps a phone on an old bundle after a deploy. The
    # hashed assets under /assets are safe to cache forever (the hash changes
    # when they do).
    def _index() -> FileResponse:
        return FileResponse(WEB_DIST / "index.html", headers={"Cache-Control": "no-cache"})

    if WEB_DIST.exists():
        app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

        @app.get("/")
        def spa_root():
            return _index()

        @app.get("/{path:path}")
        def spa_fallback(path: str):
            if path.startswith("api/"):
                return JSONResponse({"error": "not found"}, 404)
            # SECURITY: `path` is the client's, already percent-decoded: it can
            # hold "..", start with "/" (which replaces WEB_DIST in the join) or
            # name a link. Resolve first, then require it inside the build.
            if "\0" in path:
                return JSONResponse({"error": "not found"}, 404)
            asset = (WEB_DIST / path).resolve()
            if not asset.is_relative_to(WEB_DIST.resolve()):
                return JSONResponse({"error": "not found"}, 404)
            return FileResponse(asset) if asset.is_file() else _index()
    else:
        @app.get("/")
        def needs_build():
            return JSONResponse(
                {"error": "React app not built. Run: cd frontend && npm run build"}, 503)

    if remote_mcp is None:
        return app

    # Route the MCP-owned paths to the MCP handler ABOVE FastAPI's router — a
    # Mount would lose bare "/mcp" to the SPA catch-all (a POST there 405s before
    # the trailing-slash redirect), and the OAuth endpoints (/authorize, /token,
    # /register, /revoke, /.well-known/oauth-*) would likewise be swallowed by the
    # SPA. The dispatcher keeps FastAPI's lifespan (it runs the session manager)
    # by delegating every other scope, including lifespan, straight to the app.
    guarded, owned = remote_mcp[1], remote_mcp[2]

    def _is_mcp(path: str) -> bool:
        return any(path == p or path.startswith(p + "/") for p in owned)

    async def dispatch(scope, receive, send):
        if scope["type"] == "http" and _is_mcp(scope["path"]):
            return await guarded(scope, receive, send)
        return await app(scope, receive, send)

    return dispatch


def serve(config: Config, host: str = "127.0.0.1", port: int = 8770) -> None:
    import uvicorn
    print(f"aito-company-ai dashboard on http://{host}:{port}  (Ctrl-C to stop)")
    print(f"  Aito: {config.instance_url}  ·  API docs: http://{host}:{port}/api/docs")
    uvicorn.run(create_app(config), host=host, port=port, log_level="warning")
