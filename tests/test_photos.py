"""Photo checks and the disk cache."""

from __future__ import annotations

import os
import stat
import struct
import uuid
import zlib

import pytest
from agentctl_core.kernel.clock import FakeClock

from actl_homebox import photos
from actl_homebox.errors import HomeboxError

ITEM, ONE, TWO, THREE, FOUR = (str(uuid.uuid5(uuid.NAMESPACE_URL, str(n))) for n in range(5))


def png(width: int = 8, height: int = 8, padding: int = 0) -> bytes:
    def chunk(kind: bytes, body: bytes) -> bytes:
        checksum = struct.pack(">I", zlib.crc32(kind + body))
        return struct.pack(">I", len(body)) + kind + body + checksum

    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    pixels = zlib.compress(b"\x00" * 9 * 8)
    end = chunk(b"IDAT", pixels) + chunk(b"IEND", b"")
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + end + b"\0" * padding


def jpeg(width: int, height: int) -> bytes:
    app0 = b"\xff\xe0" + struct.pack(">H", 16) + b"JFIF\0" + b"\0" * 9
    frame = b"\xff\xc0" + struct.pack(">HBHHB", 11, 8, height, width, 1) + b"\x01\x11\x00"
    return b"\xff\xd8" + app0 + b"\xff" + frame + b"\xff\xd9"


def webp(chunk: bytes, body: bytes) -> bytes:
    data = b"WEBP" + chunk + struct.pack("<I", len(body)) + body
    return b"RIFF" + struct.pack("<I", len(data)) + data


class Fetch:
    def __init__(self, data: bytes) -> None:
        self.data, self.paths = data, []

    def __call__(self, path: str, cap: int) -> bytes:
        self.paths.append(path)
        return self.data


def cache_at(path, **kwargs):
    return photos.PhotoCache(path, max_bytes=kwargs.pop("max_bytes", 10**7), **kwargs)


def test_format_by_magic_bytes():
    assert photos.image_format(png()) == "png"
    assert photos.image_format(jpeg(4, 4)) == "jpg"
    assert photos.image_format(webp(b"VP8X", b"\0" * 10)) == "webp"
    for other in (b"", b"GIF89a....", b"<svg/>", b"RIFF\0\0\0\0WAVE"):
        assert photos.image_format(other) is None


def test_sizes_from_headers():
    assert photos.image_size(png(640, 480), "png") == (640, 480)
    assert photos.image_size(jpeg(300, 200), "jpg") == (300, 200)
    extended = b"\0" * 4 + (1023).to_bytes(3, "little") + (767).to_bytes(3, "little")
    assert photos.image_size(webp(b"VP8X", extended), "webp") == (1024, 768)
    lossless = b"\x2f" + (99 | (49 << 14)).to_bytes(4, "little") + b"\0" * 8
    assert photos.image_size(webp(b"VP8L", lossless), "webp") == (100, 50)
    lossy = b"\0" * 3 + b"\x9d\x01\x2a" + struct.pack("<HH", 320, 240)
    assert photos.image_size(webp(b"VP8 ", lossy), "webp") == (320, 240)


@pytest.mark.parametrize(
    ("data", "fmt"),
    [
        (png()[:20], "png"),
        (jpeg(4, 4)[:22], "jpg"),
        (b"\xff\xd8\xff\xda\x00\x02", "jpg"),
        (b"\xff\xd8\xff\xe0\x00\x00", "jpg"),
        (webp(b"ALPH", b"\0" * 10), "webp"),
        (png(0, 8), "png"),
    ],
)
def test_unreadable_header(data, fmt):
    assert photos.image_size(data, fmt) is None


def test_get_stores_privately_and_fetches_once(tmp_path):
    directory = tmp_path / "plugins" / "photos"
    cache, fetch = cache_at(directory), Fetch(png())
    for _ in range(2):
        assert cache.get(ITEM, ONE, fetch=fetch, cap=photos.THUMB_MAX) == (png(), "image/png")
    assert fetch.paths == [f"/items/{ITEM}/attachments/{ONE}"]
    (stored,) = directory.iterdir()
    assert stored.suffix == ".png"
    assert stat.S_IMODE(stored.stat().st_mode) == 0o600
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700


def test_a_symlink_in_the_cache_is_not_read(tmp_path):
    directory = tmp_path / "photos"
    cache = cache_at(directory)
    cache.get(ITEM, ONE, fetch=Fetch(png()), cap=photos.THUMB_MAX)
    (stored,) = directory.iterdir()
    outside = tmp_path / "outside.png"
    outside.write_bytes(png(16, 16))
    stored.unlink()
    stored.symlink_to(outside)
    fetch = Fetch(png())
    assert cache.get(ITEM, ONE, fetch=fetch, cap=photos.THUMB_MAX)[0] == png()
    assert len(fetch.paths) == 1
    assert outside.read_bytes() == png(16, 16)
    assert not stored.is_symlink()


