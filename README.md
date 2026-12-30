# orberad-homebox

<img src="docs/orberad.svg" align="right" width="72" alt="The logo of Orberad">

A plugin of [Orberad](https://github.com/Vasissualiyp/orberad) that reads your
[Homebox](https://homebox.software) inventory and shows it, as a page and as the command `orberad homebox`.

![A place: its sub-places and its items, with made-up things](docs/screenshots/place.png)

## What it does

- The tree of places with item counts, a search over items and places, a place with its sub-places and items, and an
  item with its photos.
- It is **read only**: nothing in it creates, changes or deletes anything in Homebox.

## What you need

- Orberad 1.13 or newer (below 2).
- A Homebox server that the computer running Orberad can reach over HTTP or HTTPS.
- An API token, or the e-mail and password of a Homebox user.

No third-party Python packages are needed.

## Install

1. Install [Orberad](https://github.com/Vasissualiyp/orberad).
2. Add the plugin:

   ```sh
   orberad plugin add https://github.com/Vasissualiyp/orberad-homebox
   ```

3. Put the token, or the login, in a file readable only by you (`chmod 600`). It holds either the token on one line,
   or two lines:

   ```sh
   EMAIL=alice@example.com
   PASSWORD=your-password
   ```

   Keys may have `export ` in front and values may be quoted; lines starting with `#` are ignored. At most 4096 bytes.
4. Add to `~/.config/orberad/config.toml`:

   ```toml
   [plugins.homebox]
   url = "http://homebox.example.com:7745"
   token_file = "~/.config/orberad-homebox/credentials"
   ```

5. Run `orberad web restart`.
6. `orberad homebox status` says what is missing and whether Homebox answers. Until both settings are there, the page
   shows how to set them.

**From a checkout** instead of `orberad plugin add`, name the directory in `config.toml`, then restart:

```toml
[plugins]
paths = ["/home/alice/src/orberad-homebox"]
```

**Update, switch off, remove:**

```sh
orberad plugin update homebox
orberad plugin disable homebox       # and: orberad plugin enable homebox
orberad plugin remove homebox        # keeps its settings and state; --purge deletes them
orberad web restart                # after any of these
```

A directory named in `paths` cannot be removed with `remove`: take it out of the file. See
[Plugins](https://github.com/Vasissualiyp/orberad/blob/main/docs/plugins.md).

## Use it

### The page

"Homebox" is under More, on a desktop and on a phone. Search for "label" to get the items and
places that match, each with its path (`Storeroom › Pegboard`); without a search the page shows the tree of places. A place lists
its sub-places and its items, 24 to a page, with a filter. An item shows its photos, description,
tags and notes, and what it contains.

If Homebox cannot be reached, the tree saved in the last 24 hours is shown with a note, and a search
looks through the names of places only.

![Search results with the path of each item](docs/screenshots/search.png)

<img src="docs/screenshots/phone.png" width="28%" alt="A place on a phone">

The pictures show made-up things from the tests, with no real Homebox.

### The command

```sh
orberad homebox ls                     # the places as a tree (--fresh asks Homebox again)
orberad homebox find "label"           # items and places
orberad homebox show ID                # a place or an item (--type location|item)
orberad homebox items location ID      # its items (--page, --size, --q)
orberad homebox item ID                # everything about one item
orberad homebox status                 # set up? reachable?
```

Add `--json` for data. Exit codes: 0 success, 1 Homebox trouble, 2 not set up or bad input, 4 not
found.

## Settings

All are read from `[plugins.homebox]` in `config.toml`. `url` and `token_file` decide where your credentials are sent,
so they are set in **config.toml only**: the Settings page shows them read-only and the web cannot
change them. The other two can also be changed on the Settings page; restart to apply.

| setting | default | where | meaning |
|---|---|---|---|
| `url` | empty | config.toml only | `http://` or `https://` with a host; no user, query or fragment |
| `token_file` | empty | config.toml only | the file with the credentials; read for every request |
| `timeout_s` | 8 | config.toml or web | seconds to wait for Homebox (1 to 30) |
| `cache_mb` | 200 | config.toml or web | room for pictures kept on disk, in megabytes (10 to 5000) |

## Privacy and security

- **Read only.** The plugin itself sends only `GET` requests and, with an e-mail and password, the
  login request. Its service for other plugins can send any Homebox API request, writes too, with your credentials, so a
  plugin you add (such as [homebox-pack](https://github.com/Vasissualiyp/orberad-homebox-pack)) can change your inventory.
- **Owner only.** Every route needs an owner device; viewer devices are refused. There is no MCP
  tool. The command is allowed inside agents, so **an agent on this computer can read your
  inventory** with `orberad homebox`, as anyone with your shell can.
- **Credentials.** Only the path of the file is configured. Its content is not logged, returned,
  cached on disk or put into error messages; the login token stays in memory. No proxy is used and
  no redirect followed, so the credentials go only to `url`. With plain `http` they cross the network
  unencrypted: use `https` unless that network is yours.
- **Data from Homebox** is cleaned, cut to length and shown as text. Pictures must be JPEG, PNG or
  WebP within size limits.
- **What is kept.** Only memory caches and a disposable picture cache under the program's cache
  directory (readable by you only; removed after 7 days). Deleting it loses nothing.

## Limits / not verified yet

- The tests use a made-up Homebox. No real Homebox server is part of them.
- With Homebox unreachable, a search looks through the names of places only.

## For other plugins

The service `homebox.client` 1.0, the server point `homebox.row_fields` and the browser points `homebox.row_badges`
and `homebox.row_actions`: [docs/for-plugins.md](docs/for-plugins.md).

## Development

In a clone, with a Python environment that has Orberad and its development tools
(`pip install -e '../orberad[dev]'`):

```sh
python -m pytest                  # everything, with a made-up Homebox
scripts/check fast                # lint, Python tests, JavaScript tests
scripts/check e2e                 # the browser tests
orberad plugin check .
```

`PYTHON` names another interpreter for `scripts/check`. The JavaScript tools are installed by
`npm ci` on the first lint. The browser tests need Playwright's Chromium
(`playwright install chromium`).

## Licence

AGPL-3.0-or-later. See [LICENSE](LICENSE).
