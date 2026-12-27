"""What a list's `detail(row_id)` or a panel group may answer, checked before the
Manager draws any of it.

The pane has a closed vocabulary, like a dialog's step: a key core does not read would be
dropped without a word, so it is refused where the extension can see it. A secret goes out
with `set` in place of its value, as it does everywhere else.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from .accounts import scrubbed
from .context import ID_KEYS, id_keys_of
from .fields import PATH_KINDS, SETTINGS_TYPES, number_text, ticked
from .pictures import is_openable
from .places import PLACES, PlaceError, place_of

ANSWER_KEYS = frozenset({"title", "under", "picture", "sections"})
SECTION_KEYS = frozenset({"key", "label", "facts", "fields", "rows"})
FACT_KEYS = frozenset({"label", "value", "kind", "to", "help", "tier", "says", "keys",
                       "picture"})
FIELD_KEYS = frozenset({"key", "type", "label", "value", "help", "choices", "min", "max",
                        "unit", "wants", "placeholder", "opens"})
ROW_KEYS = frozenset({"label", "under"})
# A panel group answers the one section itself, with no title or sections around it.
GROUP_KEYS = frozenset({"facts", "fields", "rows"})
GROUP_SECTION = "group"
# An entry of the extension's own panel may also title groups of its own and say it is busy.
OWN_KEYS = GROUP_KEYS | {"groups", "busy", "actions"}
GROUP_TITLED_KEYS = frozenset({"title", "facts", "fields", "rows"})
# What a fact of such an entry may carry beyond a panel group's: a button on its row, and
# lines under its value.
OWN_FACT_KEYS = frozenset({"act", "lines", "subject", "of"})
BUTTON_KEYS = frozenset({"key", "label", "icon"})
ACTION_KEYS = frozenset({"key", "label", "description", "icon", "out", "url"})
LINE_KEYS = frozenset({"kind", "text", "to", "job", "place", "of", "tier", "reason", "value",
                       "act", "when"})
LINE_KINDS = ("link", "chip", "bar", "text")

# The cell drawings of a list that a fact can use. A `game` or `table` fact is the id, drawn
# as one row of the name control.
FACT_KINDS = ("text", "number", "date", "ago", "state", "chips", "link", "picture", "game",
              "table", "backups")
LIBRARY_FACTS = ("game", "table")
# A `backups` fact is the copies the extension keeps of one thing (`subject`, as its listing
# names it), so it belongs to the extension's own panel and holds no value.
BACKUPS_FACT = "backups"
TIERS = ("on", "off", "unknown", "warn", "bad")


_ICON = re.compile(r"[a-z][a-z0-9_]*")


class PaneError(ValueError):
    """The answer is not one the pane draws. `line` is the catalog line that says why."""

    def __init__(self, line: str, **params: Any) -> None:
        super().__init__(line)
        self.line = line
        self.params = params


def _dict(value: Any, what: str) -> dict:
    if not isinstance(value, dict):
        raise PaneError("error.extensions.pane_shape", what=what, need="a dict")
    return value


def _list(value: Any, what: str) -> list:
    if value is None:
        return []
    if not isinstance(value, list):
        raise PaneError("error.extensions.pane_shape", what=what, need="a list")
    return value


def _only(found: dict, allowed: frozenset[str], what: str) -> None:
    unknown = sorted(set(found) - allowed)
    if unknown:
        raise PaneError("error.extensions.pane_key", what=what, key=unknown[0],
                        drawn=", ".join(sorted(allowed)))


def _text(found: dict, key: str, what: str) -> str:
    value = found.get(key)
    if value is None:
        return ""
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        raise PaneError("error.extensions.pane_shape", what=f"{what} {key}", need="text")
    return str(value)


def _limit(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise PaneError("error.extensions.pane_shape", what=what, need="a number")
    try:
        number = float(value)
    except ValueError:
        raise PaneError("error.extensions.pane_shape", what=what, need="a number") from None
    if number != number or number in (float("inf"), float("-inf")):
        raise PaneError("error.extensions.pane_shape", what=what, need="a finite number")
    return number


def _button(one: Any, where: str) -> dict:
    button = _dict(one, f"{where} button")
    _only(button, BUTTON_KEYS, f"{where} button")
    key = str(button.get("key") or "").strip()
    if not key:
        raise PaneError("error.extensions.pane_shape", what=f"{where} button", need="a key")
    icon = _text(button, "icon", f"{where} button").strip()
    if icon and not _ICON.fullmatch(icon):
        raise PaneError("error.extensions.pane_shape", what=f"{where} button icon",
                        need="a Material icon name")
    return {"key": key, "label": _text(button, "label", f"{where} button") or key,
            "icon": icon}


def _action(one: Any) -> dict:
    """One line of an own panel's actions: a picture, a name and what pressing it does."""
    action = _dict(one, "an action")
    _only(action, ACTION_KEYS, "an action")
    shaped_button = _button({k: v for k, v in action.items() if k in BUTTON_KEYS}, "an action")
    shaped_button["description"] = _text(action, "description", "an action")
    if action.get("out"):
        shaped_button["out"] = True
    address = _text(action, "url", "an action").strip()
    if address:
        if not address.startswith(("https://", "http://")):
            raise PaneError("error.extensions.pane_shape", what="an action url",
                            need="a web address")
        shaped_button["url"] = address
    return shaped_button


