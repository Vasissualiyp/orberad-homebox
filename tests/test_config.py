from __future__ import annotations

import os

import pytest

from orberad_homebox.config import (
    MAX_CRED,
    Credential,
    Settings,
    read_credential,
    setup_of,
    shared,
)
from orberad_homebox.errors import NOT_CONFIGURED, HomeboxError


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        ("http://homebox.example.com:7745", "http://homebox.example.com:7745"),
        ("http://homebox.example.com:7745/", "http://homebox.example.com:7745"),
        ("https://box1.example.com/api/v1", "https://box1.example.com"),
        ("https://box1.example.com/inventory/api/v1/", "https://box1.example.com/inventory"),
        ("http://[::1]:7745", "http://[::1]:7745"),
    ],
)
def test_urls_kept(given: str, kept: str) -> None:
    settings = Settings.from_view({"url": given})
    assert (settings.url, settings.url_problem) == (kept, "")


@pytest.mark.parametrize(
    "given",
    [
        "http://alice:pw@example.com",
        "http://homebox.example.com/?a=1",
        "http://homebox.example.com/#x",
        "http://homebox.example.com /",
        " http://homebox.example.com",
        "http://home\x00box.local",
        "ftp://homebox.example.com",
        "homebox.example.com:7745",
        "http://",
        "http://homebox.example.com:port",
        7,
    ],
)
def test_urls_refused(given: object) -> None:
    settings = Settings.from_view({"url": given})
    assert (settings.url, settings.url_problem) == ("", "invalid")


def test_defaults_and_clamps() -> None:
    empty = Settings.from_view({})
    assert (empty.url_problem, empty.token_file) == ("missing", "")
    assert (empty.timeout_s, empty.cache_mb) == (8, 200)
    wild = Settings.from_view({"timeout_s": 999, "cache_mb": 1, "token_file": "~/cred"})
    assert (wild.timeout_s, wild.cache_mb) == (30, 10)
    assert wild.token_file == os.path.expanduser("~/cred")
    odd = Settings.from_view({"timeout_s": "9", "cache_mb": True})
    assert (odd.timeout_s, odd.cache_mb) == (8, 200)


@pytest.mark.parametrize(
    "text",
    ["abc123\n", "Bearer abc123", "bearer abc123", '"abc123"', "# mine\n\nabc123\n\n"],
)
def test_token_forms(tmp_path, text: str) -> None:
    path = tmp_path / "cred"
    path.write_text(text)
    assert read_credential(str(path)) == (Credential("Bearer abc123", None, None), "")


@pytest.mark.parametrize(
    "text",
    [
        "EMAIL=alice@example.com\nPASSWORD=s3cret=x\n",
        "# login\nexport email='alice@example.com'\nexport Password=\"s3cret=x\"\n",
        "\ufeffEMAIL = alice@example.com\r\nPASSWORD = s3cret=x\r\n",
    ],
)
def test_login_forms(tmp_path, text: str) -> None:
    path = tmp_path / "cred"
    path.write_text(text, encoding="utf-8")
    assert read_credential(str(path))[0] == Credential(None, "alice@example.com", "s3cret=x")


@pytest.mark.parametrize(
    ("data", "reason"),
    [
        (b"", "empty"),
        (b" \n\n", "empty"),
        (b"EMAIL=alice@example.com\n", "no token or EMAIL and PASSWORD"),
        (b"two words\n", "no token or EMAIL and PASSWORD"),
        (b"one\ntwo\n", "no token or EMAIL and PASSWORD"),
        (b"x" * (MAX_CRED + 1), "too large"),
        (b"\xff\xfe\x00", "not UTF-8"),
    ],
)
def test_credential_refusals(tmp_path, data: bytes, reason: str) -> None:
    path = tmp_path / "cred"
    path.write_bytes(data)
    assert read_credential(str(path)) == (None, reason)


def test_credential_not_there(tmp_path) -> None:
    assert read_credential("") == (None, "missing")
    assert read_credential(str(tmp_path / "none")) == (None, "missing")
    assert read_credential(str(tmp_path)) == (None, "unreadable")
    os.mkfifo(tmp_path / "pipe")
    assert read_credential(str(tmp_path / "pipe")) == (None, "unreadable")


def test_repr_hides_values() -> None:
    assert repr(Credential("Bearer hidden", None, None)) == "Credential(token)"
    login = Credential(None, "alice@example.com", "hidden")
    assert repr(login) == str(login) == "Credential(login)"


def test_shared(tmp_path) -> None:
    path = tmp_path / "cred"
    path.write_text("abc")
    path.chmod(0o600)
    assert not shared(str(path))
    path.chmod(0o640)
    assert shared(str(path))
    assert not shared(str(tmp_path / "none"))


def test_setup(tmp_path) -> None:
    path = tmp_path / "cred"
    both = setup_of(Settings.from_view({}))
    assert both == {"missing": ["url", "token_file"], "text": NOT_CONFIGURED}
    bad = setup_of(Settings.from_view({"url": "ftp://x", "token_file": str(path)}))
    assert bad["missing"] == ["url", "token_file"]
    assert "http or https" in bad["text"] and "token_file: missing" in bad["text"]
    assert str(path) not in bad["text"]
    path.write_text("abc")
    ready = {"url": "http://homebox.example.com", "token_file": str(path)}
    assert setup_of(Settings.from_view(ready)) is None


def test_upstream_status_has_its_own_name() -> None:
    error = HomeboxError("homebox_error", "homebox answered 500", status=500)
    assert (error.status, error.exit, error.extra) == (502, 1, {"upstream_status": 500})
