"""Item photos: which attachment to ask for, what is accepted, and a disposable disk cache.

Nothing here opens a connection: the bytes come through the `fetch` callable the caller
passes in. Pictures are never decoded; type and dimensions are read from their headers.
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path

from orberad.kernel.clock import Clock, SystemClock

from orberad_homebox.errors import HomeboxError
from orberad_homebox.model import photo_list, uuid_of

THUMB_MAX = 1_000_000
PHOTO_MAX = 6_000_000
SIDE_MAX = 8192
PIXELS_MAX = 40_000_000
SWEEP_EVERY = 50  # writes
MIME = {"jpg": "image/jpeg", "png": "image/png", "webp": "image/webp"}

_OURS = re.compile(r"[0-9a-f]{32}\.(?:jpg|png|webp)|\..*\.tmp")
# JPEG start-of-frame markers; C4, C8 and CC lie in the same range but are not frames.
_SOF = frozenset(range(0xC0, 0xD0)) - {0xC4, 0xC8, 0xCC}
_BARE = frozenset({0x01, *range(0xD0, 0xD9)})  # markers without a length
_SCAN_OR_END = frozenset({0xD9, 0xDA})


def image_format(data: bytes) -> str | None:
    """ "jpg", "png" or "webp" by the magic bytes, else None."""
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


def image_size(data: bytes, fmt: str) -> tuple[int, int] | None:
    """(width, height) as the header states them; None when it cannot be read."""
    reader = {"png": _png_size, "jpg": _jpeg_size, "webp": _webp_size}.get(fmt)
    size = reader(data) if reader else None
    return size if size and size[0] > 0 and size[1] > 0 else None


def _png_size(data: bytes) -> tuple[int, int] | None:
    if len(data) < 24 or data[12:16] != b"IHDR":
        return None
    return int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")


def _webp_size(data: bytes) -> tuple[int, int] | None:
    if len(data) < 30:
        return None
    chunk = data[12:16]
    if chunk == b"VP8X":
        width = int.from_bytes(data[24:27], "little") + 1
        return width, int.from_bytes(data[27:30], "little") + 1
    if chunk == b"VP8L" and data[20] == 0x2F:
        bits = int.from_bytes(data[21:25], "little")
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if chunk == b"VP8 " and data[23:26] == b"\x9d\x01\x2a":
        width = int.from_bytes(data[26:28], "little") & 0x3FFF
        return width, int.from_bytes(data[28:30], "little") & 0x3FFF
    return None


def _jpeg_size(data: bytes) -> tuple[int, int] | None:
    at = 2
    while at + 4 <= len(data) and data[at] == 0xFF:
        marker = data[at + 1]
        if marker == 0xFF:  # fill byte
            at += 1
            continue
        if marker in _BARE:
            at += 2
            continue
        if marker in _SCAN_OR_END:
            return None
        length = int.from_bytes(data[at + 2 : at + 4], "big")
        if marker in _SOF:
            if length < 7 or at + 9 > len(data):
                return None
            height = int.from_bytes(data[at + 5 : at + 7], "big")
            return int.from_bytes(data[at + 7 : at + 9], "big"), height
        if length < 2:
            return None
        at += 2 + length
    return None


def _thumbnail_id(photo: dict) -> object:
    thumbnail = photo.get("thumbnail")
    return thumbnail.get("id") if isinstance(thumbnail, dict) else None


def candidates(raw_item: dict, which: str) -> list[str]:
    """The attachment ids to try, in order, for `which` = "thumb" or "0" to "7"."""
    photos = photo_list(raw_item)
    if which == "thumb":
        first = photos[0] if photos else {}
        wanted = [
            raw_item.get("thumbnailId"),
            raw_item.get("imageId"),
            _thumbnail_id(first),
            first.get("id"),
        ]
    else:
        index = int(which) if which in tuple("01234567") else len(photos)
        wanted = [photos[index].get("id")] if index < len(photos) else []
    return list(dict.fromkeys(found for value in wanted if (found := uuid_of(value))))


def _check(data: bytes, cap: int) -> str:
    """The format of an acceptable picture; refuses anything else."""
    if len(data) > cap:
        raise HomeboxError("too_large", "image too large")
    fmt = image_format(data)
    size = image_size(data, fmt) if fmt else None
    if fmt is None or size is None:
        raise HomeboxError("not_an_image", "not an image")
    width, height = size
    if width > SIDE_MAX or height > SIDE_MAX or width * height > PIXELS_MAX:
        raise HomeboxError("too_large", "image too large")
    return fmt


class PhotoCache:
    """Accepted pictures on disk, private to the owner. Deleting the directory loses nothing."""

    def __init__(
        self,
        directory: Path,
        *,
        max_bytes: int,
        max_files: int = 4000,
        ttl_s: float = 7 * 86400,
        clock: Clock | None = None,
    ) -> None:
        self.directory = Path(directory)
        self.max_bytes, self.max_files, self.ttl_s = max_bytes, max_files, ttl_s
        self._clock = clock or SystemClock()
        self._writes = 0
        self._lock = threading.Lock()

    def get(
        self,
        item_id: str,
        attachment_id: str,
        *,
        fetch: Callable[[str, int], bytes],
        cap: int,
    ) -> tuple[bytes, str]:
        """(bytes, MIME type) from the cache, else fetched, checked and stored."""
        if not (uuid_of(item_id) and uuid_of(attachment_id)):
            raise HomeboxError("bad_request", "bad id")
        name = hashlib.sha256(f"{item_id}/{attachment_id}".encode()).hexdigest()[:32]
        for fmt, mime in MIME.items():
            data = self._read(self.directory / f"{name}.{fmt}", cap)
            if data is not None and image_format(data) == fmt:
                _check(data, cap)
                return data, mime
        data = fetch(f"/items/{item_id}/attachments/{attachment_id}", cap)
        fmt = _check(data, cap)
        self._store(self.directory / f"{name}.{fmt}", data)
        return data, MIME[fmt]

    def _read(self, path: Path, cap: int) -> bytes | None:
        """A cached file, never through a symlink; reading it marks it as used."""
        try:
            # O_NONBLOCK: opening a FIFO put there by someone else must not hang.
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as file:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    return None
                data = file.read(cap + 1)
                self._touch(fd)
                return data
        except OSError:
            return None

    def _touch(self, target: int | str) -> None:
        now = self._clock.now()
        os.utime(target, (now, now))

    def _store(self, path: Path, data: bytes) -> None:
        temporary = None
        try:
            self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.directory.chmod(0o700)
            fd, temporary = tempfile.mkstemp(dir=self.directory, prefix=".", suffix=".tmp")
            with os.fdopen(fd, "wb") as file:
                os.fchmod(fd, 0o600)
                file.write(data)
            self._touch(temporary)
            os.replace(temporary, path)
        except OSError:  # a full or read-only disk only costs the cache
            if temporary is not None:
                _unlink(temporary)
            return
        with self._lock:
            self._writes += 1
            due = self._writes % SWEEP_EVERY == 0
        if due:
            self.sweep()

    def sweep(self) -> dict:
        """Remove expired files, then the oldest until under both caps. Returns how many
        files and bytes were removed."""
        kept: list[tuple[float, int, str]] = []
        removed = freed = 0
        try:
            with os.scandir(self.directory) as entries:
                for entry in entries:
                    if not _OURS.fullmatch(entry.name):
                        continue
                    try:
                        info = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if stat.S_ISREG(info.st_mode):
                        kept.append((info.st_mtime, info.st_size, entry.path))
        except OSError:
            return {"removed": 0, "bytes": 0}
        kept.sort()
        oldest_allowed = self._clock.now() - self.ttl_s
        count, total = len(kept), sum(size for _, size, _ in kept)
        for mtime, size, path in kept:
            if mtime >= oldest_allowed and count <= self.max_files and total <= self.max_bytes:
                break
            count, total = count - 1, total - size
            if _unlink(path):
                removed, freed = removed + 1, freed + size
        return {"removed": removed, "bytes": freed}


def _unlink(path: str) -> bool:
    try:
        os.unlink(path)
    except OSError:
        return False
    return True
