"""Fetching over HTTP, with a timeout every time.

A thin wrapper over requests rather than a client: the point is that no call site can
forget the timeout and hang the app on a server that never answers, or ask a host again
before the time it said to wait.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
import os
import threading
import time
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

import requests

from common import service_errors
from common.atomic_write import staged_for
from common.i18n import t
from common.security import pinned_certificates

DEFAULT_TIMEOUT = 15
DOWNLOAD_TIMEOUT = 60
QUIET_SECONDS = 60.0

# Set to refuse every host but this machine, as an offline machine would.
OFFLINE = "VPINFE_OFFLINE"

logger = logging.getLogger("vpinfe.common.security.http_client")

_quiet: dict[str, float] = {}
_quiet_lock = threading.Lock()


class HostQuietError(requests.RequestException):
    """A host that said wait, asked before the time it gave."""

    def __init__(self, host: str, until: float, **kwargs: Any) -> None:
        self.host = host
        self.until = until
        super().__init__(t("said.why.rate_limited_at", host=host,
                           time=datetime.fromtimestamp(until).strftime("%H:%M")), **kwargs)


class OfflineError(requests.ConnectionError):
    """A host outside this machine, asked while OFFLINE is set."""


def unreachable(log: logging.Logger, what: str, exc: requests.RequestException) -> None:
    refused = isinstance(exc, (HostQuietError, OfflineError))
    log.log(logging.DEBUG if refused else logging.WARNING, "%s: %s", what, exc)


def _clock(when: float) -> str:
    return datetime.fromtimestamp(when).strftime("%H:%M:%S")


def _host(url: str) -> str:
    return urlsplit(url).netloc.lower()


def _loopback(url: str) -> bool:
    name = (urlsplit(url).hostname or "").lower()
    if name == "localhost":
        return True
    try:
        return ipaddress.ip_address(name).is_loopback
    except ValueError:
        return False


def _number(value: str | None) -> float | None:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def _retry_after(value: str | None, now: float) -> float | None:
    if value is None:
        return None
    seconds = _number(value)
    if seconds is not None:
        return now + seconds
    try:
        return parsedate_to_datetime(value).timestamp()
    except (TypeError, ValueError):
        return None


def _wait_until(response: requests.Response, now: float) -> float | None:
    """When the host said to ask again, or None when this answer is not a wait."""
    headers = response.headers
    remaining = headers.get("x-ratelimit-remaining")
    limited = remaining is not None or "retry-after" in headers
    if not (response.status_code == 429 or (response.status_code == 403 and limited)):
        return None
    said = _retry_after(headers.get("retry-after"), now)
    if said is None and _number(remaining) == 0:
        said = _number(headers.get("x-ratelimit-reset"))
    return said if said is not None and said > now else now + QUIET_SECONDS


def require_reachable(url: str) -> None:
    """Raise OfflineError where `url` is outside this machine and OFFLINE is set.

    The gate itself asks this. A transport that cannot go through it - a connection kept
    open for a whole transfer, a session that signs its own requests - asks it first.
    """
    if os.environ.get(OFFLINE, "").strip() and not _loopback(url):
        raise OfflineError(f"{_host(url)} is outside this machine and {OFFLINE} is set")


def _asked(verb: Callable[..., requests.Response], url: str, *, trust: str | None = None,
           **kwargs: Any) -> requests.Response:
    """`trust` is a certificate fingerprint to meet in place of the one kept for an https
    address, or `pinned_certificates.UNVERIFIED` for a call that carries no secret."""
    host = _host(url)
    require_reachable(url)
    now = time.time()
    with _quiet_lock:
        until = _quiet.get(host, 0.0)
    if until > now:
        raise HostQuietError(host, until)
    response = pinned_certificates.sending(verb, url, trust)(url, **kwargs)
    wait = _wait_until(response, time.time())
    if wait is not None:
        with _quiet_lock:
            _quiet[host] = wait
        logger.warning("%s said to wait; not asking it again until %s", host, _clock(wait))
        response.close()
        raise HostQuietError(host, wait, response=response)
    return response


def get_response(url: str, *, timeout: float = DEFAULT_TIMEOUT,
                 headers: dict[str, str] | None = None,
                 stream: bool = False) -> requests.Response:
    """The answer whatever its status, for a caller that reads the status itself: a 404
    that means nothing held. A host that said wait still raises HostQuietError. With
    `stream` the body is left unread, and the caller closes the response."""
    return _asked(requests.get, url, timeout=timeout, headers=headers, stream=stream)


def post_response(url: str, payload: Any = None, *, timeout: float = DEFAULT_TIMEOUT,
                  headers: dict[str, str] | None = None) -> requests.Response:
    """POST a JSON body and return the answer whatever its status."""
    return _asked(requests.post, url, json=payload, timeout=timeout, headers=headers)


def get_json(
        url: str, *, timeout: float = DEFAULT_TIMEOUT, headers: dict[str, str] | None = None,
        trust: str | None = None) -> Any:
    response = _asked(requests.get, url, timeout=timeout, headers=headers, trust=trust)
    response.raise_for_status()
    try:
        return response.json()
    except json.JSONDecodeError as exc:
        raise ValueError(t("said.why.unreadable_at", host=_host(url))) from exc


def put_json(url: str, payload: Any, *, timeout: float = DEFAULT_TIMEOUT,
             headers: dict[str, str] | None = None, trust: str | None = None) -> Any:
    """PUT a JSON body and read the answer back. Same rule as the readers: a timeout
    every time, so no call site can hang the app on a server that never answers."""
    response = _asked(requests.put, url, json=payload, timeout=timeout, headers=headers,
                      trust=trust)
    response.raise_for_status()
    try:
        return response.json()
    except json.JSONDecodeError:
        return None


def post_json(url: str, payload: Any = None, *, timeout: float = DEFAULT_TIMEOUT,
              headers: dict[str, str] | None = None, trust: str | None = None) -> Any:
    """POST a JSON body and read the answer back.

    An empty answer is None rather than an error: a 202 that says a thing was started
    need not describe it, and one route here goes down as its own response is sent.
    """
    response = _asked(requests.post, url, json=payload, timeout=timeout, headers=headers,
                      trust=trust)
    response.raise_for_status()
    try:
        return response.json()
    except json.JSONDecodeError:
        return None


def get_text(url: str, *, timeout: float = DEFAULT_TIMEOUT,
             headers: dict[str, str] | None = None) -> str:
    response = _asked(requests.get, url, timeout=timeout, headers=headers)
    response.raise_for_status()
    return response.text


def get_bytes(url: str, *, timeout: int = DOWNLOAD_TIMEOUT,
              headers: dict[str, str] | None = None, limit: int | None = None) -> bytes:
    """The body at `url`. With `limit`, a body over that many bytes is refused as it
    arrives, so a source cannot fill memory by naming something large."""
    if limit is None:
        response = _asked(requests.get, url, timeout=timeout, headers=headers)
        response.raise_for_status()
        return response.content
    with _asked(requests.get, url, timeout=timeout, headers=headers, stream=True) as response:
        response.raise_for_status()
        body = bytearray()
        for chunk in response.iter_content(chunk_size=64 * 1024):
            body.extend(chunk)
            if len(body) > limit:
                raise requests.RequestException(
                    t("said.why.too_large_at", host=_host(url), size=limit // (1024 * 1024)))
        return bytes(body)


def get_if_changed(url: str, etag: str = "", *, timeout: int = DOWNLOAD_TIMEOUT,
                   limit: int = 20 * 1024 * 1024) -> tuple[bytes, str] | None:
    """The body at `url` and the ETag it came with, or None when the host says the copy
    behind `etag` is still current. A body over `limit` bytes is refused, so a source
    cannot fill the disk by naming something large."""
    headers = {"If-None-Match": etag} if etag else None
    with _asked(requests.get, url, timeout=timeout, headers=headers, stream=True) as response:
        if response.status_code == 304:
            return None
        response.raise_for_status()
        body = bytearray()
        for chunk in response.iter_content(chunk_size=64 * 1024):
            body.extend(chunk)
            if len(body) > limit:
                raise requests.RequestException(
                    t("said.why.too_large_at", host=_host(url), size=limit // (1024 * 1024)))
        return bytes(body), response.headers.get("etag", "")


def download_file(
    url: str,
    dest: Path,
    *,
    timeout: int = DOWNLOAD_TIMEOUT,
    headers: dict[str, str] | None = None,
    chunk_size: int = 1024 * 1024,
    progress: Callable[[int], None] | None = None,
) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with _asked(requests.get, url, timeout=timeout, headers=headers, stream=True) as response:
        response.raise_for_status()
        if response.headers.get("content-type", "").partition(";")[0].strip().lower() \
                == "text/html":
            raise service_errors.NotAFileError(urlsplit(url).hostname or "")
        written = 0
        with open(dest, "wb") as fh:
            for chunk in response.iter_content(chunk_size=chunk_size):
                if chunk:
                    fh.write(chunk)
                    written += len(chunk)
                    if progress is not None:
                        progress(written)


# The most a file of each family may be, whatever size an offer declares.
CEILINGS = {"image": 64 * 1024 * 1024, "video": 256 * 1024 * 1024, "audio": 64 * 1024 * 1024}
MAX_HOPS = 5
_REDIRECTS = frozenset({301, 302, 303, 307, 308})
_ALGORITHMS = frozenset({"md5", "sha1", "sha256", "sha512"})
_LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1"})


class DamagedDownloadError(requests.RequestException):
    """A download core refused to keep: past its size, the wrong bytes, or from a host the
    source did not declare. Nothing was written to the target."""


@dataclass(frozen=True)
class Downloaded:
    size: int
    md5: str


def _hasher(algorithm: str) -> Any:
    name = algorithm.lower() or "md5"
    if name not in _ALGORITHMS:
        raise DamagedDownloadError(t("said.why.damaged_download"))
    return hashlib.new(name)


def _declared_hop(url: str, hosts: Collection[str]) -> None:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    secure = parts.scheme == "https" or (parts.scheme == "http" and host in _LOOPBACK)
    if not secure or host not in {one.lower() for one in hosts}:
        raise DamagedDownloadError(t("said.why.undeclared_at", host=_host(url)))


def download_checked(url: str, dest: Path, *, hosts: Collection[str], size: int = 0,
                     ceiling: int = CEILINGS["video"], digest: str = "",
                     algorithm: str = "md5", timeout: int = DOWNLOAD_TIMEOUT,
                     progress: Callable[[int], None] | None = None) -> Downloaded:
    """Fetch `url` to `dest` only over https from `hosts`, following each redirect by hand
    and checking the host it names. The bytes replace `dest` only once they are no more than
    the smaller of `ceiling` and the declared `size`, exactly that size when one is declared,
    and match `digest`; any other outcome leaves `dest` as it was."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    limit = min(size, ceiling) if size else ceiling
    asked = _hasher(algorithm) if digest else None
    md5 = hashlib.md5()
    written = 0
    where = url
    for _hop in range(MAX_HOPS + 1):
        _declared_hop(where, hosts)
        response = _asked(requests.get, where, timeout=timeout, stream=True,
                          allow_redirects=False)
        if response.status_code not in _REDIRECTS:
            break
        moved = response.headers.get("location", "")
        response.close()
        if not moved:
            raise DamagedDownloadError(t("said.why.damaged_download"))
        where = urljoin(where, moved)
    else:
        raise DamagedDownloadError(t("said.why.damaged_download"))
    with response, staged_for(dest) as staged:
        response.raise_for_status()
        told = _number(response.headers.get("content-length"))
        if told is not None and told > limit:
            raise DamagedDownloadError(t("said.why.damaged_download"))
        with open(staged, "wb") as handle:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                if not chunk:
                    continue
                written += len(chunk)
                if written > limit:
                    raise DamagedDownloadError(t("said.why.damaged_download"))
                handle.write(chunk)
                md5.update(chunk)
                if asked is not None:
                    asked.update(chunk)
                if progress is not None:
                    progress(written)
        if (size and written != size) or (asked is not None
                                          and asked.hexdigest() != digest.lower()):
            raise DamagedDownloadError(t("said.why.damaged_download"))
    return Downloaded(size=written, md5=md5.hexdigest())
