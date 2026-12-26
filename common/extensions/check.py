"""`--check-extension <folder>`: load an extension as the host does and say what it declared.

One line for each thing declared, then one for each read: only functions that read are
called (settings, `rows()`, `status()`, a dialog's first `ask()`), so nothing is sent,
saved or run. An extension whose service is down is told so, not failed: that is not
a mistake in what it declared. A missing README is a `warns` line: it never fails the check.
"""

from __future__ import annotations

import logging
import re
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from common import i18n
from common.failures import why

from . import contract, imports, pictures, serving
from .context import IN_PANEL
from .host import LOADED, Record, Registry, platform_refusal
from .store import ExtensionStore

# What fits on one line under the name.
DESCRIPTION_LIMIT = 40


def check(folder: Path | str) -> tuple[list[str], bool]:
    """The report for the extension in `folder`, and whether it passed."""
    lines: list[str] = []
    # A failure is reported on its own line; the log of it would print the same twice.
    quiet = logging.root.manager.disable
    logging.disable(logging.ERROR)
    try:
        with tempfile.TemporaryDirectory() as scratch:
            registry = Registry(ExtensionStore(scratch))
            record = registry.load(Path(folder).resolve(), any_platform=True,
                                   unaccepted=True)
            try:
                if record.state != LOADED:
                    lines.append(f"fails      {_why(record)}")
                    lines.extend(_boundary(Path(folder).resolve(), _listed(Path(folder))))
                    return lines, False
                return lines, _report(record, lines)
            finally:
                registry.clear()
                i18n.disown(f"ext.{record.name}")
    finally:
        logging.disable(quiet)


def _why(record: Record) -> str:
    said = i18n.t_source(record.why, **record.why_values) if record.why else ""
    return " - ".join(part for part in (said, record.error) if part) or record.name


def _report(record: Record, lines: list[str]) -> bool:
    ui = record.context.ui if record.context is not None else None
    assert ui is not None and record.manifest is not None
    manifest = record.manifest
    lines.append(f"loads      {manifest.name} {manifest.version}")
    lines.append(f"author     {manifest.author}")
    if manifest.home:
        lines.append(f"home       {manifest.home}")
    if manifest.about:
        lines.append(f"about      {manifest.about}")
    if manifest.about_site:
        lines.append(f"about site {manifest.about_site}")
    lines.append(f"source     {manifest.source}")
    problems: list[str] = []
    if manifest.picture:
        if pictures.is_image(record.directory / manifest.picture):
            lines.append(f"picture    {manifest.picture}")
        else:
            problems.append(f"fails      picture {manifest.picture}: is not an image that "
                            "can be read")
    if manifest.platforms:
        refused = platform_refusal(manifest)
        lines.append(f"platforms  {', '.join(manifest.platforms)}"
                     + (f" - not this machine: {refused}" if refused else ""))

    for field in ui.settings_declared:
        default = f", default {field['default']!r}" if field["default"] else ""
        lines.append(f"settings   {field['key']} ({field['type']}{default})")
    for declared in record.declared_lists:
        lines.append(f"list       {declared['key']} in "
                     f"{'its own panel' if declared['area'] == IN_PANEL else declared['area']}: "
                     f"{len(declared['columns'])} columns, {len(declared['views'])} views, "
                     f"{len(declared['verbs'])} verbs"
                     + (f", adds {' '.join(declared['add'])}" if declared["add"] else "")
                     + (", opens a pane" if declared["detail"] else ""))
    for declared in record.declared_sections:
        placed = [one["key"] for one in record.actions if one["section"] == declared["key"]]
        lines.append(f"section    {declared['key']}"
                     + (", with fields" if declared["save"] else "")
                     + (f", holds {' '.join(placed)}" if placed else ""))
    if record.declared_panel:
        lines.append(f"panel      in {record.declared_panel['area']}")
    for declared in record.declared_groups:
        lines.append(f"group      on a {declared['subject']}'s panel, "
                     + (f"at the end of {declared['section']}" if declared["section"]
                        else "in a section of its own")
                     + (", with fields" if declared["save"] else "")
                     + (", works on Private games" if declared["private_ok"] else ""))
    for declared in record.declared_library_verbs:
        lines.append(f"verb       {declared['key']} in the {declared['subject']} menu"
                     + (", asks first" if declared["danger"] else "")
                     + (", works on Private games" if declared["private_ok"] else ""))
    for declared in record.declared_needs:
        lines.append(f"need       {declared['kind']} opens the {declared['opens']} "
                     f"{declared['to']}, {declared['tone']}"
                     + (", counts on the Extensions entry" if declared.get("counts") else "")
                     + (", shows on launcher panels" if declared.get("launcher") else "")
                     + (", can be skipped and stopped" if declared.get("handled") else ""))
    answered = {one["key"]: one["url"] for one in record.links()}
    for declared in record.declared_links:
        where = f" in {declared['area']}" if declared["area"] else ""
        if declared["key"] in answered:
            lines.append(f"link       {declared['key']}{where}: {answered[declared['key']]}")
        else:
            problems.append(f"fails      link {declared['key']}: answers no http:// or "
                            "https:// address")
    for declared in record.actions:
        dialog = ui.action_objects[declared["key"]]
        methods = [one for one in ("ask", "check", "act", "run", "progress")
                   if callable(getattr(dialog, one, None))]
        lines.append(f"dialog     {declared['key']}: {' '.join(methods)}"
                     + (f", in the + of {' '.join(declared['add'])}" if declared["add"] else "")
                     + (f", in the menu of a {' and a '.join(declared['menu'])}"
                        if declared["menu"] else "")
                     + (", works on Private games" if declared["private_ok"] else ""))
    if ui.account_functions is not None:
        lines.append("account    a player can hold one")
    for router, scope in record.routers:
        lines.append(f"routes     its own, on {scope}"
                     f" ({len(getattr(router, 'routes', []))} routes)")

    for key in ui.list_functions:
        _read(lines, problems, record, f"list {key}", lambda key=key: _read_list(record, key))
    for key in ui.section_functions:
        _read(lines, problems, record, f"section {key}",
              lambda key=key: _read_section(record, key))
    if ui.needs_function is not None:
        _read(lines, problems, record, "needs", lambda: _read_needs(record))
    if ui.settings_declared:
        _read(lines, problems, record, "settings", lambda: _read_settings(record))
    for declared in record.actions:
        key = declared["key"]
        _read(lines, problems, record, f"dialog {key}",
              lambda key=key: _read_dialog(record, key))

    for key, reason in _missing(record, ui):
        problems.append(f"missing    {key} - {reason}")
    boundary = _boundary(record.directory, manifest.dependencies)
    problems.extend(one for one in boundary if one.startswith("fails"))
    lines.extend(problems)
    lines.extend(one for one in boundary if one.startswith("warns"))
    described = f"ext.{record.name}.description"
    said = manifest.description or i18n.t_source(described)
    if said != described and len(said) > DESCRIPTION_LIMIT:
        lines.append(f"warns      the description is {len(said)} characters - it shows under "
                     f"the name, where {DESCRIPTION_LIMIT} fit")
    if not _has_readme(record.directory):
        lines.append("warns      no README.md in the folder - Help on its page opens it unless "
                     "`home` points elsewhere")
    return not problems


