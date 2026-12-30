"""The Homebox plugin of agentctl-core: your inventory as a page and a command, read only.

`register` only declares things. It runs in trial boots and in every command, so it writes
nothing, opens no connection and starts no process.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from agentctl_core.kernel.contrib import (
    AssetBundle,
    CliCommand,
    Policy,
    RateCategory,
    Route,
    SettingsSchema,
    Worker,
)
from agentctl_core.kernel.lazy import lazy

from actl_homebox.client import HomeboxClient
from actl_homebox.points import RowField, check_row_field

__version__ = "0.1.0"

SWEEP_EVERY_S = 3600.0
# The bare /api/x/homebox cannot be a plugin route, so the tree has a path of its own.
ROUTES = (
    ("/api/x/homebox/tree", "tree", "homebox-read", "the places with their counts"),
    ("/api/x/homebox/find", "find", "homebox-read", "search items and places"),
    ("/api/x/homebox/places/{id}", "place", "homebox-read", "one place and its sub-places"),
    ("/api/x/homebox/items", "items", "homebox-read", "the items of a place or an item"),
    ("/api/x/homebox/items/{id}", "item", "homebox-read", "one item"),
    ("/api/x/homebox/items/{id}/photo", "photo", "homebox-photo", "a picture of an item"),
)

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "url": {
            "type": "string",
            "default": "",
            "x-restart": True,
            "x-file-only": True,
            "description": "Address of your Homebox, e.g. http://homebox.example.com:7745",
        },
        "token_file": {
            "type": "string",
            "default": "",
            "x-restart": True,
            "x-file-only": True,
            "description": "File with an API token, or EMAIL= and PASSWORD= lines (mode 600)",
        },
        "timeout_s": {
            "type": "number",
            "default": 8,
            "minimum": 1,
            "maximum": 30,
            "x-restart": True,
            "description": "Seconds to wait for Homebox",
        },
        "cache_mb": {
            "type": "number",
            "default": 200,
            "minimum": 10,
            "maximum": 5000,
            "x-restart": True,
            "description": "Room for the pictures kept on disk, in megabytes",
        },
    },
}


class _Contributor:
    id = "homebox"
    owner = "homebox"
    requires: tuple[str, ...] = ()
    optional: tuple[str, ...] = ()

    def register(self, api: Any) -> None:
        api.points.define(
            "homebox.row_fields",
            RowField,
            key="id",
            validate=check_row_field,
            doc="extra data another plugin adds to result rows, under row.x.<its id>",
        )
        client = HomeboxClient(
            settings=api.settings,
            cache_dir=api.paths.cache_dir / "plugins" / "homebox",
            log=api.log,
            clock=api.clock,
        )
        api.services.provide("homebox.client", client, version="1.0")
        api.on_ready(
            lambda booted: client.set_row_fields(booted.points.items("homebox.row_fields"))
        )
        add = api.points.contribute
        add("core.settings", SettingsSchema("homebox", "server", SCHEMA))
        add("core.rate_limits", RateCategory("homebox-read", 120))
        add("core.rate_limits", RateCategory("homebox-photo", 480))
        for path, handler, rate, doc in ROUTES:
            target = lazy(f"actl_homebox.routes:{handler}")
            policy = Policy(role="owner", rate=rate, own_rate=True)
            add("core.routes", Route("GET", path, target, policy, doc))
        add(
            "core.cli",
            CliCommand(
                "homebox",
                "your Homebox inventory: places, search, items (read only)",
                "actl_homebox.cli:Command",
                inside_agent="allow",
            ),
        )
        add(
            "core.assets",
            AssetBundle(
                "homebox",
                str(Path(__file__).parent / "static"),
                entries=("entry.js",),
                surface="app",
                css=("homebox.css",),
            ),
        )
        add(
            "core.workers",
            Worker(
                "homebox.photo-sweep",
                run=lambda stop: client.sweep(),
                every=SWEEP_EVERY_S,
                when="always",
            ),
        )


contributor = _Contributor()
