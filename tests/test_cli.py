"""`actl homebox` through core's command line, against a fake client."""

from __future__ import annotations

import io
import json
from types import SimpleNamespace

import pytest
from agentctl_core.cli import main
from agentctl_core.kernel.config import Config
from agentctl_core.kernel.contrib import CliCommand
from agentctl_core.kernel.services import Services

from actl_homebox.errors import CODES, HomeboxError
from fake_client import BENCH, IRON, STOREROOM, TOOLBOX, FakeClient

COMMAND = CliCommand("homebox", "inventory", "actl_homebox.cli:Command", inside_agent="allow")


@pytest.fixture
def client():
    return FakeClient()


@pytest.fixture
def run(client, capsys):
    """run(*argv) -> (exit status, stdout, stderr)."""

    def go(*argv):
        services = Services()
        services.provide("homebox.client", client, version="1.0", owner="homebox")
        booted = SimpleNamespace(
            points=SimpleNamespace(items=lambda _name: [COMMAND]),
            services=services,
            config=Config({}),
        )
        out, err = io.StringIO(), io.StringIO()
        status = main.run(["homebox", *argv], booted, out, err)
        return status, out.getvalue(), err.getvalue() + capsys.readouterr().err

    return go


@pytest.mark.parametrize("argv", [(), ("ls",)])
def test_ls_prints_the_tree(run, client, argv):
    status, out, _ = run(*argv)
    assert status == 0
    assert out == "Storeroom  (0 items, 1 inside)\n  Pegboard  (1 item, 0 inside)\n"
    assert client.calls == [("tree", False)]


def test_ls_fresh_and_json(run, client):
    status, out, _ = run("ls", "--fresh", "--json")
    assert status == 0
    assert json.loads(out) == client.answers["tree"]
    assert client.calls == [("tree", True)]


def test_ls_stale_and_empty(run, client):
    client.answers["tree"].update(stale=True, ok=False, error="homebox unreachable")
    status, out, _ = run("ls")
    assert status == 0
    assert out.splitlines()[0] == "(saved at 2030-01-02T03:04:05Z: homebox unreachable)"
    client.answers["tree"].update(stale=False, tree=[])
    assert run("ls")[:2] == (1, "(no places: homebox unreachable)\n")
    client.answers["tree"].update(ok=True, error=None)
    assert run("ls")[:2] == (0, "(no places)\n")


def test_find(run, client):
    status, out, _ = run("find", "label")
    assert status == 0
    assert out.splitlines() == [
        "1. Label maker  [item ×3]  Storeroom › Pegboard",
        "2. Pegboard  [place]  Storeroom › Pegboard",
    ]
    assert json.loads(run("find", "label", "--json")[1]) == client.answers["find"]


def test_find_nothing_and_degraded(run, client):
    client.answers["find"].update(results=[], degraded=True, error="homebox unreachable")
    assert run("find", "label")[1].splitlines() == [
        "(only place names were searched: homebox unreachable)",
        'no match for "label"',
    ]


def test_show_chooses_a_place_or_an_item(run, client):
    status, out, _ = run("show", STOREROOM)
    assert status == 0
    assert out.splitlines() == [
        "Storeroom",
        "Storeroom",
        "0 items, 1 inside",
        "  Pegboard  (1 item, 0 inside)",
    ]
    assert client.calls[-1] == ("place", STOREROOM)
    run("show", BENCH)  # a place below the top level
    assert client.calls[-1] == ("place", BENCH)
    assert run("show", IRON)[0] == 0
    assert client.calls[-1] == ("item", IRON)


def test_show_with_a_type_skips_the_tree(run, client):
    assert (
        json.loads(run("show", STOREROOM, "--type", "location", "--json")[1])
        == (client.answers["place"])
    )
    assert json.loads(run("show", IRON, "--type", "item", "--json")[1]) == client.answers["item"]
    assert client.calls == [("place", STOREROOM), ("item", IRON)]


def test_items(run, client):
    status, out, _ = run("items", "location", BENCH)
    assert status == 0
    assert out.splitlines() == [
        "Storeroom › Pegboard  2 items  page 1/1",
        "  Label maker  ×1  tools, electric  photo  in Parts bin",
        "  Spare box  -  -  -",
    ]
    assert client.calls == [("items", "location", BENCH, 1, 24, None, False)]


