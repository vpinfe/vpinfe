#!/usr/bin/env python3
"""Checking the release zips against the extension list each one carries. Run by CI before
anything is published, not by the app.

Every build holds `extensions/fingerprints.json`, the files each included extension was
made of when the build was packed. VPinFE refuses to run an extension whose files differ
from that list, so a zip that lost a file on the way here would publish extensions that
cannot start. A zip that holds only a disk image (the Mac builds) cannot be opened here and
is reported as not checked.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from common.extensions import fingerprint  # noqa: E402

NOT_CHECKED = "holds a disk image"


def check_zip(zip_path: Path) -> list[str]:
    """What is wrong with the extensions in `zip_path`, one line each; empty when it
    matches its list. `NOT_CHECKED` alone means there was nothing here to open."""
    with zipfile.ZipFile(zip_path) as archive:
        members = [one for one in archive.infolist() if not one.is_dir()]
        lists = [one for one in members
                 if PurePosixPath(one.filename).name == fingerprint.BUILD_LIST
                 and PurePosixPath(one.filename).parent.name == "extensions"]
        if not lists:
            if any(one.filename.endswith(".dmg") for one in members):
                return [NOT_CHECKED]
            return [f"there is no {fingerprint.BUILD_LIST} in it"]
        folder = PurePosixPath(lists[0].filename).parent
        with tempfile.TemporaryDirectory(prefix="check-release-") as work:
            unpacked = Path(work)
            for one in members:
                where = PurePosixPath(one.filename)
                if folder not in where.parents or ".." in where.parts:
                    continue
                target = unpacked.joinpath(*where.relative_to(folder).parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.read(one))
            return _differences(unpacked)


def _differences(unpacked: Path) -> list[str]:
    held = fingerprint.read_build_list(unpacked) or {}
    problems = []
    for name in fingerprint.INCLUDED:
        if name not in held:
            problems.append(f"the list does not name {name}")
            continue
        expected = held[name].files
        directory = unpacked / name
        found = fingerprint.hash_files(directory) if directory.is_dir() else {}
        for path in fingerprint.differences(expected, found):
            state = ("missing" if path not in found
                     else "not in the list" if path not in expected else "different")
            problems.append(f"{name}/{path} is {state}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("zips", nargs="+", type=Path, help="the release zips to check")
    failed = False
    for zip_path in parser.parse_args(argv).zips:
        problems = check_zip(zip_path)
        if problems == [NOT_CHECKED]:
            print(f"check_release_zips: {zip_path.name} not checked, it {NOT_CHECKED}")
        elif problems:
            failed = True
            for line in problems:
                print(f"check_release_zips: {zip_path.name}: {line}", file=sys.stderr)
        else:
            print(f"check_release_zips: {zip_path.name} matches its list")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
