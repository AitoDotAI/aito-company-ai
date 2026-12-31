"""OAuth 2.1 authorization server for the remote MCP (docs/26, docs/29).

claude.ai's "Add custom connector" dialog speaks OAuth, not a bearer field: it
discovers the endpoints, registers itself (dynamic client registration), sends
the operator through an authorization redirect, and exchanges the returned code
for a token it then presents to `/mcp`. This module implements the small OAuth
*provider* the MCP SDK needs to serve that flow — the SDK owns the HTTP handlers
(`/authorize`, `/token`, `/register`, `/revoke`, the `.well-known` metadata),
PKCE verification, and the redirect_uri check; we own only storage and the
minting of codes and tokens.

The security boundary is Microsoft, not this code. `/authorize` runs *behind*
Azure Entra Easy Auth, so only someone who can sign into the tenant ever reaches
`authorize()`. That says who they are, not that they meant to connect anything,
so `authorize()` only parks the request and sends the browser to a confirmation
page (`confirm.py`, also behind the login). A code is minted when that person
presses Connect, and the tokens carry their email: they work only while that
person is an active user. The return address is checked against a fixed list
(`_known_address`). The other
endpoints are server-to-server (Easy-Auth-excluded) and are protected by the
OAuth machinery itself: the one-time code, PKCE, and the bearer token. The
remote surface is the same read+safe-write set for any operator the tenant
trusts — the same rationale as the named bearer tokens (docs/28), which keep
working through the same `/mcp` gate because `load_access_token` also accepts
them.

Storage: clients, codes and tokens carry no business data, so they never touch
Aito. By default they live in memory, and a process restart drops every issued
token. That turned out to cost more than "one click": the connector does not say
it was logged out, it just stops working (the 2026-10-09/10 restarts on Azure).
So with a `state_path` (COMPANY_AI_OAUTH_STATE, docs/29) the registered clients
and the access/refresh tokens are kept in a JSON file, written atomically with
mode 0600 on every change. Tokens are stored as SHA-256 hashes, never as the
secret itself (the same rule as named tokens, docs/28): a leaked file cannot be
replayed against /mcp. Authorization codes stay in memory; they live minutes.
Rule 1/2 are untouched: this is transport auth, not reasoning; no prediction, no
number lives here.
"""

import contextlib
import hashlib
import json
import logging
import os
import secrets
import tempfile
import time

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    RefreshToken,
    RegistrationError,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

from .lookups import Lookups, is_master

_CODE_TTL = 300              # an authorization code is valid for 5 min (RFC: short)
_TOKEN_TTL = 3600           # access-token lifetime; the refresh token renews it
_REFRESH_TTL = 30 * 24 * 3600   # refresh token lifetime (30 days)
_PENDING_TTL = 300          # how long a confirmation page stays valid
_ACTIVE_TTL = 60            # how long "is still an active user" is remembered
# What we keep of a registration: the fields this server uses. The others are
# dropped, so nothing we don't know the shape of gets into the state file.
_CLIENT_FIELDS = {"client_id", "client_id_issued_at", "client_secret", "client_secret_expires_at",
                  "redirect_uris", "token_endpoint_auth_method", "grant_types",
                  "response_types", "client_name", "scope"}
_MAX_NAME = 200             # characters in the name a client gives itself
_MAX_ADDRESSES = 10         # return addresses one client may register

# Where a code may be sent. Registration is open (claude.ai registers itself), so
# this list decides who can receive one. Claude's hosted apps share one callback;
# Claude Code listens on the user's own machine, on any port. Both as documented
# at claude.com/docs/connectors/building/authentication ("Callback URLs").
_CALLBACKS = {"https://claude.ai/api/mcp/auth_callback"}
_LOOPBACK_HOSTS = {"localhost", "127.0.0.1"}


def _known_address(uri) -> bool:
    if str(uri) in _CALLBACKS:
        return True
    return (uri.scheme == "http" and uri.host in _LOOPBACK_HOSTS and uri.path == "/callback"
            and not (uri.username or uri.password or uri.query or uri.fragment))


