"""The default theme a release carries, and placing it in the themes folder when none is there."""

from __future__ import annotations

import json
import logging
import os
import shutil
import tempfile
from collections.abc import Mapping
from pathlib import Path

from common.config.paths import THEMES_DIR, bundled
from common.extensions import fingerprint
from common.online import theme_sources
from common.security import accepted

logger = logging.getLogger("vpinfe.common.online.theme_bundled")

FOLDER = "bundled_themes"
LIST_NAME = "files.json"
BUNDLED_DIR = bundled(FOLDER)

_STAGING_PREFIX = ".placing-"


def write_list(root: Path | str, versions: Mapping[str, str]) -> Path:
    """The files each named theme under `root` is made of, as `read_list` reads them."""
    root = Path(root)
    held = {name: {"version": version, "files": fingerprint.hash_files(root / name)}
            for name, version in versions.items()}
    target = root / LIST_NAME
    target.write_text(json.dumps(held, indent=2, sort_keys=True), encoding="utf-8")
    return target


def read_list(root: Path | str) -> dict[str, dict[str, str]]:
    """`{theme: {path: sha256}}` for the themes `root` holds, empty where it has no list,
    as in a source checkout."""
    try:
        held = json.loads((Path(root) / LIST_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(held, dict):
        return {}
    return {name: dict(one["files"]) for name, one in held.items()
            if isinstance(one, dict) and isinstance(one.get("files"), dict)}


def place() -> list[str]:
    """Copy each bundled theme that is not in the themes folder yet. Returns the names.

    A copy that differs from the build's list is left where it is: a theme missing a file
    would be installed as the version the online check then finds up to date.
    """
    placed = []
    for name, expected in read_list(BUNDLED_DIR).items():
        target = THEMES_DIR / name
        if os.path.lexists(target):
            continue
        source = BUNDLED_DIR / name
        wrong = fingerprint.differences(expected, fingerprint.hash_files(source)
                                        if source.is_dir() else {})
        if wrong:
            logger.warning("The bundled theme %s does not match its list (%s), not placing it",
                           name, ", ".join(wrong[:5]))
            continue
        staging = ""
        try:
            THEMES_DIR.mkdir(parents=True, exist_ok=True)
            staging = tempfile.mkdtemp(prefix=_STAGING_PREFIX, dir=THEMES_DIR)
            shutil.copytree(source, staging, dirs_exist_ok=True)
            os.rename(staging, target)
        except OSError:
            if staging:
                shutil.rmtree(staging, ignore_errors=True)
            if not os.path.lexists(target):
                logger.exception("Could not place the bundled theme %s in %s", name, THEMES_DIR)
            continue
        accepted.accept_theme(name, theme_sources.stock_list())
        logger.info("Placed the bundled theme %s", name)
        placed.append(name)
    return placed
