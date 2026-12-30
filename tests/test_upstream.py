from __future__ import annotations

import threading
import time

import pytest
from orberad.kernel.clock import FakeClock

from fake_homebox import ITEM, PNG, FakeHomebox
from orberad_homebox import upstream as upstream_module
from orberad_homebox.config import Settings
from orberad_homebox.errors import HomeboxError
from orberad_homebox.upstream import NEG_TTL, Upstream


@pytest.fixture
def fake():
    server = FakeHomebox()
    yield server
    server.close()


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def make(fake, tmp_path, clock):
    def build(*, login: bool = False, timeout_s: float = 8, url: str | None = None) -> Upstream:
        write = fake.write_login if login else fake.write_token
        view = {
            "url": url or fake.url,
            "token_file": str(write(tmp_path / "cred")),
            "timeout_s": timeout_s,
        }
        return Upstream(Settings.from_view(view), clock=clock)

    return build


def fails(call, code: str) -> HomeboxError:
    with pytest.raises(HomeboxError) as caught:
        call()
    assert caught.value.code == code
    return caught.value


def test_token_get(fake, make) -> None:
    assert make().get_json("/locations")[0]["name"] == "Upstairs"
    assert fake.logins == 0


def test_login_once_then_remembered(fake, make) -> None:
    upstream = make(login=True)
    upstream.get_json("/locations")
    upstream.get_json("/locations/tree")
    assert fake.logins == 1


def test_login_again_after_expiry(fake, make) -> None:
    upstream = make(login=True)
    upstream.get_json("/locations")
    fake.expire()
    assert upstream.get_json("/locations")
    assert fake.logins == 2
    assert fake.writes == []


def test_forget_logs_in_again(fake, make) -> None:
    upstream = make(login=True)
    upstream.get_json("/locations")
    upstream.forget()
    upstream.get_json("/locations")
    assert fake.logins == 2


@pytest.mark.parametrize("login", [False, True])
def test_refused(fake, make, login: bool) -> None:
    upstream = make(login=login)
    fake.fail = "auth"
    error = fails(lambda: upstream.get_json("/locations"), "homebox_refused")
    assert error.message == "homebox refused the credentials"


def test_refused_after_one_retry(fake, make) -> None:
    upstream = make()
    fake.token = "another"
    fails(lambda: upstream.get_json("/locations"), "homebox_refused")
    assert len(fake.gets) == 1  # an API token cannot be renewed


def test_down_is_not_asked_again_for_a_while(fake, make, clock) -> None:
    upstream = make()
    fake.fail = "down"
    fails(lambda: upstream.get_json("/locations"), "homebox_unreachable")
    fake.fail = None
    clock.advance(NEG_TTL - 1)
    fails(lambda: upstream.get_json("/locations"), "homebox_unreachable")
    assert len(fake.gets) == 1
    clock.advance(2)
    assert upstream.get_json("/locations")
    assert len(fake.gets) == 2


def test_missing_is_not_a_failure(make) -> None:
    upstream = make()
    error = fails(lambda: upstream.get_json("/items/nothing"), "homebox_error")
    assert error.message == "homebox answered 404"
    assert error.extra == {"upstream_status": 404}
    assert upstream.get_json("/locations")


def test_slow(fake, make) -> None:
    upstream = make(timeout_s=1)
    fake.fail = "slow"
    started = time.monotonic()
    fails(lambda: upstream.get_json("/locations"), "homebox_unreachable")
    assert time.monotonic() - started < 2.5


@pytest.mark.parametrize("login", [False, True])
def test_redirect_is_not_followed(fake, make, login: bool) -> None:
    upstream = make(login=login)
    fake.fail = "redirect"
    error = fails(lambda: upstream.get_json("/locations"), "homebox_redirect")
    assert "redirects to" in error.message
    assert fake.seen_auth == []