def _boundary(directory: Path, dependencies: tuple[str, ...] = ()) -> list[str]:
    """What the extension's source imports that it may not, and any compiled file it carries,
    one line for each module and each file.

    With dependencies listed, an import no listed name matches is a `warns` line, not a failure:
    a dependency's import name is often not its name on PyPI (`paho` for `paho-mqtt`), and the
    wheel that says which is not fetched here."""
    problems: list[str] = []
    names = [line.split("==")[0] for line in dependencies]
    try:
        refused = imports.folder_refusals(directory, names)
    except SyntaxError as exc:
        return [f"fails      {exc.filename}: {exc.msg} (line {exc.lineno})"]
    except (ValueError, OSError, RecursionError) as exc:
        return [f"fails      a source file could not be read: {why(exc)}"]
    first_seen: dict[str, imports.Refusal] = {}
    for one in refused:
        first_seen.setdefault(one.module, one)
    for module, one in first_seen.items():
        if one.kind == imports.FIRST_PARTY_IMPORT:
            problems.append(f"fails      imports {module} ({one.file}, line {one.line}): an "
                            f"extension reaches VPinFE through its context, or through "
                            f"{imports.CONTRACT}")
        else:
            say = "warns " if names else "fails "
            problems.append(f"{say}     imports {module} ({one.file}, line {one.line}): not the "
                            "standard library, the contract, "
                            + ", ".join(imports.DEPENDENCIES_OF_THE_CONTRACT)
                            + " or a dependency the manifest lists"
                            + (", unless a dependency it lists provides it" if names else ""))
    for path in imports.compiled_files(directory):
        shown = "/".join(path.relative_to(directory).parts)
        problems.append(f"fails      compiled file {shown}: compiled code comes only as a "
                        "dependency the manifest lists")
    return problems


def _listed(folder: Path) -> tuple[str, ...]:
    """The dependencies the folder's manifest lists, or none when it will not read."""
    try:
        return contract.read_manifest(folder.resolve()).dependencies
    except (contract.ManifestError, OSError, ValueError):
        return ()


def _has_readme(directory: Path) -> bool:
    return any(one.is_file() and one.stem.lower() == "readme" for one in directory.iterdir())


def _read(lines: list[str], problems: list[str], record: Record, what: str,
          read: Any) -> None:
    try:
        said, found = read()
    except serving.ExtensionError as exc:
        if exc.unreachable:
            lines.append(f"reads      {what}: could not reach its service - {exc.message}")
        else:
            problems.append(f"fails      {what}: {exc.message}")
        return
    except Exception as exc:  # noqa: BLE001 - a bad shape is a finding, not a crash
        problems.append(f"fails      {what}: {type(exc).__name__}: {exc}")
        return
    lines.append(f"reads      {what}: {said}")
    problems.extend(f"missing    {key} - shown by {what}" for key in _stray(record, found))


