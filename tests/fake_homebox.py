"""A small stand-in for Homebox's REST API on 127.0.0.1, with generated synthetic data."""

from __future__ import annotations

import json
import os
import secrets
import struct
import threading
import uuid
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

NAMESPACE = uuid.UUID("5f0c6a4e-2f7b-4c55-9a53-0d6c2b1e8a11")


def _id(name: str) -> str:
    return str(uuid.uuid5(NAMESPACE, name))


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


PNG = (
    b"\x89PNG\r\n\x1a\n"
    + _chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 8, 8, 2, 0, 0, 0))
    + _chunk(b"IDAT", zlib.compress((b"\x00" + b"\x40\x80\xc0" * 8) * 8))
    + _chunk(b"IEND", b"")
)

# name -> name of the place around it
_PLACES = {
    "Upstairs": None,
    "Sunroom": "Upstairs",
    "Bookcase": "Sunroom",
    "Box A1": "Bookcase",
    "Larder": "Upstairs",
    "Tin 4": "Larder",
    "Storeroom": None,
    "Pegboard": "Storeroom",
    "Parts bin": "Pegboard",
    "Mezzanine": "Storeroom",
}
# (name, place, quantity, containing item)
_ITEMS = [
    ("Label maker", "Pegboard", 1, None),
    ("Label tape", "Parts bin", 3, None),
    ("Pen markers", "Tin 4", 1, None),
    ("Spare box", "Pegboard", 1, None),
    ("Hammer", "Pegboard", 1, "Spare box"),
    ("Tape measure", "Pegboard", 1, "Spare box"),
    ("Tea cups", "Bookcase", 6, None),
    ("Batteries AA", "Box A1", 12, None),
    ("Spare fuse <b>5A</b>", "Parts bin", 2, None),
    *((f"Bolt M{n}", "Parts bin", n % 5 + 1, None) for n in range(1, 31)),
]

LOC: dict[str, str] = {name: _id(name) for name in _PLACES}
ITEM: dict[str, str] = {name: _id(name) for name, *_ in _ITEMS}


def _items() -> dict[str, dict]:
    items = {}
    for name, place, quantity, holder in _ITEMS:
        items[ITEM[name]] = {
            "id": ITEM[name],
            "name": name,
            "description": f"A synthetic entry: {name}",
            "quantity": quantity,
            "location": {"id": LOC[place], "name": place},
            "tags": [{"id": _id("tag tools"), "name": "tools"}] if "Label" in name else [],
            "updatedAt": "2026-01-02T03:04:05Z",
            "parent": {"id": ITEM[holder], "name": holder} if holder else None,
            "notes": "Keep dry.\nSecond line." if name == "Label maker" else "",
            "attachments": [],
        }
    markers = items[ITEM["Pen markers"]]
    markers["attachments"] = [
        {
            "id": _id(f"photo {n}"),
            "type": "photo",
            "primary": n == 1,
            "thumbnail": {"id": _id(f"thumb {n}")},
        }
        for n in (1, 2)
    ]
    markers["imageId"], markers["thumbnailId"] = _id("photo 1"), _id("thumb 1")
    items[ITEM["Batteries AA"]]["thumbnailId"] = _id("thumb batteries")
    return items


def _attachments(item: dict) -> set[str]:
    found = {item.get("imageId"), item.get("thumbnailId")}
    for attachment in item["attachments"]:
        found |= {attachment["id"], attachment["thumbnail"]["id"]}
    return found - {None}


