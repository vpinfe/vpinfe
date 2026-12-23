"""The VPinMediaDB source as its extension registers it, for tests of core that need a catalog.

Core ships no catalog of its own, so a test that wants one builds the real source through
the extension's `register`, with the host's own checks in between.
"""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from common import i18n
from common.extensions import reach
from common.extensions.context import ExtensionSources
from common.online import sources
from common.online.sources import Source
from extensions import vpinmediadb as extension
from extensions.vpinmediadb import catalog


def _build() -> Source:
    from pathlib import Path

    i18n.own("ext.vpinmediadb", Path(extension.__file__).resolve().parent / "i18n")
    context = SimpleNamespace(
        t=lambda key, **_: i18n.t(f"ext.vpinmediadb.{key}"),
        sources=ExtensionSources("vpinmediadb", ("games:read",), (reach.LIBRARY,),
                                 official=True))
    with patch.object(sources, "_sources", {}), patch.object(sources, "_built_in_loaded", True):
        extension.register(context)
        built = sources.get("vpinmediadb")
    assert built is not None
    return built


SOURCE = _build()
ID = catalog.ID


def present(case: unittest.TestCase) -> None:
    """Register the VPinMediaDB source for the length of one test."""
    sources.register(SOURCE)
    case.addCleanup(sources.unregister, ID)
