"""The settings of `[plugins.homebox]` and the credential file they point to."""

from __future__ import annotations

import math
import os
import re
import stat
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from orberad_homebox.errors import NOT_CONFIGURED

MAX_CRED = 4096

_TOKEN = re.compile(r"[!-~]+")  # printable ASCII, no spaces: safe in a header


def _number(value: object, default: float, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or math.isnan(value):
        return float(default)
    return float(min(max(value, low), high))


def _normal_url(value: str) -> str:
    """The base address without trailing "/" and "/api/v1", or "" when it is not acceptable."""
    if any(c.isspace() or not c.isprintable() for c in value) or "?" in value or "#" in value:
        return ""
    try:
        parts = urlsplit(value)
        _ = parts.port  # raises on a port that is no number or out of range
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or not parts.hostname or "@" in parts.netloc:
        return ""
    path = parts.path.rstrip("/").removesuffix("/api/v1").rstrip("/")
    return f"{parts.scheme}://{parts.netloc}{path}"


@dataclass(frozen=True)
class Settings:
    url: str
    url_problem: str  # "" | "missing" | "invalid"
    token_file: str
    timeout_s: float
    cache_mb: float

    @classmethod
    def from_view(cls, view: Mapping[str, Any]) -> Settings:
        raw = view.get("url", "")
        url, problem = "", "missing"
        if raw not in ("", None):
            url = _normal_url(raw) if isinstance(raw, str) else ""
            problem = "" if url else "invalid"
        token_file = view.get("token_file", "")
        if not isinstance(token_file, str):
            token_file = ""
        return cls(
            url=url,
            url_problem=problem,
            token_file=os.path.expanduser(token_file) if token_file else "",
            timeout_s=_number(view.get("timeout_s", 8), 8, 1, 30),
            cache_mb=_number(view.get("cache_mb", 200), 200, 10, 5000),
        )


@dataclass(frozen=True)
class Credential:
    token: str | None  # "Bearer ..." form
    email: str | None
    password: str | None

    def __repr__(self) -> str:
        return "Credential(token)" if self.token else "Credential(login)"


def bearer(token: str) -> str:
    """`token` with exactly one "Bearer " in front."""
    if token[:7].lower() == "bearer ":
        token = token[7:].strip()
    return f"Bearer {token}"


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def _parse(text: str) -> Credential | None:
    lines = [line.strip() for line in text.splitlines()]
    lines = [line for line in lines if line and not line.startswith("#")]
    if len(lines) == 1 and "=" not in lines[0]:
        header = bearer(_unquote(lines[0]))
        return Credential(header, None, None) if _TOKEN.fullmatch(header[7:]) else None
    values: dict[str, str] = {}
    for line in lines:
        key, found, value = line.removeprefix("export ").partition("=")
        if found:
            values[key.strip().upper()] = _unquote(value)
    email, password = values.get("EMAIL"), values.get("PASSWORD")
    if email and password:
        return Credential(None, email, password)
    return None


def read_credential(path: str) -> tuple[Credential | None, str]:
    """(credential, "") or (None, why not). The reason never quotes the file or its path."""
    if not path:
        return None, "missing"
    try:
        # O_NONBLOCK: a pipe put in the file's place must not hang the reader.
        fd = os.open(os.path.expanduser(path), os.O_RDONLY | os.O_NONBLOCK)
        try:  # checked before the descriptor gets a file object: a directory would leak it
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return None, "unreadable"
            data = os.read(fd, MAX_CRED + 1)
        finally:
            os.close(fd)
    except FileNotFoundError:
        return None, "missing"
    except (OSError, ValueError):
        return None, "unreadable"
    if len(data) > MAX_CRED:
        return None, "too large"
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None, "not UTF-8"
    if not text.strip():
        return None, "empty"
    credential = _parse(text)
    return (credential, "") if credential else (None, "no token or EMAIL and PASSWORD")


def shared(path: str) -> bool:
    """Whether the group or others may read the file."""
    try:
        return bool(os.stat(os.path.expanduser(path)).st_mode & (stat.S_IRGRP | stat.S_IROTH))
    except (OSError, ValueError):
        return False


def setup_of(settings: Settings) -> dict | None:
    """What still has to be set, as {"missing": [...], "text": ...}; None when all is there."""
    missing, reasons = [], []
    if settings.url_problem:
        missing.append("url")
        if settings.url_problem == "invalid":
            reasons.append("url must be a plain http or https address")
    credential, reason = read_credential(settings.token_file)
    if credential is None:
        missing.append("token_file")
        if settings.token_file:
            reasons.append(f"token_file: {reason}")
    if not missing:
        return None
    detail = f" ({'; '.join(reasons)})" if reasons else ""
    return {"missing": missing, "text": NOT_CONFIGURED + detail}
