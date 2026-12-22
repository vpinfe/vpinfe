"""Every owner's catalog as one, keyed the way the app serves it."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]


def _script() -> Any:
    spec = importlib.util.spec_from_file_location("i18n_script", ROOT / "scripts" / "i18n.py")
    assert spec is not None and spec.loader is not None, "scripts/i18n.py is gone"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def served(name: str = "en") -> dict[str, Any]:
    return dict(_script().merged(name))


def digest(value: Any) -> str:
    """The short hash the translators' staleness report keeps for an entry's English."""
    return str(_script().digest(value))
