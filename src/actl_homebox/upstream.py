"""The only code that talks to Homebox: authentication, limits and error mapping.

No proxy is used and no redirect is followed, so credentials only ever go to the configured
address. Error texts are fixed; what Homebox or the network library said is never passed on.
"""

from __future__ import annotations

import http.client
import json as jsonlib
import logging
import re
import threading
import urllib.error
import urllib.request
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

from agentctl_core.kernel.clock import Clock, SystemClock

from actl_homebox.config import Credential, Settings, bearer, read_credential
from actl_homebox.errors import HomeboxError, not_configured

MAX_JSON = 8 * 1024 * 1024
MAX_BYTES = 64 * 1024 * 1024
NEG_TTL = 30.0
SLOTS = 4
BUSY_WAIT = 10.0
API = "/api/v1"
LOGIN = "/users/login"
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")

_PATH = re.compile(r"/[A-Za-z0-9._~/-]*")


@dataclass(frozen=True)
class Reply:
    """A 2xx answer of Homebox."""

    status: int
    headers: dict[str, str]  # lower-case names
    body: bytes

    def json(self) -> Any:
        try:
            return jsonlib.loads(self.body)
        except (ValueError, RecursionError):
            raise HomeboxError("homebox_bad_answer", "homebox sent no JSON") from None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Leave every 3xx to the default error handler."""

    def http_error_302(self, req, fp, code, msg, headers):
        return None

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


def _bad_request() -> HomeboxError:
    return HomeboxError("bad_request", "bad request")


def _status_error(status: int) -> HomeboxError:
    if status in (401, 403):
        return HomeboxError("homebox_refused", "homebox refused the credentials")
    if 300 <= status < 400:
        text = "homebox redirected; set url to the address it redirects to"
        return HomeboxError("homebox_redirect", text)
    return HomeboxError("homebox_error", f"homebox answered {status}", status=status)


def _is_failure(error: HomeboxError) -> bool:
    """Whether the error says Homebox is in trouble (rather than that one thing is wrong)."""
    if error.code == "homebox_error":
        return error.extra.get("upstream_status", 0) >= 500
    return error.code.startswith("homebox_")


def _check_path(path: object) -> None:
    if not isinstance(path, str) or not _PATH.fullmatch(path):
        raise _bad_request()
    if any(segment in ("", ".", "..") for segment in path[1:].split("/")):
        raise _bad_request()


class Upstream:
    def __init__(
        self, settings: Settings, *, clock: Clock | None = None, log: logging.Logger | None = None
    ) -> None:
        self._settings = settings
        self._clock = clock or SystemClock()
        self._log = log or logging.getLogger(__name__)
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
        self._slots = threading.BoundedSemaphore(SLOTS)
        self._login_lock = threading.Lock()
        self._memo: tuple[Credential, str] | None = None  # login credential -> its token
        self._failure: tuple[float, HomeboxError] | None = None  # (until, error)

    def get_json(self, path: str, params: Sequence[tuple[str, str]] = ()) -> Any:
        reply = self.request("GET", path, params=params)
        try:
            return reply.json()
        except HomeboxError as error:
            self._remember(error)
            raise

    def get_bytes(self, path: str, cap: int) -> bytes:
        over = HomeboxError("too_large", "image too large")
        return self._call("GET", path, max_bytes=cap, over=over).body

    def request(
        self,
        method: str,
        path: str,
        *,
        params: Sequence[tuple[str, str]] = (),
        json: Any = None,
        body: bytes | None = None,
        content_type: str | None = None,
        max_bytes: int = MAX_JSON,
        timeout: float | None = None,
    ) -> Reply:
        """One authenticated call of `<url>/api/v1<path>`."""
        if method not in METHODS:
            raise _bad_request()
        _check_path(path)
        if (json is not None and body is not None) or not 1 <= max_bytes <= MAX_BYTES:
            raise _bad_request()
        if body is not None and not isinstance(body, bytes):
            raise _bad_request()
        if json is not None:
            try:
                body = jsonlib.dumps(json, allow_nan=False).encode()
            except (TypeError, ValueError, RecursionError):
                raise _bad_request() from None
            content_type = "application/json"
        if content_type is not None and not (content_type.isascii() and content_type.isprintable()):
            raise _bad_request()
        if timeout is not None:
            timeout = min(max(timeout, 1.0), 120.0)
        over = HomeboxError("homebox_bad_answer", "homebox answered too much")
        return self._call(
            method,
            path,
            params=params,
            body=body,
            content_type=content_type,
            max_bytes=max_bytes,
            timeout=timeout,
            over=over,
        )

    def forget(self) -> None:
        """Drop the login token and the memory of a failure."""
        with self._login_lock:
            self._memo = None
        self._failure = None

    def _remember(self, error: HomeboxError) -> None:
        self._failure = (self._clock.monotonic() + NEG_TTL, error)

    def _check_failure(self) -> None:
        failure = self._failure
        if failure and self._clock.monotonic() < failure[0]:
            error = failure[1]
            raise HomeboxError(error.code, error.message, **error.extra)

    def _credential(self) -> Credential:
        credential, _ = read_credential(self._settings.token_file)
        missing = ["url"] if self._settings.url_problem else []
        if credential is None:
            missing.append("token_file")
        if missing:
            raise not_configured(missing)
        return credential

    def _call(
        self,
        method,
        path,
        *,
        max_bytes,
        over,
        params=(),
        body=None,
        content_type=None,
        timeout=None,
    ) -> Reply:
        credential = self._credential()
        self._check_failure()
        if not self._slots.acquire(timeout=BUSY_WAIT):
            raise HomeboxError("busy", "homebox busy")
        try:
            self._check_failure()  # it may have failed while this call waited
            url = self._settings.url + API + path
            if params:
                url += "?" + urlencode(list(params))
            headers = {"Accept": "application/json"}
            if content_type:
                headers["Content-Type"] = content_type
            limit = timeout or self._settings.timeout_s
            token = credential.token or self._login(credential)
            for attempt in (1, 2):
                headers["Authorization"] = token
                reply = self._send(
                    method, url, headers=headers, body=body, cap=max_bytes, timeout=limit, over=over
                )
                if reply.status == 401 and credential.token is None and attempt == 1:
                    token = self._login(credential, stale=token)
                    continue
                break
            if not 200 <= reply.status < 300:
                raise _status_error(reply.status)
            return reply
        except HomeboxError as error:
            if _is_failure(error):
                self._log.debug("Homebox call failed: %s", error.code)
                self._remember(error)
            raise
        finally:
            self._slots.release()

    def _login(self, credential: Credential, *, stale: str | None = None) -> str:
        """The token of a login credential; `stale` is one Homebox no longer accepts."""
        with self._login_lock:
            if self._memo and self._memo[0] == credential and self._memo[1] != stale:
                return self._memo[1]
            self._memo = None
            self._check_failure()
            data = {"username": credential.email, "password": credential.password}
            over = HomeboxError("homebox_bad_answer", "homebox answered too much")
            try:
                reply = self._send(
                    "POST",
                    self._settings.url + API + LOGIN,
                    headers={"Accept": "application/json", "Content-Type": "application/json"},
                    body=jsonlib.dumps(data).encode(),
                    cap=MAX_JSON,
                    timeout=self._settings.timeout_s,
                    over=over,
                )
                if not 200 <= reply.status < 300:
                    raise _status_error(reply.status)
                answer = reply.json()
                token = answer.get("token") if isinstance(answer, dict) else None
                if not (isinstance(token, str) and token.isascii() and token.isprintable()):
                    raise HomeboxError("homebox_bad_answer", "homebox sent no JSON")
            except HomeboxError as error:
                error.at_login = True  # a 404 here says nothing about the thing asked for
                self._remember(error)
                raise
            self._memo = (credential, bearer(token.strip()))
            return self._memo[1]

    def _send(self, method, url, *, headers, body, cap, timeout, over) -> Reply:
        """One exchange. A non-2xx answer comes back as a Reply with no body."""
        try:
            # The scheme is http or https: the url setting is checked when it is read.
            request = urllib.request.Request(url, data=body, headers=headers, method=method)  # noqa: S310
            with self._opener.open(request, timeout=timeout) as answer:
                data = answer.read(cap + 1)
                found = {name.lower(): value for name, value in answer.headers.items()}
                status = answer.status
        except urllib.error.HTTPError as error:
            error.close()
            return Reply(error.code, {}, b"")
        except (OSError, http.client.HTTPException, ValueError):
            raise HomeboxError("homebox_unreachable", "homebox unreachable") from None
        if len(data) > cap:
            raise over
        return Reply(status, found, data)
