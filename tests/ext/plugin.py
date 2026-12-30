"""An adapter as another plugin would write it: one row field on the server, one badge and one
action in the browser. `tests/ext/__init__.py` writes it out as a plugin tree of its own."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from agentctl_core.kernel.contrib import AssetBundle

from actl_homebox.points import RowField

STATIC = Path(__file__).resolve().parent / "static"


def where(row: dict) -> dict | None:
    return {"where": "In Studio"} if row["name"] == "Label maker" else None


class Plugin:
    id = "homebox-ext"
    owner = "homebox-ext"
    requires = ("homebox",)

    def register(self, api: Any) -> None:
        api.points.contribute("homebox.row_fields", RowField("homebox-ext", where))
        bundle = AssetBundle(self.owner, str(STATIC), entries=("ext.js",), surface="app")
        api.points.contribute("core.assets", bundle)
