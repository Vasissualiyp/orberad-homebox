from __future__ import annotations

import logging
import time

import pytest
from agentctl_core.kernel.clock import FakeClock
from agentctl_core.kernel.errors import PointError

from actl_homebox.client import HomeboxClient
from actl_homebox.errors import HomeboxError
from actl_homebox.points import RowField, check_row_field
from fake_homebox import ITEM, LOC, FakeHomebox

LOGGER = "test.homebox"
UNKNOWN = "11111111-2222-3333-4444-555555555555"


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
    def build(*, login: bool = False) -> HomeboxClient:
        write = fake.write_login if login else fake.write_token
        settings = {"url": fake.url, "token_file": str(write(tmp_path / "cred"))}
        return HomeboxClient(
            settings=settings,
            cache_dir=tmp_path / "cache",
            log=logging.getLogger(LOGGER),
            clock=clock,
        )

    return build


@pytest.fixture
def client(make) -> HomeboxClient:
    return make()


def fails(call, code: str) -> HomeboxError:
    with pytest.raises(HomeboxError) as caught:
        call()
    assert caught.value.code == code
    return caught.value


def names(rows: list[dict]) -> list[str]:
    return [row["name"] for row in rows]


def test_tree(client, fake) -> None:
    tree = client.tree()
    assert (tree["configured"], tree["ok"], tree["stale"], tree["error"]) == (
        True,
        True,
        False,
        None,
    )
    assert names(tree["tree"]) == ["Upstairs", "Storeroom"]
    storeroom = tree["tree"][1]
    assert storeroom["count"] == 0 and storeroom["inside"] > 4
    assert tree["at"]
    client.tree()
    assert fake.gets.count("/locations/tree") == 1
    client.tree(fresh=True)
    assert fake.gets.count("/locations/tree") == 2
    assert fake.writes == []


def test_tree_served_stale_for_a_day(client, fake, clock) -> None:
    saved = client.tree()
    fake.fail = "down"
    clock.advance(301)
    stale = client.tree()
    assert (stale["ok"], stale["stale"], stale["error"]) == (True, True, "homebox unreachable")
    assert (stale["at"], stale["tree"]) == (saved["at"], saved["tree"])
    clock.advance(24 * 3600)
    gone = client.tree()
    assert (gone["ok"], gone["stale"], gone["tree"], gone["at"]) == (False, False, [], None)
    assert fake.writes == []


def test_find(client, fake) -> None:
    found = client.find("  label ")
    assert (found["q"], found["ok"], found["degraded"]) == ("label", True, False)
    assert names(found["results"]) == ["Label maker", "Label tape"]
    iron = found["results"][0]
    assert iron["path"] == ["Storeroom", "Pegboard"] and iron["x"] == {}
    both = client.find("box")
    assert {r["type"] for r in both["results"]} == {"item", "location"}
    assert "Box A1" in names(both["results"])
    nested = client.find("hammer")["results"][0]
    assert nested["path"] == ["Storeroom", "Pegboard", "Spare box"]
    assert nested["chain"][:2] == [ITEM["Hammer"], ITEM["Spare box"]]
    assert names(client.find("fuse")["results"]) == ["Spare fuse <b>5A</b>"]
    assert fake.writes == []


def test_find_limits_and_cache(client, fake) -> None:
    found = client.find("bolt")
    assert len(found["results"]) == 20
    details = [p for p in fake.gets if p.startswith("/items/")]
    assert len(details) == 5
    before = len(fake.gets)
    client.find("BOLT")
    assert len(fake.gets) == before
    assert fake.writes == []


def test_find_degraded(client, fake) -> None:
    client.tree()
    fake.fail = "down"
    found = client.find("box")
    assert (found["ok"], found["degraded"], found["error"]) == (False, True, "homebox unreachable")
    assert {r["type"] for r in found["results"]} == {"location"}
    assert fake.writes == []


def test_find_without_any_tree(client, fake) -> None:
    fake.fail = "down"
    fails(lambda: client.find("box"), "homebox_unreachable")


def test_place(client, fake) -> None:
    place = client.place(LOC["Storeroom"])
    assert place["row"]["path"] == ["Storeroom"] and place["row"]["x"] == {}
    assert names(place["children"]) == ["Pegboard", "Mezzanine"]
    assert [c["has_children"] for c in place["children"]] == [True, False]
    assert set(place["children"][0]) == {"id", "name", "count", "inside", "has_children"}
    fails(lambda: client.place(UNKNOWN), "not_found")
    fails(lambda: client.place("../x"), "bad_request")
    assert fake.writes == []