def _place(found: dict, where: str) -> tuple[str, str]:
    """The Manager place a line or an answer names, with the thing in it, or two empty
    strings where it names none."""
    place = _text(found, "place", where).strip()
    of = _text(found, "of", where).strip()
    if not place:
        if of:
            raise PaneError("error.extensions.pane_place_of", what=where)
        return "", ""
    try:
        return place_of(place, of)
    except PlaceError as refused:
        raise PaneError(f"error.extensions.pane_place_{refused.code}", what=where, place=place,
                        drawn=", ".join(PLACES)) from None


def _line(one: Any, where: str) -> dict:
    """One line under a fact's value: a link, a chip with its reason, a bar, or a
    sentence."""
    line = _dict(one, f"{where} line")
    _only(line, LINE_KEYS, f"{where} line")
    kind = str(line.get("kind") or "")
    if kind not in LINE_KINDS:
        raise PaneError("error.extensions.pane_kind", what=f"{where} line", kind=kind,
                        drawn=", ".join(LINE_KINDS))
    tier = str(line.get("tier") or "")
    if tier and tier not in TIERS:
        raise PaneError("error.extensions.pane_tier", what=f"{where} line", tier=tier,
                        drawn=", ".join(TIERS))
    to = _text(line, "to", f"{where} line")
    job = _text(line, "job", f"{where} line")
    place, of = _place(line, f"{where} line")
    if kind == "link":
        if [bool(to), bool(job), bool(place)].count(True) != 1 or (to and not is_openable(to)):
            raise PaneError("error.extensions.pane_line_link", what=f"{where} line")
    elif to or job or place:
        raise PaneError("error.extensions.pane_line_own", what=f"{where} line", kind=kind)
    if kind == "bar":
        value = _limit(line.get("value", 0), f"{where} line value")
        if not 0 <= value <= 1:
            raise PaneError("error.extensions.pane_shape", what=f"{where} line value",
                            need="a number from 0 to 1")
    else:
        value = 0.0
    if kind != "chip" and (tier or line.get("reason")):
        raise PaneError("error.extensions.pane_line_own", what=f"{where} line", kind=kind)
    return {"kind": kind, "text": _text(line, "text", f"{where} line"), "to": to, "job": job,
            "place": place, "of": of, "tier": tier,
            "reason": _text(line, "reason", f"{where} line"), "value": value,
            "when": _text(line, "when", f"{where} line"),
            "act": _button(line["act"], f"{where} line") if line.get("act") else None}


