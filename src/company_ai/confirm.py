"""The confirmation page of the remote-MCP sign-in (docs/29).

/authorize parks the request; this page names what is being connected and asks
the signed-in person. Only their own press of Connect mints a code. It sits
behind the same login as /authorize, and takes the person from the same identity
header as the rest of the app.
"""

import hashlib
import hmac
from html import escape
from urllib.parse import parse_qs, urlsplit

from starlette.responses import HTMLResponse, RedirectResponse
from starlette.routing import Route

from .lookups import RETRY_AFTER, Lookups, StoreUnavailable

PATH = "/authorize/confirm"

_HEADERS = {
    "Cache-Control": "no-store",
    # no other site may show this page in a frame and place it under a click
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
                               "frame-ancestors 'none'; base-uri 'none'",
    "X-Frame-Options": "DENY",
    # not no-referrer: that makes browsers send "Origin: null" with the form
    "Referrer-Policy": "same-origin",
}
_STYLE = ("body{font:16px/1.5 system-ui,sans-serif;max-width:32rem;margin:3rem auto;padding:0 1rem}"
          "button{font:inherit;padding:.6rem 1.2rem;margin-right:.5rem}code{word-break:break-all}.host{font-size:1.4rem}")


def _page(title: str, body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(
        "<!doctype html><html lang=en><meta charset=utf-8>"
        "<meta name=viewport content='width=device-width,initial-scale=1'>"
        f"<title>{title}</title><style>{_STYLE}</style><h1>{title}</h1>{body}</html>",
        status_code=status, headers=_HEADERS)


def _cookie(request_id: str) -> str:
    """One cookie per request, so two sign-ins side by side don't collide."""
    return "connect_" + hashlib.sha256(request_id.encode()).hexdigest()[:16]


def _cookie_header(request_id: str, p: dict, provider, issuer: str) -> str:
    return (f"{_cookie(request_id)}={p['browser']}; Path=/authorize; "
            f"Max-Age={int(provider.PENDING_TTL)}; HttpOnly; SameSite=Lax"
            + ("; Secure" if issuer.startswith("https://") else ""))


def _form_token(p: dict, email: str) -> str:
    """Only the page shown to this person for this request carries it."""
    return hmac.new(p["form_key"].encode(), email.encode(), hashlib.sha256).hexdigest()


def remember_browser(app, provider, issuer: str):
    """Give the browser that called /authorize a cookie for its request; the
    confirmation page works only in that browser."""
    async def wrapped(scope, receive, send):
        async def send_with_cookie(message):
            if message["type"] == "http.response.start":
                location = dict(message["headers"]).get(b"location", b"").decode()
                if location.startswith(PATH + "?"):
                    request_id = parse_qs(urlsplit(location).query)["request"][0]
                    p = provider.pending(request_id)
                    cookie = _cookie_header(request_id, p, provider, issuer)
                    message = {**message, "headers": [
                        *message["headers"], (b"set-cookie", cookie.encode())]}
            await send(message)

        if scope["type"] == "http" and scope["path"] == "/authorize":
            return await app(scope, receive, send_with_cookie)
        return await app(scope, receive, send)

    return wrapped


def route(provider, issuer: str, identify, on_approve) -> Route:
    """`identify(headers) -> email | None` is the signed-in user of the app;
    `on_approve(email, address)` records the approval before anything is granted."""
    parts = urlsplit(issuer)
    origin = f"{parts.scheme}://{parts.netloc}"
    people = Lookups()
    # no short timeout: a write that arrives after we gave up would be an approval
    # on record that connected nothing
    records = Lookups(timeout=None)

    def refuse(why: str, status: int) -> HTMLResponse:
        page = _page("Not connected", f"<p>{why}</p>", status)
        if status == 503:
            page.headers.update(RETRY_AFTER)
        return page

    async def handle(request):
        try:
            _, email = await people.ask(identify, request.headers)
        except StoreUnavailable:
            return refuse("We can't check who you are right now, because the database doesn't "
                          "answer. Try again in a moment.", 503)
        if not email:
            return refuse("Your account is not a user of this Company AI.", 403)
        form = await request.form() if request.method == "POST" else None
        request_id = str((form if form is not None else request.query_params).get("request", ""))
        p = provider.pending(request_id)
        if p is None or p.get("answering") or not hmac.compare_digest(
                request.cookies.get(_cookie(request_id), "").encode(), p["browser"].encode()):
            return refuse("This request has expired, was already answered, or was started in "
                          "another browser. Start again from Claude.", 400)
        address = str(p["params"].redirect_uri)
        if form is None:
            host = p["params"].redirect_uri.host
            local = host != "claude.ai"
            receiver = "a program on this computer" if local else "a Claude account"
            risk = ("It could be a program you don't know." if local
                    else "It may be somebody else's account.")
            where = "Claude Code on this computer" if local else "Claude's connector settings"
            name = escape((p["client"].client_name or "no name")[:80])
            return _page("Connect to Company AI?", f"""
<p>This gives <b>{receiver}</b> access to your company's CRM <b>as you</b>
({escape(email)}): it can read it and make changes.</p>
<p><b>Only continue if you started this yourself a moment ago, from {where}.</b>
{risk} If you came here from a link, press Cancel.</p>
<p>Access goes to: <strong class=host>{escape(host)}</strong><br><code>{escape(address)}</code></p>
<p>Name it gives itself, not verified: {name}</p>
<form method=post action="{PATH}">
<input type=hidden name=request value="{escape(request_id)}">
<input type=hidden name=form_token value="{_form_token(p, email)}">
<button name=answer value=cancel>Cancel</button><button name=answer value=connect>I started this, connect</button>
</form>""")
        # the form token is the control; the Origin check is an extra
        if (not hmac.compare_digest(str(form.get("form_token", "")).encode(),
                                    _form_token(p, email).encode())
                or request.headers.get("origin") != origin):
            return refuse("This answer did not come from your confirmation page.", 403)
        answer = form.get("answer")
        if answer == "connect":
            provider.answering(request_id, email)
            try:
                await records.ask(on_approve, email, address)
            except BaseException as e:
                provider.answer_failed(p)
                if isinstance(e, StoreUnavailable):
                    page = refuse("Your approval couldn't be saved, because the database doesn't "
                                  "answer. Go back and press Connect again in a moment.", 503)
                    # the request got its full time again, so its cookie does too
                    page.headers["set-cookie"] = _cookie_header(request_id, p, provider, issuer)
                    return page
                raise
            if provider.pending(request_id) is not p:
                return refuse("The operator ended your connections meanwhile. "
                              "Start again from Claude.", 400)
            target = provider.approve(request_id, email)
        elif answer == "cancel":
            target = provider.cancel(request_id)
        else:
            return refuse("Unknown answer.", 400)
        return RedirectResponse(target, status_code=303, headers={"Cache-Control": "no-store"})

    return Route(PATH, handle, methods=["GET", "POST"])
