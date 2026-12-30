from __future__ import annotations

import uuid

import pytest

from orberad_homebox import model
from orberad_homebox.errors import HomeboxError


def uid(name: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, name))


def node(name: str, *children: dict) -> dict:
    return {"id": uid(name), "name": name, "children": list(children)}


TREE = [node("Storeroom", node("Pegboard", node("Parts bin")), node("Mezzanine"))]
COUNTS = [
    {"id": uid("Storeroom"), "itemCount": 1},
    {"id": uid("Pegboard"), "itemCount": 2},
    {"id": uid("Parts bin"), "itemCount": 5},
]


@pytest.fixture
def idx() -> dict:
    return model.index(model.build_tree(TREE, COUNTS))


def test_cleaning() -> None:
    assert model.one_line("  a\x00b\n\tc\u202e  d ", 80) == "ab c d"
    assert model.one_line("x" * 90, 80) == "x" * 80
    assert model.one_line(None, 80) == model.one_line(5, 80) == ""
    assert model.multi_line("one\r\ntwo\x07\tthree\ud800\n", 80) == "one\ntwo\tthree"
    assert model.one_line("<b>5A</b>", 80) == "<b>5A</b>"


@pytest.mark.parametrize("q", ["", "   ", "x" * 81, "a\x00b", "a\nb", None, 3])
def test_bad_queries(q: object) -> None:
    with pytest.raises(HomeboxError, match="bad query"):
        model.valid_query(q)


def test_good_query() -> None:
    assert model.valid_query("  iron ") == "iron"


def test_tree_inside_sums(idx) -> None:
    storeroom = model.build_tree(TREE, COUNTS)[0]
    assert (storeroom["count"], storeroom["inside"]) == (1, 7)
    assert idx["inside"][uid("Pegboard")] == 5
    assert idx["count"][uid("Mezzanine")] is None
    assert idx["children"][uid("Storeroom")] == [uid("Pegboard"), uid("Mezzanine")]


def test_tree_drops_what_it_cannot_use() -> None:
    raw = [
        {"id": uid("a"), "name": " \x00 "},
        {"name": "no id"},
        {"id": "../x", "name": "odd id"},
        "text",
        {"id": uid("b"), "name": "n" * 100, "children": "none"},
        {"id": uid("b"), "name": "twice"},
    ]
    nodes = model.build_tree(raw, [{"id": uid("b"), "itemCount": True}])
    assert [n["name"] for n in nodes] == ["n" * 80]
    assert nodes[0]["count"] is None
    assert model.build_tree({"x": 1}, None) == []


def test_tree_caps() -> None:
    deep = node("d20")
    for level in range(19, 0, -1):
        deep = node(f"d{level}", deep)
    assert len(model.index(model.build_tree([deep], []))["name"]) == model.DEPTH_MAX
    wide = [node(f"w{n}") for n in range(model.NODES_MAX + 10)]
    assert len(model.build_tree(wide, [])) == model.NODES_MAX


def test_path_and_chain(idx) -> None:
    assert model.path_of(idx, uid("Parts bin")) == ["Storeroom", "Pegboard", "Parts bin"]
    assert model.chain_of(idx, uid("Parts bin")) == [
        uid("Parts bin"),
        uid("Pegboard"),
        uid("Storeroom"),
    ]
    assert model.chain_of(idx, uid("nowhere")) == []
    row = model.location_row(idx, uid("Pegboard"))
    assert row["chain_names"] == ["Pegboard", "Storeroom"]
    assert (row["type"], row["count"], row["inside"], row["img"]) == ("location", 2, 5, False)
    assert model.location_row(idx, uid("nowhere")) is None


