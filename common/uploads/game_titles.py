"""Which of the tables in one drop are the same game, and which files go with which.

A table named `Foo VR` or `Foo v2.1` is another table of `Foo`; one named `Bar` is another
game. Two names in the `Name (Manufacturer Year)` form that disagree on maker or year are
two games whatever else they share.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import PurePosixPath

from common.online.vpsdb import parse_folder_name

# What a table's name can carry after the title without being a different game.
_VARIANT_WORDS = frozenset({
    "vr", "vpw", "mod", "mods", "fss", "fs", "dt", "desktop", "cab", "cabinet", "night",
    "nightmod", "hd", "fixed", "update", "updated", "patched", "final", "beta", "rev",
    "release", "version", "edition", "mixed", "reality", "mr", "vpx", "table",
})
_VERSION = re.compile(r"^(?:v|r|rev)?\d+(?:[._]\d+)*[a-z]?$")
_TITLE_END = re.compile(r"\s+(?:\(|\[|- )")


def _words(text: str) -> list[str]:
    return re.sub(r"[_\s]+", " ", text).strip().casefold().split(" ")


def _title(stem: str) -> str:
    parsed = parse_folder_name(stem)
    if parsed:
        return str(parsed["name"])
    return _TITLE_END.split(stem, 1)[0]


def _variant(rest: Iterable[str]) -> bool:
    return all(word in _VARIANT_WORDS or _VERSION.match(word) for word in rest if word)


def _unversioned(title: str) -> str:
    return _TRAILING_VERSION.sub("", title).strip() or title


def same_game(first: str, second: str) -> bool:
    """Whether two file stems name one game."""
    one, two = parse_folder_name(first), parse_folder_name(second)
    if one and two and (one["manufacturer"].casefold() != two["manufacturer"].casefold()
                        or one["year"] != two["year"]):
        return False
    a, b = _words(_unversioned(_title(first))), _words(_unversioned(_title(second)))
    short, long = (a, b) if len(a) <= len(b) else (b, a)
    return long[:len(short)] == short and _variant(long[len(short):])


_TRAILING_VERSION = re.compile(
    r"\s+(?:(?:v|r|rev)\s?\d+(?:[._]\d+)*[a-z]?|\d+[._]\d+(?:[._]\d+)*[a-z]?)$", re.IGNORECASE)


def folder_name(stem: str, wrapper: str = "") -> str:
    """What a new game's folder is called for a table file `stem`: the folder the table
    came in where that is named for the same game, else the file's name; a version at the
    end is never part of it."""
    if wrapper and same_game(wrapper, stem):
        return wrapper
    return _TRAILING_VERSION.sub("", stem).strip() or stem


def _stem(arcname: str) -> str:
    return PurePosixPath(arcname).stem


def game_groups(table_stems: list[str]) -> list[list[int]]:
    """The tables, by position, in one list for each game, in order of first appearance."""
    groups: list[list[int]] = []
    for index, stem in enumerate(table_stems):
        for group in groups:
            if all(same_game(table_stems[one], stem) for one in group):
                group.append(index)
                break
        else:
            groups.append([index])
    return groups


def game_keys(table_stems: list[str]) -> list[str]:
    """What names each game of a drop for as long as the drop lasts: the name of its first
    table. It does not move when a game is left out of the plan, which a game's number does."""
    return [table_stems[group[0]] for group in game_groups(table_stems)]


_LABEL = re.compile(r"^[(\[][^)\]]+[)\]]\s+(?=\S)")

# The words that name what a picture or video is, which end a media file's name and are not
# part of the game's.
_KIND_WORDS = frozenset({
    "wheel", "logo", "backglass", "b2s", "scoreview", "playfield", "pf", "flyer", "topper",
    "marquee", "video", "image", "picture", "art", "artwork", "cover", "cab", "cabinet",
    "fss", "desktop", "table", "audio", "sound", "music",
})


def _without_kind_words(stem: str) -> str:
    words = [one for one in re.sub(r"[_\s]+", " ", stem).strip().split(" ") if one]
    while len(words) > 1 and (words[-1].casefold() in _KIND_WORDS or words[-1] == "-"):
        words.pop()
    return " ".join(words)


def belongs_to(stem: str, table_stems: list[str]) -> int | None:
    """The table a file named `stem` is named for, by position: the exact name, then the
    longest table name it starts with, then a table it is a variant of. A leading label such
    as `(Wheel) ` and a closing word for what the file is, such as `wheel`, are not part of
    the name."""
    unlabelled = _LABEL.sub("", stem, count=1)
    for name in dict.fromkeys((stem, unlabelled, _without_kind_words(unlabelled))):
        if (found := _belongs_to(name, table_stems)) is not None:
            return found
    return None


def _belongs_to(stem: str, table_stems: list[str]) -> int | None:
    folded = stem.casefold()
    names = [table.casefold() for table in table_stems]
    if folded in names:
        return names.index(folded)
    starts = [index for index, name in enumerate(names) if folded.startswith(name + " ")]
    if starts:
        return max(starts, key=lambda index: len(names[index]))
    return next((index for index, table in enumerate(table_stems)
                 if same_game(table, stem)), None)
