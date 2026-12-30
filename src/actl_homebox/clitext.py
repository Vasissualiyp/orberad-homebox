"""The text `actl homebox` prints. Every name and text from the inventory is made safe here."""

from __future__ import annotations

from agentctl_core.cli.output import clean

_PATH_SEP = " › "


def _path(names: list[str]) -> str:
    return _PATH_SEP.join(clean(name) for name in names)


def _items_count(count: int | None) -> str:
    if count is None:
        return "no count"
    return "1 item" if count == 1 else f"{count} items"


def _counts(node: dict) -> str:
    return f"{_items_count(node['count'])}, {node['inside'] or 0} inside"


def _quantity(value: int | None) -> str:
    return "-" if value is None else f"×{value}"


def tree_lines(tree: dict) -> list[str]:
    error = clean(tree.get("error") or "")
    nodes = tree.get("tree") or []
    if not nodes:
        return [f"(no places: {error})" if error else "(no places)"]
    lines = [f"(saved at {clean(tree.get('at') or '?')}: {error})"] if tree.get("stale") else []
    stack = [(node, 0) for node in reversed(nodes)]
    while stack:
        node, depth = stack.pop()
        lines.append(f"{'  ' * depth}{clean(node['name'])}  ({_counts(node)})")
        stack.extend((child, depth + 1) for child in reversed(node["children"]))
    return lines


def found_lines(found: dict) -> list[str]:
    lines = []
    if found.get("degraded"):
        lines.append(f"(only place names were searched: {clean(found.get('error') or '')})")
    for number, row in enumerate(found["results"], 1):
        if row["type"] == "location":
            tag = "place"
        else:
            quantity = row.get("quantity")
            tag = f"item ×{quantity}" if quantity is not None and quantity > 1 else "item"
        lines.append(f"{number}. {clean(row['name'])}  [{tag}]  {_path(row['path'])}")
    if not found["results"]:
        lines.append(f'no match for "{clean(found["q"])}"')
    return lines


def place_lines(place: dict) -> list[str]:
    row = place["row"]
    lines = [clean(row["name"]), _path(row["path"]), _counts(row)]
    lines.extend(f"  {clean(child['name'])}  ({_counts(child)})" for child in place["children"])
    return lines


def items_lines(page: dict) -> list[str]:
    container = page["container"]
    names = list(container["path"])
    if names[-1:] != [container["name"]]:  # the path may or may not end with the container
        names.append(container["name"])
    head = f"{_path(names)}  {page['total']} items  page {page['page']}/{page['pages']}"
    lines = [f"{head}  (saved copy)" if page.get("stale") else head]
    for item in page["items"]:
        tags = ", ".join(clean(tag) for tag in item["tags"]) or "-"
        columns = [
            clean(item["name"]),
            _quantity(item["qty"]),
            tags,
            "photo" if item["img"] else "-",
        ]
        if item.get("in"):
            columns.append(f"in {clean(item['in'])}")
        lines.append("  " + "  ".join(columns))
    return lines


def item_lines(item: dict) -> list[str]:
    title = clean(item["name"])
    if item.get("qty") is not None:
        title += f"  {_quantity(item['qty'])}"
    lines = [title, _path(item["path"])]
    if item.get("parent"):
        lines.append(f"inside: {clean(item['parent']['name'])}")
    if item.get("tags"):
        lines.append("tags: " + ", ".join(clean(tag) for tag in item["tags"]))
    for label in ("description", "notes"):
        text = clean(item.get(label) or "", lines=True).strip()
        if text:
            lines.append(f"{label}:")
            lines.extend(f"  {line}" for line in text.split("\n"))
    lines.append(f"photos: {item['photos']}")
    if item.get("updated"):
        lines.append(f"updated: {clean(item['updated'])}")
    return lines


def status_lines(status: dict) -> list[str]:
    lines = [f"url: {status['url']}", f"credentials: {clean(status['credential'])}"]
    if status.get("shared"):
        path = clean(status["token_file"])
        lines.append(f"warning: other users can read the credential file: chmod 600 {path}")
    reachable = status.get("reachable")
    if reachable:
        state = "reachable"
    elif reachable is None:
        state = "not checked"
    else:
        state = clean(status.get("error") or "unreachable")
    lines.append(f"Homebox: {state}")
    places = status.get("places")
    lines.append(f"places: {'not known' if places is None else places}")
    if not status["configured"] and status.get("setup"):
        lines.extend(clean(status["setup"]["text"], lines=True).split("\n"))
    return lines