def _fact(one: Any, where: str, own: bool = False) -> dict:
    fact = _dict(one, f"{where} fact")
    _only(fact, FACT_KEYS | (OWN_FACT_KEYS if own else frozenset()), f"{where} fact")
    kind = str(fact.get("kind") or "text")
    if kind not in FACT_KINDS:
        raise PaneError("error.extensions.pane_kind", what=f"{where} fact", kind=kind,
                        drawn=", ".join(FACT_KINDS))
    tier = str(fact.get("tier") or "")
    if tier and tier not in TIERS:
        raise PaneError("error.extensions.pane_tier", what=f"{where} fact", tier=tier,
                        drawn=", ".join(TIERS))
    if tier and kind != "state":
        raise PaneError("error.extensions.pane_looks", what=f"{where} fact", kind=kind)
    if kind == BACKUPS_FACT and not own:
        raise PaneError("error.extensions.pane_backups", what=f"{where} fact")
    if kind == BACKUPS_FACT and (fact.get("act") or fact.get("lines")):
        raise PaneError("error.extensions.pane_backups_alone", what=f"{where} fact")
    if (fact.get("subject") is not None or fact.get("of") is not None) and kind != BACKUPS_FACT:
        raise PaneError("error.extensions.pane_own", what=f"{where} fact")
    value = fact.get("value")
    if kind == "chips":
        value = [str(each) for each in _list(value, f"{where} fact value")]
    else:
        value = _text(fact, "value", f"{where} fact")
    if kind == "link" and not is_openable(str(fact.get("to") or "")):
        raise PaneError("error.extensions.pane_link", what=f"{where} fact")
    keys = str(fact.get("keys") or ID_KEYS[0])
    if kind in LIBRARY_FACTS:
        if keys not in id_keys_of(kind):
            raise PaneError("error.extensions.pane_shape", what=f"{where} fact keys",
                            need=f"one of {', '.join(id_keys_of(kind))}")
    elif any(fact.get(own) is not None for own in ("says", "keys", "picture")):
        raise PaneError("error.extensions.pane_own", what=f"{where} fact")
    out: dict[str, Any] = {"label": _text(fact, "label", f"{where} fact"), "value": value,
           "kind": kind,
           "to": _text(fact, "to", f"{where} fact"),
           "help": _text(fact, "help", f"{where} fact"),
           "tier": tier,
           "says": _text(fact, "says", f"{where} fact"),
           "keys": keys if kind in LIBRARY_FACTS else "",
           "picture": _text(fact, "picture", f"{where} fact")}
    if own:
        out["subject"] = _text(fact, "subject", f"{where} fact")
        out["of"] = _text(fact, "of", f"{where} fact")
        out["act"] = _button(fact["act"], f"{where} fact") if fact.get("act") else None
        out["lines"] = [_line(each, f"{where} fact")
                        for each in _list(fact.get("lines"), f"{where} fact lines")]
    return out


def _field(one: Any, where: str) -> dict:
    field = _dict(one, f"{where} field")
    _only(field, FIELD_KEYS, f"{where} field")
    key = str(field.get("key") or "").strip()
    if not key:
        raise PaneError("error.extensions.pane_shape", what=f"{where} field", need="a key")
    kind = str(field.get("type") or "string")
    if kind not in SETTINGS_TYPES:
        raise PaneError("error.extensions.pane_field", what=f"{where} field {key}", kind=kind,
                        drawn=", ".join(sorted(SETTINGS_TYPES)))
    out: dict[str, Any] = {"key": key, "type": kind,
                           "label": _text(field, "label", f"{where} field") or key,
                           "help": _text(field, "help", f"{where} field")}
    if field.get("opens"):
        out["opens"] = str(field["opens"])
    choices = []
    for each in _list(field.get("choices"), f"{where} field {key} choices"):
        if not isinstance(each, (list, tuple)) or len(each) != 2:
            raise PaneError("error.extensions.pane_shape", what=f"{where} field {key} choice",
                            need="a [value, label] pair")
        choices.append([str(each[0]), str(each[1])])
    if kind in ("select", "multi"):
        if not choices:
            raise PaneError("error.extensions.pane_choices", what=f"{where} field {key}",
                            kind=kind)
        out["choices"] = choices
    value = field.get("value")
    if kind == "secret":
        out = scrubbed({**out, "value": value})
    elif kind == "switch":
        out["value"] = value in (True, "true")
    elif kind == "multi":
        out["value"] = ticked(value)
    elif kind == "number":
        out["value"] = "" if value in (None, "") else str(value)
        for bound in ("min", "max"):
            if field.get(bound) not in (None, ""):
                out[bound] = _limit(field[bound], f"{where} field {key} {bound}")
        if field.get("unit"):
            out["unit"] = _text(field, "unit", f"{where} field {key}")
    else:
        out["value"] = "" if value is None else str(value)
        if kind == "path":
            out["wants"] = str(field.get("wants") or "dir")
            if out["wants"] not in PATH_KINDS:
                raise PaneError("error.extensions.pane_shape",
                                what=f"{where} field {key} wants", need=" or ".join(PATH_KINDS))
        out["placeholder"] = _text(field, "placeholder", f"{where} field")
    return out