def test_row_of_an_item_inside_another(idx) -> None:
    raw = {
        "id": uid("Hammer"),
        "name": "Hammer",
        "quantity": 2.0,
        "location": {"id": uid("Pegboard"), "name": "Pegboard"},
        "parent": {"id": uid("Spare box"), "name": "Spare box"},
        "imageId": uid("img"),
    }
    row = model.item_row(idx, raw)
    assert row["path"] == ["Storeroom", "Pegboard", "Spare box"]
    assert row["chain"] == [uid("Hammer"), uid("Spare box"), uid("Pegboard"), uid("Storeroom")]
    assert row["chain_names"] == ["Hammer", "Spare box", "Pegboard", "Storeroom"]
    assert (row["quantity"], row["count"], row["inside"], row["img"]) == (2, None, None, True)


def test_row_without_a_known_place(idx) -> None:
    raw = {"id": uid("x"), "name": "Lamp", "location": {"id": uid("new"), "name": "Porch"}}
    row = model.item_row(idx, raw)
    assert (row["path"], row["chain"]) == (["Porch"], [uid("x"), uid("new")])
    alone = model.item_row(idx, {"id": uid("x"), "name": "Lamp", "imageId": model.NIL_UUID})
    assert (alone["path"], alone["chain"], alone["img"]) == ([], [uid("x")], False)
    assert model.item_row(idx, {"name": "Lamp"}) is None


def test_rank() -> None:
    rows = [
        {"type": "item", "name": "Unrelated"},
        {"type": "item", "name": "Desk box"},
        {"type": "location", "name": "Box"},
        {"type": "item", "name": "Box cutter"},
        {"type": "item", "name": "box"},
        {"type": "item", "name": "Tool box"},
    ]
    names = [r["name"] for r in model.rank("Box", rows)]
    assert names == ["box", "Box", "Box cutter", "Desk box", "Tool box", "Unrelated"]
    assert len(model.rank("a", rows * 5)) == model.RESULTS_MAX


def test_items_row() -> None:
    raw = {
        "id": uid("x"),
        "name": "n" * 120,
        "description": "first\nsecond " + "d" * 200,
        "quantity": "3",
        "tags": [{"name": "t" * 50}, {}, *({"name": f"t{n}"} for n in range(9))],
        "location": {"id": uid("sub"), "name": "Parts bin"},
        "thumbnailId": uid("thumb"),
        "updatedAt": "2026-01-02T03:04:05Z",
    }
    row = model.items_row(raw, kind="location", container_id=uid("Pegboard"))
    assert set(row) == {"id", "name", "desc", "qty", "tags", "img", "in", "updated"}
    assert len(row["name"]) == 100 and len(row["desc"]) == 160 and "\n" not in row["desc"]
    assert len(row["tags"]) == 6 and row["tags"][0] == "t" * 40
    assert (row["qty"], row["img"], row["in"]) == (None, True, "Parts bin")
    assert model.items_row(raw, kind="location", container_id=uid("sub"))["in"] is None
    assert model.items_row(raw, kind="item", container_id=uid("y"))["in"] is None


def test_detail_and_photos(idx) -> None:
    attachments = [{"id": uid(f"p{n}"), "type": "photo", "primary": n == 3} for n in range(10)] + [
        {"id": "bad", "type": "photo"},
        {"id": uid("m"), "type": "manual"},
        None,
    ]
    raw = {
        "id": uid("x"),
        "name": "Lamp",
        "description": "a\r\nb\x00" + "d" * 2000,
        "notes": "n" * 900,
        "tags": [{"name": f"t{n}"} for n in range(20)],
        "location": {"id": uid("Mezzanine"), "name": "Mezzanine"},
        "attachments": attachments,
    }
    photos = model.photo_list(raw)
    assert len(photos) == 8 and photos[0]["id"] == uid("p3")
    detail = model.item_detail(idx, raw)
    assert detail["description"].startswith("a\nbd") and len(detail["description"]) == 1000
    assert len(detail["notes"]) == 500 and len(detail["tags"]) == 10
    assert (detail["photos"], detail["img"], detail["parent"]) == (8, True, None)
    assert detail["path"] == ["Storeroom", "Mezzanine"]
    assert detail["location"] == {"id": uid("Mezzanine"), "name": "Mezzanine"}
