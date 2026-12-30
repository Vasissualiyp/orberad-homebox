"""The reads of this plugin, with their caches: the service `homebox.client`."""

from __future__ import annotations

import copy
import logging
import math
import threading
from collections import OrderedDict
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from orberad.kernel.clock import Clock, SystemClock, iso

from orberad_homebox import model
from orberad_homebox.config import Settings, read_credential, setup_of, shared
from orberad_homebox.errors import HomeboxError, not_configured, not_found
from orberad_homebox.points import RowField, RowFields
from orberad_homebox.upstream import Reply, Upstream

TREE_TTL = 300.0
TREE_STALE = 24 * 3600.0
LIST_TTL = 60.0
ITEM_TTL = 120.0
DETAILS_IN_FIND = 5


class _Cache:
    """A small thread-safe LRU that remembers when each value was stored."""

    def __init__(self, size: int, clock: Clock) -> None:
        self._size, self._clock = size, clock
        self._entries: OrderedDict[object, tuple[float, Any]] = OrderedDict()
        self.generation = 0  # raised by clear(): a read that began before must not store
        self._lock = threading.Lock()

    def get(self, key: object, max_age: float = math.inf) -> Any:
        with self._lock:
            entry = self._entries.get(key)
            if entry is None or self._clock.monotonic() - entry[0] >= max_age:
                return None
            self._entries.move_to_end(key)
            return entry[1]

    def put(self, key: object, value: Any, generation: int) -> None:
        """Keep `value`, unless the cache was cleared since `generation` was read."""
        with self._lock:
            if generation != self.generation:
                return
            self._entries[key] = (self._clock.monotonic(), value)
            self._entries.move_to_end(key)
            while len(self._entries) > self._size:
                self._entries.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self.generation += 1
            self._entries.clear()


def _expect(value: Any, kind: type) -> Any:
    if not isinstance(value, kind):
        raise HomeboxError("homebox_bad_answer", "homebox sent no JSON")
    return value


def _missing_thing(error: HomeboxError) -> bool:
    """Whether Homebox answered 404 about the thing asked for."""
    return error.extra.get("upstream_status") == 404 and not getattr(error, "at_login", False)


def _bad_id() -> HomeboxError:
    return HomeboxError("bad_request", "bad id")


def _check_id(value: object) -> None:
    if not isinstance(value, str) or not model.UUID_RE.match(value):
        raise _bad_id()


