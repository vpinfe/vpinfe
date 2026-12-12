"""Protects: (e) a path call that raises on Windows when two paths are on different drives.

`os.path.relpath(path)` measures from the working directory, and `os.path.commonpath` needs
both paths on one drive. On Windows either raises `ValueError` when the drives differ, which
is the usual state of a CI runner (code on D:, temp folders on C:) and never of a Mac or a
Linux machine, so only Windows CI says so.

A call is allowed with the start folder given to `relpath`, and with `commonpath` inside a
`try` that catches `ValueError`.
"""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

from tests.support import trees

REPO_ROOT = Path(__file__).resolve().parents[2]
SOURCES = ("common", "httpapi", "manager", "frontend", "tests")


def _attr(node: ast.AST) -> str:
    return node.func.attr if isinstance(node, ast.Call) and isinstance(
        node.func, ast.Attribute) else ""


def _guarded(tree: ast.AST, call: ast.AST) -> bool:
    """Is `call` in the body of a `try` that catches `ValueError`?"""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Try):
            continue
        if not any(call is inner for stmt in node.body for inner in ast.walk(stmt)):
            continue
        for handler in node.handlers:
            names = ast.walk(handler.type) if handler.type else ()
            if handler.type is None or any(
                    isinstance(n, ast.Name) and n.id in ("ValueError", "Exception")
                    for n in names):
                return True
    return False


def offences(tree: ast.AST) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = _attr(node)
        if name == "relpath" and len(node.args) + len(node.keywords) < 2:
            found.append((node.lineno, "os.path.relpath() with no start folder"))
        elif name == "commonpath" and not _guarded(tree, node):
            found.append((node.lineno, "os.path.commonpath() outside a try that "
                                       "catches ValueError"))
    return found


class CrossDrivePathCallTests(unittest.TestCase):
    def test_no_path_call_depends_on_two_paths_sharing_a_drive(self) -> None:
        bad = []
        for source in SOURCES:
            for path in sorted((REPO_ROOT / source).rglob("*.py")):
                rel = path.relative_to(REPO_ROOT).as_posix()
                if rel == Path(__file__).resolve().relative_to(REPO_ROOT).as_posix():
                    continue
                try:
                    tree = trees.tree_for(path)
                except SyntaxError:
                    continue
                bad += [f"{rel}:{line} {what}" for line, what in offences(tree)]

        self.assertEqual(
            bad, [],
            "these raise ValueError on Windows when the drives differ - give relpath its "
            "start folder, or catch ValueError around commonpath:\n  " + "\n  ".join(bad))

    def test_the_check_sees_the_calls_it_exists_for(self) -> None:
        bare = trees.parse_snippet("import os\nx = os.path.relpath(table)\n")
        given = trees.parse_snippet("import os\nx = os.path.relpath(table, root)\n")
        loose = trees.parse_snippet(
            "import os\ndef f(a, b):\n    return os.path.commonpath([a, b]) == a\n")
        caught = trees.parse_snippet(
            "import os\ndef f(a, b):\n    try:\n        return os.path.commonpath([a, b]) == a\n"
            "    except ValueError:\n        return False\n")

        self.assertEqual(len(offences(bare)), 1)
        self.assertEqual(offences(given), [])
        self.assertEqual(len(offences(loose)), 1)
        self.assertEqual(offences(caught), [])


if __name__ == "__main__":
    unittest.main()