def test_items_paging_and_filter(client, fake) -> None:
    first = client.items("location", LOC["Parts bin"])
    assert (first["page"], first["size"], first["total"], first["pages"]) == (1, 24, 32, 2)
    assert first["container"]["path"] == ["Storeroom", "Pegboard", "Parts bin"]
    assert len(first["items"]) == 24 and first["items"][0]["in"] is None
    assert len(client.items("location", LOC["Parts bin"], page=2)["items"]) == 8
    bolts = client.items("location", LOC["Parts bin"], q=" M3 ", size=500)
    assert (bolts["q"], bolts["size"]) == ("M3", 48)
    assert names(bolts["items"]) == ["Bolt M3", "Bolt M30"]
    assert fake.queries[-1]["locations"] == [LOC["Parts bin"]]
    empty = client.items("location", LOC["Mezzanine"])
    assert (empty["total"], empty["pages"], empty["items"]) == (0, 1, [])
    assert fake.writes == []


def test_items_inside_an_item(client, fake) -> None:
    inside = client.items("item", ITEM["Spare box"])
    assert names(inside["items"]) == ["Hammer", "Tape measure"]
    assert inside["container"]["name"] == "Spare box"
    assert inside["container"]["path"] == ["Storeroom", "Pegboard", "Spare box"]
    assert fake.queries[-1]["parentIds"] == [ITEM["Spare box"]]
    fails(lambda: client.items("item", UNKNOWN), "not_found")
    fails(lambda: client.items("location", UNKNOWN), "not_found")
    fails(lambda: client.items("bookcase", UNKNOWN), "bad_request")
    assert fake.writes == []


def test_items_stale(client, fake, clock) -> None:
    saved = client.items("location", LOC["Parts bin"])
    fake.fail = "down"
    clock.advance(61)
    again = client.items("location", LOC["Parts bin"])
    assert again == {**saved, "stale": True}
    fails(lambda: client.items("location", LOC["Mezzanine"]), "homebox_unreachable")
    assert fake.writes == []


def test_item(client, fake) -> None:
    item = client.item(ITEM["Pen markers"])
    assert (item["name"], item["photos"], item["img"], item["x"]) == (
        "Pen markers",
        2,
        True,
        {},
    )
    assert item["path"] == ["Upstairs", "Larder", "Tin 4"]
    assert client.item(ITEM["Label maker"])["notes"] == "Keep dry.\nSecond line."
    assert client.item(ITEM["Hammer"])["parent"] == {"id": ITEM["Spare box"], "name": "Spare box"}
    fails(lambda: client.item(UNKNOWN), "not_found")
    fails(lambda: client.item("x"), "bad_request")
    assert fake.writes == []


def test_callers_cannot_change_the_caches(client) -> None:
    client.tree()["tree"].clear()
    client.items("location", LOC["Bookcase"])["items"].clear()
    assert client.tree()["tree"]
    assert client.items("location", LOC["Bookcase"])["items"]


def test_row_fields(client, caplog) -> None:
    def slow(row: dict) -> dict:
        time.sleep(0.03)
        return {"a": 1}

    def broken(row: dict) -> dict:
        raise RuntimeError("boom")

    def meddling(row: dict) -> dict:
        assert "x" not in row
        row["path"].clear()
        return {"where": row["name"]}

    client.set_row_fields(
        [
            RowField("good", meddling),
            RowField("slow", slow, budget_ms=5),
            RowField("broken", broken),
            RowField("large", lambda row: {"a": "x" * 3000}),
            RowField("list", lambda row: [1]),
            RowField("odd", lambda row: {"a": object()}),
            RowField("none", lambda row: None),
        ]
    )
    results = client.find("label")["results"]
    assert [r["x"] for r in results] == [{"good": {"where": r["name"]}} for r in results]
    assert results[0]["path"] == ["Storeroom", "Pegboard"]
    assert client.place(LOC["Mezzanine"])["row"]["x"] == {"good": {"where": "Mezzanine"}}
    assert client.item(ITEM["Hammer"])["x"] == {"good": {"where": "Hammer"}}
    warned = [r.getMessage() for r in caplog.records if "row field broken" in r.getMessage()]
    assert len(warned) == 1


def test_row_field_owner() -> None:
    field = RowField("other", lambda row: None)
    check_row_field(field, "other")
    with pytest.raises(PointError):
        check_row_field(field, "homebox-ext")
    with pytest.raises(PointError):
        check_row_field({"id": "other"}, "other")


