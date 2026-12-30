"""The routes and the command of a real server process, against the stand-in Homebox."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from orberad.testing import plugins, web

import ext
from conftest import ROOT
from fake_homebox import ITEM, LOC, PNG, FakeHomebox

READS = (
    "/api/x/homebox/tree",
    "/api/x/homebox/find?q=label",
    f"/api/x/homebox/places/{LOC['Pegboard']}",
    f"/api/x/homebox/items?type=location&id={LOC['Pegboard']}",
    f"/api/x/homebox/items/{ITEM['Label maker']}",
    f"/api/x/homebox/items/{ITEM['Pen markers']}/photo?which=0",
)


@pytest.fixture
def fake() -> Iterator[FakeHomebox]:
    found = FakeHomebox()
    yield found
    found.close()


def configure(orberad_home: Path, url: str, token_file: Path) -> None:
    directory = orberad_home / "config"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "config.toml").write_text(
        f"[plugins.homebox]\nurl = {json.dumps(url)}\ntoken_file = {json.dumps(str(token_file))}\n"
    )


def with_plugins(home: Path, tmp_path: Path) -> None:
    """Both plugins in `[plugins] paths` of the home, as a person would set them up."""
    plugins.home_with([ROOT, ext.tree(tmp_path)], home)


@contextmanager
def serving(tmp_path: Path) -> Iterator[tuple[web.ServerProcess, web.HttpSession]]:
    with_plugins(Path(os.environ["ORBERAD_HOME"]), tmp_path)
    with web.ServerProcess() as server:
        yield server, web.pair(server.url, server.pair_link)


def secrets_of(fake: FakeHomebox) -> list[str]:
    return [fake.token, fake.password, fake.email, *fake.issued]


def assert_secret_free(fake: FakeHomebox, texts: list[str]) -> None:
    for secret in secrets_of(fake):
        assert not [t for t in texts if secret in t]


@pytest.mark.parametrize("credential", ["token", "login"])
def test_every_read(credential: str, fake: FakeHomebox, isolated: Path, tmp_path: Path) -> None:
    write = fake.write_token if credential == "token" else fake.write_login
    configure(isolated, fake.url, write(tmp_path / "credentials"))
    seen: list[str] = []
    with serving(tmp_path) as (server, session):

        def get(path: str) -> Any:
            reply = session.get(path)
            assert reply.status == 200, (path, reply.body)
            seen.append(reply.body.decode())
            return reply.json()

        tree = get("/api/x/homebox/tree")
        assert tree["configured"] and tree["ok"] and not tree["stale"]
        assert [n["name"] for n in tree["tree"]] == ["Upstairs", "Storeroom"]
        found = get("/api/x/homebox/find?q=label")
        iron = next(r for r in found["results"] if r["name"] == "Label maker")
        assert iron["x"] == {"homebox-ext": {"where": "In Studio"}}
        assert iron["path"] == ["Storeroom", "Pegboard"]
        place = get(READS[2])
        assert [c["name"] for c in place["children"]] == ["Parts bin"]
        page = get(READS[3])
        assert "Spare box" in [i["name"] for i in page["items"]]
        assert get(READS[4])["x"]["homebox-ext"]["where"] == "In Studio"
        photo = session.get(READS[5])
        assert (photo.status, photo.headers["content-type"]) == (200, "image/png")
        assert photo.body == PNG
        logs = server.logs
    assert fake.writes == []
    assert fake.logins == (1 if credential == "login" else 0)
    assert_secret_free(fake, [*seen, logs])


def test_a_viewer_device_is_refused(fake: FakeHomebox, isolated: Path, tmp_path: Path) -> None:
    configure(isolated, fake.url, fake.write_token(tmp_path / "credentials"))
    with serving(tmp_path) as (server, owner):
        made = owner.post("/api/pair", {"via": "click", "viewer": True})
        assert made.status == 200, made.body
        viewer = web.pair(server.url, made.json()["link"])
        for path in READS:
            reply = viewer.get(path)
            assert (reply.status, reply.json()["code"]) == (403, "viewer"), path
    assert fake.gets == []


def test_the_web_cannot_change_where_the_credentials_go(
    fake: FakeHomebox, isolated: Path, tmp_path: Path
) -> None:
    configure(isolated, fake.url, fake.write_token(tmp_path / "credentials"))
    with serving(tmp_path) as (server, session):

        def save(values: dict[str, Any]) -> web.Reply:
            body = {"owner": "homebox", "values": values, "via": "click"}
            return session.post("/api/settings", body)

        schemas = session.get("/api/settings/schema").json()["schemas"]
        (mine,) = [s for s in schemas if s["owner"] == "homebox"]
        marked = {n for n, rule in mine["schema"]["properties"].items() if rule.get("x-file-only")}
        assert marked == {"url", "token_file"}
        before = session.get("/api/settings").json()["values"]["homebox"]
        assert before["url"] == fake.url
        for name, value in (("url", "http://192.0.2.10"), ("token_file", "/etc/hostname")):
            reply = save({name: value})
            assert (reply.status, reply.json()["code"]) == (400, "bad_request")
            assert reply.json()["error"] == f"{name} can only be changed in the config file"
        assert session.get("/api/settings").json()["values"]["homebox"] == before
        assert save({"timeout_s": 5, "cache_mb": 50}).status == 200
        after = session.get("/api/settings").json()["values"]["homebox"]
        assert (after["timeout_s"], after["cache_mb"]) == (5, 50)
        logs = server.logs
    assert_secret_free(fake, [logs])


def test_not_set_up(tmp_path: Path) -> None:
    with serving(tmp_path) as (_, session):
        tree = session.get(READS[0]).json()
        assert tree["configured"] is False
        assert tree["setup"]["missing"] == ["url", "token_file"]
        for path in READS[1:]:
            reply = session.get(path)
            assert (reply.status, reply.json()["code"]) == (503, "not_configured"), path


def test_homebox_down(fake: FakeHomebox, isolated: Path, tmp_path: Path) -> None:
    configure(isolated, fake.url, fake.write_token(tmp_path / "credentials"))
    with serving(tmp_path) as (server, session):
        assert session.get(READS[0]).json()["ok"]
        fake.fail = "down"
        stale = session.get("/api/x/homebox/tree?fresh=1").json()
        assert (stale["ok"], stale["stale"], stale["error"]) == (True, True, "homebox unreachable")
        assert stale["tree"] and stale["at"]
        found = session.get(READS[1]).json()
        assert (found["ok"], found["degraded"]) == (False, True)
        for path in (READS[3], READS[4], READS[5]):
            reply = session.get(path)
            assert (reply.status, reply.json()["code"]) == (502, "homebox_unreachable"), path
        logs = server.logs
    assert fake.writes == []
    assert_secret_free(fake, [logs])


def test_an_upstream_status_is_passed_on_beside_our_own(
    fake: FakeHomebox, isolated: Path, tmp_path: Path
) -> None:
    configure(isolated, f"{fake.url}/nowhere", fake.write_token(tmp_path / "credentials"))
    with serving(tmp_path) as (_, session):
        reply = session.get(READS[1])
        assert reply.status == 502
        assert reply.json()["code"] == "homebox_error"
        assert reply.json()["upstream_status"] == 404


def test_the_command_works_inside_an_agent(
    fake: FakeHomebox, isolated: Path, tmp_path: Path
) -> None:
    configure(isolated, fake.url, fake.write_token(tmp_path / "credentials"))
    with_plugins(isolated, tmp_path)
    env = {**os.environ, "ORBERAD_AGENT": "box1/claude-aaaaa"}
    command = [sys.executable, "-P", "-m", "orberad", "homebox", "find", "label", "--json"]
    run = subprocess.run(command, check=False, env=env, capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    names = [r["name"] for r in json.loads(run.stdout)["results"]]
    assert "Label maker" in names
    assert fake.writes == []
    assert_secret_free(fake, [run.stdout, run.stderr])
