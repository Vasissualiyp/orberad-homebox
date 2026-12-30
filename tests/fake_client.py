"""A stand-in for the `homebox.client` service with canned, synthetic answers."""

from __future__ import annotations

import copy
import uuid
from typing import Any

from orberad_homebox.errors import HomeboxError


def ident(name: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"https://example.com/{name}"))


STOREROOM, BENCH, IRON, TOOLBOX = (ident(n) for n in ("storeroom", "bench", "iron", "toolbox"))
PICTURE = b"\x89PNG\r\n\x1a\n" + b"synthetic"
SETUP = {"missing": ["url", "token_file"], "text": "Set url and token_file."}
NOT_SET_UP = "Homebox is not set up: set url and token_file in [plugins.homebox] of config.toml"


def _node(node_id: str, name: str, count: int, inside: int, children: list) -> dict:
    return {"id": node_id, "name": name, "count": count, "inside": inside, "children": children}


def _row(kind: str, row_id: str, name: str, path: list[str], **extra: Any) -> dict:
    row = {
        "type": kind,
        "id": row_id,
        "name": name,
        "quantity": None,
        "path": path,
        "chain": [row_id],
        "chain_names": [name],
        "count": None,
        "inside": None,
        "img": False,
        "x": {},
    }
    return {**row, **extra}


ANSWERS: dict[str, Any] = {
    "tree": {
        "configured": True,
        "setup": None,
        "ok": True,
        "error": None,
        "stale": False,
        "at": "2030-01-02T03:04:05Z",
        "tree": [_node(STOREROOM, "Storeroom", 0, 1, [_node(BENCH, "Pegboard", 1, 0, [])])],
    },
    "find": {
        "q": "label",
        "ok": True,
        "degraded": False,
        "error": None,
        "results": [
            _row("item", IRON, "Label maker", ["Storeroom", "Pegboard"], quantity=3),
            _row("location", BENCH, "Pegboard", ["Storeroom", "Pegboard"], count=1, inside=0),
        ],
    },
    "place": {
        "row": _row("location", STOREROOM, "Storeroom", ["Storeroom"], count=0, inside=1),
        "children": [
            {"id": BENCH, "name": "Pegboard", "count": 1, "inside": 0, "has_children": False}
        ],
    },
    "items": {
        "container": {"type": "location", "id": BENCH, "name": "Pegboard", "path": ["Storeroom"]},
        "page": 1,
        "size": 24,
        "total": 2,
        "pages": 1,
        "q": None,
        "stale": False,
        "items": [
            {
                "id": IRON,
                "name": "Label maker",
                "desc": "",
                "qty": 1,
                "tags": ["tools", "electric"],
                "img": True,
                "in": "Parts bin",
                "updated": None,
            },
            {
                "id": TOOLBOX,
                "name": "Spare box\x1b[31m",
                "desc": "",
                "qty": None,
                "tags": [],
                "img": False,
                "in": None,
                "updated": None,
            },
        ],
    },
    "item": {
        "id": IRON,
        "name": "Label maker",
        "description": "Temperature controlled.\nSpare tips in the lid.",
        "qty": 1,
        "tags": ["tools"],
        "location": {"id": BENCH, "name": "Pegboard"},
        "parent": {"id": TOOLBOX, "name": "Spare box"},
        "path": ["Storeroom", "Pegboard", "Spare box"],
        "chain": [IRON, TOOLBOX, BENCH, STOREROOM],
        "notes": "Borrowed once.",
        "photos": 2,
        "img": True,
        "updated": "2030-01-02",
        "x": {},
    },
    "status": {
        "configured": True,
        "setup": None,
        "url": "ok",
        "token_file": "/example/credentials",
        "credential": "token",
        "shared": False,
        "reachable": True,
        "error": None,
        "places": 2,
    },
}


class FakeClient:
    """Set `error` to make the reads raise it, `answers` to change what they say."""

    version = "1.0"

    def __init__(self) -> None:
        self.answers = copy.deepcopy(ANSWERS)
        self.calls: list[tuple] = []
        self.error: HomeboxError | None = None
        self.configured = True

    def _read(self, *call: Any) -> Any:
        self.calls.append(call)
        if not self.configured:
            raise HomeboxError("not_configured", NOT_SET_UP, missing=list(SETUP["missing"]))
        if self.error:
            raise self.error
        return copy.deepcopy(self.answers.get(call[0]))

    def set_row_fields(self, fields: list) -> None:
        self.calls.append(("set_row_fields", list(fields)))

    def setup(self) -> dict | None:
        self.calls.append(("setup",))
        return None if self.configured else dict(SETUP)

    def tree(self, *, fresh: bool = False) -> dict:
        self.calls.append(("tree", fresh))
        if not self.configured:
            empty = {"configured": False, "setup": dict(SETUP), "ok": False, "at": None}
            return {**empty, "error": None, "stale": False, "tree": []}
        return copy.deepcopy(self.answers["tree"])

    def find(self, q: str) -> dict:
        return self._read("find", q)

    def place(self, location_id: str) -> dict:
        return self._read("place", location_id)

    def items(
        self,
        kind: str,
        container_id: str,
        *,
        page: int = 1,
        size: int = 24,
        q: str | None = None,
        fresh: bool = False,
    ) -> dict:
        return self._read("items", kind, container_id, page, size, q, fresh)

    def item(self, item_id: str) -> dict:
        return self._read("item", item_id)

    def photo(self, item_id: str, which: str) -> tuple[bytes, str]:
        self._read("photo", item_id, which)
        return PICTURE, "image/png"

    def request(self, method: str, path: str, **kwargs: Any) -> Any:
        return self._read("request", method, path, kwargs)

    def forget(self) -> None:
        self.calls.append(("forget",))

    def status(self) -> dict:
        self.calls.append(("status",))
        return copy.deepcopy(self.answers["status"])

    def sweep(self) -> dict:
        self.calls.append(("sweep",))
        return {"removed": 0, "bytes": 0}
