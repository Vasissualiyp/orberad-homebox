"""`orberad homebox`: the inventory from the command line. Every subcommand only reads."""

from __future__ import annotations

import argparse
import sys
from typing import Any, TextIO

from orberad.cli import output

from orberad_homebox import clitext
from orberad_homebox.errors import HomeboxError, not_configured
from orberad_homebox.model import PAGE_DEFAULT, UUID_RE

_KINDS = ("location", "item")


class Command:
    @staticmethod
    def configure(parser: argparse.ArgumentParser) -> None:
        parser.set_defaults(fresh=False)
        commands = parser.add_subparsers(dest="sub", metavar="SUBCOMMAND")

        sub = commands.add_parser("ls", help="the places as a tree (the default)")
        sub.add_argument("--fresh", action="store_true", help="ask Homebox again")

        sub = commands.add_parser("find", help="search items and places")
        sub.add_argument("q", metavar="Q")

        sub = commands.add_parser("show", help="one place or item")
        sub.add_argument("id", metavar="ID")
        sub.add_argument("--type", choices=_KINDS, help="found out when not given")

        sub = commands.add_parser("items", help="the items in a place or in an item")
        sub.add_argument("type", choices=_KINDS)
        sub.add_argument("id", metavar="ID")
        sub.add_argument("--page", type=int, default=1)
        sub.add_argument("--size", type=int, default=PAGE_DEFAULT)
        sub.add_argument("--q", help="only items matching this text")

        sub = commands.add_parser("item", help="everything about one item")
        sub.add_argument("id", metavar="ID")

        commands.add_parser("status", help="whether Homebox is set up and reachable")

    def run(self, args: argparse.Namespace, out: TextIO) -> int:
        client = args.booted.services.require("homebox.client", ">=1,<2")
        try:
            return _SUBCOMMANDS[args.sub or "ls"](client, args, out)
        except HomeboxError as err:
            output.error_line(sys.stderr, err.message, err.code, as_json=args.json, **err.extra)
            return err.exit


def _print(args: argparse.Namespace, out: TextIO, data: dict, lines: list[str]) -> None:
    if args.json:
        output.emit_json(out, data)
    else:
        for line in lines:
            print(line, file=out)


def _id(value: str) -> str:
    if not UUID_RE.fullmatch(value):
        raise HomeboxError("bad_request", "bad id")
    return value


def _tree(client: Any, *, fresh: bool = False) -> dict:
    """The tree; the client does not raise when Homebox is not set up, so it is done here."""
    tree = client.tree(fresh=fresh)
    if not tree["configured"]:
        missing = list((tree.get("setup") or {}).get("missing", ()))
        raise not_configured(missing)
    return tree


def _ls(client: Any, args: argparse.Namespace, out: TextIO) -> int:
    tree = _tree(client, fresh=args.fresh)
    _print(args, out, tree, clitext.tree_lines(tree))
    return output.EXIT_OK if tree["ok"] or tree["stale"] else output.EXIT_ERROR


def _find(client: Any, args: argparse.Namespace, out: TextIO) -> int:
    found = client.find(args.q)
    _print(args, out, found, clitext.found_lines(found))
    return output.EXIT_OK


def _show(client: Any, args: argparse.Namespace, out: TextIO) -> int:
    ident = _id(args.id)
    kind = args.type
    if kind is None:
        kind = "location" if _has_place(_tree(client)["tree"], ident) else "item"
    if kind == "item":
        return _item(client, args, out)
    place = client.place(ident)
    _print(args, out, place, clitext.place_lines(place))
    return output.EXIT_OK


def _has_place(nodes: list[dict], ident: str) -> bool:
    return any(node["id"] == ident or _has_place(node["children"], ident) for node in nodes)


def _items(client: Any, args: argparse.Namespace, out: TextIO) -> int:
    page = client.items(args.type, _id(args.id), page=args.page, size=args.size, q=args.q)
    _print(args, out, page, clitext.items_lines(page))
    return output.EXIT_OK


def _item(client: Any, args: argparse.Namespace, out: TextIO) -> int:
    item = client.item(_id(args.id))
    _print(args, out, item, clitext.item_lines(item))
    return output.EXIT_OK


def _status(client: Any, args: argparse.Namespace, out: TextIO) -> int:
    status = client.status()
    _print(args, out, status, clitext.status_lines(status))
    if not status["configured"]:
        return not_configured(()).exit
    return output.EXIT_ERROR if status["reachable"] is False else output.EXIT_OK


_SUBCOMMANDS = {
    "ls": _ls,
    "find": _find,
    "show": _show,
    "items": _items,
    "item": _item,
    "status": _status,
}
