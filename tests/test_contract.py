"""Booted with core in this process: what the plugin declares, and how another plugin extends it."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from agentctl_core import builtin
from agentctl_core.harness import registry
from agentctl_core.kernel.boot import Booted, boot
from agentctl_core.kernel.config import Config
from agentctl_core.kernel.paths import Paths
from agentctl_core.testing import plugins

from actl_homebox import contributor
from actl_homebox.points import RowField
from ext import CONTRIBUTOR as EXT

TREE = Path(__file__).resolve().parent.parent
ROUTES = {
    "/api/x/homebox/tree": "homebox-read",
    "/api/x/homebox/find": "homebox-read",
    "/api/x/homebox/places/{id}": "homebox-read",
    "/api/x/homebox/items": "homebox-read",
    "/api/x/homebox/items/{id}": "homebox-read",
    "/api/x/homebox/items/{id}/photo": "homebox-photo",
}


@pytest.fixture(autouse=True)
def _clean_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(registry, "_installed", {})


def booted(extra: Sequence[Any], config: dict | None = None) -> Booted:
    made = Config(config)
    return boot(
        builtin.contributors(config=made, env={}, extra=extra),
        paths=Paths.from_env(),
        config=made,
        disabled=builtin.disabled_owners(made),
    )


def report(found: Booted) -> dict[str, tuple[str, str]]:
    return {e.id: (e.status, e.reason) for e in found.report}


def test_core_finds_nothing_wrong_with_it() -> None:
    assert plugins.contract(TREE) == []


def test_what_the_plugin_declares() -> None:
    found = booted([contributor])
    assert report(found)["homebox"] == ("ok", "")
    items = found.points.items

    routes = [r for r in items("core.routes") if r.path.startswith("/api/x/homebox")]
    assert {r.path: r.policy.rate for r in routes} == ROUTES
    assert len(routes) == 6
    for route in routes:
        assert route.method == "GET"
        assert route.policy.role == "owner"
        assert route.policy.own_rate

    assert found.services.version("homebox.client") == "1.0"
    command = next(c for c in items("core.cli") if c.name == "homebox")
    assert command.target == "actl_homebox.cli:Command"
    assert command.inside_agent == "allow"
    bundle = next(a for a in items("core.assets") if a.owner == "homebox")
    assert (bundle.surface, bundle.entries, bundle.css) == ("app", ("entry.js",), ("homebox.css",))
    schema = next(s for s in items("core.settings") if s.owner == "homebox")
    assert schema.scope == "server"
    properties = schema.schema["properties"]
    assert set(properties) == {"url", "token_file", "timeout_s", "cache_mb"}
    file_only = {n for n, rule in properties.items() if rule.get("x-file-only")}
    assert file_only == {"url", "token_file"}
    rates = {c.name: c.per_minute for c in items("core.rate_limits")}
    assert (rates["homebox-read"], rates["homebox-photo"]) == (120, 480)
    worker = next(w for w in items("core.workers") if w.id == "homebox.photo-sweep")
    assert (worker.every, worker.when) == (3600.0, "always")
    assert "homebox.row_fields" in found.points.defined()
    assert not [t for t in items("core.mcp_tools") if t.name.startswith("homebox")]
    assert not [a for a in items("core.agent_actions") if a.id.startswith("homebox")]


def test_booting_writes_nothing() -> None:
    paths = Paths.from_env()
    booted([contributor])
    assert not (paths.cache_dir / "plugins" / "homebox").exists()


@pytest.mark.parametrize("order", [(contributor, EXT), (EXT, contributor)])
def test_an_adapter_registers_in_either_order(order: tuple) -> None:
    found = booted(order)
    assert report(found)["homebox"][0] == report(found)["homebox-ext"][0] == "ok"
    assert [f.id for f in found.points.items("homebox.row_fields")] == ["homebox-ext"]


def test_a_row_field_under_another_name_fails_only_its_plugin() -> None:
    class Impostor:
        id = owner = "homebox-other"
        requires = ("homebox",)

        def register(self, api: Any) -> None:
            field = RowField("homebox-ext", lambda row: None)
            api.points.contribute("homebox.row_fields", field)

    found = booted([contributor, Impostor()])
    assert report(found)["homebox"][0] == "ok"
    assert report(found)["homebox-other"][0] == "failed"
    assert found.points.items("homebox.row_fields") == ()


def test_without_the_entry_nothing_of_it_exists() -> None:
    found = booted([])
    items = found.points.items
    assert "homebox.row_fields" not in found.points.defined()
    assert found.services.version("homebox.client") is None
    assert not [r for r in items("core.routes") if "homebox" in r.path]
    assert not [c for c in items("core.cli") if c.name == "homebox"]
    assert not [a for a in items("core.assets") if a.owner == "homebox"]


def test_disabled_takes_its_adapter_with_it() -> None:
    found = booted([contributor, EXT], {"plugins": {"disabled": ["homebox"]}})
    assert report(found)["homebox"][0] == "skipped"
    status, reason = report(found)["homebox-ext"]
    assert status == "skipped"
    assert "requires homebox, which is disabled" in reason
