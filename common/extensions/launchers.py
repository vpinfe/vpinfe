"""The launchers an extension may read and change: `ctx.launchers`.

Visual Pinball's, for now. Reading is `launchers:read`; turning a plugin on or off and
pointing a launcher at another program are `launchers:write`.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .offered import Offered, Registry

LAUNCHERS: Registry = {}


def offer_launcher(name: str, scope: str, run: Callable[..., Any]) -> None:
    """Core: let extensions call this on `ctx.launchers`, for anything declaring `scope`."""
    LAUNCHERS[name] = (scope, run)


class ExtensionLaunchers(Offered):
    def __init__(self, name: str, scopes: Any) -> None:
        super().__init__(name, scopes, LAUNCHERS)
