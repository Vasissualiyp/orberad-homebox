# orberad-homebox for other plugins

Require `homebox` in your manifest. [`tests/ext`](../tests/ext) is a complete small example: its
`plugin.py` and `ext.js` add a row field, a badge and an action without any change here (the tests
write them out as a plugin tree of their own).

## Service `homebox.client` 1.0

`services.require("homebox.client", ">=1,<2")`. Errors are `HomeboxError` (an `OrberadError`) with a
stable `code`. Except `setup`, `tree`, `status` and `sweep`, every method raises `not_configured`
when Homebox is not set up.

| method | returns |
|---|---|
| `setup()` | `None`, or `{"missing": [...], "text": str}` |
| `tree(fresh=False)` | `{"configured", "setup", "ok", "error", "stale", "at", "tree": [node]}`; a node is `{"id", "name", "count", "inside", "children"}` |
| `find(q)` | `{"q", "ok", "degraded", "error", "results": [row]}`, at most 20 |
| `place(id)` | `{"row": row, "children": [{"id", "name", "count", "inside", "has_children"}]}` |
| `items(kind, id, page=1, size=24, q=None, fresh=False)` | `{"container": {"type", "id", "name", "path"}, "page", "size", "total", "pages", "q", "stale", "items": [{"id", "name", "desc", "qty", "tags", "img", "in", "updated"}]}`; `kind` is `location` or `item` |
| `item(id)` | `{"id", "name", "description", "qty", "tags", "location", "parent", "path", "chain", "notes", "photos", "img", "updated", "x"}` |
| `photo(id, which)` | `(bytes, mime type)`; `which` is `"thumb"` or `"0"` to `"7"` |
| `request(method, path, ...)` | `Reply(status, headers, body)` with `json()` |
| `forget()` | drops the memory caches and the login token; call it after writing |
| `status()` | `{"configured", "setup", "url", "token_file", "credential", "shared", "reachable", "error", "places"}`; `url` is `ok`, `missing` or `invalid`, `credential` is `token`, `login` or why the file cannot be used |
| `sweep()` | `{"removed", "bytes"}` after trimming the picture cache |

A `row` is `{"type": "item" or "location", "id", "name", "quantity", "path", "chain", "chain_names",
"count", "inside", "img", "x"}`. `path` lists names from the top; `chain` lists ids from the row
itself upwards.

`request` is the one authenticated door to the Homebox API, so that no other plugin has to touch the
credentials:

```python
reply = client.request("GET", "/items", params=[("q", "label")])
```

`method` is `GET`, `POST`, `PUT`, `PATCH` or `DELETE`; `path` is below `/api/v1`, of letters,
digits and `._~-/`, without empty or `..` parts; give `json=` or `body=` (with `content_type=`),
and optionally `max_bytes=` and `timeout=`. Anything but a 2xx answer raises. This plugin never
writes through it; a plugin that does is responsible for what it writes.

## Server point `homebox.row_fields`

```python
from orberad_homebox.points import RowField

api.points.contribute("homebox.row_fields", RowField("my-plugin", fn, budget_ms=50))
```

The id must be your plugin's id. `fn(row)` gets a copy of a row without `x` and returns a small JSON
object (at most 2 KB) or `None`; the result appears as `row["x"]["my-plugin"]` in search results,
places and items. A field that fails or takes too long is left out; the row is always shown.

## Browser points

- `homebox.row_badges`: `{id, render(row, ctx) => {text, tone?: 'info' | 'ok' | 'warn'} | null}`;
  at most 24 characters of `text` are shown.
- `homebox.row_actions`: `{id, label, icon?, applies?(row, ctx), run(row, ctx)}`.

`ctx` is `{sdk, where: 'result' | 'place' | 'item'}`. One that throws is skipped.
