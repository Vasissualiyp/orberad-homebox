"""Stand-ins for the browser tests of the page: canned answers on the plugin's real paths, the
plugin's real static files, and a second plugin that adds a badge and an action to rows."""

from __future__ import annotations

import math
import struct
import uuid
import zlib
from pathlib import Path
from typing import Any

from agentctl_core.kernel.contrib import AssetBundle, Policy, Route
from agentctl_core.web.http import HttpError, Response

STATIC = Path(__file__).resolve().parents[2] / "src" / "actl_homebox" / "static"
NAMESPACE = uuid.UUID("6f1c2d3e-4a5b-4c6d-8e7f-001122334455")
MARKUP = "Spare fuse <b>5A</b>"
SAVED_AT = "2030-01-02T03:04:05Z"


def ident(name: str) -> str:
    return str(uuid.uuid5(NAMESPACE, name))


# name -> (parent, own item count)
PLACES: dict[str, tuple[str | None, int]] = {
    "Upstairs": (None, 0),
    "Sunroom": ("Upstairs", 0),
    "Bookcase": ("Sunroom", 6),
    "Box A1": ("Bookcase", 12),
    "Larder": ("Upstairs", 0),
    "Tin 4": ("Larder", 1),
    "Storeroom": (None, 0),
    "Pegboard": ("Storeroom", 2),
    "Parts bin": ("Pegboard", 35),
    "Mezzanine": ("Storeroom", 0),
}
# name -> (place, quantity, containing item)
ITEMS: dict[str, tuple[str, int, str | None]] = {
    "Label maker": ("Pegboard", 1, None),
    "Spare box": ("Pegboard", 1, None),
    "Hammer": ("Pegboard", 1, "Spare box"),
    "Tape measure": ("Pegboard", 1, "Spare box"),
    "Label tape": ("Parts bin", 3, None),
    MARKUP: ("Parts bin", 2, None),
    **{f"Bolt M{n}": ("Parts bin", 1, None) for n in range(1, 31)},
    "Pen markers": ("Tin 4", 1, None),
    "Tea cups": ("Bookcase", 6, None),
    "Batteries AA": ("Box A1", 12, None),
}
PHOTOS = {"Pen markers": 2, "Label maker": 1}


