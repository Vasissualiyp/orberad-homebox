"""The server point `homebox.row_fields`: what another plugin contributes, and how it is run."""

from __future__ import annotations

import copy
import json
import logging
import math
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from agentctl_core.kernel.clock import Clock
from agentctl_core.kernel.errors import PointError

ROW_FIELD_BYTES = 2048


@dataclass(frozen=True)
class RowField:
    """Extra data on result rows, found under `row["x"][id]`.

    `fn` gets a copy of the row (without "x") and returns a small JSON object or None. A result
    that takes longer than `budget_ms`, or is not a JSON object of at most 2 KB, is left out.
    """

    id: str  # the id of the contributing plugin
    fn: Callable[[dict], dict | None]
    budget_ms: int = 50


def check_row_field(item: RowField, owner: str) -> None:
    if not isinstance(item, RowField) or item.id != owner:
        raise PointError(f"homebox.row_fields: {owner} may only add a RowField with id {owner}")


class RowFields:
    """The contributed fields; a failing one never harms the row."""

    def __init__(self, log: logging.Logger, clock: Clock) -> None:
        self.fields: tuple[RowField, ...] = ()
        self._log, self._clock = log, clock
        self._warned: dict[str, float] = {}

    def apply(self, row: dict) -> dict:
        """`row` with what the fields add under "x"."""
        extra: dict[str, Any] = {}
        for field in self.fields:
            started = time.monotonic()
            try:
                value = field.fn(copy.deepcopy({k: v for k, v in row.items() if k != "x"}))
                if (time.monotonic() - started) * 1000 > field.budget_ms:
                    self._warn(field.id, "too slow")
                    continue
                if value is None:
                    continue
                text = json.dumps(value, allow_nan=False, ensure_ascii=False)
                if not isinstance(value, dict) or len(text.encode()) > ROW_FIELD_BYTES:
                    self._warn(field.id, "not a small JSON object")
                    continue
                extra[field.id] = json.loads(text)
            except Exception as error:  # another plugin's code
                self._warn(field.id, type(error).__name__)
        return {**row, "x": extra}

    def _warn(self, field_id: str, reason: str) -> None:
        """At most once a minute for each field."""
        now = self._clock.monotonic()
        if now - self._warned.get(field_id, -math.inf) >= 60:
            self._warned[field_id] = now
            self._log.warning("row field %s left out: %s", field_id, reason)
