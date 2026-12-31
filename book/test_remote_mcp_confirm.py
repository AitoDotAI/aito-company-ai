"""Connecting a Claude account takes the signed-in person's own yes (docs/29).

/authorize grants nothing: it parks the request and shows a page. A code exists
only after that person presses Connect, in the browser that started it, once.
The tokens carry who approved them and stop working when that person is no longer
an active user. Offline: the change log is a stub.
"""

import base64
import hashlib
import html
import re
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

import booktest as bt
from fastapi.testclient import TestClient
from mcp.shared.auth import OAuthClientInformationFull

from book.test_remote_mcp_oauth import (
    MASTER, PERSON, PUBLIC, REDIRECT, _ACC, _INIT, _cfg, _connect, _mcp_status, _pkce, answer_page, nobody)
from company_ai import api, confirm, remotemcp
from company_ai.api import create_app
from company_ai.lookups import KEEP_FAILURE, StoreUnavailable
from company_ai.mcpoauth import _ACTIVE_TTL, OAuthProvider, _hash

LOOPBACK = "http://localhost:54321/callback"


def _start(c: TestClient, address: str = REDIRECT, name: str = "Claude", challenge: str | None = None):
    client_id = c.post("/register", json={
        "client_name": name, "redirect_uris": [address],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"], "token_endpoint_auth_method": "none"}).json()["client_id"]
    return client_id, c.get("/authorize", params={
        "response_type": "code", "client_id": client_id, "redirect_uri": address,
        "code_challenge": challenge or _pkce()[1], "code_challenge_method": "S256",
        "state": "their-state"}, follow_redirects=False)


def _text(page) -> str:
    body = re.sub(r"<style>.*?</style>", "", page.text)
    return html.unescape(re.sub(r"\n\s*\n+", "\n", re.sub(r"<[^>]+>", "", body.replace("<br>", "\n")))).strip()


def _code(r) -> str | None:
    return parse_qs(urlparse(r.headers.get("location", "")).query).get("code", [None])[0]


def test_the_page_says_what_is_being_connected(t: bt.TestCaseRun) -> None:
    with TestClient(create_app(_cfg())) as c:
        for title, address, name in [
                ("a Claude account", REDIRECT, "Claude"),
                ("Claude Code", LOOPBACK, "Claude Code"),
                ("a name with markup in it", REDIRECT, "<b>Approved</b><script>x()</script>")]:
            _, authz = _start(c, address, name)
            page = c.get(authz.headers["location"], headers={"X-Auth-Request-Email": PERSON})
            t.h1(title)
            t.tln(_text(page))
            assert page.status_code == 200 and "<script" not in page.text and "<b>Approved" not in page.text
        t.h1("headers")
        for h in ("content-security-policy", "x-frame-options", "cache-control", "referrer-policy"):
            t.tln(f"{h}: {page.headers[h]}")
        cookie = re.sub(r"connect_\w+=[^;]+", "connect_<id>=<secret>", authz.headers["set-cookie"])
        t.tln(f"set-cookie from /authorize: {cookie}")
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]


@mock.patch("company_ai.aito.AitoClient.query", nobody)
def test_only_the_persons_own_yes_grants_a_code(t: bt.TestCaseRun) -> None:
    app = create_app(_cfg())
    wrong = []

    def check(label, r, status, code=False):
        ok = r.status_code == status and bool(_code(r)) == code
        t.tln(f"  {label:46} -> {r.status_code}, code: {bool(_code(r))}")
        if not ok:
            wrong.append(label)

    with TestClient(app) as c:
        me = {"X-Auth-Request-Email": PERSON}
        t.h1("no code without the button")
        _, authz = _start(c)
        check("/authorize itself", authz, 302)
        check("opening the page", c.get(authz.headers["location"], headers=me), 200)
        check("opening it again", c.get(authz.headers["location"], headers=me), 200)
        check("not signed in", c.get(authz.headers["location"]), 403)
        check("signed in, not a user of the app",
              c.get(authz.headers["location"], headers={"X-Auth-Request-Email": "guest@example.com"}), 403)
        page = c.get(authz.headers["location"], headers=me)
        fields = dict(re.findall(r'type=hidden name=(\w+) value="([^"]*)"', page.text))

        def press(client=c, headers=None, **change):
            with mock.patch("company_ai.changelog.record"):
                return client.post("/authorize/confirm", data={**fields, "answer": "connect", **change},
                                   headers={**me, "Origin": PUBLIC, **(headers or {})},
                                   follow_redirects=False)

        t.h1("the button, pressed wrongly")
        check("without the form token", press(form_token=""), 403)
        check("from another site", press(headers={"Origin": "https://other.example"}), 403)
        check("an unknown answer", press(answer="maybe"), 400)
        with mock.patch("company_ai.users.resolve", return_value={"email": "other@example.com"}):
            check("with another person's form",
                  press(headers={"X-Auth-Request-Email": "other@example.com"}), 403)
        other_browser = TestClient(app)
        check("same person, another browser", press(client=other_browser), 400)
        check("the page in another browser",
              other_browser.get(authz.headers["location"], headers=me), 400)

        with mock.patch("company_ai.changelog.record") as record:
            r = c.post("/authorize/confirm", data={**fields, "answer": "connect"},
                       headers={"X-Auth-Request-Email": "guest@example.com", "Origin": PUBLIC},
                       follow_redirects=False)
        check("signed in, not a user of the app", r, 403)
        t.tln(f"  that attempt was recorded as an approval: {record.called}")
        assert not record.called

        t.h1("the button, pressed by the person")
        with mock.patch("company_ai.changelog.record", side_effect=RuntimeError("no change log")):
            try:
                c.post("/authorize/confirm", data={**fields, "answer": "connect"},
                       headers={**me, "Origin": PUBLIC}, follow_redirects=False)
                raise AssertionError("granted without a record")
            except RuntimeError as e:
                t.tln(f"  approval can't be recorded                     -> error ({e}), nothing granted")
        r = press(redirect_uri="https://other.example/x", state="changed")
        check("connect", r, 303, code=True)
        q = parse_qs(urlparse(r.headers["location"]).query)
        t.tln(f"  sent to {r.headers['location'].split('?')[0]}, state {q['state']}")
        assert r.headers["location"].startswith(REDIRECT + "?") and q["state"] == ["their-state"]
        check("pressed a second time", press(), 400)

        t.h1("cancel")
        _, authz = _start(c)
        _, r, record = answer_page(c, authz, "cancel")
        check("cancel", r, 303)
        t.tln(f"  told the client: {parse_qs(urlparse(r.headers['location']).query)}; "
              f"recorded as approved: {record.called}")
        check("the page after cancel", c.get(authz.headers["location"], headers=me), 400)
        assert not record.called
    assert not wrong, f"wrong answer for: {wrong}"


@mock.patch("company_ai.aito.AitoClient.query", nobody)
def test_the_approval_is_recorded_and_can_be_ended(t: bt.TestCaseRun) -> None:
    with TestClient(create_app(_cfg())) as c:
        me = {"X-Auth-Request-Email": PERSON}
        _, authz = _start(c)
        _, _, record = answer_page(c, authz)
        t.h1("the change log line")
        t.tln(f"{record.call_args.args[1:]}")
        _, access, refresh = _connect(c)
        t.h1("the operator lists and ends connections")
        t.tln(f"connected: {c.get('/api/connectors', headers=me).json()}")
        t.tln(f"/mcp                -> {_mcp_status(c, access)}")
        guest = [c.get("/api/connectors").status_code, c.delete(f"/api/connectors/{PERSON}").status_code]
        t.tln(f"list, end, by a guest -> {guest}")
        ended = c.delete(f"/api/connectors/{PERSON}", headers=me)
        after = _mcp_status(c, access)
        t.tln(f"end                 -> {ended.status_code} {ended.json()}")
        t.tln(f"/mcp afterwards     -> {after}")
        t.tln(f"connected: {c.get('/api/connectors', headers=me).json()}")
    assert guest == [403, 403] and ended.status_code == 200 and after == 401


@mock.patch("company_ai.aito.AitoClient.query", nobody)
async def test_a_token_works_only_while_its_person_is_a_user(t: bt.TestCaseRun) -> None:
    clock, active = {"now": 1_000_000.0}, {"answer": True}

    def is_active(email):
        if active["answer"] is None:
            raise ConnectionError("Aito can't be asked")
        return active["answer"]

    p = OAuthProvider(lambda tok: False, is_active, now=lambda: clock["now"])
    client = OAuthClientInformationFull(
        client_id="c1", redirect_uris=[REDIRECT], token_endpoint_auth_method="none")
    await p.register_client(client)
    pair, nobody = p._issue("c1", [], PERSON), p._issue("c1", [], None)

    async def state():
        out = []
        for load in (lambda: p.load_access_token(pair.access_token),
                     lambda: p.load_refresh_token(client, pair.refresh_token)):
            try:
                out.append("works" if await load() else "refused")
            except StoreUnavailable:
                out.append("error, not a refusal")
        return out

    t.h1("access token, refresh token")
    t.tln(f"active user                       {await state()}")
    active["answer"] = None
    clock["now"] += _ACTIVE_TTL
    unknown = await state()
    t.tln(f"Aito can't be asked               {unknown}")
    active["answer"] = False
    clock["now"] += KEEP_FAILURE         # a failure is remembered that long
    removed = await state()
    t.tln(f"no longer an active user          {removed}")
    p.disconnect("somebody.else@example.com")
    assert PERSON in p._active
    active["answer"] = True
    clock["now"] += _ACTIVE_TTL
    back = await state()
    t.tln(f"active again, a minute later      {back}")
    asked = p._active[PERSON]
    other = p._issue("c1", [], "leaver@example.com")
    await p.load_access_token(other.access_token)
    p.disconnect("leaver@example.com")
    t.tln(f"disconnected: the remembered answer is dropped {'leaver@example.com' not in p._active}, "
          f"others keep theirs {p._active[PERSON] == asked}")
    old = [await p.load_access_token(nobody.access_token),
           await p.load_refresh_token(client, nobody.refresh_token)]
    t.tln(f"issued before approvals existed   {['works' if x else 'refused' for x in old]}")
    p._refresh[_hash(pair.refresh_token)].expires_at = None
    t.h1("a stored token without an expiry does not stop the start-up list")
    t.tln(re.sub(r"last token [\d-]+", "last token <date>", p.describe_clients()[0]))
    assert removed == ["refused"] * 2 and back == ["works"] * 2 and old == [None, None]
    assert unknown == ["error, not a refusal"] * 2


def test_the_challenge_is_the_one_from_the_first_request(t: bt.TestCaseRun) -> None:
    verifier = "v" * 60
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    t.h1("exchanging the code")
    out = []
    with TestClient(create_app(_cfg())) as c:
        for label, v in (("another verifier", "w" * 60), ("the original verifier", verifier)):
            client_id, authz = _start(c, challenge=challenge)
            code = _code(answer_page(c, authz)[1])
            r = c.post("/token", data={"grant_type": "authorization_code", "code": code,
                                       "redirect_uri": REDIRECT, "client_id": client_id, "code_verifier": v})
            out.append(r.status_code)
            t.tln(f"  {label:24} -> {r.status_code}")
    assert out == [400, 200]


def test_no_path_without_a_login_reads_the_identity_header(t: bt.TestCaseRun) -> None:
    """docs/29: some paths are excluded from the login, so a caller can send any
    identity header there. Each handler the MCP app has under them, and an address
    below it, gets a request with the operator's name in that header."""
    built, asked = [], []
    real_wrap, real_identity = confirm.remember_browser, api.request_identity

    def wrap(app, *args):
        built.append(app)
        return real_wrap(app, *args)

    def identity(config, headers, resolve):
        asked.append(1)
        return real_identity(config, headers, resolve)

    forged = {"X-Auth-Request-Email": PERSON}
    token = {"Authorization": f"Bearer {MASTER}", "Accept": _ACC}
    behind_login = lambda path: path == "/authorize" or path.startswith("/authorize/")
    read = {}
    with mock.patch.object(confirm, "remember_browser", wrap), \
            mock.patch.object(api, "request_identity", identity):
        with TestClient(create_app(_cfg())) as c:
            for path in sorted({r.path for r in built[0].routes} | set(remotemcp.OAUTH_PATHS)):
                address = re.sub(r"{[^}]*}", "x", path)
                asked.clear()
                for a in (address, address + "/", address + "/below"):
                    c.get(a, headers=forged, follow_redirects=False)
                    c.post(a, json=_INIT, headers={**forged, **token}, follow_redirects=False)
                read[path] = bool(asked)
    t.h1("a request that names the operator in the identity header")
    for path, was in read.items():
        t.tln(f"  {path:42} {'behind the login' if behind_login(path) else 'no login':17} "
              f"header {'read' if was else 'not read'}")
    # the check above sees only request_identity, so nothing else may take the name
    source = Path(api.__file__).parent
    others = sorted(f.name for f in source.glob("*.py")
                    if re.search(r"\bidentity_header\b|client-principal|IDENTITY_HEADER", f.read_text(), re.I)
                    and f.name not in ("api.py", "config.py"))
    in_code = [l.strip() for l in (source / "api.py").read_text().splitlines()
               if re.search(r"config\.identity_header\.", l)]
    t.h1("where the code takes the header's name from the settings")
    t.tln(f"  api.py: {in_code}")
    t.tln(f"  other files: {others}")
    assert read["/authorize/confirm"], "the check itself must see a handler that reads the header"
    assert [p for p, was in read.items() if was and not behind_login(p)] == []
    assert len(in_code) == 1 and others == []