def _listed(item: dict) -> dict:
    """An item as a row of the list: without what only the detail has."""
    return {k: v for k, v in item.items() if k not in ("parent", "notes", "attachments")}


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    block_on_close = False

    def handle_error(self, request, client_address) -> None:
        """A client that gave up is no news."""


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args) -> None:
        pass

    def _reply(self, status: int, body: bytes, kind: str = "application/json", **headers) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        for name, value in headers.items():
            self.send_header(name.title(), value)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, value: object, status: int = 200) -> None:
        self._reply(status, json.dumps(value).encode())

    def _handle(self) -> None:
        fake: FakeHomebox = self.server.fake
        parts = urlsplit(self.path)
        sent = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        auth = self.headers.get("Authorization") or ""
        if parts.path == "/elsewhere":
            fake.seen_auth.append(auth)
            return self._json([])
        path = parts.path.removeprefix("/api/v1")
        login = self.command == "POST" and path == "/users/login"
        if self.command == "GET":
            fake.gets.append(path)
            fake.queries.append(parse_qs(parts.query))
        elif not login:
            fake.writes.append((self.command, path))
        if fake.fail == "down":
            self.close_connection = True
            return None
        if fake.fail == "slow":
            fake.closing.wait(fake.slow_s)
        if fake.fail == "redirect":
            return self._reply(302, b"", location=f"{fake.url}/elsewhere")
        if fake.fail == "huge":
            return self._reply(200, b"[" + b" " * (9 * 1024 * 1024) + b"]")
        if fake.fail == "notjson":
            return self._reply(200, b"<html>hello</html>", "text/html")
        if fake.fail == "auth":
            return self._json({"error": "no"}, 401)
        if login:
            return self._login(json.loads(sent))
        if auth.removeprefix("Bearer ") not in {fake.token, *fake.issued}:
            return self._json({"error": "no"}, 401)
        if self.command != "GET":
            return self._json({}, 201)
        return self._get(path, parse_qs(parts.query))

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = _handle

    def _login(self, data: dict) -> None:
        fake: FakeHomebox = self.server.fake
        if (data.get("username"), data.get("password")) != (fake.email, fake.password):
            return self._json({"error": "no"}, 401)
        fake.logins += 1
        token = f"fake-session-{secrets.token_hex(8)}"
        fake.issued.add(token)
        return self._json({"token": f"Bearer {token}"})

    def _get(self, path: str, query: dict[str, list[str]]) -> None:
        fake: FakeHomebox = self.server.fake
        steps = path.strip("/").split("/")
        if path == "/locations/tree":
            return self._json(fake.tree())
        if path == "/locations":
            return self._json(fake.locations())
        if path == "/items":
            return self._json(fake.search(query))
        item = fake.items.get(steps[1]) if steps[0] == "items" and len(steps) > 1 else None
        if item and len(steps) == 2:
            return self._json(item)
        if (
            item
            and len(steps) == 4
            and steps[2] == "attachments"
            and steps[3] in _attachments(item)
        ):
            return self._reply(200, PNG, "image/png")
        return self._json({"error": "not found"}, 404)


class FakeHomebox:
    """Homebox's REST API on 127.0.0.1:0 in a thread."""

    email = "alice@example.com"

    def __init__(self) -> None:
        self.token = f"fake-hb-{secrets.token_hex(8)}"
        self.password = secrets.token_hex(12)
        self.items = _items()
        self.issued: set[str] = set()
        self.logins = 0
        self.gets: list[str] = []
        self.queries: list[dict[str, list[str]]] = []  # of the GETs, in the same order
        self.writes: list[tuple[str, str]] = []
        self.seen_auth: list[str] = []
        self.fail: str | None = None  # "down" | "auth" | "slow" | "redirect" | "huge" | "notjson"
        self.slow_s = 3.0
        self.closing = threading.Event()
        self._server = _Server(("127.0.0.1", 0), _Handler)
        self._server.fake = self
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, args=(0.05,), daemon=True).start()

    def tree(self, around: str | None = None) -> list[dict]:
        return [
            {"id": LOC[name], "name": name, "children": self.tree(name)}
            for name, parent in _PLACES.items()
            if parent == around
        ]

    def locations(self) -> list[dict]:
        counts = dict.fromkeys(LOC.values(), 0)
        for item in self.items.values():
            counts[item["location"]["id"]] += item["quantity"]
        return [{"id": i, "name": name, "itemCount": counts[i]} for name, i in LOC.items()]

    def search(self, query: dict[str, list[str]]) -> dict:
        wanted = query.get("q", [""])[0].casefold()
        found = [
            item
            for item in self.items.values()
            if wanted in item["name"].casefold() or wanted in item["description"].casefold()
        ]
        if places := query.get("locations"):
            found = [i for i in found if i["location"]["id"] in places]
        if holders := query.get("parentIds"):
            found = [i for i in found if i["parent"] and i["parent"]["id"] in holders]
        page = int(query.get("page", ["1"])[0])
        size = int(query.get("pageSize", ["100"])[0])
        rows = found[(page - 1) * size : page * size]
        return {
            "page": page,
            "pageSize": size,
            "total": len(found),
            "items": [_listed(i) for i in rows],
        }

    def _write(self, path: Path, text: str) -> Path:
        path.touch(mode=0o600)
        os.chmod(path, 0o600)
        path.write_text(text, encoding="utf-8")
        return path

    def write_token(self, path: Path) -> Path:
        return self._write(path, f"{self.token}\n")

    def write_login(self, path: Path) -> Path:
        return self._write(path, f"EMAIL={self.email}\nPASSWORD={self.password}\n")

    def expire(self) -> None:
        self.issued.clear()

    def close(self) -> None:
        self.closing.set()
        self._server.shutdown()
        self._server.server_close()