def test_forget(client, fake) -> None:
    client.tree()
    client.item(ITEM["Hammer"])
    before = len(fake.gets)
    client.forget()
    client.item(ITEM["Hammer"])
    assert len(fake.gets) == before + 3


@pytest.mark.parametrize(
    "read",
    [
        lambda client: client.tree(),
        lambda client: client.find("label"),
        lambda client: client.item(ITEM["Hammer"]),
        lambda client: client.items("location", LOC["Pegboard"]),
    ],
    ids=["tree", "find", "item", "items"],
)
def test_forget_during_a_read_keeps_nothing_old(client, fake, monkeypatch, read) -> None:
    """A writer forgets while a read is still waiting for Homebox: the next read asks again."""
    upstream = client._upstream
    real = upstream.get_json

    def overtaken(path, params=()):
        answer = real(path, params)
        client.forget()
        return answer

    monkeypatch.setattr(upstream, "get_json", overtaken)
    read(client)
    monkeypatch.setattr(upstream, "get_json", real)
    before = len(fake.gets)
    read(client)
    first = len(fake.gets) - before
    client.forget()
    before = len(fake.gets)
    read(client)
    assert first == len(fake.gets) - before > 0


def test_request(client, fake) -> None:
    assert client.request("GET", "/locations").json()
    assert fake.writes == []


def test_status(client, fake, tmp_path) -> None:
    status = client.status()
    assert status == {
        "configured": True,
        "setup": None,
        "url": "ok",
        "token_file": str(tmp_path / "cred"),
        "credential": "token",
        "shared": False,
        "reachable": True,
        "error": None,
        "places": 10,
    }
    (tmp_path / "cred").chmod(0o644)
    fake.fail = "down"
    status = client.status()
    assert (status["shared"], status["reachable"], status["places"]) == (True, False, 10)
    assert status["error"] == "homebox unreachable"
    (tmp_path / "cred").write_text("")
    status = client.status()
    assert (status["configured"], status["credential"], status["reachable"]) == (
        False,
        "empty",
        None,
    )


def test_not_configured(tmp_path) -> None:
    client = HomeboxClient(settings={}, cache_dir=tmp_path, log=logging.getLogger(LOGGER))
    tree = client.tree()
    assert (tree["configured"], tree["ok"], tree["tree"]) == (False, False, [])
    assert tree["setup"]["missing"] == ["url", "token_file"]
    for call in (
        lambda: client.find("a"),
        lambda: client.place(UNKNOWN),
        lambda: client.items("location", UNKNOWN),
        lambda: client.item(UNKNOWN),
        lambda: client.photo(UNKNOWN, "thumb"),
        lambda: client.request("GET", "/items"),
    ):
        assert fails(call, "not_configured").extra == {"missing": ["url", "token_file"]}
    assert client.status()["credential"] == "missing"
    assert set(client.sweep()) == {"removed", "bytes"}


@pytest.mark.parametrize("login", [False, True])
def test_secrets_never_come_out(make, fake, caplog, login: bool) -> None:
    caplog.set_level(logging.DEBUG)
    client = make(login=login)
    seen: list[object] = [client.tree(), client.status(), client.find("label")]
    seen += [client.item(ITEM["Hammer"]), client.items("location", LOC["Bookcase"]), client]
    for mode in ("auth", "down", "redirect", "notjson"):
        fake.fail = mode
        client.forget()
        seen += [client.tree(), client.status()]
        for call in (lambda: client.item(ITEM["Spare box"]), lambda: client.find("a")):
            with pytest.raises(HomeboxError) as caught:
                call()
            seen += [caught.value, caught.value.extra]
    text = repr(seen) + caplog.text + " ".join(str(value) for value in seen)
    secrets = [fake.token, fake.email, fake.password, *fake.issued]
    assert not [secret for secret in secrets if secret in text]
    assert fake.writes == []


def test_a_thumbnail_too_large_gives_way_to_the_next(client, monkeypatch) -> None:
    asked: list[str] = []

    def get(item_id, attachment_id, *, fetch, cap):
        asked.append(attachment_id)
        if len(asked) == 1:
            raise HomeboxError("too_large", "image too large")
        return b"picture", "image/png"

    monkeypatch.setattr(client._photos(), "get", get)
    assert client.photo(ITEM["Pen markers"], "thumb") == (b"picture", "image/png")
    assert len(asked) == 2 and asked[0] != asked[1]
    asked.clear()
    fails(lambda: client.photo(ITEM["Pen markers"], "0"), "too_large")
    assert len(asked) == 1
