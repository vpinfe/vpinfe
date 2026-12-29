"""Which of a theme's settings are drawn, by what another setting holds or what this device is.

A setting's `shown` field says when it is drawn, and it is hidden otherwise. What is saved
for a hidden setting is never touched. It can name one or more of:

- `follows` and `for`: the key of another setting and the values it shows for.
- `layout`: `cabinet` or `desktop`, or a list of them.
- `screen`: `backglass` or `scoreview`, or a list of them, for a part with a screen of its own.

All it names must hold. A list of such rules is drawn when any one holds. A layout that cannot
be known is no condition. A rule that cannot be read, or that names no setting of this theme,
or the setting itself, or that loops back through other settings to itself, is no rule: the
setting is drawn, so a mistake in a theme never takes a setting out of reach.

A setting's `section` puts it in a region the person can close, and a section the theme
lists as `closed` starts closed. Closing hides what a rule shows and shows what a rule
hides in no way: a setting is drawn only while its rule and its section both say so.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, NamedTuple

from common.config.device_facts import LAYOUTS, SCREENS, DeviceFacts
from manager.kit import panel


def token(value: Any) -> str:
    """A value as the theme file and the saved settings both write it: a switch is true or
    false whichever way it is held, and 1 is 1.0."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    text = str(value)
    return text.lower() if text.startswith("#") else text


class Clause(NamedTuple):
    """One rule: the setting followed and its values, and the layouts and screens it is for.
    An empty set names nothing, so it holds."""

    follows: str | None = None
    tokens: frozenset[str] = frozenset()
    layouts: frozenset[str] = frozenset()
    screens: frozenset[str] = frozenset()


def _named(value: Any, allowed: tuple[str, ...]) -> frozenset[str] | None:
    """The names a rule lists, or None where it lists none this build knows."""
    listed = value if isinstance(value, list) else [value]
    names = frozenset(str(one).strip().lower() for one in listed if isinstance(one, str))
    return names if names and names <= set(allowed) and len(names) == len(listed) else None


def _clause(said: Any, key: str, keys: set[str]) -> Clause | None:
    if not isinstance(said, dict) or not {"follows", "layout", "screen"} & said.keys():
        return None
    follows: str | None = None
    tokens: frozenset[str] = frozenset()
    layouts: frozenset[str] = frozenset()
    screens: frozenset[str] = frozenset()
    if "follows" in said:
        follows = said["follows"]
        if not isinstance(follows, str) or follows not in keys or follows == key:
            return None
        values = said.get("for")
        values = values if isinstance(values, list) else [values]
        tokens = frozenset(token(one) for one in values if one is not None
                           and not isinstance(one, dict | list))
        if not tokens:
            return None
    if "layout" in said:
        named = _named(said["layout"], LAYOUTS)
        if named is None:
            return None
        layouts = named
    if "screen" in said:
        named = _named(said["screen"], SCREENS)
        if named is None:
            return None
        screens = named
    return Clause(follows, tokens, layouts, screens)


def rule_of(option: dict[str, Any], keys: set[str]) -> tuple[Clause, ...] | None:
    """The rules a setting is drawn by, any one of which is enough, or None when it has no
    usable rule."""
    said = option.get("shown")
    listed = said if isinstance(said, list) else [said]
    clauses = tuple(_clause(one, str(option["key"]), keys) for one in listed)
    return None if not listed or None in clauses else clauses  # type: ignore[return-value]