def _row(one: Any, where: str) -> dict:
    row = _dict(one, f"{where} row")
    _only(row, ROW_KEYS, f"{where} row")
    return {"label": _text(row, "label", f"{where} row"),
            "under": _text(row, "under", f"{where} row")}


def _section(section: dict, key: str, label: str, names: set[str],
             own: bool = False) -> dict:
    """One section's facts, fields and rows, shaped. `names` holds the field keys the pane
    has so far, and takes this section's."""
    fields = [_field(each, f"section {key}") for each in _list(section.get("fields"), "fields")]
    for each in fields:
        if each["key"] in names:
            raise PaneError("error.extensions.pane_twice", what="field", key=each["key"])
        names.add(each["key"])
    return {
        "key": key, "label": label,
        "facts": [_fact(each, f"section {key}", own)
                  for each in _list(section.get("facts"), "facts")],
        "fields": fields,
        "rows": [_row(each, f"section {key}") for each in _list(section.get("rows"), "rows")],
    }


def shaped(answer: Any, row_id: str) -> dict:
    """`answer` as the pane draws it, or `PaneError` saying what is wrong with it."""
    found = _dict(answer, "the answer")
    _only(found, ANSWER_KEYS, "the answer")
    title = _text(found, "title", "the answer").strip()
    if not title:
        raise PaneError("error.extensions.pane_shape", what="the answer", need="a title")
    sections: list[dict] = []
    keys: set[str] = set()
    names: set[str] = set()
    declared = _list(found.get("sections"), "sections")
    for index, one in enumerate(declared):
        section = _dict(one, "a section")
        _only(section, SECTION_KEYS, "a section")
        key = str(section.get("key") or "").strip() or f"section{index + 1}"
        if key in keys:
            raise PaneError("error.extensions.pane_twice", what="section", key=key)
        keys.add(key)
        label = _text(section, "label", f"section {key}").strip()
        if len(declared) > 1 and not label:
            raise PaneError("error.extensions.pane_shape", what=f"section {key}",
                            need="a label, as it is one of several")
        sections.append(_section(section, key, label, names))
    return {"id": row_id, "title": title, "under": _text(found, "under", "the answer"),
            "picture": _text(found, "picture", "the answer"), "sections": sections}


def grouped(answer: Any) -> dict | None:
    """What a panel group answers, as the one section the panel draws, or None where it
    has nothing to say. `PaneError` says what is wrong with an answer that is not one."""
    if answer is None:
        return None
    found = _dict(answer, "the answer")
    _only(found, GROUP_KEYS, "the answer")
    section = _section(found, GROUP_SECTION, "", set())
    if not (section["facts"] or section["fields"] or section["rows"]):
        return None
    return section


