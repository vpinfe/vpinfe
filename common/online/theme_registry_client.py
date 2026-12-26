"""Fetching a theme catalog and checking it is one before trusting it."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from io import BytesIO
from typing import Any, TypeVar
from urllib.parse import urlsplit

import requests

from common.failures import why
from common.i18n import t
from common.security.http_client import OfflineError, get_bytes, get_json

logger = logging.getLogger("vpinfe.common.online.theme_registry_client")

BUILD_ATTEMPTS = 4
BUILD_PAUSE = 5.0

_Answer = TypeVar("_Answer")


def _worth_asking_again(exc: requests.RequestException) -> bool:
    """Whether the host failed rather than refused: a 5xx, a timeout, a dropped connection.
    An answer that says no, or that says wait, is the same on the next try."""
    if isinstance(exc, requests.HTTPError):
        return int(getattr(exc.response, "status_code", 0) or 0) >= 500
    if isinstance(exc, (OfflineError, requests.exceptions.SSLError)):
        return False
    return isinstance(exc, (requests.Timeout, requests.ConnectionError,
                            requests.exceptions.ChunkedEncodingError))


class ThemeRegistryError(Exception):
    pass


class ThemeRegistryClient:
    """Fetches one theme catalog and validates its shape before returning it."""

    def __init__(self, timeout: int = 10, attempts: int = 1, pause: float = 0.0) -> None:
        """`attempts` above one asks again, `pause` seconds longer each time, after a failure
        that may pass. The app leaves it at one."""
        self.timeout = timeout
        self.attempts = max(1, attempts)
        self.pause = pause

    @classmethod
    def for_build(cls) -> ThemeRegistryClient:
        return cls(attempts=BUILD_ATTEMPTS, pause=BUILD_PAUSE)

    def _asked(self, url: str, ask: Callable[[], _Answer]) -> _Answer:
        attempt = 1
        while True:
            try:
                return ask()
            except requests.RequestException as exc:
                if self.attempts > 1:
                    status = getattr(getattr(exc, "response", None), "status_code", None)
                    logger.warning("%s: %s (attempt %d of %d)", urlsplit(url).netloc,
                                   f"HTTP {status}" if status else type(exc).__name__,
                                   attempt, self.attempts)
                if attempt >= self.attempts or not _worth_asking_again(exc):
                    raise
                time.sleep(self.pause * attempt)
                attempt += 1

    def fetch_json(self, url: str) -> dict:
        try:
            payload = self._asked(url, lambda: get_json(url, timeout=self.timeout))
        except requests.RequestException as exc:
            raise ThemeRegistryError(why(exc, url)) from exc
        except ValueError as exc:
            raise ThemeRegistryError(why(exc)) from exc

        if not isinstance(payload, dict):
            raise ThemeRegistryError(t("said.why.unreadable_at",
                                       host=urlsplit(url).hostname or url))
        return payload

    def fetch_any(self, url: str) -> Any:
        """JSON that need not be an object, such as a host's list of commits."""
        return get_json(url, timeout=self.timeout)

    def download_zip(self, url: str, limit: int | None = None) -> BytesIO:
        try:
            return BytesIO(self._asked(url, lambda: get_bytes(url, limit=limit)))
        except requests.RequestException as exc:
            raise ThemeRegistryError(why(exc, url)) from exc