class Shown:
    """The wrappers drawn around each setting that can hide, and what they follow."""

    def __init__(self, options: Iterable[dict[str, Any]], wanted: dict[str, Any],
                 sections: Iterable[dict[str, Any]] = (),
                 opened: dict[str, bool] | None = None, *,
                 facts: DeviceFacts | None = None) -> None:
        """`opened` is where each section's state is kept, so a page drawn again starts
        every section as the person left it."""
        listed = list(options)
        keys = {str(one["key"]) for one in listed}
        self._wanted = wanted
        self._facts = facts
        self._switches = {str(one["key"]) for one in listed if one.get("type") == "boolean"}
        self._rules = {str(one["key"]): rule for one in listed
                       if (rule := rule_of(one, keys)) is not None}
        for key in [one for one in self._rules if self._loops(one)]:
            del self._rules[key]
        self._groups: dict[tuple[str, str], list[str]] = {}
        self._section_of: dict[str, str] = {}
        self.order: list[str] = []
        self._opened = opened if opened is not None else {}
        for one in sections:
            self._opened.setdefault(str(one["name"]), not one.get("closed"))
            self.order.append(str(one["name"]))
        for one in listed:
            section = str(one.get("section") or "")
            if section and section not in self.order:
                self.order.append(section)
                self._opened.setdefault(section, True)
            self._section_of[str(one["key"])] = section
            self._groups.setdefault((section, str(one.get("group") or "")),
                                    []).append(str(one["key"]))
        self._wrappers: dict[str, list[Any]] = {}
        self._headings: dict[tuple[str, str], list[Any]] = {}
        self._headers: dict[str, list[Any]] = {}

    def _loops(self, start: str) -> bool:
        """Whether following settings from this one comes back to it."""
        seen: set[str] = set()
        pending = [start]
        while pending:
            for clause in self._rules.get(pending.pop(), ()):
                if clause.follows == start:
                    return True
                if clause.follows is not None and clause.follows not in seen:
                    seen.add(clause.follows)
                    pending.append(clause.follows)
        return False

    def is_shown(self, key: str) -> bool:
        """A setting is drawn while any of its rules holds."""
        rules = self._rules.get(key)
        return rules is None or any(self._holds(one) for one in rules)

    def _holds(self, clause: Clause) -> bool:
        if self._facts is not None:
            layout = self._facts.layout
            if clause.layouts and layout is not None and layout not in clause.layouts:
                return False
            if clause.screens and not clause.screens & self._facts.screens:
                return False
        return clause.follows is None or (
            self._held(clause.follows) in clause.tokens and self.is_shown(clause.follows))

    def _held(self, key: str) -> str:
        """What a setting holds, as its control draws it: a switch with nothing saved and no
        default is off."""
        value = self._wanted.get(key)
        return token(bool(value) if key in self._switches else value)

    def hides(self, group: str, section: str = "") -> bool:
        """True when every setting in the group can hide, so its heading can too."""
        members = self._groups.get((section, group), [])
        return bool(members) and all(one in self._rules for one in members)

    def _drawn(self, key: str) -> bool:
        return self.is_shown(key) and self._opened.get(self._section_of.get(key, ""), True)

    def wrap(self, key: str, entries: list[tuple]) -> list[tuple]:
        """The entries of one setting, each given a wrapper that is shown or hidden with it."""
        if key not in self._rules and not self._section_of.get(key):
            return entries
        collect = self._wrappers.setdefault(key, []).append
        return [(*entry[:2], panel.Toggle(collect)) for entry in entries]

    def wrap_heading(self, group: str, entry: tuple, section: str = "") -> tuple:
        if not group or not (section or self.hides(group)):
            return entry
        return (*entry[:2], panel.Toggle(self._headings.setdefault((section, group),
                                                                   []).append))

    def header(self, section: str) -> tuple:
        """The line that opens and closes a section, hidden while no setting in it is."""
        def draw() -> None:
            built = panel.disclosure(section).classes("manager-disclosure-section")
            built.value = self._opened[section]
            built.on_value_change(lambda event: self._set(section, bool(event.value)))

        return (panel.FULL, draw, panel.Toggle(self._headers.setdefault(section, []).append))

    def _set(self, section: str, opened: bool) -> None:
        self._opened[section] = opened
        self.reconcile()

    def reconcile(self) -> None:
        """Show or hide every wrapper for what the settings hold now."""
        for key, wrappers in self._wrappers.items():
            for wrapper in wrappers:
                wrapper.set_visibility(self._drawn(key))
        for (section, group), wrappers in self._headings.items():
            seen = any(self._drawn(one) for one in self._groups[(section, group)])
            for wrapper in wrappers:
                wrapper.set_visibility(seen)
        for section, wrappers in self._headers.items():
            seen = any(self.is_shown(one) for (name, _g), members in self._groups.items()
                       if name == section for one in members)
            for wrapper in wrappers:
                wrapper.set_visibility(seen)
