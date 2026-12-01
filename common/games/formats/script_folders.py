"""The folders a table's script names: DMD animations, music and PUP packs.

Read from the script's text and never run. A name the script writes out is kept as it
is; one it builds from something unreadable keeps what is readable and holds `*` for the
rest, so `myGameName & ".FlexDMD"` is `*.FlexDMD`. Only a DMD folder keeps a wildcard.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from common.games.formats.vpx_parser import VPXParser

DMD_SUFFIXES = (".ultradmd", ".flexdmd")

_LISTS = ("dmd", "music", "music_files", "pup")
_DEPTH = 6
_CAP = 16
_BUDGET = 4000

_WORTH_READING = re.compile(
    r"projectfolder|playmusic|musicdirectory|pup\w*\.(?:b2s)?init\b|\.b2sinit\b",
    re.IGNORECASE)
_ASSIGN = re.compile(
    r"(?im)(?:^|:|\bthen\b|\belse\b)[ \t]*(?:(?:dim|const|public|private|set)[ \t]+)*"
    r"([a-z_]\w*)[ \t]*(?:\([^)\n]*\))?[ \t]*=(?!=)[ \t]*([^\n]*)")
_PROJECT_FOLDER = re.compile(r"(?i)\.projectfolder[ \t]*=(?!=)[ \t]*([^\n]*)")
_SET_PROJECT_FOLDER = re.compile(r"(?i)\bsetprojectfolder\b[ \t]*([^\n]*)")
_PLAY_MUSIC = re.compile(r"(?i)(?<![\w.])playmusic\b[ \t]*([^\n]*)")
_MUSIC_DIRECTORY = re.compile(r"(?i)\bmusicdirectory\b[ \t]*(\([^\n]*)")
_PUP_INIT = re.compile(r"(?i)\b(?:pup\w*\.(?:b2s)?init|\w+\.b2sinit)\b[ \t]*([^\n]*)")
_OWN_DEFINITION = re.compile(
    r"(?im)^[ \t]*(?:(?:public|private)[ \t]+)?(?:sub|function)[ \t]+(playmusic|musicdirectory)\b")
_CONTINUED = re.compile(r"[ \t]_[ \t]*\n")
_STATEMENT_END = re.compile(r'"(?:[^"]|"")*"|:|\belse\b', re.IGNORECASE)
_STATEMENT_BREAK = re.compile(r'"(?:[^"]|"")*"|:|\b(?:then|else)\b', re.IGNORECASE)
_TOKEN = re.compile(r'"(?:[^"]|"")*"|[()]|[&+,]|[^"()&+,]+')
_LITERAL = re.compile(r'"((?:[^"]|"")*)"')
_NUMBER = re.compile(r"\d+")
_NAME_AND_ARGS = re.compile(r"([A-Za-z_][\w.]*)[ \t]*(?:\((.*)\))?", re.DOTALL)
_OWN_FOLDER = frozenset({"curdir", "tablesdirectory", "getabsolutepathname"})
_EMPTY = frozenset({"vbnullstring", "vbcrlf", "vblf", "vbcr", "vbtab", "vbnewline"})
_PASSES_ITS_ARGUMENT = frozenset(
    {"cstr", "trim", "ltrim", "rtrim", "lcase", "ucase", "musicdirectory"})
_OLD_MUSIC_PATH = re.compile(
    r"(?i)\blen\s*\(.*\)\s*-\s*6\b|\.\.[\\/]+music")


def empty() -> dict:
    return {"dmd": [], "music": [], "music_files": [], "pup": [], "old_music_path": False}


def tidy(value: object) -> dict:
    """A stored answer as it should read, whatever was written: every list present, only
    strings in them, the flag a real boolean."""
    stored = value if isinstance(value, dict) else {}
    answer = empty()
    for key in _LISTS:
        held = stored.get(key)
        if isinstance(held, list):
            answer[key] = [str(one) for one in held if one is not None and str(one)]
    flag = stored.get("old_music_path")
    answer["old_music_path"] = (flag.strip().lower() in ("true", "1", "yes", "on")
                                if isinstance(flag, str) else bool(flag))
    return answer


def is_dmd_folder(name: str) -> bool:
    return name.casefold().endswith(DMD_SUFFIXES)


def folders_matching(name: str, folders: Iterable[str]) -> list[str]:
    """The folders a name picks, in any case. A `*` in the name stands for any text."""
    wanted = re.compile(".*".join(re.escape(part) for part in name.casefold().split("*")))
    return [one for one in folders if wanted.fullmatch(one.casefold())]


def dmd_named(declared: Iterable[str], folders: Iterable[str]) -> list[str]:
    """Of `folders`, the DMD folders the script's names pick. A name with a wildcard picks
    one only where it fits exactly one folder, since it could be either."""
    folders = list(folders)
    picked: list[str] = []
    for name in declared:
        hits = folders_matching(name, folders)
        if len(hits) == 1 or (hits and "*" not in name):
            picked.extend(one for one in hits if one not in picked)
    return picked


def folders_in(script: str) -> dict:
    """Which folders the script names, in the shape a table's entry keeps.

    `dmd`, `music` and `pup` are each a folder's name, `music_files` a track the script
    plays from the top of the music folder, and `old_music_path` whether the script looks
    for music in the one shared folder, as it was before a folder per table.
    """
    found = empty()
    if not script or not _WORTH_READING.search(script):
        return found
    code = _CONTINUED.sub(" ", VPXParser.strip_vbscript_comments(script))
    code = _STATEMENT_BREAK.sub(lambda m: m.group() if m.group().startswith('"') else "\n", code)
    found["old_music_path"] = any(
        "music" in line.casefold() and _OLD_MUSIC_PATH.search(line)
        for line in code.splitlines())
    values = _Values(_assignments(code))
    own = {name.casefold() for name in _OWN_DEFINITION.findall(code)}

    for pattern in (_PROJECT_FOLDER, _SET_PROJECT_FOLDER):
        for rest in pattern.findall(code):
            for path in values.of(_arguments(rest)[:1]):
                _keep(found["dmd"], _first(path)[0], wildcard=True)
    if "playmusic" not in own:
        for rest in _PLAY_MUSIC.findall(code):
            for path in values.of(_arguments(rest)[:1]):
                name, folder = _first(path)
                _keep(found["music" if folder else "music_files"], name)
    if "musicdirectory" not in own:
        for rest in _MUSIC_DIRECTORY.findall(code):
            for path in values.of(_arguments(rest)[:1]):
                _keep(found["music"], _first(path)[0])
    for rest in _PUP_INIT.findall(code):
        for path in values.of(_arguments(rest)[1:2]):
            _keep(found["pup"], _first(path)[0])
    return found


def _assignments(code: str) -> dict[str, list[str]]:
    held: dict[str, list[str]] = {}
    for name, expression in _ASSIGN.findall(code):
        listed = held.setdefault(name.casefold(), [])
        if len(listed) < _CAP:
            listed.append(_statement(expression))
    return held


def _statement(text: str) -> str:
    """The text up to where the statement ends."""
    for token in _STATEMENT_END.finditer(text):
        if not token.group().startswith('"'):
            return text[:token.start()]
    return text


def _split(text: str, separators: str) -> list[str]:
    parts: list[str] = []
    current: list[str] = []
    depth = 0
    for token in _TOKEN.findall(text):
        if token == "(":
            depth += 1
        elif token == ")":
            depth -= 1
        elif depth == 0 and token in separators:
            parts.append("".join(current))
            current = []
            continue
        current.append(token)
    parts.append("".join(current))
    return [part.strip() for part in parts]


def _arguments(rest: str) -> list[str]:
    """What a call is handed, with or without brackets round it."""
    text = _statement(rest).strip()
    if text.startswith("(") and text.endswith(")") and len(_split(text, ",")) == 1:
        inside = text[1:-1]
        if inside.count("(") == inside.count(")"):
            text = inside
    return _split(text, ",")


def _first(path: str) -> tuple[str, bool]:
    """The first folder of a path, and whether more follows it. VPX starts a relative path
    at the table's folder, so a leading `./` says nothing."""
    parts = path.replace("\\", "/").split("/")
    while parts and parts[0] in ("", "."):
        parts.pop(0)
    if not parts:
        return "", False
    return parts[0].strip(), len(parts) > 1