def png(colour: tuple[int, int, int], side: int = 64) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    rows = b""
    for y in range(side):
        shade = [bytes(colour) if (x // 16 + y // 16) % 2 else b"\xee\xee\xee" for x in range(side)]
        rows += b"\x00" + b"".join(shade)
    head = struct.pack(">IIBBBBB", side, side, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", head)
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def line(place: str | None) -> list[str]:
    """A place and everything above it, the place first."""
    found = []
    while place:
        found.append(place)
        place = PLACES[place][0]
    return found


def children(place: str | None) -> list[str]:
    return [name for name, (parent, _) in PLACES.items() if parent == place]


def inside(place: str) -> int:
    return sum(PLACES[c][1] + inside(c) for c in children(place))


def node(place: str) -> dict[str, Any]:
    return {
        "id": ident(place),
        "name": place,
        "count": PLACES[place][1],
        "inside": inside(place),
        "children": [node(c) for c in children(place)],
    }


def row(name: str) -> dict[str, Any]:
    if name in PLACES:
        chain = line(name)
        kind, path, quantity = "location", chain[::-1], None
        count, within, img = PLACES[name][1], inside(name), False
    else:
        place, quantity, holder = ITEMS[name]
        chain = [name, *([holder] if holder else []), *line(place)]
        kind, path = "item", chain[1:][::-1]
        count, within, img = None, None, name in PHOTOS
    extra = {"stub": {"text": "In Studio"}} if name == "Label maker" else {}
    return {
        "type": kind,
        "id": ident(name),
        "name": name,
        "quantity": quantity,
        "path": path,
        "chain": [ident(n) for n in chain],
        "chain_names": chain,
        "count": count,
        "inside": within,
        "img": img,
        "x": extra,
    }


def by_id(value: str, table: dict[str, Any]) -> str:
    for name in table:
        if ident(name) == value:
            return name
    raise HttpError(404, "not_found", "not found in Homebox")


class Stub:
    id = "homebox-stub"
    owner = "homebox"

    def __init__(self) -> None:
        self.mode = "ok"

    def register(self, api: Any) -> None:
        for method, path, handler in (
            ("GET", "/api/x/homebox/tree", self.tree),
            ("GET", "/api/x/homebox/find", self.find),
            ("GET", "/api/x/homebox/places/{id}", self.place),
            ("GET", "/api/x/homebox/items", self.items),
            ("GET", "/api/x/homebox/items/{id}", self.item),
            ("GET", "/api/x/homebox/items/{id}/photo", self.photo),
            ("POST", "/api/x/homebox/stub", self.switch),
        ):
            api.points.contribute("core.routes", Route(method, path, handler, Policy(role="owner")))
        bundle = AssetBundle(
            self.owner, str(STATIC), entries=("entry.js",), surface="app", css=("homebox.css",)
        )
        api.points.contribute("core.assets", bundle)

    def switch(self, req: Any) -> dict[str, str]:
        self.mode = req.json["mode"]
        return {"mode": self.mode}

    def ready(self) -> None:
        if self.mode == "setup":
            raise HttpError(503, "not_configured", "Homebox is not set up", missing=["url"])

    def tree(self, req: Any) -> dict[str, Any]:
        setup = self.mode == "setup"
        stale = self.mode == "stale"
        return {
            "configured": not setup,
            "setup": {"missing": ["url"], "text": "url is missing"} if setup else None,
            "ok": not setup,
            "error": "homebox unreachable" if stale else None,
            "stale": stale,
            "at": SAVED_AT,
            "tree": [] if setup else [node(p) for p in children(None)],
        }

    def find(self, req: Any) -> dict[str, Any]:
        self.ready()
        q = (req.arg("q") or "").strip()
        stale = self.mode == "stale"
        names = [*PLACES] if stale else [*ITEMS, *PLACES]
        results = [row(n) for n in names if q.casefold() in n.casefold()][:20]
        return {
            "q": q,
            "ok": not stale,
            "degraded": stale,
            "error": "homebox unreachable" if stale else None,
            "results": results,
        }

    def place(self, req: Any) -> dict[str, Any]:
        self.ready()
        name = by_id(req.params["id"], PLACES)
        subs = [
            {
                **{k: v for k, v in node(c).items() if k != "children"},
                "has_children": bool(children(c)),
            }
            for c in children(name)
        ]
        return {"row": row(name), "children": subs}

    def items(self, req: Any) -> dict[str, Any]:
        self.ready()
        if self.mode == "fail":
            raise HttpError(502, "homebox_unreachable", "homebox unreachable")
        kind, value = req.arg("type"), req.arg("id") or ""
        if kind == "location":
            name = by_id(value, PLACES)
            found = [n for n, (place, _, _) in ITEMS.items() if place == name]
        else:
            name = by_id(value, ITEMS)
            found = [n for n, (_, _, holder) in ITEMS.items() if holder == name]
        q = req.arg("q")
        if q:
            found = [n for n in found if q.casefold() in n.casefold()]
        page, size = int(req.arg("page", "1")), int(req.arg("size", "24"))
        cards = [
            {
                "id": ident(n),
                "name": n,
                "desc": "",
                "qty": ITEMS[n][1],
                "tags": [],
                "img": n in PHOTOS,
                "in": None,
                "updated": SAVED_AT,
            }
            for n in found[(page - 1) * size : page * size]
        ]
        return {
            "container": {"type": kind, "id": value, "name": name, "path": row(name)["path"]},
            "page": page,
            "size": size,
            "total": len(found),
            "pages": max(1, math.ceil(len(found) / size)),
            "q": q,
            "stale": self.mode == "stale",
            "items": cards,
        }

    def item(self, req: Any) -> dict[str, Any]:
        self.ready()
        name = by_id(req.params["id"], ITEMS)
        place, quantity, holder = ITEMS[name]
        base = row(name)
        return {
            "id": base["id"],
            "name": name,
            "description": "Prints on 12 mm tape.\nSecond line." if name in PHOTOS else "",
            "qty": quantity,
            "tags": ["tools", "hand"] if name in PHOTOS else [],
            "location": {"id": ident(place), "name": place},
            "parent": {"id": ident(holder), "name": holder} if holder else None,
            "path": base["path"],
            "chain": base["chain"],
            "notes": "Keep dry." if name in PHOTOS else "",
            "photos": PHOTOS.get(name, 0),
            "img": base["img"],
            "updated": SAVED_AT,
            "x": base["x"],
        }

    def photo(self, req: Any) -> Response:
        name = by_id(req.params["id"], ITEMS)
        if name not in PHOTOS:
            raise HttpError(404, "no_image", "no image")
        second = req.arg("which") == "1"
        body = png((190, 90, 40) if second else (40, 100, 180))
        return Response(status=200, body=body, content_type="image/png")


EXT_ENTRY = """export function register(sdk) {
  sdk.points.contribute('homebox.row_badges', {
    id: 'stub',
    render: (row) => (row.x?.stub ? { text: row.x.stub.text } : null),
  });
  sdk.points.contribute('homebox.row_actions', {
    id: 'stub',
    label: 'Say hi',
    run: (row, ctx) => ctx.sdk.ui.toast('hi ' + row.name),
  });
}
"""


class Extension:
    """Another plugin, using the two browser points."""

    id = "homebox-stub-ext"
    owner = "homebox-stub-ext"
    requires = ("homebox",)

    def register(self, api: Any) -> None:
        # test only: the bundle is written under the test's own cache directory
        directory = api.paths.cache_dir / "stub-ext"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "ext.js").write_text(EXT_ENTRY)
        bundle = AssetBundle(self.owner, str(directory), entries=("ext.js",), surface="app")
        api.points.contribute("core.assets", bundle)


CONTRIBUTOR = Stub()
EXT = Extension()
