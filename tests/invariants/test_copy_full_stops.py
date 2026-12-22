"""A help line, a tooltip, a state or a setting's description that is one sentence takes
no full stop, and a line of two or more sentences ends every one of them with one.

Help is one sentence of at most 12 words. The help lines already over that
are listed in `tests/help_length_baseline.txt`, each with a hash of its text, so a new line
or a changed one fails and the list only shrinks. A tooltip is held to it as well. An error,
a confirmation and a state are not help and are not held to it."""

from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path
from typing import Any

from tests.support import trees
from tests.support.catalogs import digest, served

ROOT = Path(__file__).resolve().parents[2]
CATALOG = served()

HELP_WORDS = 12
HELP_LEAVES = ("help", "description", "summary")
BASELINE = ROOT / "tests" / "help_length_baseline.txt"
# The list only shrinks: a line leaves it when it is cut, and a line is added to it only
# by a maintainer, who raises this number in the same commit.
BASELINE_CEILING = 225

# One sentence ending and the next beginning. A number before the stop is a step's
# number ("1. Download it"), which starts a line and ends no sentence.
_BOUNDARY = re.compile(r"(?<!\b\d)[.!?][”\"')]?\s+(?=[A-Z0-9“\"(])")
# The same for the length limit, where a sentence may also begin with a name or a value.
_SENTENCES = re.compile(r"(?<!\b\d)(?<!\be\.g)(?<!\bi\.e)(?<!\betc)(?<!\bvs)"
                        r"[.!?][”\"')]?\s+(?=[A-Za-z0-9{“\"(])")
_ENDS_WITH_A_STOP = re.compile(r"[.!?…:][”\"')]?$")

# The Manager's helpers that draw their first argument as a help line or a state.
_PANEL_HELP = frozenset({"note", "intro", "lede", "state"})


def _lone_stops(value: Any) -> list[str]:
    forms = value.values() if isinstance(value, dict) else [value]
    lines = [line.strip() for form in forms for line in str(form).split("\n")]
    return [line for line in lines
            if line.endswith(".") and not line.endswith("...")
            and not _BOUNDARY.search(line[:-1])]


def _unfinished(value: Any) -> list[str]:
    forms = value.values() if isinstance(value, dict) else [value]
    lines = [line.strip() for form in forms for line in str(form).split("\n")]
    return [line for line in lines
            if _BOUNDARY.search(line) and not _ENDS_WITH_A_STOP.search(line)]


def _keys(node: ast.AST) -> list[str]:
    if isinstance(node, ast.IfExp):
        return _keys(node.body) + _keys(node.orelse)
    if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "t" \
       and node.args and isinstance(node.args[0], ast.Constant):
        return [str(node.args[0].value)]
    return []


def _styled_as_help(label: ast.Call, parents: dict[ast.AST, ast.AST]) -> bool:
    chained = parents.get(label)
    if not (isinstance(chained, ast.Attribute) and chained.attr == "classes"):
        return False
    call = parents.get(chained)
    return isinstance(call, ast.Call) and bool(call.args) \
        and isinstance(call.args[0], ast.Constant) \
        and "manager-help" in str(call.args[0].value)