def _keep(into: list[str], name: str, *, wildcard: bool = False) -> None:
    name = re.sub(r"\*+", "*", name)
    if (not name or name == ".." or ":" in name or name == "*"
            or ("*" in name and not wildcard)):
        return
    if all(name.casefold() != one.casefold() for one in into):
        into.append(name)


class _Values:
    """What an expression can come to, from the strings and the names it is built of."""

    def __init__(self, assigned: dict[str, list[str]]) -> None:
        self.assigned = assigned
        self.steps = 0

    def of(self, expressions: list[str]) -> list[str]:
        self.steps = 0
        answers: list[str] = []
        for expression in expressions:
            answers.extend(one for one in self._expression(expression, ()) if one not in answers)
        return answers

    def _expression(self, text: str, trail: tuple[str, ...]) -> list[str]:
        self.steps += 1
        if len(trail) > _DEPTH or self.steps > _BUDGET:
            return ["*"]
        joined = [""]
        for part in _split(text, "&+"):
            joined = [a + b for a in joined for b in self._operand(part, trail)][:_CAP]
        return joined

    def _operand(self, text: str, trail: tuple[str, ...]) -> list[str]:
        if not text:
            return [""]
        if text.startswith('"'):
            literal = _LITERAL.fullmatch(text)
            return [literal.group(1).replace('""', '"')] if literal else ["*"]
        if text.startswith("(") and text.endswith(")"):
            return self._expression(text[1:-1], trail)
        if _NUMBER.fullmatch(text):
            return [text]
        called = _NAME_AND_ARGS.fullmatch(text)
        if not called:
            return ["*"]
        name = called.group(1).casefold()
        if name in self.assigned:
            return self._variable(name, trail)
        if name in _EMPTY:
            return [""]
        function = name.rsplit(".", 1)[-1]
        arguments = _split(called.group(2) or "", ",")
        if function in _OWN_FOLDER:
            return [""]
        if function == "chr" and _NUMBER.fullmatch(arguments[0]):
            return [chr(int(arguments[0])) if len(arguments[0]) < 6 and int(arguments[0]) < 0x110000
                    else "*"]
        if function == "array" and called.group(2):
            return [one for argument in arguments
                    for one in self._expression(argument, trail)][:_CAP]
        if function in _PASSES_ITS_ARGUMENT and called.group(2):
            return self._expression(arguments[0], trail)
        return ["*"]

    def _variable(self, name: str, trail: tuple[str, ...]) -> list[str]:
        if name in trail:
            return ["*"]
        answers: list[str] = []
        for expression in self.assigned[name]:
            answers.extend(one for one in self._expression(expression, (*trail, name))
                           if one not in answers)
        return answers[:_CAP] or ["*"]
