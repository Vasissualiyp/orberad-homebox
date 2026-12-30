"""The HTTP handlers against a fake client."""

from __future__ import annotations

import inspect
from types import SimpleNamespace

import pytest
from agentctl_core.kernel.services import Services
from agentctl_core.web.http import HttpError, Request, Response

from actl_homebox import routes
from actl_homebox.errors import CODES, HomeboxError
from fake_client import BENCH, IRON, PICTURE, FakeClient


@pytest.fixture
def client():
    return FakeClient()


def request(client, params=None, **query):
    services = Services()
    services.provide("homebox.client", client, version="1.0", owner="homebox")
    return Request(
        method="GET",
        path="/api/x/homebox",
        params=params or {},
        query={name: (value,) for name, value in query.items()},
        headers={},
        body=b"",
        json=None,
        actor=None,
        device=None,
        listener="local",
        client="127.0.0.1",
        origin="http://localhost",
        app=SimpleNamespace(services=services),
    )


def refused(handler, req) -> HttpError:
    with pytest.raises(HttpError) as error:
        handler(req)
    return error.value


def test_there_are_six_handlers():
    public = {
        name
        for name, value in vars(routes).items()
        if inspect.isfunction(value)
        and value.__module__ == routes.__name__
        and not name.startswith("_")
    }
    assert public == {"tree", "find", "place", "items", "item", "photo"}


def test_reads_pass_checked_values_on(client):
    assert routes.tree(request(client))["configured"]
    routes.tree(request(client, fresh="1"))
    routes.find(request(client, q="  label "))
    routes.place(request(client, {"id": BENCH}))
    routes.items(request(client, type="location", id=BENCH))
    routes.items(
        request(client, type="item", id=IRON, page="2", size="12", q="tip", fresh="1", other="x")
    )
    routes.item(request(client, {"id": IRON}))
    assert client.calls == [
        ("tree", False),
        ("tree", True),
        ("find", "label"),
        ("place", BENCH),
        ("items", "location", BENCH, 1, 24, None, False),
        ("items", "item", IRON, 2, 12, "tip", True),
        ("item", IRON),
    ]


@pytest.mark.parametrize(
    ("which", "sent"), [(None, "thumb"), ("thumb", "thumb"), ("0", "0"), ("7", "7")]
)
def test_photo_answers_the_picture(client, which, sent):
    query = {} if which is None else {"which": which}
    response = routes.photo(request(client, {"id": IRON}, **query))
    assert isinstance(response, Response)
    assert (response.status, response.body, response.content_type) == (200, PICTURE, "image/png")
    assert response.headers == {"content-disposition": "inline"}
    assert client.calls == [("photo", IRON, sent)]


BAD = [
    (routes.tree, {}, {"fresh": "0"}, "bad query"),
    (routes.find, {}, {}, "bad query"),
    (routes.find, {}, {"q": "   "}, "bad query"),
    (routes.find, {}, {"q": "a" * 81}, "bad query"),
    (routes.place, {"id": "nope"}, {}, "bad id"),
    (routes.place, {"id": BENCH + "\n"}, {}, "bad id"),
    (routes.items, {}, {"id": BENCH}, "bad id"),
    (routes.items, {}, {"type": "room", "id": BENCH}, "bad id"),
    (routes.items, {}, {"type": "item"}, "bad id"),
    (routes.items, {}, {"type": "item", "id": "../x"}, "bad id"),
    (routes.items, {}, {"type": "item", "id": IRON, "page": "-1"}, "bad page"),
    (routes.items, {}, {"type": "item", "id": IRON, "page": "1.5"}, "bad page"),
    (routes.items, {}, {"type": "item", "id": IRON, "size": "many"}, "bad page"),
    (routes.items, {}, {"type": "item", "id": IRON, "size": "9" * 5000}, "bad page"),
    (routes.items, {}, {"type": "item", "id": IRON, "q": "a" * 81}, "bad query"),
    (routes.items, {}, {"type": "item", "id": IRON, "fresh": "yes"}, "bad query"),
    (routes.item, {"id": "1"}, {}, "bad id"),
    (routes.photo, {"id": "1"}, {}, "bad id"),
    (routes.photo, {"id": IRON}, {"which": "8"}, "bad photo"),
    (routes.photo, {"id": IRON}, {"which": "01"}, "bad photo"),
    (routes.photo, {"id": IRON}, {"which": "../x"}, "bad photo"),
]


@pytest.mark.parametrize(("handler", "params", "query", "message"), BAD)
def test_bad_values_never_reach_the_client(client, handler, params, query, message):
    error = refused(handler, request(client, params, **query))
    assert (error.status, error.code, error.message) == (400, "bad_request", message)
    assert client.calls == []


@pytest.mark.parametrize("code", sorted(CODES))
def test_every_error_keeps_its_status_and_code(client, code):
    client.error = HomeboxError(code, "fixed text")
    error = refused(routes.item, request(client, {"id": IRON}))
    assert (error.status, error.code, error.message) == (CODES[code][0], code, "fixed text")


def test_extras_are_passed_on(client):
    client.configured = False
    error = refused(routes.find, request(client, q="label"))
    assert error.status == 503
    assert error.extra == {"missing": ["url", "token_file"]}
    client.configured = True
    client.error = HomeboxError("homebox_error", "homebox answered 500", status=500)
    error = refused(routes.photo, request(client, {"id": IRON}))
    assert (error.status, list(error.extra.values())) == (502, [500])  # not the HTTP status
    body = Response.error(error.status, error.message, error.code, **error.extra).body
    assert b":500" in body
