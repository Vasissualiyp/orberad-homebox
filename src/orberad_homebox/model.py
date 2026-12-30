"""Pure functions that turn Homebox's answers into the shapes this plugin serves.

Every field of an answer is treated as optional and of any type.
"""

from __future__ import annotations

import math
import re
import unicodedata

from orberad_homebox.errors import HomeboxError

UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\Z")
NIL_UUID = "00000000-0000-0000-0000-000000000000"
Q_MAX = 80
RESULTS_MAX = 20
CHAIN_MAX = 12
PAGE_MAX = 48
PAGES_MAX = 50
PAGE_DEFAULT = 24
NAME_MAX = 100  # of an item
PLACE_NAME_MAX = 80
DEPTH_MAX = 12
NODES_MAX = 2000
PHOTOS_MAX = 8

# Characters that reorder the text around them.
_BIDI = {chr(c) for c in (*range(0x202A, 0x202F), *range(0x2066, 0x206A))}


def _visible(char: str) -> bool:
    return unicodedata.category(char) not in ("Cc", "Cs") and char not in _BIDI


def one_line(value: object, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    text = "".join(" " if c.isspace() else c for c in value if c.isspace() or _visible(c))
    return " ".join(text.split())[:limit].rstrip()


def multi_line(value: object, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    text = value.replace("\r\n", "\n").replace("\r", "\n")
    return "".join(c for c in text if c in "\n\t" or _visible(c)).strip()[:limit].rstrip()


def valid_query(q: object) -> str:
    text = q.strip() if isinstance(q, str) else ""
    if not 1 <= len(text) <= Q_MAX or any(unicodedata.category(c) in ("Cc", "Cs") for c in text):
        raise HomeboxError("bad_request", "bad query")
    return text


def uuid_of(value: object) -> str | None:
    """`value` when it is the id of something, else None."""
    if isinstance(value, str) and value != NIL_UUID and UUID_RE.match(value):
        return value
    return None


def _count(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    if not math.isfinite(value) or not 0 <= value <= 10**12:
        return None
    return int(value)


def _dicts(value: object) -> list[dict]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _ref(value: object, limit: int) -> dict | None:
    """{"id", "name"} of a referenced place or item, or None."""
    if not isinstance(value, dict):
        return None
    ident, name = uuid_of(value.get("id")), one_line(value.get("name"), limit)
    return {"id": ident, "name": name} if ident and name else None


def build_tree(raw_tree: object, raw_locations: object) -> list[dict]:
    counts = {
        ident: _count(row.get("itemCount"))
        for row in _dicts(raw_locations)
        if (ident := uuid_of(row.get("id")))
    }
    seen: set[str] = set()

    def walk(raw: object, depth: int) -> list[dict]:
        nodes = []
        for entry in _dicts(raw):
            ref = _ref(entry, PLACE_NAME_MAX)
            if ref is None or ref["id"] in seen or len(seen) >= NODES_MAX:
                continue
            seen.add(ref["id"])
            children = walk(entry.get("children"), depth + 1) if depth < DEPTH_MAX else []
            inside = sum((c["count"] or 0) + c["inside"] for c in children)
            node = {**ref, "count": counts.get(ref["id"]), "inside": inside, "children": children}
            nodes.append(node)
        return nodes

    return walk(raw_tree, 1)


def index(nodes: list[dict]) -> dict:
    idx: dict = {"parent": {}, "name": {}, "count": {}, "inside": {}, "children": {}}
    todo = [(node, None) for node in reversed(nodes)]
    while todo:
        node, parent = todo.pop()
        ident = node["id"]
        idx["parent"][ident] = parent
        for key in ("name", "count", "inside"):
            idx[key][ident] = node[key]
        idx["children"][ident] = [child["id"] for child in node["children"]]
        todo.extend((child, ident) for child in reversed(node["children"]))
    return idx


def chain_of(idx: dict, loc_id: str) -> list[str]:
    """The place and its ancestors, nearest first; empty for an unknown id."""
    chain: list[str] = []
    current: str | None = loc_id
    while current in idx["name"] and len(chain) < CHAIN_MAX:
        chain.append(current)
        current = idx["parent"][current]
    return chain


def path_of(idx: dict, loc_id: str) -> list[str]:
    """The names from the root down to and including the place."""
    return [idx["name"][i] for i in reversed(chain_of(idx, loc_id))]


def location_row(idx: dict, loc_id: str) -> dict | None:
    if loc_id not in idx["name"]:
        return None
    chain = chain_of(idx, loc_id)
    return {
        "type": "location",
        "id": loc_id,
        "name": idx["name"][loc_id],
        "quantity": None,
        "path": path_of(idx, loc_id),
        "chain": chain,
        "chain_names": [idx["name"][i] for i in chain],
        "count": idx["count"][loc_id],
        "inside": idx["inside"][loc_id],
        "img": False,
    }


def _has_image(raw: dict) -> bool:
    return bool(uuid_of(raw.get("thumbnailId")) or uuid_of(raw.get("imageId")))


def item_row(idx: dict, raw_item: dict) -> dict | None:
    ref = _ref(raw_item, NAME_MAX)
    if ref is None:
        return None
    holder = _ref(raw_item.get("parent"), NAME_MAX)
    place = _ref(raw_item.get("location"), PLACE_NAME_MAX)
    # (id, name) pairs, nearest first.
    above = [(holder["id"], holder["name"])] if holder else []
    path: list[str] = []
    if place:
        known = chain_of(idx, place["id"])
        above += [(i, idx["name"][i]) for i in known] or [(place["id"], place["name"])]
        path = path_of(idx, place["id"]) or [place["name"]]
    if holder:
        path = [*path, holder["name"]]
    chain = [(ref["id"], ref["name"]), *above][:CHAIN_MAX]
    return {
        "type": "item",
        **ref,
        "quantity": _count(raw_item.get("quantity")),
        "path": path,
        "chain": [i for i, _ in chain],
        "chain_names": [n for _, n in chain],
        "count": None,
        "inside": None,
        "img": _has_image(raw_item),
    }


def rank(q: str, rows: list[dict]) -> list[dict]:
    """Exact name, then prefix, then substring, then the rest; items before places."""
    wanted = q.casefold()

    def key(row: dict) -> tuple[int, bool]:
        name = row["name"].casefold()
        if name == wanted:
            score = 0
        elif name.startswith(wanted):
            score = 1
        else:
            score = 2 if wanted in name else 3
        return score, row["type"] != "item"

    return sorted(rows, key=key)[:RESULTS_MAX]


def _tags(raw: dict, limit: int) -> list[str]:
    names = (one_line(tag.get("name"), 40) for tag in _dicts(raw.get("tags")))
    return [name for name in names if name][:limit]


def items_row(raw: dict, *, kind: str, container_id: str) -> dict:
    place = _ref(raw.get("location"), PLACE_NAME_MAX)
    elsewhere = kind == "location" and place is not None and place["id"] != container_id
    return {
        "id": raw.get("id"),
        "name": one_line(raw.get("name"), NAME_MAX),
        "desc": one_line(raw.get("description"), 160),
        "qty": _count(raw.get("quantity")),
        "tags": _tags(raw, 6),
        "img": _has_image(raw),
        "in": place["name"] if elsewhere else None,
        "updated": one_line(raw.get("updatedAt"), 40) or None,
    }


def photo_list(raw: dict) -> list[dict]:
    photos = [
        a
        for a in _dicts(raw.get("attachments"))
        if a.get("type") == "photo" and uuid_of(a.get("id"))
    ]
    photos.sort(key=lambda a: a.get("primary") is not True)
    return photos[:PHOTOS_MAX]


def item_detail(idx: dict, raw: dict) -> dict:
    row = item_row(idx, raw) or {"id": raw.get("id"), "name": "", "path": [], "chain": []}
    photos = len(photo_list(raw))
    place = _ref(raw.get("location"), PLACE_NAME_MAX)
    return {
        "id": row["id"],
        "name": row["name"],
        "description": multi_line(raw.get("description"), 1000),
        "qty": _count(raw.get("quantity")),
        "tags": _tags(raw, 10),
        "location": place,
        "parent": _ref(raw.get("parent"), NAME_MAX),
        "path": list(row["path"]),
        "chain": list(row["chain"]),
        "notes": multi_line(raw.get("notes"), 500),
        "photos": photos,
        "img": _has_image(raw) or photos > 0,
        "updated": one_line(raw.get("updatedAt"), 40) or None,
    }
