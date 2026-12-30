"""The Homebox page in a real browser, over the fixture server with canned answers."""

from __future__ import annotations

import contextlib
import os
import re
from collections.abc import Iterator
from typing import Any

import pytest

pytest.importorskip("playwright.sync_api")

from orberad.testing import browser, web
from playwright.sync_api import expect

from conftest import ROOT

from .page_stub import MARKUP, ident

SIZES = {"desktop": browser.DESKTOP, "phone": browser.PHONE}
SHOTS = ROOT / "test-results"


@contextlib.contextmanager
def opened(size: str = "desktop", theme: str = "light") -> Iterator[tuple[Any, Any, Any]]:
    """A paired page on a server of its own; the console must stay clean."""
    path = os.pathsep.join([str(ROOT / "src"), str(ROOT / "tests" / "e2e")])
    env = {"PYTHONPATH": path, "ORBERAD_CONTRIB": "page_stub:CONTRIBUTOR,page_stub:EXT"}
    with (
        web.ServerProcess("--fixture", "--seed", "0", "--clock", "manual", env=env) as server,
        browser.browser_page("chromium", SIZES[size], theme) as page,
    ):
        watch = browser.watch_console(page)
        browser.paired_page(server, page)
        yield page, server, watch
        browser.assert_clean(watch)


def go_home(page: Any, server: Any) -> None:
    page.goto(f"{server.url}app/x/homebox")
    expect(page.get_by_test_id("homebox-page")).to_be_visible()


def post(page: Any, path: str, body: dict[str, Any]) -> Any:
    return page.evaluate(
        """async ([path, body]) => {
          const session = await (await fetch('/api/session')).json();
          const answer = await fetch(path, {
            method: 'POST',
            headers: {'content-type': 'application/json', 'x-orberad-csrf': session.csrf,
                      'x-orberad-via': 'click'},
            body: JSON.stringify(body),
          });
          return answer.json();
        }""",
        [path, body],
    )


def mode(page: Any, value: str) -> None:
    post(page, "/api/x/homebox/stub", {"mode": value})


def node(page: Any, name: str) -> Any:
    return page.get_by_test_id(f"homebox-node-{ident(name)}")


def card(page: Any, name: str) -> Any:
    return page.get_by_test_id(f"homebox-card-{ident(name)}")


def open_place(page: Any, *names: str) -> None:
    """From the tree: disclose the places above and click the last one."""
    for name in names[:-1]:
        page.get_by_test_id(f"homebox-toggle-{ident(name)}").click()
    node(page, names[-1]).locator(".homebox-main").first.click()
    expect(page.get_by_test_id("homebox-place").locator("h2")).to_have_text(names[-1])


def find(page: Any, q: str) -> None:
    page.get_by_test_id("homebox-search").fill(q)
    expect(page.get_by_test_id("homebox-results").locator("li, p").first).to_be_visible()


@pytest.mark.parametrize("size", SIZES)
def test_the_navigation_reaches_the_page(size: str) -> None:
    with opened(size) as (page, _, _):
        if size == "phone":
            page.locator(".ribbon").get_by_role("button", name="More").click()
            page.locator(".more-pages").get_by_text("Homebox", exact=True).click()
        else:
            page.locator('.rail [data-page="homebox"]').click()
        page.wait_for_url(re.compile(r"/app/x/homebox$"))
        expect(page.get_by_test_id("homebox-tree")).to_contain_text("Storeroom")


def test_the_setup_card() -> None:
    with opened() as (page, server, watch):
        mode(page, "setup")
        go_home(page, server)
        setup = page.get_by_test_id("homebox-setup")
        expect(setup.locator("pre")).to_contain_text('url = "http://homebox.example.com:7745"')
        expect(setup).to_contain_text("chmod 600")
        expect(page.get_by_test_id("homebox-search")).to_be_hidden()
        watch.allow(r"503")
        page.goto(f"{server.url}app/x/homebox/item/{ident('Hammer')}")
        expect(page.get_by_test_id("homebox-setup")).to_be_visible()


def test_a_viewer_is_told_to_use_an_owner_device() -> None:
    with opened() as (page, server, _):
        link = post(page, "/api/pair", {"via": "click", "viewer": True})["link"]
        # a second browser context: Playwright's sync API cannot be started twice
        with contextlib.closing(page.context.browser.new_context(**browser.DESKTOP)) as context:
            context.set_default_timeout(10_000)
            other = context.new_page()
            watch = browser.watch_console(other)
            watch.allow(r"403")
            browser.paired_page(server, other, link)
            go_home(other, server)
            expect(other.get_by_test_id("homebox-viewer")).to_have_text(
                "Homebox needs an owner device."
            )
            expect(other.get_by_test_id("homebox-search")).to_be_hidden()
            browser.assert_clean(watch)


