"""Protects: (a) a folder source's file is copied only from inside the folders it declared."""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from common.online import offer_files
from common.online.offer_files import FolderFileError
from common.online.sources import Offer, Source
from common.security.http_client import CEILINGS


class FolderFileTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.root = self.tmp / "media"
        self.root.mkdir()
        self.outside = self.tmp / "outside"
        self.outside.mkdir()
        self.staging = self.tmp / "staging"
        self.answers: dict[str, str] = {}

    def source(self) -> Source:
        return Source(id="x.folders", name="Folders", kinds=frozenset({"wheel"}),
                      files=lambda key: self.answers.get(key),
                      roots=lambda: [str(self.root)])

    def offer(self, key: str) -> Offer:
        return Offer(source="x.folders", name="w.png", url="", index_key=key, kind="wheel")

    def test_a_file_inside_a_declared_folder_is_copied_and_left_where_it_was(self) -> None:
        wheel = self.root / "w.png"
        wheel.write_bytes(b"abc")
        self.answers["k"] = str(wheel)
        staged, done = offer_files.bring(self.source(), self.offer("k"), self.staging, "image")
        self.assertEqual(staged.read_bytes(), b"abc")
        self.assertEqual(done.size, 3)
        self.assertEqual(wheel.read_bytes(), b"abc")

    def test_a_path_outside_every_declared_folder_is_refused(self) -> None:
        other = self.outside / "secret.png"
        other.write_bytes(b"x")
        self.answers["k"] = str(other)
        with self.assertRaises(FolderFileError):
            offer_files.bring(self.source(), self.offer("k"), self.staging, "image")
        self.assertFalse(self.staging.exists())

    def test_a_link_inside_the_folder_to_a_file_outside_it_is_refused(self) -> None:
        other = self.outside / "secret.png"
        other.write_bytes(b"x")
        link = self.root / "link.png"
        try:
            os.symlink(other, link)
        except (OSError, NotImplementedError):
            self.skipTest("this device cannot make a link")
        self.answers["k"] = str(link)
        with self.assertRaises(FolderFileError):
            offer_files.bring(self.source(), self.offer("k"), self.staging, "image")

    def test_a_key_the_source_does_not_know_and_a_missing_file_are_refused(self) -> None:
        with self.assertRaises(FolderFileError):
            offer_files.bring(self.source(), self.offer("nope"), self.staging, "image")
        self.answers["k"] = str(self.root / "gone.png")
        with self.assertRaises(FolderFileError):
            offer_files.bring(self.source(), self.offer("k"), self.staging, "image")

    def test_a_file_over_the_ceiling_is_refused(self) -> None:
        big = self.root / "big.png"
        big.write_bytes(b"x" * 10)
        self.answers["k"] = str(big)
        with patch.dict(CEILINGS, {"image": 5}), self.assertRaises(FolderFileError):
            offer_files.bring(self.source(), self.offer("k"), self.staging, "image")
        self.assertEqual(list(self.staging.glob("*")) if self.staging.exists() else [], [])

    def test_a_source_that_reads_folders_cannot_also_download(self) -> None:
        with self.assertRaises(ValueError):
            from common.online import sources
            sources.register(Source(id="y.f", name="F", kinds=frozenset({"wheel"}),
                                    files=lambda _k: None, roots=lambda: [],
                                    hosts=frozenset({"example.invalid"})))


if __name__ == "__main__":
    unittest.main()
