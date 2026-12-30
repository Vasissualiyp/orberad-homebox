"""One desktop run through the real routes, against the stand-in Homebox and a second plugin."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

pytest.importorskip("playwright.sync_api")

from agentctl_core.testing import browser, plugins, web
from playwright.sync_api import expect

import ext
from conftest import ROOT
from fake_homebox import ITEM, LOC, FakeHomebox


@pytest.fixture
def fake() -> Iterator[FakeHomebox]:
    found = FakeHomebox()
    yield found
    found.close()


@pytest.mark.parametrize("credential", ["token", "login"])
def test_search_open_and_look_at_photos(
    credential: str, fake: FakeHomebox, isolated: Path, tmp_path: Path
) -> None:
    write = fake.write_token if credential == "token" else fake.write_login
    token_file = write(tmp_path / "credentials")
    config = isolated / "config"
    config.mkdir(parents=True, exist_ok=True)
    (config / "config.toml").write_text(
        f"[plugins.homebox]\nurl = {json.dumps(fake.url)}\n"
        f"token_file = {json.dumps(str(token_file))}\n"
    )
    plugins.home_with([ROOT, ext.tree(tmp_path)], isolated)
    with (
        web.ServerProcess() as server,
        browser.browser_page() as page,
    ):
        watch = browser.watch_console(page)
        browser.paired_page(server, page)
        page.goto(f"{server.url}app/x/homebox")
        page.get_by_test_id("homebox-search").fill("label")
        iron = page.get_by_test_id("homebox-results").locator("li", has_text="Label maker")
        expect(iron.get_by_test_id("homebox-badge-homebox-ext")).to_have_text("In Studio")
        iron.get_by_test_id("homebox-action-homebox-ext").click()
        expect(page.locator(".toast")).to_contain_text("marked Label maker")

        iron.locator(".homebox-main").click()
        expect(page.get_by_test_id("homebox-item").locator("h2")).to_have_text("Label maker")
        page.get_by_test_id("homebox-item").wait_for()
        page.locator('[data-testid^="homebox-crumb-"]', has_text="Pegboard").click()
        expect(page.get_by_test_id("homebox-place").locator("h2")).to_have_text("Pegboard")
        expect(page.get_by_test_id(f"homebox-card-{ITEM['Spare box']}")).to_be_visible()

        page.goto(f"{server.url}app/x/homebox/loc/{LOC['Tin 4']}")
        page.get_by_test_id(f"homebox-card-{ITEM['Pen markers']}").click()
        photo = page.get_by_test_id("homebox-photo")
        expect(photo).to_have_attribute("src", re.compile(r"which=0$"))
        page.get_by_test_id("homebox-photo-next").click()
        expect(photo).to_have_attribute("src", re.compile(r"which=1$"))
        page.wait_for_function("img => img.naturalWidth > 0", arg=photo.element_handle())
        browser.assert_clean(watch)
    assert fake.writes == []
    assert fake.logins == (1 if credential == "login" else 0)
