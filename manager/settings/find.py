"""Search in Settings: which of a page's rows a typed query keeps.

A row is kept when every typed word matches it. A word of four letters or more matches
anywhere in the setting's name. A word of three letters matches the start of a word in the
name, a capital inside one or the letter after a number, so "rom" finds ROM and not "from".
One or two letters match only the start of a word. Every length matches the start of a word
in the setting's other words, its choices, its heading or its page's name, except one or two
letters, which only the name answers.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from manager.kit import panel

_NOT_WORD = re.compile(r"[^\w°' ]|_")
_INSIDE = re.compile(r"(?<=[a-z])(?=[A-Z])|(?<=\d)(?=[A-Za-z])")
FEW_LETTERS = 3
ANYWHERE = 4


def norm(text: str) -> str:
    return _NOT_WORD.sub(" ", str(text).lower())


def words(query: str) -> list[str]:
    return norm(query).split()


def parts(text: str) -> str:
    """The text with a break at each capital inside a word and after each number, so
    AltSound reads as Alt Sound and PIN2DMD as PIN2 DMD."""
    return norm(_INSIDE.sub(" ", str(text)))


def starts(text: str, word: str) -> bool:
    return any(" ".join(["", word]) in " ".join(["", spelled])
               for spelled in (norm(text), parts(text)))


def within(text: str, word: str) -> bool:
    return word in norm(text)


def few(typed: Sequence[str]) -> bool:
    return len("".join(typed)) < FEW_LETTERS


def _named(name: str, one: str) -> bool:
    return within(name, one) if len(one) >= ANYWHERE else starts(name, one)


def said(name: str, more: str, typed: Sequence[str]) -> bool:
    """Whether a setting called `name`, with `more` words around it, answers every word."""
    return all(_named(name, one) or (len(one) >= FEW_LETTERS and starts(more, one))
               for one in typed)


@dataclass
class _Section:
    head: list[tuple[Any, ...]] = field(default_factory=list)
    heading: str = ""
    units: list[list[tuple[Any, ...]]] = field(default_factory=list)


def _sections(entries: Sequence[tuple[Any, ...]]) -> list[_Section]:
    """A page's entries as headings with the settings under them. What follows a setting
    without a name of its own - a note, a sub-row, a finding - stays with that setting,
    a full-width block with no setting above it is a setting called by its heading or its
    page, and the page's opening intro belongs to no setting and is left out."""
    found: list[_Section] = [_Section()]
    for entry in entries:
        tag = entry[0]
        here = found[-1]
        if tag is panel.HEADING or tag is panel.OWNED:
            found.append(_Section(head=[entry],
                                  heading=str(entry[1] if tag is panel.HEADING
                                              else entry[1][0])))
        elif tag is panel.RULE:
            continue
        elif tag is panel.LEDE:
            here.head.append(entry)
        elif tag in (panel.FULL, panel.ASIDE, panel.SUB):
            if here.units:
                here.units[-1].append(entry)
            elif tag is panel.FULL:
                here.units.append([entry])
            elif tag is not panel.FULL:
                here.head.append(entry)
        else:
            here.units.append([entry])
    return found


def narrow(entries: Sequence[tuple[Any, ...]], typed: Sequence[str], page: str,
           other_words: Mapping[str, str]) -> tuple[list[tuple[Any, ...]], int]:
    """The entries whose settings answer `typed`, each under its heading as on the page,
    and how many settings that is. `other_words` is what else a setting is known by,
    by its label: its other names and its choices."""
    kept: list[tuple[Any, ...]] = []
    count = 0
    for section in _sections(entries):
        around = " ".join((section.heading, page))
        hits = []
        for unit in section.units:
            block = unit[0][0] is panel.FULL
            name = (section.heading or page) if block else str(unit[0][0])
            known = " ".join((other_words.get(name, ""),
                              other_words.get(page, "") if block else ""))
            if said(name, " ".join((around, known)), typed):
                hits.append(unit)
        if not hits:
            continue
        kept += section.head
        for unit in hits:
            kept += unit
        count += len(hits)
    return kept, count


def names_page(typed: Sequence[str], name: str) -> bool:
    return bool(typed) and all(starts(name, one) for one in typed)


def other_page(typed: Sequence[str], name: str, more: str) -> bool:
    return bool(typed) and all(starts(name if few(typed) else " ".join((name, more)), one)
                               for one in typed)



def answers(names: Sequence[str], around: str, typed: Sequence[str]) -> bool:
    """Whether any of `names` is a setting that `typed` finds, with `around` words near it."""
    return any(said(name, around, typed) for name in names if name)
