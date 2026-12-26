#!/usr/bin/env python3
"""Fetching the default theme a build includes. Run by CI, not by the app.

Reads the VPinFE Theme List, takes the default theme at the version its repository holds
and puts it under `bundled_themes/`, with the list of its files that `common/online/
theme_bundled.py` checks before it places a copy. A build fails rather than ship without it.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from common.online import theme_bundled, theme_sources  # noqa: E402
from common.online.theme_installer import ThemeInstallStore  # noqa: E402
from common.online.theme_level import MIN_VERSION_KEY  # noqa: E402
from common.online.theme_registry_client import (  # noqa: E402
    ThemeRegistryClient,
    ThemeRegistryError,
)
from common.online.themes import ThemeRegistry  # noqa: E402
from common.security import accepted  # noqa: E402
from common.values import newer_version, parse_version  # noqa: E402
from common.vpinfe_version import get_version  # noqa: E402


class FetchError(Exception):
    pass


def fetch_default(client: ThemeRegistryClient, list_url: str, outdir: Path,
                  key: str | None = None) -> tuple[str, str]:
    """The default theme, replaced under `outdir` by what its repository holds. Returns its
    name and version. Nothing under `outdir` changes unless it was fetched whole."""
    key = key or accepted.default_theme()
    entry = (client.fetch_json(list_url).get("themes") or {}).get(key)
    if not isinstance(entry, dict):
        raise FetchError(f"the VPinFE Theme List does not name {key}")
    base_url = ThemeRegistry._base_url(entry)
    if not base_url:
        raise FetchError(f"the VPinFE Theme List gives {key} no address")
    manifest = client.fetch_json(ThemeRegistry._manifest_url(base_url, entry))
    needs = parse_version(manifest.get(MIN_VERSION_KEY))
    running = parse_version(get_version())
    if needs and running and newer_version(needs, running):
        raise FetchError(f"{key} needs VPinFE {manifest[MIN_VERSION_KEY]}")

    archive = client.download_zip(ThemeInstallStore.build_zip_url(base_url,
                                                                  ThemeRegistry._ref(entry)))
    with tempfile.TemporaryDirectory(prefix="fetch-default-theme-") as work:
        with zipfile.ZipFile(archive) as opened:
            opened.extractall(work)
        folders = [one for one in Path(work).iterdir() if one.is_dir()]
        if len(folders) != 1:
            raise FetchError(f"the download of {key} holds {len(folders)} folders, not one")
        version = str(_read_manifest(folders[0]).get("version") or "")
        if not version:
            raise FetchError(f"{key} names no version")
        staged = Path(work) / "staged"
        shutil.copytree(folders[0], staged / key,
                        ignore=lambda _folder, names: [one for one in names if one.startswith(".")])
        theme_bundled.write_list(staged, {key: version})
        if outdir.exists():
            shutil.rmtree(outdir)
        shutil.copytree(staged, outdir)
    return key, version


def _read_manifest(folder: Path) -> dict:
    try:
        held = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise FetchError(f"{folder.name} has no readable manifest.json: {exc}") from exc
    return held if isinstance(held, dict) else {}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list", default=theme_sources.stock_list(), dest="list_url",
                        help="the theme list to read")
    parser.add_argument("--outdir", default=str(ROOT / theme_bundled.FOLDER),
                        help="where the theme goes")
    args = parser.parse_args(argv)
    try:
        name, version = fetch_default(ThemeRegistryClient.for_build(), args.list_url,
                                      Path(args.outdir))
    except (FetchError, ThemeRegistryError, zipfile.BadZipFile) as exc:
        print(f"fetch_default_theme: {exc}", file=sys.stderr)
        return 1
    print(f"fetch_default_theme: {name} {version}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
