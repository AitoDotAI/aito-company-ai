"""The remote-MCP sign-in sends its code only to known addresses (docs/29).

Registration is open by design (claude.ai registers itself), so the return
address is what decides who receives a code. Only Claude's own callbacks and a
loopback address on the user's own computer are accepted: when registering, and
again for every client already in the state file.

Offline: protocol only, no Aito.
"""

import dataclasses
import json
import os
import tempfile

import booktest as bt
from fastapi.testclient import TestClient
from mcp.shared.auth import OAuthClientInformationFull

from book.test_remote_mcp_oauth import REDIRECT, _cfg, _connect, _mcp_status, _pkce
from company_ai.api import create_app
from company_ai.mcpoauth import OAuthProvider

ADDRESSES = [
    ("claude.ai", [REDIRECT], True),
    ("claude.com (not documented)", ["https://claude.com/api/mcp/auth_callback"], False),
    ("Claude Code, loopback", ["http://localhost:54321/callback"], True),
    ("loopback by number", ["http://127.0.0.1:54321/callback"], True),
    ("loopback, another path", ["http://localhost:54321/other"], False),
    ("another site", ["https://other.example/callback"], False),
    ("known and unknown together", [REDIRECT, "https://other.example/callback"], False),
    ("claude.ai, another path", ["https://claude.ai/other"], False),
    ("claude.ai with a query", [REDIRECT + "?next=x"], False),
    ("claude.ai over http", ["http://claude.ai/api/mcp/auth_callback"], False),
    ("claude.ai as a subdomain", ["https://claude.ai.other.example/api/mcp/auth_callback"], False),
    ("claude.ai as a user name", ["https://claude.ai@other.example/api/mcp/auth_callback"], False),
    ("localhost as a user name", ["http://localhost:1@other.example/callback"], False),
    ("localhost as a subdomain", ["http://localhost.other.example/callback"], False),
    ("an app link", ["myapp://callback"], False),
]


def _register(c: TestClient, addresses: list[str]):
    return c.post("/register", json={
        "client_name": "connector", "redirect_uris": addresses,
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"], "token_endpoint_auth_method": "none"})


def _authorize(c: TestClient, client_id: str, address: str):
    return c.get("/authorize", params={
        "response_type": "code", "client_id": client_id, "redirect_uri": address,
        "code_challenge": _pkce()[1], "code_challenge_method": "S256"}, follow_redirects=False)


def test_registration_takes_known_addresses_only(t: bt.TestCaseRun) -> None:
    t.h1("registering with an address")
    wrong = []
    with TestClient(create_app(_cfg())) as c:
        for label, addresses, accepted in ADDRESSES:
            r = _register(c, addresses)
            t.tln(f"  {label:28} -> {r.status_code} {r.json().get('error', '')}")
            if (r.status_code == 201) != accepted:
                wrong.append(label)
    assert not wrong, f"wrong answer for: {wrong}"


async def test_an_old_registration_with_an_unknown_address_is_refused(t: bt.TestCaseRun) -> None:
    path = os.path.join(tempfile.mkdtemp(prefix="oauth-state-"), "oauth-state.json")
    elsewhere = "https://other.example/callback"
    # what an earlier version would have left in the file: the client and its tokens
    old = OAuthProvider(lambda tok: False, state_path=path)
    old._clients["old"] = OAuthClientInformationFull(
        client_id="old", redirect_uris=[elsewhere], token_endpoint_auth_method="none")
    issued = old._issue("old", [])
    cfg = dataclasses.replace(_cfg(), oauth_state=path)
    t.h1("a client registered by an earlier version, with an address not on the list")
    with TestClient(create_app(cfg)) as c:
        authz = _authorize(c, "old", elsewhere)
        refresh = c.post("/token", data={"grant_type": "refresh_token", "client_id": "old",
                                         "refresh_token": issued.refresh_token})
        access = _mcp_status(c, issued.access_token)
        t.tln(f"authorize                 -> {authz.status_code}, "
              f"redirected: {'location' in authz.headers}")
        t.tln(f"refresh its token         -> {refresh.status_code}")
        t.tln(f"/mcp with its token       -> {access}")
        _, good, _ = _connect(c)
        ok = _mcp_status(c, good)
        t.tln(f"claude.ai, same process   -> {ok}")
    with open(path, encoding="utf-8") as f:
        kept = "old" in [x["client_id"] for x in json.load(f)["clients"]]
    t.tln(f"its record is kept in the file, to look into: {kept}")
    assert authz.status_code == 400 and "location" not in authz.headers
    assert refresh.status_code in (400, 401) and access == 401 and ok == 200 and kept