def _known_client(client) -> bool:
    """Every address the client registered is on the list, not just the one in use."""
    return bool(client.redirect_uris) and all(map(_known_address, client.redirect_uris))


def _new_token() -> str:
    """A 256-bit URL-safe secret — well above the RFC 6749 §10.10 minimum."""
    return secrets.token_urlsafe(32)


def _hash(token: str) -> str:
    """How a token is keyed, in memory and on disk: never the secret itself."""
    return hashlib.sha256(token.encode()).hexdigest()


_STATE_VERSION = 1
log = logging.getLogger(__name__)


class OAuthProvider:
    """An ``OAuthAuthorizationServerProvider`` (the MCP SDK's Protocol).

    ``verify(token) -> bool`` recognises the env-master / named bearer tokens
    (docs/28); ``load_access_token`` consults it so Claude Code's existing tokens
    reach the same ``/mcp`` surface as OAuth-issued ones. ``now`` is injectable so
    booktests can exercise expiry deterministically. ``state_path`` keeps clients
    and hashed tokens in a file across restarts; None keeps them in memory.

    The token stores are keyed by ``_hash(token)`` and hold the token object with
    its ``token`` field set to that hash; a lookup hands back a copy carrying the
    token the caller presented. So nothing held in memory or on disk is a usable
    secret once the response that issued it has been sent.

    ``is_active(email) -> bool`` says whether the person who approved a connector
    may still use it; it raises when it can't tell.
    """

    PENDING_TTL = _PENDING_TTL

    def __init__(self, verify, is_active, now=time.time, state_path=None, master=""):
        self._master = master
        self._verify = verify
        self._is_active = is_active
        self._active: dict = {}    # email -> (asked at, answer)
        self._ended = 0            # how often somebody's connections were ended
        # two sets: anyone can send an unknown token, and that must not use up the
        # threads the approved connectors need
        self._people = Lookups(now=now)
        self._named = Lookups(now=now)
        self._pending: dict = {}   # request id -> the parked /authorize request
        self._now = now
        self._path = state_path
        self._clients: dict = {}
        self._codes: dict = {}
        self._access: dict = {}    # hash -> AccessToken(token=hash)
        self._refresh: dict = {}   # hash -> RefreshToken(token=hash)
        self._pair: dict = {}      # hash -> its sibling's hash (access<->refresh), for revoke
        if self._path:
            self._load()

    # ---- dynamic client registration -------------------------------------
    async def get_client(self, client_id):
        # checked here too, not only at registration: the state file can hold
        # clients from before the list. /authorize and /token both start here.
        client = self._clients.get(client_id)
        return client if client is not None and _known_client(client) else None

    async def register_client(self, client_info):
        if not _known_client(client_info):
            raise RegistrationError(
                "invalid_redirect_uri",
                "only Claude's callback address or a loopback /callback is accepted")
        if len(client_info.redirect_uris) > _MAX_ADDRESSES:
            raise RegistrationError(
                "invalid_client_metadata", f"at most {_MAX_ADDRESSES} redirect_uris are accepted")
        if len(client_info.client_name or "") > _MAX_NAME:
            raise RegistrationError(
                "invalid_client_metadata", f"client_name is longer than {_MAX_NAME} characters")
        for field in OAuthClientInformationFull.model_fields:
            if field not in _CLIENT_FIELDS:
                setattr(client_info, field, None)     # the answer says what is kept
        with self._all_or_nothing():
            self._clients[client_info.client_id] = client_info
            self._save()

    # ---- authorization endpoint ------------------------------------------
    async def authorize(self, client, params):
        # Nothing is granted yet: park the request and ask the person.
        now = self._now()
        self._pending = {k: p for k, p in self._pending.items() if p["expires_at"] >= now}
        request_id = _new_token()
        self._pending[request_id] = {
            "client": client, "params": params, "expires_at": now + _PENDING_TTL,
            "browser": _new_token(), "form_key": _new_token()}
        return f"/authorize/confirm?request={request_id}"

    def pending(self, request_id):
        """The parked request, or None if unknown, answered or expired. Reading it
        changes nothing."""
        p = self._pending.get(request_id)
        return p if p is not None and p["expires_at"] >= self._now() else None

    def answering(self, request_id, email):
        """The person pressed Connect in time: a second press is refused, and the
        request stays while the approval is recorded, however long that takes."""
        p = self._pending[request_id]
        p.update(answering=email, expires_at=float("inf"))
        return p

    def answer_failed(self, p):
        """It wasn't recorded: they can press again."""
        p.update(answering=None, expires_at=self._now() + _PENDING_TTL)

    def cancel(self, request_id):
        """Drop a parked request; the address that tells the client so."""
        params = self._pending.pop(request_id)["params"]
        return construct_redirect_uri(
            str(params.redirect_uri), error="access_denied", state=params.state)

    def approve(self, request_id, email):
        """The person pressed Connect, and it is recorded: mint a one-time code bound to them, the PKCE
        challenge and the redirect_uri. The SDK verifies the PKCE verifier and the
        redirect_uri again at /token."""
        p = self._pending.pop(request_id)
        client, params = p["client"], p["params"]
        code = _new_token()
        self._codes[code] = AuthorizationCode(
            code=code,
            scopes=params.scopes or [],
            expires_at=self._now() + _CODE_TTL,
            client_id=client.client_id,
            code_challenge=params.code_challenge,
            redirect_uri=params.redirect_uri,
            redirect_uri_provided_explicitly=params.redirect_uri_provided_explicitly,
            resource=params.resource,
            subject=email,
        )
        return construct_redirect_uri(
            str(params.redirect_uri), code=code, state=params.state)

    async def load_authorization_code(self, client, authorization_code):
        code = self._codes.get(authorization_code)
        if code is None or code.client_id != client.client_id:
            return None
        if code.expires_at < self._now():
            self._codes.pop(authorization_code, None)
            return None
        return code

    async def exchange_authorization_code(self, client, authorization_code):
        # one-time use: burn the code before issuing the token pair
        with self._all_or_nothing():
            self._codes.pop(authorization_code.code, None)
            return self._issue(client.client_id, authorization_code.scopes, authorization_code.subject)

    # ---- refresh ----------------------------------------------------------
    async def load_refresh_token(self, client, refresh_token):
        rt = self._refresh.get(_hash(refresh_token))
        if rt is None or rt.client_id != client.client_id:
            return None
        if rt.expires_at is not None and rt.expires_at < self._now():
            self._save()           # prunes the expired entries
            return None
        if not await self._may_use(rt.subject):
            return None
        if self._refresh.get(rt.token) is not rt:
            return None        # used or ended while we asked: a token works once
        return rt.model_copy(update={"token": refresh_token})

    async def exchange_refresh_token(self, client, refresh_token, scopes):
        # rotate both tokens (SDK guidance); requested scopes may only narrow —
        # they were already validated against the grant by the SDK handler.
        # one change, one save: the old pair goes and the new one comes
        with self._all_or_nothing():
            self._drop(refresh_token.token)
            return self._issue(client.client_id, scopes or refresh_token.scopes, refresh_token.subject)

    # ---- resource-server verification (/mcp) -----------------------------
    async def load_access_token(self, token):
        at = self._access.get(_hash(token))
        if at is not None:
            if at.expires_at is not None and at.expires_at < self._now():
                # drop THIS token only. Forgetting its pair here (as revoke
                # does) deleted the still-valid refresh token, so a connector
                # presenting an expired access token could no longer refresh
                # and had to sign in again.
                self._save()       # prunes the expired entries
                return None
            if await self.get_client(at.client_id) is None:
                return None        # its client is not (or no longer) accepted
            if not await self._may_use(at.subject):
                return None
            if self._access.get(at.token) is not at:
                return None        # ended while we asked
            return at.model_copy(update={"token": token})
        # Not an OAuth token: accept the env-master / named bearer tokens so
        # Claude Code (docs/28) reaches the same surface through this one gate.
        if (is_master(token, self._master)
                or (await self._named.ask(self._verify, token, key=_hash(token)))[1]):
            return AccessToken(
                token=token, client_id="bearer", scopes=[], expires_at=None)
        return None

    async def revoke_token(self, token):
        # revoke the presented token and its sibling (SDK: revoke both halves)
        self._forget(token.token)

    # ---- helpers ----------------------------------------------------------
    async def _may_use(self, email):
        """Is the person who approved this still an active user? A token from
        before approvals were recorded names nobody and is refused. Others are
        served while Aito is asked, so the caller must check afterwards that its
        token is still there."""
        if not email:
            return False
        checked, answer = self._active.get(email, (None, False))
        if checked is None or not 0 <= self._now() - checked < _ACTIVE_TTL:
            ended = self._ended
            # raises when Aito can't be asked, or not in time
            asked, answer = await self._people.ask(self._is_active, email, key=email)
            # an answer from before a newer one, or from before the operator ended
            # this person's connections, is not remembered
            if ended == self._ended and self._active.get(email, (asked,))[0] <= asked:
                self._active[email] = (asked, answer)
        return answer

    @contextlib.contextmanager
    def _all_or_nothing(self):
        """If the change can't be saved, the old state is back and the client can
        try again with what it has. Nothing may be awaited inside."""
        stores = ("_clients", "_codes", "_access", "_refresh", "_pair")
        before = {name: dict(getattr(self, name)) for name in stores}
        try:
            yield
        except BaseException:
            for name, store in before.items():
                setattr(self, name, store)
            raise

    def _issue(self, client_id, scopes, subject):
        access, refresh = _new_token(), _new_token()
        ha, hr = _hash(access), _hash(refresh)
        now = int(self._now())
        self._access[ha] = AccessToken(
            token=ha, client_id=client_id, scopes=scopes, subject=subject,
            expires_at=now + _TOKEN_TTL)
        self._refresh[hr] = RefreshToken(
            token=hr, client_id=client_id, scopes=scopes, subject=subject,
            expires_at=now + _REFRESH_TTL)
        self._pair[ha] = hr
        self._pair[hr] = ha
        self._save()
        return OAuthToken(
            access_token=access, token_type="Bearer",
            expires_in=_TOKEN_TTL, refresh_token=refresh,
            scope=" ".join(scopes) if scopes else None)

    def _forget(self, token):
        self._drop(token)
        self._save()

    def _drop(self, token):
        """Take a token (given as the secret) and its paired sibling out of every
        store; the caller saves."""
        h = _hash(token)
        sibling = self._pair.pop(h, None)
        self._pair.pop(sibling, None)
        for t in (h, sibling):
            if t is not None:
                self._access.pop(t, None)
                self._refresh.pop(t, None)

    # ---- persistence (COMPANY_AI_OAUTH_STATE) -----------------------------
    def _prune(self):
        """Drop expired tokens (and their pairs), and clients whose secret expired."""
        now = self._now()
        for store in (self._access, self._refresh):
            for h, tok in list(store.items()):
                if tok.expires_at is not None and tok.expires_at < now:
                    del store[h]
        live = self._access.keys() | self._refresh.keys()
        self._pair = {a: b for a, b in self._pair.items() if a in live and b in live}
        self._clients = {
            cid: c for cid, c in self._clients.items()
            if not (c.client_secret_expires_at and c.client_secret_expires_at < now)}

    def _load(self):
        """Read the state file. A missing file is a first start; a file that
        cannot be read is an error naming the path (rule 3). Starting empty
        instead would silently log every connector out: the bug this exists for."""
        if not os.path.exists(self._path):
            return
        try:
            with open(self._path, encoding="utf-8") as f:
                state = json.load(f)
            assert state.get("version") == _STATE_VERSION, \
                f"unknown state version {state.get('version')!r}"
            self._clients = {c["client_id"]: OAuthClientInformationFull.model_validate(c)
                             for c in state["clients"]}
            self._access = {h: AccessToken.model_validate({**t, "token": h})
                            for h, t in state["access"].items()}
            self._refresh = {h: RefreshToken.model_validate({**t, "token": h})
                             for h, t in state["refresh"].items()}
            self._pair = dict(state["pair"])
        except Exception as e:
            raise RuntimeError(
                f"cannot read the OAuth state file {self._path} "
                f"(COMPANY_AI_OAUTH_STATE): {type(e).__name__}: {e}") from e
        for line in self.describe_clients():
            print(f"[remote-mcp] {line}", flush=True)
        self._save()               # what expired while the process was down goes now

    def describe_clients(self) -> list[str]:
        """One line per registered client: accepted or refused, its addresses, when
        it registered, its unexpired refresh tokens and when it last got one. No
        ids and no tokens. A refused client stays in the file, to look into."""
        def day(ts):
            return time.strftime("%Y-%m-%d", time.gmtime(ts)) if ts else "unknown"

        lines = []
        for c in self._clients.values():
            expiries = [t.expires_at for t in self._refresh.values()
                        if t.client_id == c.client_id and t.expires_at is not None]
            last = max(expiries) - _REFRESH_TTL if expiries else None
            lines.append(
                f"client {'accepted' if _known_client(c) else 'REFUSED'}: "
                f"{', '.join(str(u) for u in c.redirect_uris or []) or 'no address'}; "
                f"registered {day(c.client_id_issued_at)}; "
                f"unexpired refresh tokens {sum(e >= self._now() for e in expiries)}; "
                f"last token {day(last) if last else 'none on file'}")
        return lines

    def connections(self) -> list[dict]:
        """Who has connected what: one row per person and address. No tokens."""
        rows: dict = {}
        now = self._now()
        for t in self._refresh.values():
            if t.expires_at is not None and t.expires_at < now:
                continue
            c = self._clients.get(t.client_id)
            for address in ([str(u) for u in c.redirect_uris or []] if c else ["unknown client"]):
                row = rows.setdefault((t.subject, address), {
                    "email": t.subject, "address": address, "connections": 0})
                row["connections"] += 1
        return sorted(rows.values(), key=lambda x: (x["email"] or "", x["address"]))

    def disconnect(self, email) -> int:
        """Drop every code and token this person approved, and an approval being
        recorded; how many connections. Like everything here it must run on the
        event loop: the stores have no lock."""
        gone = [h for h, t in self._refresh.items() if t.subject == email]
        self._codes = {k: c for k, c in self._codes.items() if c.subject != email}
        for store in (self._access, self._refresh):
            for h in [h for h, t in store.items() if t.subject == email]:
                del store[h]
        self._pending = {k: p for k, p in self._pending.items() if p.get("answering") != email}
        self._ended += 1
        self._active.pop(email, None)
        self._people.forget(email)
        try:
            self._save()
        except OSError as e:
            # ended all the same: only a restart could bring them back
            raise RuntimeError("the connections are ended, but that could not be saved: "
                               "try again") from e
        return len(gone)

    def _save(self):
        """Prune, then write the state atomically (temp file + rename), readable
        by the owner only. In memory (no path) it only prunes."""
        self._prune()
        if not self._path:
            return

        def dump(store):
            return {h: t.model_dump(mode="json", exclude={"token"}) for h, t in store.items()}

        state = {"version": _STATE_VERSION,
                 "clients": [c.model_dump(mode="json") for c in self._clients.values()],
                 "access": dump(self._access), "refresh": dump(self._refresh),
                 "pair": self._pair}
        folder = os.path.dirname(os.path.abspath(self._path))
        os.makedirs(folder, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=folder, prefix=".oauth-state-")
        try:
            try:
                os.fchmod(fd, 0o600)
            except OSError as e:
                # Azure's /home is an SMB share, where chmod can be refused.
                # The file holds hashes, not usable tokens (only client secrets
                # as issued, docs/29), so carry on, but say so.
                if not getattr(self, "_chmod_warned", False):
                    log.warning("OAuth state %s: cannot restrict permissions (%s)",
                                self._path, e)
                    self._chmod_warned = True
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(state, f)
            os.replace(tmp, self._path)
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