def test_the_tree_shows_counts_and_remembers_what_is_open() -> None:
    with opened() as (page, server, _):
        go_home(page, server)
        expect(node(page, "Storeroom")).to_contain_text("0 items · 37 inside")
        expect(node(page, "Pegboard")).to_be_hidden()
        toggle = page.get_by_test_id(f"homebox-toggle-{ident('Storeroom')}")
        toggle.click()
        expect(toggle).to_have_attribute("aria-expanded", "true")
        expect(node(page, "Pegboard")).to_contain_text("2 items · 35 inside")
        expect(node(page, "Mezzanine")).to_contain_text("0 items")
        expect(node(page, "Mezzanine")).not_to_contain_text("inside")
        page.reload()
        expect(node(page, "Pegboard")).to_be_visible()


@pytest.mark.parametrize("size", SIZES)
def test_search_shows_paths_and_what_another_plugin_adds(size: str) -> None:
    with opened(size) as (page, server, _):
        go_home(page, server)
        find(page, "label")
        first = page.get_by_test_id("homebox-result-0")
        expect(first).to_contain_text("Label maker")
        expect(first).to_contain_text("Storeroom › Pegboard")
        expect(first.get_by_test_id("homebox-badge-stub")).to_have_text("In Studio")
        expect(page.get_by_test_id("homebox-result-1")).to_contain_text("item ×3")
        if size == "phone":
            expect(first.get_by_test_id("homebox-action-stub")).to_be_hidden()
            first.get_by_role("button", name="Actions for Label maker").click()
            page.get_by_role("menuitem", name="Say hi").click()
        else:
            first.get_by_test_id("homebox-action-stub").click()
        expect(page.locator(".toast")).to_contain_text("hi Label maker")
        find(page, "zzz")
        expect(page.get_by_test_id("homebox-results")).to_contain_text('No match for "zzz"')
        page.get_by_role("button", name="Clear the search").click()
        expect(page.get_by_test_id("homebox-tree")).to_be_visible()


def test_back_returns_to_the_previous_screen() -> None:
    with opened() as (page, server, _):
        go_home(page, server)
        find(page, "label")
        page.get_by_test_id("homebox-result-0").locator(".homebox-main").click()
        expect(page.get_by_test_id("homebox-item").locator("h2")).to_have_text("Label maker")
        page.go_back()
        expect(page.get_by_test_id("homebox-result-0")).to_contain_text("Label maker")
        expect(page.get_by_test_id("homebox-search")).to_have_value("label")
        page.get_by_test_id("homebox-result-0").locator(".homebox-main").click()
        page.get_by_test_id("homebox-crumb-0").click()
        expect(page.get_by_test_id("homebox-tree")).to_be_visible()
        expect(page.get_by_test_id("homebox-search")).to_have_value("")


def test_a_place_with_its_crumbs_pages_and_filter() -> None:
    with opened() as (page, server, _):
        go_home(page, server)
        open_place(page, "Storeroom", "Pegboard")
        expect(page.get_by_test_id("homebox-crumb-0")).to_have_text("All places")
        expect(page.get_by_test_id("homebox-crumb-1")).to_have_text("Storeroom")
        expect(page.get_by_test_id("homebox-crumb-2")).to_have_attribute("aria-current", "page")
        image = card(page, "Label maker").locator("img")
        expect(image).to_be_visible()
        page.wait_for_function("img => img.naturalWidth > 0", arg=image.element_handle())
        expect(card(page, "Spare box").locator(".homebox-letter")).to_have_text("S")

        page.get_by_test_id(f"homebox-child-{ident('Parts bin')}").click()
        items = page.get_by_test_id("homebox-items")
        expect(items).to_contain_text("Page 1 of 2")
        expect(card(page, MARKUP).locator(".homebox-name")).to_have_text(MARKUP)
        expect(items.locator("b")).to_have_count(0)
        expect(page.get_by_test_id("homebox-prev")).to_be_disabled()
        page.get_by_test_id("homebox-next").click()
        expect(items).to_contain_text("Page 2 of 2")
        expect(card(page, "Bolt M30")).to_be_visible()
        page.get_by_test_id("homebox-prev").click()
        expect(items).to_contain_text("Page 1 of 2")
        page.get_by_test_id("homebox-filter").fill("label")
        expect(items.locator(".homebox-tile")).to_have_count(1)
        expect(card(page, "Label tape")).to_contain_text("×3")


def test_a_failed_load_of_items_offers_retry() -> None:
    with opened() as (page, server, watch):
        go_home(page, server)
        mode(page, "fail")
        watch.allow(r"502")
        open_place(page, "Storeroom")
        items = page.get_by_test_id("homebox-items")
        expect(items).to_contain_text("Could not load the items: homebox unreachable")
        mode(page, "ok")
        items.get_by_role("button", name="Retry").click()
        expect(items).to_contain_text("No items here")


