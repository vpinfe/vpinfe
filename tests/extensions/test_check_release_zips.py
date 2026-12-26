"""Protects: (d) a release zip that lost a file its build listed is caught before it is
published, because every extension, and the default theme, that file belongs to then fails
to start.
"""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from common.extensions import contract, fingerprint
from common.online import theme_bundled
from tests.support.identity import IDENTITY

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_release_zips.py"


def _load():
    spec = importlib.util.spec_from_file_location("check_release_zips_script", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check_release_zips = _load()
INSIDE = "vpinfe/_internal/extensions"
INSIDE_THEMES = "vpinfe/_internal/bundled_themes"


class Case(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.built = self.root / "built"
        for name in fingerprint.INCLUDED:
            directory = self.built / name
            directory.mkdir(parents=True)
            manifest = {"name": name, "version": "1.0.0",
                        "requires_platform": contract.PLATFORM_ABI, **IDENTITY}
            (directory / "extension.json").write_text(json.dumps(manifest), encoding="utf-8")
            (directory / "__init__.py").write_text("def register(ctx): pass\n", encoding="utf-8")
            (directory / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
        fingerprint.write_build_list(self.built)
        self.themes = self.root / "themes"
        (self.themes / "Revolution" / "img").mkdir(parents=True)
        (self.themes / "Revolution" / "manifest.json").write_text("{}", encoding="utf-8")
        (self.themes / "Revolution" / "img" / "back.png").write_bytes(b"png")
        theme_bundled.write_list(self.themes, {"Revolution": "2.0.0"})

    def pack(self, *, leave_out: str = "", edited: dict[str, str] | None = None,
             also: dict[str, str] | None = None, theme_leave_out: str = "") -> Path:
        path = self.root / "release.zip"
        edited = edited or {}
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("vpinfe/vpinfe", "binary")
            for one in sorted(self.built.rglob("*")):
                name = one.relative_to(self.built).as_posix()
                if one.is_file() and name != leave_out:
                    archive.writestr(f"{INSIDE}/{name}",
                                     edited[name] if name in edited else one.read_bytes())
            for name, text in (also or {}).items():
                archive.writestr(f"{INSIDE}/{name}", text)
            for one in sorted(self.themes.rglob("*")):
                name = one.relative_to(self.themes).as_posix()
                if one.is_file() and name != theme_leave_out:
                    archive.writestr(f"{INSIDE_THEMES}/{name}", one.read_bytes())
        return path


class CheckZipTests(Case):
    def test_a_zip_with_every_listed_file_matches(self) -> None:
        self.assertEqual(check_release_zips.check_zip(self.pack()), [])

    def test_a_listed_file_the_zip_lost_is_named(self) -> None:
        found = check_release_zips.check_zip(self.pack(leave_out="vpxmedia/.gitignore"))

        self.assertEqual(found, ["vpxmedia/.gitignore is missing"])

    def test_a_file_the_list_does_not_name_is_named(self) -> None:
        found = check_release_zips.check_zip(self.pack(also={"vpxmedia/extra.py": "x = 1\n"}))

        self.assertEqual(found, ["vpxmedia/extra.py is not in the list"])

    def test_a_changed_file_is_named(self) -> None:
        found = check_release_zips.check_zip(self.pack(edited={"vpxmedia/__init__.py": "x = 1\n"}))

        self.assertEqual(found, ["vpxmedia/__init__.py is different"])

    def test_a_file_of_the_default_theme_the_zip_lost_is_named(self) -> None:
        found = check_release_zips.check_zip(self.pack(theme_leave_out="Revolution/img/back.png"))

        self.assertEqual(found, ["bundled_themes/Revolution/img/back.png is missing"])

    def test_a_zip_with_no_theme_list_fails(self) -> None:
        found = check_release_zips.check_zip(self.pack(theme_leave_out="files.json"))

        self.assertEqual(found, ["there is no files.json in it"])

    def test_a_zip_with_only_a_disk_image_is_reported_as_not_checked(self) -> None:
        path = self.root / "mac.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("VPinFE.dmg", "image")

        self.assertEqual(check_release_zips.check_zip(path), [check_release_zips.NOT_CHECKED])

    def test_a_zip_with_neither_a_list_nor_a_disk_image_fails(self) -> None:
        path = self.root / "odd.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("vpinfe/vpinfe", "binary")

        self.assertEqual(check_release_zips.check_zip(path),
                         ["there is no fingerprints.json in it"])


class MainTests(Case):
    def test_it_exits_nonzero_only_when_a_zip_does_not_match(self) -> None:
        good = self.pack()
        self.assertEqual(check_release_zips.main([str(good)]), 0)

        bad = self.pack(leave_out="media_folders/.gitignore")
        self.assertEqual(check_release_zips.main([str(good), str(bad)]), 1)


if __name__ == "__main__":
    unittest.main()
