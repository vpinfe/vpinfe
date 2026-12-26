"""Protects: (d) a build includes the default theme at the version its repository holds, and
fails rather than ship without it or with half of it.
"""

from __future__ import annotations

import importlib.util
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from common.online import theme_bundled
from common.online.theme_registry_client import ThemeRegistryClient, ThemeRegistryError

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "fetch_default_theme.py"
LIST_URL = "https://example.test/themes.json"
REPO = "https://github.com/example/theme-revolution"


def _load():
    spec = importlib.util.spec_from_file_location("fetch_default_theme_script", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


fetch_default_theme = _load()


def _archive(version: str, *, top: str = "theme-revolution-master") -> io.BytesIO:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr(f"{top}/manifest.json", json.dumps({"version": version}))
        archive.writestr(f"{top}/theme.js", f"// {version}")
        archive.writestr(f"{top}/img/back.png", "png")
        archive.writestr(f"{top}/.gitignore", "node_modules\n")
        archive.writestr(f"{top}/img/.DS_Store", "x")
    out.seek(0)
    return out


class Client(ThemeRegistryClient):
    def __init__(self, version: str = "2.0.0", minimum: str | None = None,
                 named: bool = True, archive: io.BytesIO | Exception | None = None) -> None:
        super().__init__()
        self.version = version
        self.minimum = minimum
        self.named = named
        self.archive = archive if archive is not None else _archive(version)

    def fetch_json(self, url: str) -> dict:
        if url == LIST_URL:
            return {"themes": {"Revolution": {"url": REPO, "default_install": True}}
                    if self.named else {}}
        if url.startswith(REPO):
            return {"version": self.version, **({"min_vpinfe": self.minimum}
                                                if self.minimum else {})}
        raise ThemeRegistryError("not found")

    def download_zip(self, url: str, limit: int | None = None) -> io.BytesIO:
        if isinstance(self.archive, Exception):
            raise self.archive
        return self.archive


class FetchDefaultTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.out = Path(folder.name) / "bundled_themes"
        running = mock.patch.object(fetch_default_theme, "get_version", return_value="3.2.0")
        running.start()
        self.addCleanup(running.stop)

    def fetch(self, client: Client) -> tuple[str, str]:
        return fetch_default_theme.fetch_default(client, LIST_URL, self.out, "Revolution")

    def test_the_theme_is_put_in_place_with_the_list_of_its_files(self) -> None:
        self.assertEqual(self.fetch(Client()), ("Revolution", "2.0.0"))

        self.assertEqual((self.out / "Revolution" / "theme.js").read_text(encoding="utf-8"),
                         "// 2.0.0")
        held = theme_bundled.read_list(self.out)["Revolution"]
        self.assertEqual(sorted(held), ["img/back.png", "manifest.json", "theme.js"])

    def test_dot_files_are_left_out_so_the_folder_the_list_and_the_zip_agree(self) -> None:
        self.fetch(Client())

        names = [one.name for one in (self.out / "Revolution").rglob("*")]
        self.assertFalse([name for name in names if name.startswith(".")])

    def test_a_copy_already_there_is_replaced_not_merged_with(self) -> None:
        (self.out / "Revolution").mkdir(parents=True)
        (self.out / "Revolution" / "stale.txt").write_text("old", encoding="utf-8")

        self.fetch(Client())

        self.assertFalse((self.out / "Revolution" / "stale.txt").exists())

    def test_a_theme_the_list_does_not_name_fails_the_build(self) -> None:
        with self.assertRaises(fetch_default_theme.FetchError):
            self.fetch(Client(named=False))

        self.assertFalse(self.out.exists())

    def test_one_that_needs_a_newer_vpinfe_fails_the_build(self) -> None:
        with self.assertRaises(fetch_default_theme.FetchError):
            self.fetch(Client(minimum="9.0"))

        self.assertFalse(self.out.exists())

    def test_a_failed_download_leaves_the_copy_where_it_was(self) -> None:
        (self.out / "Revolution").mkdir(parents=True)
        (self.out / "Revolution" / "marker.txt").write_text("kept", encoding="utf-8")

        with self.assertRaises(ThemeRegistryError):
            self.fetch(Client(archive=ThemeRegistryError("connection lost")))

        self.assertEqual((self.out / "Revolution" / "marker.txt").read_text(encoding="utf-8"),
                         "kept")


if __name__ == "__main__":
    unittest.main()