def test_an_item_its_photos_and_what_is_inside() -> None:
    with opened() as (page, server, _):
        go_home(page, server)
        open_place(page, "Upstairs", "Larder", "Tin 4")
        card(page, "Pen markers").click()
        item = page.get_by_test_id("homebox-item")
        photo = page.get_by_test_id("homebox-photo")
        expect(item).to_contain_text("1 / 2")
        expect(photo).to_have_attribute("src", re.compile(r"which=0$"))
        page.get_by_test_id("homebox-photo-next").click()
        expect(item).to_contain_text("2 / 2")
        expect(photo).to_have_attribute("src", re.compile(r"which=1$"))
        page.get_by_test_id("homebox-photo-prev").click()
        expect(item).to_contain_text("1 / 2")
        expect(item).to_contain_text("Second line.")
        expect(item).to_contain_text("Updated")
        expect(item.get_by_text("Inside", exact=True)).to_be_hidden()

        page.goto(f"{server.url}app/x/homebox/item/{ident('Spare box')}")
        expect(item.get_by_text("Inside", exact=True)).to_be_visible()
        expect(page.get_by_test_id("homebox-photo")).to_have_count(0)
        card(page, "Hammer").click()
        expect(item.locator("h2")).to_have_text("Hammer")
        expect(page.get_by_test_id("homebox-crumb-3")).to_have_text("Spare box")
        page.get_by_test_id("homebox-crumb-3").click()
        expect(item.locator("h2")).to_have_text("Spare box")


def test_the_notes_when_homebox_is_unreachable() -> None:
    with opened() as (page, server, _):
        mode(page, "stale")
        go_home(page, server)
        note = page.get_by_test_id("homebox-note")
        expect(note).to_contain_text("Homebox unreachable: showing places saved at")
        expect(node(page, "Storeroom")).to_be_visible()
        find(page, "storeroom")
        expect(note).to_have_text("Homebox unreachable: only place names were searched")


# the lowest WCAG contrast among the words that are dimmed or boxed and carry a count or a state
CONTRAST = """() => {
  const canvas = document.createElement('canvas').getContext('2d', {willReadFrequently: true});
  const rgba = (color) => {
    canvas.clearRect(0, 0, 1, 1);
    canvas.fillStyle = color;
    canvas.fillRect(0, 0, 1, 1);
    return [...canvas.getImageData(0, 0, 1, 1).data];
  };
  const light = (color) => {
    const [r, g, b] = color.map((v) => v / 255)
      .map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const behind = (el) => {
    for (; el; el = el.parentElement) {
      const color = rgba(getComputedStyle(el).backgroundColor);
      if (color[3] === 255) return color;
    }
    return rgba(getComputedStyle(document.body).backgroundColor);
  };
  const words = '.homebox-path, .homebox-tag, .homebox-muted, .homebox-badge, .homebox-note';
  const found = [...document.querySelectorAll(words)].filter((el) => el.offsetParent);
  const ratios = found.map((el) => {
    const [a, b] = [light(rgba(getComputedStyle(el).color)), light(behind(el))];
    return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
  });
  return ratios.length ? Math.min(...ratios) : null;
}"""


def readable(page: Any) -> None:
    assert page.evaluate(CONTRAST) >= 4.5


def shoot(page: Any, name: str) -> None:
    page.wait_for_function("() => [...document.images].every((img) => img.complete)")
    page.screenshot(path=SHOTS / f"{name}.png", scale="css")


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("size", SIZES)
def test_screenshots(size: str, theme: str) -> None:
    SHOTS.mkdir(exist_ok=True)
    with opened(size, theme) as (page, server, _):
        go_home(page, server)
        page.get_by_test_id(f"homebox-toggle-{ident('Storeroom')}").click()
        shoot(page, f"tree-{size}-{theme}")
        readable(page)
        find(page, "label")
        shoot(page, f"results-{size}-{theme}")
        readable(page)
        page.get_by_role("button", name="Clear the search").click()
        open_place(page, "Pegboard")  # Storeroom is still open
        expect(card(page, "Spare box")).to_be_visible()
        shoot(page, f"place-{size}-{theme}")
        readable(page)
        card(page, "Label maker").click()
        expect(page.get_by_test_id("homebox-photo")).to_be_visible()
        shoot(page, f"item-{size}-{theme}")
        readable(page)
        mode(page, "stale")
        go_home(page, server)
        expect(page.get_by_test_id("homebox-note")).to_be_visible()
        shoot(page, f"stale-{size}-{theme}")
        readable(page)
