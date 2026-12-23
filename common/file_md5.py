"""The hash a file is recorded under."""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path

logger = logging.getLogger("vpinfe.common.file_md5")


def file_md5(path: str | Path) -> str:
    """The file's own hash, or "" when it cannot be read."""
    try:
        with open(path, "rb") as handle:
            digest = hashlib.md5()
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
            return digest.hexdigest()
    except OSError:
        logger.debug("Could not hash %s", path, exc_info=True)
        return ""