def _read_list(record: Record, key: str) -> tuple[str, Any]:
    rows = serving.list_rows(record, key)["rows"]
    about = serving.list_about(record, key)
    acts = ", ".join(one["key"] for one in about["acts"]) or "none"
    said, found = f"{len(rows)} rows, acts: {acts}", [rows, about]
    first = next((one["id"] for one in rows if "id" in one), None)
    if first is not None and any(one["key"] == key and one["detail"]
                                 for one in record.declared_lists):
        shown = serving.list_detail(record, key, first)
        said += f", a pane of {len(shown['sections'])} sections for {first}"
        found.append(shown)
    return said, found


def _read_section(record: Record, key: str) -> tuple[str, Any]:
    shown = serving.section_read(record, key)
    found = shown["section"] or {"facts": [], "fields": [], "rows": []}
    groups = found.get("groups") or []
    return (f"{len(found['facts'])} facts, {len(found['fields'])} fields, "
            f"{len(found['rows'])} rows"
            + (f", {len(groups)} groups" if groups else "")
            + (", busy" if found.get("busy") else "")), shown


def _read_needs(record: Record) -> tuple[str, Any]:
    raised = serving.needs_read(record)
    said = ", ".join(f"{one['kind']} ({one['count']})" for one in raised) or "none raised now"
    return said, [[one["label"], one["says"]] for one in raised]


def _read_settings(record: Record) -> tuple[str, Any]:
    found = serving.settings_read(record)
    return f"{len(found['fields'])} fields", found


def _read_dialog(record: Record, key: str) -> tuple[str, Any]:
    step = serving.dialog_ask(record, key)
    return f"first step has {len(step.get('fields') or [])} fields", step


def _strings(found: Any) -> Iterator[str]:
    if isinstance(found, str):
        yield found
    elif isinstance(found, dict):
        for one in found.values():
            yield from _strings(one)
    elif isinstance(found, list):
        for one in found:
            yield from _strings(one)


def _stray(record: Record, found: Any) -> list[str]:
    """Words a read showed as their own key, which is how a lookup with no entry looks."""
    shape = re.compile(rf"^ext\.{re.escape(record.name)}\.[\w.]+$")
    return sorted({one for one in _strings(found) if shape.match(one)})


def _missing(record: Record, ui: Any) -> list[tuple[str, str]]:
    """Every word the declarations leave to `i18n/en.json` that it has no entry for."""
    manifest = record.manifest
    wanted: list[tuple[str, str]] = []
    if manifest is not None and not manifest.display_name:
        wanted.append(("name", "the extension's name"))
    if manifest is not None and not manifest.description:
        wanted.append(("description", "the extension's description"))
    for field in ui.settings_declared:
        wanted.append((f"settings.{field['key']}.label", "a setting's label"))
        wanted.extend((f"settings.{field['key']}.choice.{value}", "a choice's label")
                      for value, label in field["choices"] if not label)
    for declared in record.declared_lists:
        key = declared["key"]
        if not declared["title"]:
            wanted.append((f"list.{key}.title", "a list's title"))
        wanted.extend((f"list.{key}.column.{one['field']}.header", "a column's header")
                      for one in declared["columns"] if not one["header"])
        wanted.extend((f"list.{key}.column.{one['field']}.state.{value}", "a state's word")
                      for one in declared["columns"] for value in one["states"])
        wanted.extend((f"list.{key}.view.{one['key']}.name", "a view's name")
                      for one in declared["views"] if not one["name"])
        for verb in declared["verbs"]:
            at = f"list.{key}.verb.{verb['key']}"
            if not verb["label"]:
                wanted.append((f"{at}.label", "a verb's label"))
            if verb["danger"]:
                wanted.append((f"{at}.confirm", "the question a danger verb asks"))
            if verb["needs"]:
                wanted.append((f"{at}.needs", "why a verb is not for a row"))
    wanted.extend((f"section.{one['key']}.title", "a section's title")
                  for one in ui.declared_sections if not one["title"])
    wanted.extend((f"need.{one['kind']}.label", "a need's label")
                  for one in record.declared_needs)
    for one in record.declared_needs:
        if one.get("launcher"):
            wanted.extend((f"need.{one['kind']}.launcher.{word}", f"a launcher line's {word}")
                          for word in ("label", "line", "button"))
    wanted.extend((f"link.{one['key']}.label", "a link's label")
                  for one in record.declared_links)
    wanted.extend((f"action.{one['key']}.label", "a dialog's label")
                  for one in record.actions if not one["label"])
    return [(f"ext.{record.name}.{suffix}", why) for suffix, why in wanted
            if not i18n.first_key(f"ext.{record.name}.{suffix}")]