@pytest.mark.parametrize(
    ("mode", "message"),
    [("huge", "homebox answered too much"), ("notjson", "homebox sent no JSON")],
)
def test_bad_answers(fake, make, mode: str, message: str) -> None:
    upstream = make()
    fake.fail = mode
    assert fails(lambda: upstream.get_json("/locations"), "homebox_bad_answer").message == message
    fails(lambda: upstream.get_json("/locations"), "homebox_bad_answer")
    assert len(fake.gets) == 1


def test_bytes_and_their_cap(fake, make) -> None:
    upstream = make()
    thumb = fake.items[ITEM["Pen markers"]]["thumbnailId"]
    path = f"/items/{ITEM['Pen markers']}/attachments/{thumb}"
    assert upstream.get_bytes(path, len(PNG)) == PNG
    fails(lambda: upstream.get_bytes(path, len(PNG) - 1), "too_large")
    assert upstream.get_bytes(path, len(PNG)) == PNG  # not remembered as a failure


def test_proxies_are_ignored(make, monkeypatch) -> None:
    for name in ("http_proxy", "HTTP_PROXY", "https_proxy", "all_proxy"):
        monkeypatch.setenv(name, "http://192.0.2.20:3128")
    monkeypatch.delenv("no_proxy", raising=False)
    monkeypatch.delenv("NO_PROXY", raising=False)
    assert make().get_json("/locations")


def test_no_server(make) -> None:
    upstream = make(url="http://127.0.0.1:1")
    error = fails(lambda: upstream.get_json("/locations"), "homebox_unreachable")
    assert error.message == "homebox unreachable"


def test_not_configured() -> None:
    upstream = Upstream(Settings.from_view({}))
    error = fails(lambda: upstream.get_json("/locations"), "not_configured")
    assert error.extra == {"missing": ["url", "token_file"]}


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("HEAD", "/items"),
        ("get", "/items"),
        ("GET", "items"),
        ("GET", "/items/../users"),
        ("GET", "//x"),
        ("GET", "/items/"),
        ("GET", "/items?a"),
        ("GET", "http://example.com/"),
        ("GET", "/it ems"),
        ("GET", "/items\n"),
        ("GET", "/%2e%2e"),
    ],
)
def test_request_refuses(fake, make, method: str, path: str) -> None:
    upstream = make()
    fails(lambda: upstream.request(method, path), "bad_request")
    assert fake.gets == [] and fake.writes == []


@pytest.mark.parametrize(
    "kwargs",
    [
        {"json": {}, "body": b"x"},
        {"max_bytes": 0},
        {"max_bytes": 65 * 1024 * 1024},
        {"json": object()},
        {"content_type": "a\r\nX-Other: 1"},
        {"body": "text, not bytes"},
    ],
)
def test_request_refuses_arguments(make, kwargs: dict) -> None:
    upstream = make()
    fails(lambda: upstream.request("GET", "/items", **kwargs), "bad_request")


def test_request_can_write_for_other_code(fake, make) -> None:
    reply = make().request("POST", "/items", json={"name": "Box A1"})
    assert (reply.status, reply.json()) == (201, {})
    assert reply.headers["content-type"] == "application/json"
    assert fake.writes == [("POST", "/items")]


def test_at_most_four_at_once(fake, make) -> None:
    upstream = make()
    fake.fail, fake.slow_s = "slow", 1.0
    threads = [threading.Thread(target=upstream.get_json, args=("/locations",)) for _ in range(5)]
    for thread in threads:
        thread.start()
    time.sleep(0.5)
    assert len(fake.gets) == 4
    for thread in threads:
        thread.join(10)
    assert len(fake.gets) == 5


def test_busy(fake, make, monkeypatch) -> None:
    monkeypatch.setattr(upstream_module, "BUSY_WAIT", 0.1)
    upstream = make()
    fake.fail, fake.slow_s = "slow", 1.0
    threads = [threading.Thread(target=upstream.get_json, args=("/locations",)) for _ in range(4)]
    for thread in threads:
        thread.start()
    time.sleep(0.3)
    assert fails(lambda: upstream.get_json("/locations"), "busy").message == "homebox busy"
    for thread in threads:
        thread.join(10)
