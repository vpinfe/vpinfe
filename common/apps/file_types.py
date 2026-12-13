"""A file type as a person types it, and as a launcher stores it.

Stored lowercase with the dot, the way `Claim.suffixes` holds them, so a stored type can
be put into a claim as it is.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

# The key a Generic launcher holds its list under.
KEY = "table_types"

# What VPS calls the program a file type is for, for the types no app claims.
VPS_FORMATS = {".vpt": "VP9", ".fpt": "FP"}


def parse(text: Any) -> str:
    """`.fpt` for `fpt`, `FPT`, `.FPT` and `*.fpt`; "" for what is not a file type: nothing
    after the dot, a space, or a slash."""
    typed = str(text or "").strip().lower().lstrip("*")
    if not typed:
        return ""
    typed = typed if typed.startswith(".") else f".{typed}"
    if len(typed) < 2 or any(one in typed for one in " \t/\\*?"):
        return ""
    return typed


def clean(values: Any) -> list[str]:
    """What a stored list reads as: each entry parsed, the ones that are not types left
    out, and no type twice, in the order given."""
    held = values if isinstance(values, Iterable) and not isinstance(values, (str, bytes)) else []
    return list(dict.fromkeys(one for one in (parse(each) for each in held) if one))
