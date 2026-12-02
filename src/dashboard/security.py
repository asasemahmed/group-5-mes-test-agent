"""Protection of the dashboard (design 6.9).

- Every request must be addressed to the dashboard itself: its Host is 127.0.0.1 or
  localhost. This keeps other web pages from reaching it through a renamed address.
- Every request that starts or stops a job must carry the token the app made at start-up
  (hidden form field `token` or header `X-Dashboard-Token`), and an Origin header, when
  present, must be the dashboard's own address.
"""

import secrets
from urllib.parse import urlsplit

LOCAL_HOSTS = ("127.0.0.1", "localhost")
TOKEN_HEADER = "X-Dashboard-Token"
# No other page may show the dashboard in a frame (a hidden frame could collect a click on
# "Stop" or "Start"), and other origins may not read its responses.
RESPONSE_HEADERS = {"X-Frame-Options": "DENY", "Content-Security-Policy": "frame-ancestors 'none'",
                    "Cross-Origin-Resource-Policy": "same-origin", "X-Content-Type-Options": "nosniff"}


def new_token() -> str:
    return secrets.token_urlsafe(24)


def host_allowed(host_header: str | None) -> bool:
    if not host_header:
        return False
    try:
        host = urlsplit(f"//{host_header}").hostname
    except ValueError:  # e.g. an unclosed "[" of an IPv6 address
        return False
    return host in LOCAL_HOSTS


def origin_allowed(origin: str | None, host_header: str | None) -> bool:
    if origin is None:
        return True
    try:
        parts = urlsplit(origin)
    except ValueError:
        return False
    return parts.scheme == "http" and parts.netloc == (host_header or "") and host_allowed(parts.netloc)


def token_valid(given: str | None, token: str) -> bool:
    return bool(given) and secrets.compare_digest(given.encode("utf-8", "replace"), token.encode())


def refusal(host: str | None, origin: str | None, given_token: str | None, token: str) -> str | None:
    """Why a state-changing request is refused, or None if it may go ahead."""
    if not host_allowed(host):
        return "the request was not addressed to the dashboard"
    if not origin_allowed(origin, host):
        return "the request came from another page"
    if not token_valid(given_token, token):
        return "the request has no valid dashboard token"
    return None