def _spots(tree: ast.AST) -> list[tuple[str, ast.expr]]:
    """Each place the source draws a catalog key, with what it draws it as: a `tooltip`, a
    `state`, a `help` line (a note, an intro, a lede, a field's hint, a help-styled label) or
    a `line` (a caption drawn through `panel.line`, a `note=` or a chip row's note)."""
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    found: list[tuple[str, ast.expr]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
        owner = getattr(func.value, "id", None) if isinstance(func, ast.Attribute) else None
        found += [("tooltip", kw.value) for kw in node.keywords if kw.arg == "hint"]
        if node.args and name == "tooltip":
            found.append(("tooltip", node.args[0]))
        if node.args and name == "state" and owner == "panel":
            found.append(("state", node.args[0]))
        if node.args and name in _PANEL_HELP - {"state"} and owner == "panel":
            found.append(("help", node.args[0]))
        if name == "hint" and owner == "panel" and len(node.args) > 1:
            found.append(("help", node.args[1]))
        found += [("line", kw.value) for kw in node.keywords if kw.arg == "note"]
        if name == "states" and owner == "panel" and len(node.args) > 1:
            found.append(("line", node.args[1]))
        if name == "line" and owner in (None, "panel") and node.args \
           and not any(kw.arg == "classes" for kw in node.keywords):
            found.append(("line", node.args[0]))
        if name == "label" and node.args and _styled_as_help(node, parents):
            found.append(("help", node.args[0]))
    return found


def _help_and_state(tree: ast.AST) -> list[tuple[int, str]]:
    """Every catalog key the source draws as a help line, a tooltip or a state."""
    return [(spot.lineno, key) for kind, spot in _spots(tree) if kind != "line"
            for key in _keys(spot)]


def _help_lines(tree: ast.AST) -> list[str]:
    """Every catalog key the source draws as help: a help line, a caption or a tooltip."""
    return [key for kind, spot in _spots(tree) if kind != "state" for key in _keys(spot)]


def _words(lines: list[str]) -> int:
    """A dash set between two words is punctuation, not a word."""
    return sum(1 for line in lines for word in line.split() if any(c.isalnum() for c in word))


def _too_long(value: Any) -> bool:
    """More than one sentence or more than `HELP_WORDS` words, in any form of the entry."""
    forms = value.values() if isinstance(value, dict) else [value]
    for form in forms:
        lines = [line.strip() for line in str(form).split("\n") if line.strip()]
        sentences = sum(1 + len(_SENTENCES.findall(line)) for line in lines)
        if sentences > 1 or _words(lines) > HELP_WORDS:
            return True
    return False


def _is_an_error(key: str) -> bool:
    return (key.split(".", 2)[-1] if key.startswith(("app.", "ext.")) else key
            ).startswith("error.")


def _of_a_missing_extension(key: str) -> bool:
    """A bundled extension is its own checkout, and a tree may be built without it."""
    parts = key.split(".")
    return parts[0] == "ext" and not (ROOT / "extensions" / parts[1]).is_dir()


def _listed() -> dict[str, str]:
    """The baseline: each catalog key allowed to stay long, with the hash of that text."""
    found = {}
    for line in BASELINE.read_text(encoding="utf-8").splitlines():
        if line.strip():
            key, _tab, hashed = line.partition("\t")
            found[key] = hashed
    return found


class TheCatalog(unittest.TestCase):
    def test_no_help_label_summary_or_description_is_a_lone_sentence_with_a_stop(self) -> None:
        found = {key: lines for key, value in CATALOG.items()
                 if key.rsplit(".", 1)[-1] in ("help", "label", "summary", "description")
                 and (lines := _lone_stops(value))}

        self.assertEqual(found, {})

    def test_no_error_is_a_lone_sentence_with_a_stop(self) -> None:
        found = {key: lines for key, value in CATALOG.items()
                 if (key.split(".", 2)[-1] if key.startswith(("app.", "ext.")) else key)
                 .startswith("error.") and (lines := _lone_stops(value))}

        self.assertEqual(found, {})


class EverySentenceOfALongerLine(unittest.TestCase):
    def test_ends_with_a_stop(self) -> None:
        found = {key: lines for key, value in CATALOG.items()
                 if (lines := _unfinished(value))}

        self.assertEqual(found, {}, "end the last sentence with a full stop")

    def test_a_numbered_step_is_not_two_sentences(self) -> None:
        self.assertEqual(_unfinished("1. Download it from the site"), [])
        self.assertEqual(_unfinished("Removed it. Nothing else changed"),
                         ["Removed it. Nothing else changed"])


class WhereTheManagerDrawsThem(unittest.TestCase):
    def setUp(self) -> None:
        self.drawn: list[tuple[str, str]] = []
        for path in sorted((ROOT / "manager").rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            tree = trees.tree_for(path)
            self.drawn += [(f"{path.relative_to(ROOT).as_posix()}:{line}", key)
                           for line, key in _help_and_state(tree)]

    def test_none_ends_a_lone_line_with_a_stop(self) -> None:
        found = sorted(f"{at} {key}" for at, key in self.drawn
                       if _lone_stops(CATALOG.get(key, "")))

        self.assertEqual(found, [], "drop the full stop")

    def test_every_position_is_read(self) -> None:
        tree = trees.parse_snippet('x.tooltip(t("a"))\n'
                                   'panel.note(t("b"))\n'
                                   'ui.label(t("c")).classes("text-xs manager-help")\n'
                                   'panel.action("x", go, hint=t("d"))\n'
                                   'panel.hint(field, t("e"))\n'
                                   'panel.state(t("f") if on else t("g"), "on")\n'
                                   'ui.label(t("h")).classes("manager-card-title")\n')

        self.assertEqual(sorted(key for _line, key in _help_and_state(tree)),
                         ["a", "b", "c", "d", "e", "f", "g"])

    def test_it_found_where_they_are_drawn(self) -> None:
        """An empty sweep passes and measures nothing, which reads the same as clean."""
        self.assertGreater(len(self.drawn), 150)


class EveryHelpLineIsShort(unittest.TestCase):
    helps: dict[str, Any]
    listed: dict[str, str]

    @classmethod
    def setUpClass(cls) -> None:
        drawn = {key for path in sorted((ROOT / "manager").rglob("*.py"))
                 if "__pycache__" not in path.parts
                 for key in _help_lines(trees.tree_for(path))}
        cls.helps = {key: value for key, value in CATALOG.items()
                     if not _is_an_error(key)
                     and (key.rsplit(".", 1)[-1] in HELP_LEAVES or key in drawn)}
        cls.listed = _listed()

    def test_no_new_or_changed_line_is_longer_than_one_short_sentence(self) -> None:
        found = {key: value for key, value in self.helps.items()
                 if _too_long(value) and self.listed.get(key) != digest(value)}

        self.assertEqual(found, {}, f"cut each to one sentence of {HELP_WORDS} words or "
                                    "fewer, or leave the help out where nothing goes wrong "
                                    "without it")

    def test_the_list_of_old_ones_only_shrinks(self) -> None:
        gone = sorted(key for key in self.listed
                      if not _of_a_missing_extension(key)
                      and (key not in self.helps or not _too_long(self.helps[key])))

        self.assertEqual(gone, [], "cut, so take them off tests/help_length_baseline.txt")
        self.assertEqual(len(self.listed), BASELINE_CEILING,
                         "the number comes down with the list, and is raised only by a maintainer")

    def test_what_is_long_is_told_from_what_is_not(self) -> None:
        self.assertFalse(_too_long("Port the theme talks to"))
        self.assertFalse(_too_long({"one": "1 copy, {size}", "other": "{count:n} copies"}))
        self.assertTrue(_too_long("Reachable from this device only. Change it to move."))
        self.assertTrue(_too_long("one two three four five six seven eight nine ten eleven "
                                  "twelve thirteen"))
        self.assertTrue(_too_long("One line\nand another"))
        self.assertTrue(_too_long({"one": "Short", "other": "Short. Then another"}))
        self.assertTrue(_too_long("Saved. {name} keeps it."))
        self.assertTrue(_too_long("Saved. vpinfe.ini keeps it."))
        self.assertFalse(_too_long("Pick one, e.g. a folder"))
        self.assertFalse(_too_long("one two three four five six seven - eight nine ten eleven"))

    def test_it_found_the_help_to_hold(self) -> None:
        """An empty sweep passes and measures nothing, which reads the same as clean."""
        self.assertGreater(len(self.helps), 500)
        short = [value for value in self.helps.values() if not _too_long(value)]
        self.assertGreater(len(short), 300)


if __name__ == "__main__":
    unittest.main()