class HomeboxClient:
    """The service `homebox.client`, version 1.0 (README "For other plugins")."""

    version = "1.0"

    def __init__(
        self,
        *,
        settings: Mapping[str, Any],
        cache_dir: Path,
        log: logging.Logger,
        clock: Clock | None = None,
    ) -> None:
        self._settings = Settings.from_view(settings)
        self._cache_dir = Path(cache_dir)
        self._log = log
        self._clock = clock or SystemClock()
        self._upstream = Upstream(self._settings, clock=self._clock, log=log)
        self._trees = _Cache(1, self._clock)  # (nodes, saved at)
        self._finds = _Cache(64, self._clock)  # query -> raw items
        self._pages = _Cache(64, self._clock)
        self._details = _Cache(256, self._clock)  # id -> raw item
        self._fields = RowFields(log, self._clock)
        self._photo_store: Any = None
        self._photo_lock = threading.Lock()

    def set_row_fields(self, fields: Sequence[RowField]) -> None:
        self._fields.fields = tuple(fields)

    def setup(self) -> dict | None:
        return setup_of(self._settings)

    def tree(self, *, fresh: bool = False) -> dict:
        setup = self.setup()
        answer = {
            "configured": setup is None,
            "setup": setup,
            "ok": False,
            "error": None,
            "stale": False,
            "at": None,
            "tree": [],
        }
        if setup is None:
            entry, error = self._load_tree(fresh)
            if error:
                answer.update(error=error.message, stale=entry is not None)
            if entry:
                answer.update(ok=True, at=entry[1], tree=copy.deepcopy(entry[0]))
        return answer

    def find(self, q: str) -> dict:
        self._ready()
        q = model.valid_query(q)
        entry, _ = self._load_tree()
        idx = model.index(entry[0] if entry else [])
        wanted = " ".join(q.casefold().split())
        items, failure = [], None
        try:
            items = self._search(wanted, q)
        except HomeboxError as error:
            if entry is None:
                raise
            failure = error
        rows = [row for raw in items if (row := model.item_row(idx, raw))]
        rows += [
            model.location_row(idx, ident)
            for ident, name in idx["name"].items()
            if wanted in name.casefold()
        ]
        return {
            "q": q,
            "ok": failure is None,
            "degraded": failure is not None,
            "error": failure.message if failure else None,
            "results": [self._with_x(row) for row in model.rank(q, rows)],
        }

    def place(self, location_id: str) -> dict:
        self._ready()
        _check_id(location_id)
        idx = self._index()
        row = model.location_row(idx, location_id)
        if row is None:
            raise not_found()
        children = [
            {
                "id": child,
                "name": idx["name"][child],
                "count": idx["count"][child],
                "inside": idx["inside"][child],
                "has_children": bool(idx["children"][child]),
            }
            for child in idx["children"][location_id]
        ]
        return {"row": self._with_x(row), "children": children}

    def items(
        self,
        kind: str,
        container_id: str,
        *,
        page: int = 1,
        size: int = model.PAGE_DEFAULT,
        q: str | None = None,
        fresh: bool = False,
    ) -> dict:
        self._ready()
        if kind not in ("location", "item"):
            raise _bad_id()
        _check_id(container_id)
        if not isinstance(page, int) or not isinstance(size, int):
            raise HomeboxError("bad_request", "bad page")
        if q is not None and not isinstance(q, str):
            raise HomeboxError("bad_request", "bad query")
        page = min(max(page, 1), model.PAGES_MAX)
        size = min(max(size, 1), model.PAGE_MAX)
        q = model.one_line(q, model.Q_MAX) or None
        key = (kind, container_id, page, size, q)
        cached = None if fresh else self._pages.get(key, LIST_TTL)
        if cached:
            return copy.deepcopy(cached)
        generation = self._pages.generation
        try:
            result = self._load_page(kind, container_id, page, size, q)
        except HomeboxError as error:
            old = self._pages.get(key)
            if old is None or error.code == "not_found":
                raise
            return {**copy.deepcopy(old), "stale": True}
        self._pages.put(key, result, generation)
        return copy.deepcopy(result)

    def item(self, item_id: str) -> dict:
        self._ready()
        _check_id(item_id)
        raw = self._raw_item(item_id)
        entry, _ = self._load_tree()
        idx = model.index(entry[0] if entry else [])
        row = model.item_row(idx, raw)
        if row is None:
            raise not_found()
        return {**model.item_detail(idx, raw), "x": self._with_x(row)["x"]}

    def photo(self, item_id: str, which: str) -> tuple[bytes, str]:
        self._ready()
        _check_id(item_id)
        if which != "thumb" and which not in tuple("01234567"):
            raise HomeboxError("bad_request", "bad photo")
        raw = self._raw_item(item_id)
        from orberad_homebox import photos

        cap = photos.THUMB_MAX if which == "thumb" else photos.PHOTO_MAX
        too_large = None
        for attachment_id in photos.candidates(raw, which):
            try:
                return self._photos().get(
                    item_id, attachment_id, fetch=self._upstream.get_bytes, cap=cap
                )
            except HomeboxError as error:
                # a full picture among the thumbnail candidates: a smaller one may follow
                if error.code == "too_large" and which == "thumb":
                    too_large = error
                elif error.extra.get("upstream_status") not in (400, 404):
                    raise
        raise too_large or HomeboxError("no_image", "no image")

    def request(self, method: str, path: str, **kwargs: Any) -> Reply:
        """`Upstream.request`: the authenticated call for other plugins."""
        self._ready()
        return self._upstream.request(method, path, **kwargs)

    def forget(self) -> None:
        for cache in (self._trees, self._finds, self._pages, self._details):
            cache.clear()
        self._upstream.forget()

    def status(self) -> dict:
        setup = self.setup()
        credential, reason = read_credential(self._settings.token_file)
        answer = {
            "configured": setup is None,
            "setup": setup,
            "url": self._settings.url_problem or "ok",
            "credential": reason or ("token" if credential and credential.token else "login"),
            "token_file": self._settings.token_file,
            "shared": bool(self._settings.token_file) and shared(self._settings.token_file),
            "reachable": None,
            "error": None,
            "places": None,
        }
        if setup is None:
            tree = self.tree(fresh=True)
            answer["reachable"] = tree["error"] is None
            answer["error"] = tree["error"]
            if tree["ok"]:
                answer["places"] = len(model.index(tree["tree"])["name"])
        return answer

    def sweep(self) -> dict:
        try:
            return self._photos().sweep()
        except Exception as error:  # a worker must not die of a disposable cache
            self._log.warning("photo sweep failed: %s", type(error).__name__)
            return {"removed": 0, "bytes": 0}

    def _ready(self) -> None:
        setup = self.setup()
        if setup:
            raise not_configured(setup["missing"])

    def _photos(self) -> Any:
        from orberad_homebox import photos

        with self._photo_lock:
            if self._photo_store is None:
                self._photo_store = photos.PhotoCache(
                    self._cache_dir / "photos",
                    max_bytes=int(self._settings.cache_mb * 1_000_000),
                    clock=self._clock,
                )
            return self._photo_store

    def _load_tree(self, fresh: bool = False) -> tuple[tuple | None, HomeboxError | None]:
        """((nodes, saved at) or None, the error that kept it from being renewed)."""
        if not fresh and (entry := self._trees.get("tree", TREE_TTL)):
            return entry, None
        generation = self._trees.generation
        try:
            raw_tree = self._upstream.get_json("/locations/tree")
            raw_locations = self._upstream.get_json("/locations")
            nodes = model.build_tree(_expect(raw_tree, list), _expect(raw_locations, list))
        except HomeboxError as error:
            return self._trees.get("tree", TREE_STALE), error
        entry = (nodes, iso(clock=self._clock))
        self._trees.put("tree", entry, generation)
        return entry, None

    def _index(self) -> dict:
        entry, error = self._load_tree()
        if entry is None:
            raise error
        return model.index(entry[0])

    def _raw_item(self, item_id: str) -> dict:
        raw = self._details.get(item_id, ITEM_TTL)
        if raw is None:
            generation = self._details.generation
            try:
                raw = _expect(self._upstream.get_json(f"/items/{item_id}"), dict)
            except HomeboxError as error:
                if _missing_thing(error):
                    raise not_found() from None
                raise
            self._details.put(item_id, raw, generation)
        return raw

    def _search(self, key: str, q: str) -> list[dict]:
        """The first items Homebox finds, the best of them with their details."""
        cached = self._finds.get(key, LIST_TTL)
        if cached is not None:
            return cached
        generation = self._finds.generation
        params = [("q", q), ("pageSize", str(model.RESULTS_MAX))]
        answer = _expect(self._upstream.get_json("/items", params), dict)
        found = [r for r in answer.get("items") or [] if isinstance(r, dict)]
        found = [r for r in found if model.uuid_of(r.get("id"))][: model.RESULTS_MAX]
        for number, row in enumerate(found[:DETAILS_IN_FIND]):
            try:
                found[number] = {**row, **self._raw_item(row["id"])}
            except HomeboxError:
                continue  # the list row alone still makes a result
        self._finds.put(key, found, generation)
        return found

    def _load_page(self, kind: str, ident: str, page: int, size: int, q: str | None) -> dict:
        if kind == "location":
            idx = self._index()
            if ident not in idx["name"]:
                raise not_found()
            name, path = idx["name"][ident], model.path_of(idx, ident)
        else:
            raw = self._raw_item(ident)
            entry, _ = self._load_tree()
            row = model.item_row(model.index(entry[0] if entry else []), raw)
            if row is None:
                raise not_found()
            name, path = row["name"], [*row["path"], row["name"]]
        params = [("q", q)] if q else []
        params += [("page", str(page)), ("pageSize", str(size))]
        params.append(("locations" if kind == "location" else "parentIds", ident))
        answer = _expect(self._upstream.get_json("/items", params), dict)
        raws = [r for r in answer.get("items") or [] if isinstance(r, dict)]
        rows = [
            model.items_row(r, kind=kind, container_id=ident)
            for r in raws[:size]
            if model.uuid_of(r.get("id")) and model.one_line(r.get("name"), model.NAME_MAX)
        ]
        total = answer.get("total")
        if not isinstance(total, int) or total < 0:
            total = len(rows)
        return {
            "container": {"type": kind, "id": ident, "name": name, "path": path},
            "page": page,
            "size": size,
            "total": total,
            "pages": min(max(math.ceil(total / size), 1), model.PAGES_MAX),
            "q": q,
            "stale": False,
            "items": rows,
        }

    def _with_x(self, row: dict) -> dict:
        return self._fields.apply(row)
