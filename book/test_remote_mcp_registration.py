"""Registration is open, because claude.ai and Claude Code register themselves
(docs/29). So it is limited in size, and no number of registrations may touch a
connection somebody has. A slow answer about one person must not stop the server
for everybody else either. Offline.
"""

import asyncio
import contextlib
import dataclasses
import io
import json
import os
import re
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

import booktest as bt
import requests
from fastapi.testclient import TestClient
from mcp.shared.auth import OAuthClientInformationFull
from starlette.concurrency import run_in_threadpool

from book.test_remote_mcp_confirm import _code, _start
from book.test_remote_mcp_oauth import (
    _ACC, _INIT, MASTER, PERSON, PUBLIC, REDIRECT, _cfg, _connect, _mcp_status, _pkce, answer_page,
    nobody)
from company_ai import aito, api, changelog, lookups, tokens, users
from company_ai.aito import AitoClient
from company_ai.api import create_app
from company_ai.mcpoauth import OAuthProvider

SLOW = 0.3     # seconds one lookup takes in these tests


def _registration(**more) -> dict:
    return {"client_name": "Claude", "redirect_uris": [REDIRECT],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"], "token_endpoint_auth_method": "none", **more}


def test_a_registration_has_a_size_limit(t: bt.TestCaseRun) -> None:
    loopbacks = [f"http://localhost:{5000 + i}/callback" for i in range(11)]
    path = os.path.join(tempfile.mkdtemp(prefix="oauth-reg-"), "state.json")
    got = {}
    with TestClient(create_app(dataclasses.replace(_cfg(), oauth_state=path))) as c:
        def post(label, body, headers=None):
            before = os.stat(path).st_mtime_ns if os.path.exists(path) else 0
            r = c.post("/register", content=body, headers={"Content-Type": "application/json", **(headers or {})})
            wrote = (os.stat(path).st_mtime_ns if os.path.exists(path) else 0) != before
            got[label] = r.status_code
            t.tln(f"  {label:44} -> {r.status_code}, state file written: {wrote}")
            if r.status_code != 201:
                t.tln(f"      {json.dumps(r.json())}")
                if r.status_code == 413:
                    # as the SDK's own answers here, so a web page may read it
                    assert r.headers.get("access-control-allow-origin") == "*"
            assert wrote == (r.status_code == 201), label

        def chunks(body):       # no Content-Length: the size shows only on reading
            for i in range(0, len(body), 1000):
                yield body[i:i + 1000]

        big = json.dumps(_registration(jwks={"keys": ["x" * 9000]})).encode()
        t.h1("registering")
        t.tln(f"  (an ordinary one is {len(json.dumps(_registration()))} bytes)")
        post("an ordinary one", json.dumps(_registration()))
        post("a name of 200 characters", json.dumps(_registration(client_name="n" * 200)))
        post("a name of 201 characters", json.dumps(_registration(client_name="n" * 201)))
        post("10 addresses", json.dumps(_registration(redirect_uris=loopbacks[:10])))
        post("11 addresses", json.dumps(_registration(redirect_uris=loopbacks)))
        post("over 8 KB", big)
        post("over 8 KB, its length not announced", chunks(big))
        post("over 8 KB, with a false length", big, {"Content-Length": "100"})
    assert list(got.values()) == [201, 201, 400, 201, 400, 413, 413, 413], got


def test_a_flood_of_registrations_leaves_connections_alone(t: bt.TestCaseRun) -> None:
    cfg = dataclasses.replace(_cfg(), oauth_state=os.path.join(tempfile.mkdtemp(prefix="oauth-flood-"), "s.json"))
    out = []

    def check(label, c, client_id, access, refresh):
        mcp = _mcp_status(c, access)       # before the refresh: that replaces both tokens
        r = c.post("/token", data={"grant_type": "refresh_token", "refresh_token": refresh, "client_id": client_id})
        out.append((mcp, r.status_code))
        t.tln(f"  {label:32} /mcp {out[-1][0]}, refresh {out[-1][1]}")
        return r.json()["access_token"], r.json()["refresh_token"]

    t.h1("one person is connected, then 300 clients register and never connect")
    with TestClient(create_app(cfg)) as c:
        client_id, access, refresh = _connect(c)
        for i in range(300):
            c.post("/register", json=_registration(client_name=f"n{i}"))
        access, refresh = check("after the flood", c, client_id, access, refresh)
    with TestClient(create_app(cfg)) as c:
        check("after a restart as well", c, client_id, access, refresh)
    assert out == [(200, 200)] * 2


async def _others_meanwhile(work) -> bool:
    """Does the event loop serve others while `work` waits for a slow lookup?"""
    ticks = 0

    async def ticker():
        nonlocal ticks
        while True:
            await asyncio.sleep(0.01)
            ticks += 1
    other = asyncio.create_task(ticker())
    await asyncio.sleep(0)
    await work
    other.cancel()
    return ticks >= 5


async def test_a_slow_lookup_does_not_stop_the_others(t: bt.TestCaseRun) -> None:
    """Whether a person is still active is asked from Aito, over the network."""
    def slow(answer):
        def ask(*_):
            time.sleep(SLOW)
            return answer
        return ask

    out = {}
    client = OAuthClientInformationFull(client_id="c1", redirect_uris=[REDIRECT])

    def provider():
        p = OAuthProvider(slow(False), slow(True))
        p._clients["c1"] = client
        return p, p._issue("c1", [], PERSON)

    p, pair = provider()
    out["/mcp with a connector's token"] = await _others_meanwhile(p.load_access_token(pair.access_token))
    p, pair = provider()
    out["a refresh"] = await _others_meanwhile(p.load_refresh_token(client, pair.refresh_token))
    out["/mcp with a named token"] = await _others_meanwhile(p.load_access_token("unknown"))
    code = await _approved(p, client)
    used = await asyncio.gather(*[_exchange(p, client, code) for _ in range(2)])
    t.h1("the server answers others while one lookup is slow")
    for k, v in out.items():
        t.tln(f"  {k:32} {v}")

    t.h1("while the lookup runs, something else ends the token")
    p, pair = provider()
    both = await asyncio.gather(*[_refresh(p, client, pair.refresh_token) for _ in range(2)])
    t.tln(f"  the same refresh token used twice at once: {sorted(both)}")
    t.tln(f"  the same code used twice at once: {sorted(used)}")
    p, pair = provider()
    asking = asyncio.create_task(p.load_access_token(pair.access_token))
    await asyncio.sleep(SLOW / 3)
    p.disconnect(PERSON)
    ended = await asking
    t.tln(f"  the operator ends the connection: {'works' if ended else 'refused'}")
    asking = asyncio.create_task(p._may_use("late@example.com"))
    await asyncio.sleep(SLOW / 3)
    p.disconnect("late@example.com")
    await asking
    late = "late@example.com" in p._active
    t.tln(f"  an answer from before that is remembered: {late}")
    with mock.patch.object(p, "_now", lambda: time.time() + 100):
        p._active["late@example.com"] = (p._now() + 1, False)
        await p._may_use("late@example.com")
        kept = p._active["late@example.com"][1] is False
    t.tln(f"  an older answer replaces a newer one: {not kept}")
    assert all(out.values()) and ended is None and not late and kept
    assert sorted(both) == sorted(used) == ["new tokens", "refused"]


async def _approved(p, client) -> str:
    from mcp.server.auth.provider import AuthorizationParams
    page = await p.authorize(client, AuthorizationParams(
        state=None, scopes=[], code_challenge="c", redirect_uri=REDIRECT,
        redirect_uri_provided_explicitly=True))
    return p.approve(page.split("request=")[1], PERSON).split("code=")[1]


async def _exchange(p, client, code) -> str:
    loaded = await p.load_authorization_code(client, code)
    if loaded is None:
        return "refused"
    await p.exchange_authorization_code(client, loaded)
    return "new tokens"


async def _refresh(p, client, token) -> str:
    """As the SDK's /token handler does it: load, then exchange."""
    loaded = await p.load_refresh_token(client, token)
    if loaded is None:
        return "refused"
    await p.exchange_refresh_token(client, loaded, [])
    return "new tokens"


def _where() -> str:
    try:
        asyncio.get_running_loop()
        return "the server's own thread"
    except RuntimeError:
        return "a worker thread"


def test_the_dashboard_asks_who_is_operator_in_a_worker_thread(t: bt.TestCaseRun) -> None:
    asked, real = [], api.request_identity

    def identity(*args):
        asked.append(_where())
        return real(*args)

    with mock.patch.object(api, "request_identity", identity), TestClient(create_app(_cfg())) as c:
        status = c.get("/api/connectors").status_code
    t.tln(f"a guest asks for an operator's page: {status}; looked up in {asked}")
    assert status == 403 and asked == ["a worker thread"]


def test_pressing_connect_twice_at_once_connects_once(t: bt.TestCaseRun) -> None:
    recorded, loops = [], []

    def record(*a, **k):
        loops.append(_where())
        time.sleep(SLOW)
        recorded.append(1)

    with mock.patch.object(changelog, "record", record), TestClient(create_app(_cfg())) as c:
        _, authz = _start(c)
        page = c.get(authz.headers["location"], headers={"X-Auth-Request-Email": PERSON})
        form = _form(page)
        press = lambda _: c.post("/authorize/confirm", data=form, follow_redirects=False, headers={
            "X-Auth-Request-Email": PERSON, "Origin": "http://localhost:8770"})
        with ThreadPoolExecutor(2) as pool:
            answers = sorted(r.status_code for r in pool.map(press, range(2)))
    t.tln(f"answers: {answers}; approvals recorded: {len(recorded)}; recorded in {sorted(set(loops))}")
    assert answers == [303, 400] and len(recorded) == 1 and set(loops) == {"a worker thread"}


def _form(page) -> dict:
    return dict(re.findall(r'name=(request|form_token) value="([^"]+)"', page.text), answer="connect")


def test_only_the_fields_we_use_are_kept(t: bt.TestCaseRun) -> None:
    path = os.path.join(tempfile.mkdtemp(prefix="oauth-fields-"), "s.json")
    with TestClient(create_app(dataclasses.replace(_cfg(), oauth_state=path))) as c:
        r = c.post("/register", json=_registration(
            logo_uri="https://example.com/x.png", software_id="s", contacts=["a"], jwks={"keys": []}))
        stored = {k for k, v in json.load(open(path))["clients"][0].items() if v is not None}
        answered = {k for k, v in r.json().items() if v is not None}
    t.tln(f"-> {r.status_code}")
    t.tln(f"kept:     {sorted(stored)}")
    t.tln(f"answered: {'the same' if answered == stored else sorted(answered)}")
    assert r.status_code == 201 and answered == stored
    assert not stored & {"logo_uri", "software_id", "contacts", "jwks"}


@mock.patch("company_ai.aito.AitoClient.query", nobody)
def test_a_failed_save_changes_nothing(t: bt.TestCaseRun) -> None:
    """The disk is full for a moment. A client keeps what it had and can try again;
    only an ending counts at once, saved or not."""
    path = os.path.join(tempfile.mkdtemp(prefix="oauth-full-"), "s.json")
    full = lambda: mock.patch("company_ai.mcpoauth.os.replace", side_effect=OSError("disk full"))
    out = {}
    with TestClient(create_app(dataclasses.replace(_cfg(), oauth_state=path)), raise_server_exceptions=False) as c:
        def note(label, failed, then):
            out[label] = (failed, then)
            t.tln(f"  {label:16} -> {failed}; tried again: {then}")

        with full():
            failed = c.post("/register", json=_registration(client_name="lost")).status_code
        again = c.post("/register", json=_registration(client_name="kept")).status_code
        note("registering", failed, again)
        names = [x["client_name"] for x in json.load(open(path))["clients"]]

        verifier, challenge = _pkce()
        client_id, authz = _start(c, challenge=challenge)
        code = _code(answer_page(c, authz)[1])
        exchange = lambda: c.post("/token", data={
            "grant_type": "authorization_code", "code": code, "redirect_uri": REDIRECT,
            "client_id": client_id, "code_verifier": verifier})
        with full():
            failed = exchange().status_code
        got = exchange()
        note("using the code", failed, got.status_code)

        access, refresh = got.json()["access_token"], got.json()["refresh_token"]
        renew = lambda: c.post("/token", data={
            "grant_type": "refresh_token", "refresh_token": refresh, "client_id": client_id})
        with full():
            failed, still = renew().status_code, _mcp_status(c, access)
        got = renew()
        note("a refresh", failed, got.status_code)
        t.tln(f"      the token it had, in between: /mcp {still}")

        end = lambda: c.delete(f"/api/connectors/{PERSON}", headers={"X-Auth-Request-Email": PERSON})
        with full():
            r = end()
            ended = _mcp_status(c, got.json()["access_token"])
        note("ending", r.status_code, end().status_code)
        t.tln(f"      {r.json()['error']}")
        t.tln(f"      its token at once: /mcp {ended}")
        on_disk = len(json.load(open(path))["refresh"])
        t.tln(f"stored: {names}; refresh tokens in the file at the end: {on_disk}")
    assert out == {"registering": (500, 201), "using the code": (500, 200),
                   "a refresh": (500, 200), "ending": (500, 200)}, out
    assert names == ["kept"] and still == 200 and ended == 401 and on_disk == 0


@mock.patch("company_ai.aito.AitoClient.query", nobody)
def test_ending_connections_while_something_is_under_way(t: bt.TestCaseRun) -> None:
    """The operator ends a person's connections during a refresh's save, and while
    an approval is being recorded."""
    me = {"X-Auth-Request-Email": PERSON}
    path = os.path.join(tempfile.mkdtemp(prefix="oauth-end-"), "s.json")
    with TestClient(create_app(dataclasses.replace(_cfg(), oauth_state=path))) as c, ThreadPoolExecutor(2) as pool:
        client_id, _, refresh = _connect(c)
        real, saves = os.replace, []

        def slowly(*a):             # only the first save: an older file must not win
            saves.append(1)
            if len(saves) == 1:
                time.sleep(SLOW)
            real(*a)
        with mock.patch("company_ai.mcpoauth.os.replace", slowly):
            refreshing = pool.submit(c.post, "/token", data={
                "grant_type": "refresh_token", "refresh_token": refresh, "client_id": client_id})
            time.sleep(SLOW / 3)
            ended = c.delete(f"/api/connectors/{PERSON}", headers=me).json()
            new = refreshing.result().json()["access_token"]
        after = _mcp_status(c, new)
        on_disk = len(json.load(open(path))["access"])
        t.tln(f"during a refresh's save: {ended}; the new token: /mcp {after}; tokens in the file: {on_disk}")

        _connect(c)
        saves.clear()
        with mock.patch("company_ai.mcpoauth.os.replace", slowly):
            ending = pool.submit(c.delete, f"/api/connectors/{PERSON}", headers=me)
            time.sleep(SLOW / 3)
            c.post("/register", json=_registration(client_name="somebody new"))
            ending.result()
        names = [x["client_name"] for x in json.load(open(path))["clients"]]
        t.tln(f"somebody registers while that is saved: in the file {'somebody new' in names}")

        def press(during):
            _, authz = _start(c)
            page = c.get(authz.headers["location"], headers=me)
            with mock.patch.object(changelog, "record", lambda *a, **k: time.sleep(SLOW)):
                answer = pool.submit(c.post, "/authorize/confirm", data=_form(page), follow_redirects=False,
                                     headers={**me, "Origin": "http://localhost:8770"})
                time.sleep(SLOW / 3)
                during()
                return answer.result()
        stopped = press(lambda: c.delete(f"/api/connectors/{PERSON}", headers=me))
        t.tln(f"while an approval is recorded -> {stopped.status_code}, code: {bool(_code(stopped))}")
        slow = press(lambda: _start(c))
        t.tln(f"another sign-in starts meanwhile -> {slow.status_code}, code: {bool(_code(slow))}")
    assert after == 401 and on_disk == 0 and "somebody new" in names and stopped.status_code == 400 and slow.status_code == 303


async def test_an_approval_pressed_in_time_does_not_run_out(t: bt.TestCaseRun) -> None:
    from mcp.server.auth.provider import AuthorizationParams
    clock = {"now": 1_000_000.0}
    p = OAuthProvider(lambda tok: False, lambda e: True, now=lambda: clock["now"])
    client = OAuthClientInformationFull(client_id="c1", redirect_uris=[REDIRECT])
    params = AuthorizationParams(state=None, scopes=[], code_challenge="c", redirect_uri=REDIRECT,
                                 redirect_uri_provided_explicitly=True)
    async def ask():
        return (await p.authorize(client, params)).split("request=")[1]
    pressed, waiting = await ask(), await ask()
    p.answering(pressed, PERSON)
    clock["now"] += 1000                 # recording takes long, and another request comes in
    await ask()
    out = [p.pending(r) is not None for r in (pressed, waiting)]
    t.tln(f"1000 s later: pressed in time is still there {out[0]}, never answered {out[1]}")
    assert out == [True, False]


async def test_slow_lookups_have_their_own_limit(t: bt.TestCaseRun) -> None:
    calls, running, most = [], [], []

    def slow(x):
        calls.append(x)
        running.append(x)
        most.append(len(running))
        time.sleep(SLOW)
        running.remove(x)
        return x

    def broken(x):
        calls.append(x)
        raise OSError("no answer")

    look = lookups.Lookups(limit=2, timeout=SLOW * 1.5)
    await asyncio.gather(*[look.ask(slow, "same", key="same") for _ in range(5)])
    t.tln(f"five ask the same at once: asked {len(calls)} time")
    one = len(calls)

    got = await asyncio.gather(*[look.ask(slow, i) for i in range(6)], return_exceptions=True)
    late = sum(isinstance(g, lookups.StoreUnavailable) for g in got)
    t.tln(f"six different, two at a time, no time for more: answered {6 - late}, too late {late}")

    # questions that hang: each caller gives up, and the threads run on
    await asyncio.sleep(SLOW)
    most.clear()
    look = lookups.Lookups(limit=2, timeout=SLOW / 10)
    for i in range(5):
        gave_up = await asyncio.gather(look.ask(slow, f"hung {i}"), return_exceptions=True)
        assert isinstance(gave_up[0], lookups.StoreUnavailable)
    t.tln(f"five that hang, one after another: at most {(hung := max(most))} threads at a time")

    # everything else shares the default pool
    look = lookups.Lookups(limit=2, timeout=SLOW * 2)
    waiting = [asyncio.create_task(look.ask(slow, f"w{i}")) for i in range(60)]
    await asyncio.sleep(SLOW / 5)
    started = time.perf_counter()
    await run_in_threadpool(lambda: None)
    free = time.perf_counter() - started < SLOW / 3
    t.tln(f"60 lookups are waiting; a page gets a thread at once: {free}")
    await asyncio.gather(*waiting, return_exceptions=True)

    calls.clear()
    errors = []
    for _ in range(3):
        try:
            await look.ask(broken, "x", key="x")
        except lookups.StoreUnavailable as e:
            errors.append(str(e))
    t.tln(f"three in a row about something that fails: asked {len(calls)} time; {errors}")
    assert one == 1 and late == 4 and hung == 2 and free and len(calls) == 1 and len(errors) == 3


def test_the_master_token_works_when_every_lookup_is_taken(t: bt.TestCaseRun) -> None:
    def slow(client, presented, master=None):
        time.sleep(SLOW * 3)
        return False

    with mock.patch.object(tokens, "verify", slow), TestClient(create_app(_cfg())) as c, \
            ThreadPoolExecutor(20) as pool:
        unknown = [pool.submit(_mcp_status, c, f"unknown-{i}") for i in range(12)]
        time.sleep(SLOW)
        started = time.perf_counter()
        status = _mcp_status(c, MASTER)
        quick = time.perf_counter() - started < SLOW
        others = sorted({u.result() for u in unknown})
    t.tln(f"12 unknown tokens are being checked -> {others}")
    t.tln(f"the master token -> {status}, at once: {quick}")
    assert (status, quick, others) == (200, True, [401])


def test_health_answers_when_every_page_is_slow(t: bt.TestCaseRun) -> None:
    def slow(*a, **k):
        time.sleep(SLOW * 3)
        return []

    with mock.patch.object(users, "list_users", slow), TestClient(create_app(_cfg())) as c, \
            ThreadPoolExecutor(60) as pool:
        pages = [pool.submit(c.get, "/api/users") for _ in range(50)]     # the pool has 40
        time.sleep(SLOW)
        started = time.perf_counter()
        status = c.get("/api/health").status_code
        quick = time.perf_counter() - started < SLOW
        done = {p.result().status_code for p in pages}
    t.tln(f"50 slow pages -> {sorted(done)}; /api/health meanwhile -> {status}, at once: {quick}")
    assert status == 200 and quick and done == {200}


def test_a_database_that_cannot_be_asked_is_not_a_refusal(t: bt.TestCaseRun) -> None:
    """It is slow, down, or broken. Nobody is told that they aren't allowed, since a
    connector that is refused can drop its sign-in; they are told to try again. The
    configured operator can still end connections."""
    someone = {"X-Auth-Request-Email": "someone@example.com"}
    me = {"X-Auth-Request-Email": PERSON}

    def answers(status, text):
        r = requests.Response()
        r.status_code, r._content = status, text.encode()
        return r
    troubles = {
        "too slow": requests.ReadTimeout("read timed out"),
        "unreachable": requests.ConnectionError("connection refused"),
        "a gateway's 502": answers(502, "Bad Gateway"),
        "a broken database": answers(500, "internal error"),
        "our key is refused": answers(401, "no"),
        "nothing at the address": answers(404, "<html>Not Found</html>"),
    }
    for name, trouble in troubles.items():
        with TestClient(create_app(_cfg()), raise_server_exceptions=False) as c, \
                mock.patch("company_ai.mcpoauth._ACTIVE_TTL", 0):
            _, access, refresh = _connect(c)
            _, authz = _start(c)
            _, mine = _start(c)

            def trouble_now(*a, **k):
                if isinstance(trouble, Exception):
                    raise trouble
                return trouble
            with mock.patch.object(aito._SESSION, "request", trouble_now):
                page = c.get(authz.headers["location"], headers=someone)
                listing = c.get("/api/connectors", headers=someone)
                named = c.post("/mcp", json=_INIT, headers={"Authorization": "Bearer a-named-token", "Accept": _ACC})
                again = c.post("/mcp", json=_INIT, headers={"Authorization": "Bearer a-named-token", "Accept": _ACC})
                approved = _code(answer_page(c, mine)[1])
                ended = c.delete(f"/api/connectors/{PERSON}", headers=me)
            answers_ = [page, listing, named, again]
            t.h1(name)
            t.tln(f"the confirmation page  -> {page.status_code} {re.sub('<[^>]+>', ' ', page.text.split('</h1>')[-1]).strip()[:150]}")
            t.tln(f"an operator's page     -> {listing.status_code} {listing.text[:130]}")
            t.tln(f"/mcp, a named token    -> {named.status_code} {named.text[:130]}")
            t.tln(f"/mcp, once more        -> {again.status_code}")
            t.tln(f"Retry-After            -> {[r.headers.get('retry-after') for r in answers_]}; "
                  f"asked to sign in: {any('www-authenticate' in r.headers for r in answers_)}")
            t.tln(f"the operator approves one: {bool(approved)}, and ends them -> {ended.status_code}")
            assert [r.status_code for r in answers_] == [503] * 4 and approved and ended.status_code == 200, name
            assert all(r.headers.get("retry-after") for r in answers_)
            assert not any("www-authenticate" in r.headers for r in answers_)


def test_a_connector_keeps_its_sign_in_through_an_outage(t: bt.TestCaseRun) -> None:
    """The tokens of a person who isn't the configured operator: Aito is asked
    whether they are a user. After the outage both tokens still work."""
    who = "colleague@example.com"
    up = {"now": True}

    def find(client, email):
        if not up["now"]:
            raise requests.ConnectionError("connection refused")
        return {"email": email, "active": True, "role": "sdr"}
    with mock.patch.object(users, "find_active", find), mock.patch("company_ai.mcpoauth._ACTIVE_TTL", 0), \
            mock.patch("company_ai.lookups.KEEP_FAILURE", 0), \
            TestClient(create_app(_cfg()), raise_server_exceptions=False) as c:
        cid, access, refresh = _connect(c, who)
        up["now"] = False
        mcp = c.post("/mcp", json=_INIT, headers={"Authorization": f"Bearer {access}", "Accept": _ACC})
        token = c.post("/token", data={"grant_type": "refresh_token", "refresh_token": refresh, "client_id": cid})
        t.tln(f"during: /mcp   -> {mcp.status_code} {mcp.text}")
        t.tln(f"during: /token -> {token.status_code} {token.text}; a web page may read it: {token.headers.get('access-control-allow-origin')}")
        up["now"] = True
        after = [_mcp_status(c, access), c.post("/token", data={
            "grant_type": "refresh_token", "refresh_token": refresh, "client_id": cid}).status_code]
        t.tln(f"after:  /mcp, /token -> {after}")
    assert [mcp.status_code, token.status_code] == [503, 503] and after == [200, 200]
    assert mcp.headers["retry-after"] and token.headers["retry-after"]


def test_a_missing_table_is_an_answer(t: bt.TestCaseRun) -> None:
    """An instance without the tables has no users and no named tokens. Aito says
    so in words (v2.14.3), and that is a plain no."""
    def missing(method, url, json=None, **k):
        r = requests.Response()
        r.status_code = 404
        r._content = f'{{"kind": "error", "data": {{"code": "not_found", "message": "{json["from"]} not found"}}}}'.encode()
        return r
    someone = {"X-Auth-Request-Email": "someone@example.com"}
    with TestClient(create_app(_cfg()), raise_server_exceptions=False) as c, \
            mock.patch.object(aito._SESSION, "request", missing):
        out = [c.get("/api/connectors", headers=someone).status_code, _mcp_status(c, "a-named-token")]
    t.tln(f"an operator's page, /mcp with an unknown token -> {out}")
    assert out == [403, 401]


def test_an_approval_that_cannot_be_saved(t: bt.TestCaseRun) -> None:
    """The approval is recorded first. If that fails, nothing is connected, and the
    same page works when the database is back."""
    down = {"now": True}

    def record(*a, **k):
        if down["now"]:
            raise requests.ConnectionError("connection refused")
    with TestClient(create_app(_cfg()), raise_server_exceptions=False) as c:
        _, authz = _start(c)
        me = {"X-Auth-Request-Email": PERSON}
        page = c.get(authz.headers["location"], headers=me)
        fields = dict(re.findall(r'type=hidden name=(\w+) value="([^"]*)"', page.text))

        def press():
            return c.post("/authorize/confirm", data={**fields, "answer": "connect"},
                          headers={**me, "Origin": PUBLIC}, follow_redirects=False)
        with mock.patch.object(changelog, "record", record):
            first = press()
            down["now"] = False
            second = press()
    t.tln(f"while it is down -> {first.status_code} {re.sub('<[^>]+>', ' ', first.text.split('</h1>')[-1]).strip()}")
    again = first.headers.get("set-cookie", "")
    same = again.split(";")[0] == authz.headers["set-cookie"].split(";")[0]
    t.tln(f"the cookie is given again: {same}, {'; '.join(again.split('; ')[1:])}")
    assert again == authz.headers["set-cookie"]
    t.tln(f"pressed again    -> {second.status_code}, code: {bool(_code(second))}")
    assert (first.status_code, _code(first), second.status_code) == (503, None, 303) and _code(second)


async def test_the_log_says_why(t: bt.TestCaseRun) -> None:
    """One line for each question that got no answer: what was asked and the kind of
    trouble. Nothing from the caller or the database is in it."""
    def _is_user(email):
        raise aito.AitoError(f"POST /x -> 401: key refused for {email}", 401)
    look, err = lookups.Lookups(), io.StringIO()
    with contextlib.redirect_stderr(err):
        for _ in range(3):
            try:
                await look.ask(_is_user, "a@example.com\n[fake] line", key="a")
            except lookups.StoreUnavailable:
                pass
    t.tln(f"asked three times in a row: {err.getvalue().splitlines()}")
    assert len(err.getvalue().splitlines()) == 1 and "401" in err.getvalue() and "example" not in err.getvalue()


@mock.patch("company_ai.aito.AitoClient.query", nobody)
def test_a_token_in_other_letters_is_only_wrong(t: bt.TestCaseRun) -> None:
    for name, cfg in (("with sign-in", _cfg()), ("tokens only", dataclasses.replace(_cfg(), public_url=""))):
        with TestClient(create_app(cfg), raise_server_exceptions=False) as c:
            out = [c.post("/mcp", json=_INIT, headers={
                b"Authorization": b"Bearer " + token, b"Accept": _ACC.encode()}).status_code
                for token in ("väärä".encode(), "väärä".encode("latin-1"))]
        t.tln(f"{name:14} -> {out}")
        assert out == [401, 401], name


async def test_remembered_failures_are_few(t: bt.TestCaseRun) -> None:
    def broken():
        raise OSError("no answer")
    look = lookups.Lookups()
    for i in range(lookups.MAX_FAILURES + 50):
        try:
            await look.ask(broken, key=i)
        except lookups.StoreUnavailable:
            pass
    t.tln(f"{lookups.MAX_FAILURES + 50} different ones failed: {len(look._failed)} are remembered")
    assert len(look._failed) == lookups.MAX_FAILURES