def own(answer: Any) -> dict | None:
    """What an entry of the extension's own panel answers: the facts, fields and rows of
    `grouped`, groups of the same under a title each, and `busy` where something it shows is
    changing. None where it has nothing to say."""
    if answer is None:
        return None
    found = _dict(answer, "the answer")
    _only(found, OWN_KEYS, "the answer")
    names: set[str] = set()
    section = _section(found, GROUP_SECTION, "", names, own=True)
    groups = []
    for index, one in enumerate(_list(found.get("groups"), "groups")):
        held = _dict(one, "a group")
        _only(held, GROUP_TITLED_KEYS, "a group")
        shaped_group = _section(held, f"{GROUP_SECTION}{index + 1}", "", names, own=True)
        shaped_group["title"] = _text(held, "title", "a group").strip()
        if not shaped_group["title"]:
            raise PaneError("error.extensions.pane_shape", what="a group", need="a title")
        if shaped_group["facts"] or shaped_group["fields"] or shaped_group["rows"]:
            groups.append(shaped_group)
    section["groups"] = groups
    busy = found.get("busy", False)
    if not isinstance(busy, bool):
        raise PaneError("error.extensions.pane_shape", what="busy", need="true or false")
    section["busy"] = busy
    section["actions"] = [_action(each) for each in _list(found.get("actions"), "actions")]
    if not (section["facts"] or section["fields"] or section["rows"] or groups
            or section["actions"]):
        return None
    return section


TOLD_KEYS = frozenset({"message", "caption", "url", "action", "setting", "place", "of",
                       "then"})
THEN_KEYS = frozenset({"label", "act"})


def told(answer: Any) -> dict:
    """What a section's act answered: the message with its caption, an address to open, a
    dialog to open, a setting of the extension to open its Settings at, a place of the Manager
    to open, and one button on the message that does another act."""
    found = _dict(answer, "the answer")
    _only(found, TOLD_KEYS, "the answer")
    url = _text(found, "url", "the answer")
    if url and not is_openable(url):
        raise PaneError("error.extensions.pane_link", what="the answer url")
    place, of = _place(found, "the answer")
    out: dict[str, Any] = {"message": _text(found, "message", "the answer"),
           "caption": _text(found, "caption", "the answer"), "url": url,
           "action": _text(found, "action", "the answer"),
           "setting": _text(found, "setting", "the answer"), "place": place, "of": of,
           "then": None}
    if found.get("then") is not None:
        then = _dict(found["then"], "the answer then")
        _only(then, THEN_KEYS, "the answer then")
        act = _text(then, "act", "the answer then").strip()
        if not act:
            raise PaneError("error.extensions.pane_shape", what="the answer then",
                            need="an act")
        out["then"] = {"act": act, "label": _text(then, "label", "the answer then") or act}
    if out["then"] and not out["message"]:
        raise PaneError("error.extensions.pane_shape", what="the answer then",
                        need="a message to hold it")
    return out


def fields_of(section: dict | None) -> list[dict]:
    """Every field a section offers, those of its groups after its own."""
    held = section or {}
    return [*held.get("fields", []),
            *(one for group in held.get("groups", []) for one in group["fields"])]


def accepted(fields: list[dict], values: dict, refuse: Callable[..., Exception]
             ) -> dict[str, Any]:
    """`values` checked against the `fields` the pane offered now: each key must be one of
    them, each value of its type. `refuse(key, **params)` builds the error to raise.
    Returns what is to be saved."""
    offered = {one["key"]: one for one in fields}
    out: dict[str, Any] = {}
    for key, value in (values or {}).items():
        one = offered.get(key)
        if one is None:
            raise refuse("error.extensions.no_field", key=key)
        kind = one["type"]
        if kind == "secret":
            if value is None or str(value).strip():
                out[key] = None if value is None else str(value)
            continue
        if kind == "switch":
            out[key] = value in (True, "true")
        elif kind == "select":
            if str(value) not in {choice[0] for choice in one["choices"]}:
                raise refuse("error.extensions.bad_choice", key=key, value=str(value))
            out[key] = str(value)
        elif kind == "multi":
            if not isinstance(value, list):
                raise refuse("error.extensions.bad_choice", key=key, value=str(value))
            offered_values = {choice[0] for choice in one["choices"]}
            for each in ticked(value):
                if each not in offered_values:
                    raise refuse("error.extensions.bad_choice", key=key, value=each)
            out[key] = ticked(value)
        elif kind == "number":
            if value in (None, ""):
                out[key] = None
                continue
            counted = number_text(value, one)
            if counted is None:
                raise refuse("error.extensions.bad_number", key=key, value=str(value))
            out[key] = int(float(counted)) if float(counted).is_integer() else float(counted)
        else:
            out[key] = "" if value is None else str(value)
    return out
