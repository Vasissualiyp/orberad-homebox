"""The HTTP handlers, all reads. Every query value is checked before the client is asked."""

from __future__ import annotations

import functools
import re
from collections.abc import Callable
from typing import Any

from agentctl_core.web.http import HttpError, Request, Response

from actl_homebox.errors import HomeboxError
from actl_homebox.model import PAGE_DEFAULT, Q_MAX, UUID_RE

_NUMBER = re.compile(r"[0-9]{1,9}")
_WHICH = re.compile(r"thumb|[0-7]")
_KINDS = ("location", "item")


def _handler(fn: Callable[[Request], Any]) -> Callable[[Request], Any]:
    """Turn the plugin's errors into HTTP answers."""

    @functools.wraps(fn)
    def run(req: Request) -> Any:
        try:
            return fn(req)
        except HomeboxError as err:
            error = HttpError(err.status, err.code, err.message)
            # Set afterwards, so that no extra can collide with an argument of HttpError.
            error.extra = dict(err.extra)
            raise error from None

    return run


def _client(req: Request) -> Any:
    return req.app.services.require("homebox.client", ">=1,<2")


def _bad(message: str) -> HomeboxError:
    return HomeboxError("bad_request", message)


def _id(value: str | None) -> str:
    if value is None or not UUID_RE.fullmatch(value):
        raise _bad("bad id")
    return value


def _number(req: Request, name: str, default: int) -> int:
    value = req.arg(name)
    if value is None:
        return default
    if not _NUMBER.fullmatch(value):
        raise _bad("bad page")
    return int(value)


def _fresh(req: Request) -> bool:
    value = req.arg("fresh")
    if value not in (None, "1"):
        raise _bad("bad query")
    return value == "1"


@_handler
def tree(req: Request) -> dict:
    fresh = _fresh(req)
    return _client(req).tree(fresh=fresh)


@_handler
def find(req: Request) -> dict:
    q = (req.arg("q") or "").strip()
    if not 1 <= len(q) <= Q_MAX:
        raise _bad("bad query")
    return _client(req).find(q)


@_handler
def place(req: Request) -> dict:
    location_id = _id(req.params.get("id"))
    return _client(req).place(location_id)


@_handler
def items(req: Request) -> dict:
    kind = req.arg("type")
    if kind not in _KINDS:
        raise _bad("bad id")
    container_id = _id(req.arg("id"))
    page = _number(req, "page", 1)
    size = _number(req, "size", PAGE_DEFAULT)
    q = req.arg("q")
    if q is not None and len(q) > Q_MAX:
        raise _bad("bad query")
    fresh = _fresh(req)
    return _client(req).items(kind, container_id, page=page, size=size, q=q or None, fresh=fresh)


@_handler
def item(req: Request) -> dict:
    item_id = _id(req.params.get("id"))
    return _client(req).item(item_id)


@_handler
def photo(req: Request) -> Response:
    item_id = _id(req.params.get("id"))
    which = req.arg("which", "thumb")
    if which is None or not _WHICH.fullmatch(which):
        raise _bad("bad photo")
    body, mime = _client(req).photo(item_id, which)
    return Response(
        status=200, body=body, content_type=mime, headers={"content-disposition": "inline"}
    )
