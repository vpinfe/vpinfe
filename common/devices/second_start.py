"""Starting VPinFE while this install is already running on the device.

The second copy finds the running one on its HTTP port, does what When VPinFE Starts says -
asks it to open the frontend, or opens the Manager in the browser itself - says so in one
line and exits. Anything else holding the port is left to `port_check`, which names the
setting.
"""

from __future__ import annotations

import ipaddress
import logging
from typing import Any
from urllib.parse import urlsplit

import requests

from common.config.config_access import ConfigSource, NetworkConfig
from common.devices import browser_opener, install_identity, port_check, startup
from common.i18n import t
from common.runtime import lifecycle
from common.security import http_client, pinned_certificates

logger = logging.getLogger("vpinfe.common.devices.second_start")

_TIMEOUT = 3
_WILDCARDS = ("", "0.0.0.0", "::", "localhost")


def _hosts(bind: str) -> list[str]:
    """Where this device's own server can be reached: loopback, which the server trusts,
    and the address it is bound to when that is one particular address."""
    found = ["127.0.0.1"]
    name = bind.strip()
    if name.lower() in _WILDCARDS:
        return found
    try:
        if ipaddress.ip_address(name).is_loopback:
            return found
    except ValueError:
        pass
    return [*found, name]


def _get(url: str) -> Any:
    return http_client.get_json(url, timeout=_TIMEOUT, trust=pinned_certificates.UNVERIFIED)


def running_install(network: NetworkConfig) -> str | None:
    """The base address of the server on this device that is this install, or None when
    nothing answers as it. Only the install's own id counts: another VPinFE on the same
    port is not this one."""
    mine = install_identity.install_id()
    if not mine:
        return None
    for host in _hosts(network.http_bind):
        for scheme in ("http", "https"):
            base = f"{scheme}://{host}:{network.http_port}"
            try:
                said = _get(f"{base}/api/v1/")
            except (requests.RequestException, ValueError):
                continue
            if isinstance(said, dict) and said.get("name") == "VPinFE" \
                    and said.get("install_id") == mine:
                return base
    return None


def _frontend_can_open(base: str) -> bool:
    try:
        listed = _get(f"{base}/api/v1/actions")
    except (requests.RequestException, ValueError):
        return False
    for entry in (listed or {}).get("actions") or []:
        if entry.get("scope") == lifecycle.FRONTEND and entry.get("action") == lifecycle.START:
            return bool(entry.get("available"))
    return False


def _open_frontend(base: str) -> bool:
    try:
        done = http_client.post_json(
            f"{base}/api/v1/actions",
            {"scope": lifecycle.FRONTEND, "action": lifecycle.START,
             "reason": t("said.second_start.reason")},
            timeout=_TIMEOUT, trust=pinned_certificates.UNVERIFIED)
    except (requests.RequestException, ValueError):
        logger.exception("The running VPinFE did not open the frontend")
        return False
    return isinstance(done, dict) and bool(done.get("performed"))


def _manager_link(base: str) -> str:
    parts = urlsplit(base)
    return f"{parts.scheme}://localhost:{parts.port}/"


def _say(key: str) -> None:
    print(t(key), flush=True)


def hand_over(network: NetworkConfig, config: ConfigSource) -> bool:
    """True when this install is already running here and has been told what this start
    asked for, so this copy has nothing left to do.

    A port the previous run is still closing is waited for first, as `port_check` does: a
    restart reaches here while the old server is still answering, and it must not read
    that as a second copy.
    """
    if not port_check.problems(network, ("http_port",)):
        return False
    base = running_install(network)
    if base is None:
        return False
    chosen = startup.start(config)
    if chosen == startup.FRONTEND and _frontend_can_open(base):
        if _open_frontend(base):
            _say("said.second_start.frontend")
            return True
    elif chosen != startup.FRONTEND and browser_opener.open_link(_manager_link(base)):
        _say("said.second_start.manager")
        return True
    _say("said.second_start.running")
    return True
