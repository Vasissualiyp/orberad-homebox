"""A second plugin used by the tests: it extends Homebox rows without any change to Homebox.

`tree` writes it out as a plugin of its own, for `[plugins] paths`; `CONTRIBUTOR` is the same
contributor for boots inside the test process.
"""

from __future__ import annotations

from pathlib import Path

from agentctl_core.testing import plugins

from ext.plugin import Plugin

HERE = Path(__file__).resolve().parent
CONTRIBUTOR = Plugin()


def tree(root: Path) -> Path:
    """The plugin `homebox-ext` as a tree under `root`."""
    made = plugins.make_tree(
        root / "homebox-ext",
        "homebox-ext",
        body=(HERE / "plugin.py").read_text(encoding="utf-8"),
        requires={"homebox": "*"},
    )
    static = made / "src" / "actl_homebox_ext" / "static"
    static.mkdir()
    (static / "ext.js").write_text((HERE / "ext.js").read_text(encoding="utf-8"), encoding="utf-8")
    return made
