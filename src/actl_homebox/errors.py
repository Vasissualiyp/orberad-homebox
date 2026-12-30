"""The one error type of the plugin: a stable code and a fixed text.

The message never holds credentials, the configured address or anything Homebox sent.
"""

from __future__ import annotations

from collections.abc import Sequence

from agentctl_core.kernel.errors import ActlError

# code -> (HTTP status, CLI exit)
CODES: dict[str, tuple[int, int]] = {
    "not_configured": (503, 2),
    "bad_request": (400, 2),
    "not_found": (404, 4),
    "no_image": (404, 4),
    "not_an_image": (415, 1),
    "too_large": (413, 1),
    "busy": (503, 1),
    "homebox_unreachable": (502, 1),
    "homebox_refused": (502, 1),
    "homebox_error": (502, 1),
    "homebox_bad_answer": (502, 1),
    "homebox_redirect": (502, 1),
}

NOT_CONFIGURED = "Homebox is not set up: set url and token_file in [plugins.homebox] of config.toml"
NOT_FOUND = "not found in Homebox"


class HomeboxError(ActlError):
    """A refusal or an upstream problem.

    `extra` goes into error answers next to the code and the message. A `status` given here (the
    status Homebox answered with) is kept as `extra["upstream_status"]`, so that it cannot be
    taken for the status of our own answer, which is `self.status`.
    """

    def __init__(self, code: str, message: str, **extra: object) -> None:
        super().__init__(message)
        if "status" in extra:
            extra["upstream_status"] = extra.pop("status")
        self.code, self.message, self.extra = code, message, dict(extra)
        self.status, self.exit = CODES[code]


def not_configured(missing: Sequence[str]) -> HomeboxError:
    return HomeboxError("not_configured", NOT_CONFIGURED, missing=list(missing))


def not_found() -> HomeboxError:
    return HomeboxError("not_found", NOT_FOUND)