@pytest.mark.parametrize(
    ("data", "cap", "code"),
    [
        (b"<html>no</html>", photos.PHOTO_MAX, "not_an_image"),
        (png()[:20], photos.PHOTO_MAX, "not_an_image"),
        (png(50_000, 50_000), photos.PHOTO_MAX, "too_large"),
        (png(8193, 1), photos.PHOTO_MAX, "too_large"),
        (png(8000, 8000), photos.PHOTO_MAX, "too_large"),
        (png(padding=200), 100, "too_large"),
    ],
)
def test_refused_pictures_are_not_stored(tmp_path, data, cap, code):
    directory = tmp_path / "photos"
    with pytest.raises(HomeboxError) as error:
        cache_at(directory).get(ITEM, ONE, fetch=Fetch(data), cap=cap)
    assert error.value.code == code
    assert not directory.exists()


def test_a_cached_picture_over_the_cap_is_refused(tmp_path):
    cache = cache_at(tmp_path / "photos")
    cache.get(ITEM, ONE, fetch=Fetch(png(padding=200)), cap=photos.PHOTO_MAX)
    with pytest.raises(HomeboxError) as error:
        cache.get(ITEM, ONE, fetch=Fetch(b""), cap=100)
    assert error.value.code == "too_large"


def test_only_uuids_are_fetched(tmp_path):
    fetch = Fetch(png())
    with pytest.raises(HomeboxError):
        cache_at(tmp_path / "photos").get(ITEM, "../x", fetch=fetch, cap=100)
    assert fetch.paths == []


def test_an_unwritable_cache_still_answers(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("")
    cache = cache_at(blocker / "photos")
    assert cache.get(ITEM, ONE, fetch=Fetch(png()), cap=photos.THUMB_MAX)[1] == "image/png"


def fill(tmp_path, clock, ages, **kwargs):
    """A cache with one file of each age in seconds; returns it and the paths."""
    directory = tmp_path / "photos"
    cache = cache_at(directory, clock=clock, **kwargs)
    paths = []
    for attachment, age in zip((ONE, TWO, THREE, FOUR), ages, strict=False):
        before = set(directory.iterdir()) if directory.exists() else set()
        cache.get(ITEM, attachment, fetch=Fetch(png()), cap=photos.THUMB_MAX)
        (path,) = set(directory.iterdir()) - before
        os.utime(path, (clock.now() - age, clock.now() - age))
        paths.append(path)
    return cache, paths


def test_sweep_by_age(tmp_path):
    cache, (old, new) = fill(tmp_path, FakeClock(), [8 * 86400, 60])
    assert cache.sweep() == {"removed": 1, "bytes": len(png())}
    assert not old.exists()
    assert new.exists()


def test_sweep_by_size(tmp_path):
    cache, paths = fill(tmp_path, FakeClock(), [10, 40, 20, 30])
    cache.max_bytes = 2 * len(png())
    assert cache.sweep() == {"removed": 2, "bytes": 2 * len(png())}
    assert [p.exists() for p in paths] == [True, False, True, False]


def test_sweep_by_count_keeps_the_recently_read(tmp_path):
    clock = FakeClock()
    cache, paths = fill(tmp_path, clock, [30, 20, 10])
    cache.get(ITEM, ONE, fetch=Fetch(b""), cap=photos.THUMB_MAX)  # a read touches it
    cache.max_files = 2
    assert cache.sweep()["removed"] == 1
    assert [p.exists() for p in paths] == [True, False, True]


def test_sweep_without_a_directory(tmp_path):
    assert cache_at(tmp_path / "absent").sweep() == {"removed": 0, "bytes": 0}


def test_sweep_after_every_fiftieth_write(tmp_path):
    cache = cache_at(tmp_path / "photos", max_files=10)
    for number in range(photos.SWEEP_EVERY):
        attachment = str(uuid.uuid5(uuid.NAMESPACE_DNS, str(number)))
        cache.get(ITEM, attachment, fetch=Fetch(png()), cap=photos.THUMB_MAX)
    assert len(list((tmp_path / "photos").iterdir())) == 10


def attachment(ident, thumbnail=None, *, primary=False, kind="photo"):
    entry = {"id": ident, "type": kind, "primary": primary}
    if thumbnail:
        entry["thumbnail"] = {"id": thumbnail}
    return entry


def test_thumb_candidates_in_order():
    raw = {
        "thumbnailId": ONE,
        "imageId": TWO,
        "attachments": [attachment(FOUR, kind="manual"), attachment(THREE, FOUR, primary=True)],
    }
    assert photos.candidates(raw, "thumb") == [ONE, TWO, FOUR, THREE]


def test_thumb_candidates_without_duplicates_or_bad_ids():
    raw = {"thumbnailId": ONE, "imageId": "../../x", "attachments": [attachment(ONE, TWO)]}
    assert photos.candidates(raw, "thumb") == [ONE, TWO]
    assert photos.candidates({"imageId": 7, "attachments": "junk"}, "thumb") == []
    assert photos.candidates({"thumbnailId": ONE + "\n"}, "thumb") == []


def test_numbered_candidates_put_the_primary_first():
    entries = [attachment("no", primary=True), attachment(ONE), attachment(TWO, primary=True)]
    raw = {"attachments": entries}
    assert photos.candidates(raw, "0") == [TWO]
    assert photos.candidates(raw, "1") == [ONE]
    assert photos.candidates(raw, "2") == []
    assert photos.candidates(raw, "7") == []