def test_items_options_saved_copy_and_json(run, client):
    client.answers["items"]["stale"] = True
    client.answers["items"]["container"] = {
        "type": "item",
        "id": TOOLBOX,
        "name": "Spare box",
        "path": ["Storeroom", "Pegboard"],
    }
    argv = ("items", "item", TOOLBOX, "--page", "2", "--size", "5", "--q", "iron")
    assert run(*argv)[1].splitlines()[0] == (
        "Storeroom › Pegboard › Spare box  2 items  page 1/1  (saved copy)"
    )
    assert client.calls[-1] == ("items", "item", TOOLBOX, 2, 5, "iron", False)
    client.answers["items"]["container"]["path"].append("Spare box")  # named once all the same
    assert run(*argv)[1].startswith("Storeroom › Pegboard › Spare box  2 items")
    assert json.loads(run(*argv, "--json")[1]) == client.answers["items"]


def test_item(run, client):
    status, out, _ = run("item", IRON)
    assert status == 0
    assert out.splitlines() == [
        "Label maker  ×1",
        "Storeroom › Pegboard › Spare box",
        "inside: Spare box",
        "tags: tools",
        "description:",
        "  Temperature controlled.",
        "  Spare tips in the lid.",
        "notes:",
        "  Borrowed once.",
        "photos: 2",
        "updated: 2030-01-02",
    ]
    assert json.loads(run("item", IRON, "--json")[1]) == client.answers["item"]


def test_status_ok(run, client):
    status, out, _ = run("status")
    assert status == 0
    assert out.splitlines() == [
        "url: ok",
        "credentials: token",
        "Homebox: reachable",
        "places: 2",
    ]
    assert json.loads(run("status", "--json")[1]) == client.answers["status"]


def test_status_unreachable_and_readable_by_others(run, client):
    client.answers["status"].update(
        reachable=False, error="homebox unreachable", shared=True, places=None
    )
    status, out, _ = run("status")
    assert status == 1
    warning = "warning: other users can read the credential file: chmod 600 /example/credentials"
    assert warning in out
    assert "Homebox: homebox unreachable" in out
    assert "places: not known" in out
    assert run("status", "--json")[0] == 1


@pytest.mark.parametrize("state", ["missing", "invalid"])
def test_status_not_set_up(run, client, state):
    client.answers["status"].update(
        configured=False,
        setup={"missing": ["url"], "text": "Set the url."},
        url=state,
        credential="missing",
        reachable=None,
        places=None,
    )
    status, out, _ = run("status")
    assert status == 2
    assert out.splitlines() == [
        f"url: {state}",
        "credentials: missing",
        "Homebox: not checked",
        "places: not known",
        "Set the url.",
    ]
    assert run("status", "--json")[0] == 2


@pytest.mark.parametrize(
    "argv",
    [
        ("ls",),
        ("find", "label"),
        ("show", IRON),
        ("show", IRON, "--type", "item"),
        ("items", "location", BENCH),
        ("item", IRON),
    ],
)
def test_reads_when_not_set_up(run, client, argv):
    client.configured = False
    status, out, err = run(*argv, "--json")
    assert (status, out) == (2, "")
    body = json.loads(err)
    assert body["code"] == "not_configured"
    assert body["error"].startswith("Homebox is not set up: ")
    assert body["missing"] == ["url", "token_file"]


@pytest.mark.parametrize("code", sorted(CODES))
def test_exit_status_follows_the_code(run, client, code):
    client.error = HomeboxError(code, "fixed text")
    status, out, err = run("item", IRON)
    assert (status, out) == (CODES[code][1], "")
    assert err == "actl: fixed text\n"


@pytest.mark.parametrize("argv", [("show", "x"), ("items", "item", "x"), ("item", "../x")])
def test_bad_ids_are_refused_before_any_call(run, client, argv):
    status, _, err = run(*argv)
    assert (status, err) == (2, "actl: bad id\n")
    assert client.calls == []


def test_allowed_inside_an_agent(run, monkeypatch):
    monkeypatch.setenv("ACTL_AGENT", "a1")
    for argv in (("ls",), ("find", "label"), ("item", IRON), ("status",)):
        assert run(*argv)[0] == 0
