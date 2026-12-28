"""Installing, removing and switching frontend themes, and the options one declares.

Here rather than under a UI package: this is what a theme *is* and what can be done to
one, and the HTTP layer may not reach into a user interface.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from common.config.config_access import cfg_get
from common.config.config_store import ConfigStore
from common.config.paths import THEMES_DIR, VPINFE_INI_PATH
from common.i18n import t
from common.media import theme_collection_screens, theme_loading, theme_menus
from common.online.theme_level import OLDEST_CONTRACT, declared_contract
from common.online.themes import ThemeRegistry
from common.settings import config_service, theme_options


def get_active_theme() -> str:
    try:
        config = ConfigStore(str(VPINFE_INI_PATH))
        theme_name = cfg_get(config, "general", "theme", "Revolution").strip()
        return theme_name or "Revolution"
    except Exception:
        return "Revolution"


def set_active_theme(theme_key: str) -> None:
    """Through the settings write, so what is waiting on a restart is told of it."""
    config_service.set_values({"themes": {"active": theme_key}})


def load_registry(previous: ThemeRegistry | None = None) -> ThemeRegistry:
    registry = ThemeRegistry()
    registry.load_registry(previous=previous)
    registry.load_theme_manifests(previous=previous)
    return registry


def install_theme(registry: ThemeRegistry, theme_key: str) -> None:
    registry.install_theme(theme_key, force=True)


def delete_theme(registry: ThemeRegistry, theme_key: str) -> None:
    registry.delete_theme(theme_key)


def get_installed_theme_dir(theme_key: str, registry: ThemeRegistry | None = None) -> Path | None:
    if registry is not None:
        try:
            folder_name = registry.get_installed_folder(theme_key)
        except Exception:
            folder_name = None
        if folder_name:
            theme_dir = THEMES_DIR / folder_name
            if theme_dir.is_dir():
                return theme_dir

    theme_dir = THEMES_DIR / str(theme_key or "").strip()
    return theme_dir if theme_dir.is_dir() else None


def _folder_for(theme_key: str, registry: ThemeRegistry | None = None) -> str:
    """The folder a theme is installed under - what its options are keyed by.

    Falls back to the key, which is what a registry install renames the folder to.
    """
    theme_dir = get_installed_theme_dir(theme_key, registry)
    return theme_dir.name if theme_dir is not None else str(theme_key or "").strip()


def _read_json_object(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    return data if isinstance(data, dict) else None


def _normalize_option_type(raw_value: Any) -> str:
    normalized = str(raw_value or "text").strip().lower()
    return {
        "str": "text",
        "string": "text",
        "integer": "number",
        "int": "number",
        "float": "number",
        "bool": "boolean",
        "checkbox": "boolean",
        "choice": "select",
        "dropdown": "select",
        "multiline": "textarea",
        "object": "json",
    }.get(normalized, normalized or "text")


PICTURE_TYPES = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg")


def picture_path(raw: Any) -> str:
    """A picture a choice names, as a path inside the theme's folder written with `/`, or
    "" for anything that points elsewhere or is not an image."""
    text = str(raw or "").strip().replace("\\", "/")
    parts = text.split("/")
    if (not text or text.startswith("/") or ":" in text or ".." in parts
            or not text.lower().endswith(PICTURE_TYPES)):
        return ""
    return "/".join(one for one in parts if one not in ("", "."))


def _choice_picture(raw: Any) -> str | dict[str, str] | None:
    """One picture for every case, or one for each value of the setting the choice follows."""
    if isinstance(raw, dict):
        named = {str(case): found for case, one in raw.items() if (found := picture_path(one))}
        return named or None
    return picture_path(raw) or None


def declared_pictures(option: dict[str, Any]) -> set[str]:
    """Every picture file a normalized option names."""
    found: set[str] = set()
    for choice in option.get("options") or []:
        said = choice.get("image") if isinstance(choice, dict) else None
        found.update(said.values() if isinstance(said, dict) else [said] if said else [])
    return found


def _normalize_select_options(raw_options: Any) -> list[Any]:
    if not isinstance(raw_options, list):
        return []

    normalized: list[Any] = []
    for item in raw_options:
        if isinstance(item, dict):
            label = str(item.get("label", "") or "").strip()
            value = item.get("value")
            if value in ("", None):
                continue
            choice = {"label": label or str(value), "value": value}
            if (picture := _choice_picture(item.get("image"))) is not None:
                choice["image"] = picture
            normalized.append(choice)
        elif item not in ("", None):
            normalized.append(item)
    return normalized


def _normalize_color_options(raw_options: Any) -> list[dict[str, Any]]:
    """The dots a color setting offers: a name and a value each, and `same_as` where the
    dot wears another setting's color. A value is a word the theme understands or a
    #rrggbb; an empty one is dropped, because the Manager draws no control for it."""
    normalized: list[dict[str, Any]] = []
    for item in raw_options if isinstance(raw_options, list) else []:
        if not isinstance(item, dict):
            continue
        value = str(item.get("value") or "").strip()
        if not value:
            continue
        label = str(item.get("label") or "").strip() or value
        one: dict[str, Any] = {"label": label, "value": value}
        same_as = str(item.get("same_as") or "").strip()
        if same_as:
            one["same_as"] = same_as
        normalized.append(one)
    return normalized


def _color_dots(raw_option: dict[str, Any]) -> list[dict[str, Any]]:
    """The dots of a color setting. The theme's own default is always among them, and
    first, called Default, when the theme does not list it."""
    dots = _normalize_color_options(raw_option.get("options"))
    default = str(raw_option.get("default") or "").strip()
    if default and not any(one["value"].lower() == default.lower() for one in dots):
        dots.insert(0, {"label": t("word.default"), "value": default})
    return dots


def is_hex_color(value: Any) -> bool:
    text = str(value or "")
    return (len(text) == 7 and text[0] == "#"
            and all(c in "0123456789abcdefABCDEF" for c in text[1:]))


def _dynamic_select_options(source: str) -> list[dict[str, Any]] | None:
    """Options a theme cannot know ahead of time, discovered from the library.

    "wheelsets" is every wheel set folder across the games plus the virtual
    "logo" set. The leading Default entry saves as "" - no set, plain wheels.
    """
    if source != "wheelsets":
        return None
    from common.games.media_service import wheel_sets

    names: list[str] = []
    try:
        names = wheel_sets()
    except Exception:
        pass
    return ([{"label": "Default", "value": ""}]
            + [{"label": name, "value": name} for name in names])


ATTRACT_TWO_X = "contract_1"
ATTRACT_OWN = "own"


def attract_left_to_the_theme(theme_key: str, registry: ThemeRegistry | None = None) -> str:
    """Why core's attract mode does not run under this theme, or "" where it does.

    The same rule vpinfe-core.js applies at its `core_attract` capability: what the theme's
    config.json states under `attract.enabled` decides, and a theme that states nothing gets
    it from contract 2 and not from contract 1.
    """
    theme_dir = get_installed_theme_dir(theme_key, registry)
    if theme_dir is None:
        return ""
    block = (_read_json_object(theme_dir / "config.json") or {}).get("attract")
    if isinstance(block, dict) and "enabled" in block:
        return "" if block["enabled"] else ATTRACT_OWN
    if declared_contract(theme_dir) <= OLDEST_CONTRACT:
        return ATTRACT_TWO_X
    return ""


NO_LOADING: dict[str, Any] = {"video": "", "image": "", "audio": "", "own": False}


def _with_option_values(config: dict[str, Any] | None, values: dict[str, Any]) -> dict[str, Any]:
    """The theme's config.json with its option values laid over it, the way the launch reads
    it. An option's key is a dotted path into the config."""
    merged: dict[str, Any] = json.loads(json.dumps(config or {}))
    for dotted, value in values.items():
        node = merged
        *parents, leaf = str(dotted).split(".")
        for part in parents:
            child = node.get(part)
            if not isinstance(child, dict):
                child = node[part] = {}
            node = child
        node[leaf] = value
    return merged


def loading_of_the_theme(theme_key: str, registry: ThemeRegistry | None = None,
                         ) -> dict[str, Any]:
    """What the theme says about the loading screen: the video, image and sound it names
    (paths inside its folder, "" for none) and whether it draws its own screen, as the launch
    reads it: a theme that does not say takes it from its contract."""
    theme_dir = get_installed_theme_dir(theme_key, registry)
    if theme_dir is None:
        return dict(NO_LOADING)
    config = _with_option_values(_read_json_object(theme_dir / "config.json"),
                                 get_theme_option_values(theme_key, registry))
    on_by_default = declared_contract(theme_dir) > OLDEST_CONTRACT
    return {**theme_loading.files(theme_dir, config),
            "own": theme_loading.draws_its_own(config, on_by_default)}


NO_COLLECTION_SCREENS: dict[str, Any] = {
    "screens": dict.fromkeys(theme_collection_screens.SCREENS, ""),
    "own": False, "two_x": False}


def collection_screens_of_the_theme(theme_key: str, registry: ThemeRegistry | None = None,
                                    ) -> dict[str, Any]:
    """What the theme says about the screens shown while the collections wheel is up: the
    background it names for each (paths inside its folder, "" for none), whether it turned
    core's behavior off, and whether it was made for a contract with no collections wheel."""
    theme_dir = get_installed_theme_dir(theme_key, registry)
    if theme_dir is None:
        return {**NO_COLLECTION_SCREENS, "screens": dict(NO_COLLECTION_SCREENS["screens"])}
    config = _with_option_values(_read_json_object(theme_dir / "config.json"),
                                 get_theme_option_values(theme_key, registry))
    return {"screens": theme_collection_screens.files(theme_dir, config),
            "own": theme_collection_screens.draws_its_own(config),
            "two_x": declared_contract(theme_dir) <= OLDEST_CONTRACT}


APPLIES_NOW = "now"
APPLIES_WINDOWS = "windows"


def option_applies(schema: dict[str, Any], option: dict[str, Any]) -> str:
    """`now` when the theme redraws from this option while it plays, else `windows`.
    An option's own word wins over the one at the top of the file."""
    said = str(option.get("applies") or schema.get("applies") or "").strip().lower()
    return APPLIES_NOW if said == APPLIES_NOW else APPLIES_WINDOWS


def _menu_look_option(theme_name: str) -> dict[str, Any]:
    return {
        "key": theme_menus.LOOK_KEY,
        "name": t("manager.themes.menu_look"),
        "description": "",
        "group": t("manager.themes.menu_group"),
        "sound": "",
        "type": "select",
        "default": theme_menus.THEME_LOOK,
        "applies": APPLIES_NOW,
        "options": [
            {"label": theme_name, "value": theme_menus.THEME_LOOK},
            {"label": t("manager.themes.menu_look.vpinfe"), "value": theme_menus.VPINFE_LOOK},
        ],
    }


def _normalize_sections(raw: Any, options: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The sections the options name, in the order the theme lists them, each with whether it
    starts closed. A section an option names and the file does not list is open and comes
    after the listed ones; a listed section no option names is left out."""
    named = {str(one["section"]) for one in options if one.get("section")}
    found: dict[str, bool] = {}
    for one in raw if isinstance(raw, list) else []:
        entry = one if isinstance(one, dict) else {"name": one}
        name = str(entry.get("name") or "").strip()
        if name in named:
            found.setdefault(name, entry.get("closed") is True)
    for option in options:
        if option.get("section"):
            found.setdefault(str(option["section"]), False)
    return [{"name": name, "closed": closed} for name, closed in found.items()]


PRESET_PICTURES = (".png", ".jpg", ".jpeg", ".webp", ".gif")


def preset_picture_path(theme_dir: Path, named: Any) -> Path | None:
    """The picture file a preset names, or None unless it is a picture inside the theme."""
    name = str(named or "").strip()
    if not name or name.startswith(("http", "/")) or "\\" in name or "\0" in name:
        return None
    root = theme_dir.resolve()
    found = (root / name).resolve()
    if not found.is_relative_to(root) or found.suffix.lower() not in PRESET_PICTURES:
        return None
    return found if found.is_file() else None


def _normalize_presets(raw: Any, options: list[dict[str, Any]],
                       theme_dir: Path) -> list[dict[str, Any]]:
    """The presets a theme declares, each with an `id`, a `name`, the `values` it sets and
    the `image` that pictures it, in the order the theme lists them. A value for a setting
    the theme does not declare, or one the setting would refuse, is left out; a preset
    with no name, a repeated id or no value left is dropped."""
    declared = {str(one["key"]): one for one in options}
    found: list[dict[str, Any]] = []
    for one in raw if isinstance(raw, list) else []:
        if not isinstance(one, dict):
            continue
        name = str(one.get("name") or "").strip()
        ident = str(one.get("id") or name).strip()
        if not name or not ident or any(held["id"] == ident for held in found):
            continue
        values: dict[str, Any] = {}
        said = one.get("values")
        for key, value in (said if isinstance(said, dict) else {}).items():
            if key not in declared:
                continue
            try:
                values[key] = _coerce_theme_option_value(declared[key], value)
            except ValueError:
                continue
        if not values:
            continue
        picture = preset_picture_path(theme_dir, one.get("image"))
        found.append({"id": ident, "name": name, "values": values,
                      "image": str(one["image"]).strip() if picture else ""})
    return found


def _preset_groups(raw: Any, options: list[dict[str, Any]],
                   presets: list[dict[str, Any]]) -> list[str]:
    """The groups whose settings a preset the person saves keeps: the ones the theme lists
    in `presetGroups`, else those holding a setting one of its own presets sets. A group
    the theme does not have, and one inside a section, is left out."""
    open_groups = {str(one["group"]) for one in options
                   if one.get("group") and not one.get("section")}
    if isinstance(raw, list):
        wanted = [str(one).strip() for one in raw]
    else:
        named = {name for one in presets for name in one["values"]}
        wanted = [str(one["group"]) for one in options
                  if one.get("group") and one["key"] in named]
    return [name for name in dict.fromkeys(wanted) if name in open_groups]


def load_theme_option_schema(
        theme_key: str, registry: ThemeRegistry | None = None,
        choices: bool = True) -> dict[str, Any] | None:
    """The theme's options, normalized. `choices` False leaves a select whose list comes
    from the library with no entries: the library is not scanned for a caller that reads
    only keys, defaults and `applies`."""
    theme_dir = get_installed_theme_dir(theme_key, registry)
    if theme_dir is None:
        return None

    schema = _read_json_object(theme_options.schema_path(
        theme_dir, declared_contract(theme_dir))) or {}
    raw_options = schema.get("options")

    normalized_options: list[dict[str, Any]] = []
    for raw_option in raw_options if isinstance(raw_options, list) else []:
        if not isinstance(raw_option, dict):
            continue
        key = str(raw_option.get("key") or raw_option.get("id") or "").strip()
        if not key:
            continue

        option_type = _normalize_option_type(raw_option.get("type"))
        option = dict(raw_option)
        option["key"] = key
        named = raw_option.get("name") or raw_option.get("label") or key
        option["name"] = str(named).strip() or key
        option["description"] = str(raw_option.get("description") or "").strip()
        option["group"] = str(raw_option.get("group") or "").strip()
        option["section"] = str(raw_option.get("section") or "").strip()
        option["sound"] = str(raw_option.get("sound") or "").strip()
        option["type"] = option_type
        if option_type == "select":
            dynamic = (_dynamic_select_options(str(raw_option.get("source") or "").strip().lower())
                       if choices else None)
            option["options"] = (dynamic if dynamic is not None
                                 else _normalize_select_options(raw_option.get("options")))
            follows = str(raw_option.get("image_follows") or "").strip()
            if follows and follows != key:
                option["image_follows"] = follows
            else:
                option.pop("image_follows", None)
        elif option_type == "color":
            option["options"] = _color_dots(raw_option)
        normalized_options.append(option)

    if theme_menus.stylesheet(theme_dir, _read_json_object(theme_dir / "config.json")) \
            and not any(one["key"] == theme_menus.LOOK_KEY for one in normalized_options):
        manifest = _read_json_object(theme_dir / "manifest.json") or {}
        shown = str(manifest.get("name") or "").strip()
        normalized_options.append(_menu_look_option(shown or theme_dir.name))

    for option in normalized_options:
        option["applies"] = option_applies(schema, option)

    if not normalized_options:
        return None

    presets = _normalize_presets(schema.get("presets"), normalized_options, theme_dir)
    return {
        "title": str(schema.get("title") or "").strip(),
        "description": str(schema.get("description") or "").strip(),
        "applies": str(schema.get("applies") or "").strip().lower(),
        "options": normalized_options,
        "sections": _normalize_sections(schema.get("sections"), normalized_options),
        "presets": presets,
        "presetGroups": _preset_groups(schema.get("presetGroups"), normalized_options, presets),
    }


def get_theme_option_values(
        theme_key: str, registry: ThemeRegistry | None = None,
        choices: bool = True) -> dict[str, Any]:
    schema = load_theme_option_schema(theme_key, registry, choices)
    if schema is None:
        return {}

    # The author's schema supplies the default; `theme_options` supplies what they
    # chose. A `value` still sitting in the package is a pre-3.0 leftover and is read
    # only until the migration lifts it out.
    chosen = theme_options.load(_folder_for(theme_key, registry))
    values: dict[str, Any] = {}
    for option in schema["options"]:
        key = option["key"]
        if key in chosen:
            values[key] = chosen[key]
            continue
        values[key] = option.get("default") if "default" in option else option.get("value")

    return values


def _coerce_theme_option_value(option: dict[str, Any], raw_value: Any) -> Any:
    option_type = option.get("type", "text")
    if option_type == "boolean":
        if isinstance(raw_value, bool):
            return raw_value
        return str(raw_value or "").strip().lower() in {"1", "true", "yes", "on"}

    if option_type == "number":
        if raw_value in ("", None):
            return option.get("default") if "default" in option else None
        try:
            number = float(raw_value)
        except (TypeError, ValueError) as exc:
            raise ValueError(t("error.themes.option_takes_number", name=option["name"])) from exc
        return int(number) if number.is_integer() else number

    if option_type == "json":
        if raw_value in ("", None):
            return option.get("default", {})
        if isinstance(raw_value, (dict, list, int, float, bool)):
            return raw_value
        try:
            return json.loads(str(raw_value))
        except json.JSONDecodeError as exc:
            raise ValueError(t("error.themes.option_not_json", name=option["name"])) from exc

    if option_type == "select":
        allowed_values = []
        for item in option.get("options", []):
            if isinstance(item, dict):
                allowed_values.append(item.get("value"))
            else:
                allowed_values.append(item)
        if raw_value in ("", None):
            return option.get("default") if "default" in option else ""
        if allowed_values and raw_value not in allowed_values:
            raise ValueError(t("error.themes.option_bad_choice", name=option["name"]))
        return raw_value

    if option_type == "color":
        if raw_value in ("", None):
            return option.get("default") if "default" in option else ""
        text = str(raw_value).strip()
        if is_hex_color(text):
            return text.lower()
        if text not in [one["value"] for one in option.get("options", [])]:
            raise ValueError(t("error.themes.option_bad_choice", name=option["name"]))
        return text

    if raw_value is None:
        return option.get("default") if "default" in option else ""
    return str(raw_value)


def coerce_option_values(theme_folder: str, values: dict[str, Any]) -> dict[str, Any]:
    """`values` checked against what the theme in that folder declares.

    A value the theme does not declare is left out. A theme that is not installed, or
    declares no options, has nothing to check against and keeps what it is given.
    """
    schema = load_theme_option_schema(theme_folder)
    if schema is None:
        return dict(values)
    declared = {option["key"]: option for option in schema["options"]}
    checked = {key: _coerce_theme_option_value(declared[key], raw_value)
               for key, raw_value in values.items() if key in declared}
    if isinstance(values.get(theme_options.PRESETS_KEY), dict):
        checked[theme_options.PRESETS_KEY] = _checked_kept(
            {str(key): one for key, one in declared.items()}, values[theme_options.PRESETS_KEY])
    return checked


def save_theme_option_values(
    theme_key: str,
    values: dict[str, Any],
    registry: ThemeRegistry | None = None,
    *,
    preview: bool = False,
) -> None:
    if not isinstance(values, dict):
        raise TypeError("Theme option values must be a mapping.")

    schema = load_theme_option_schema(theme_key, registry)
    theme_dir = get_installed_theme_dir(theme_key, registry)
    if schema is None or theme_dir is None:
        raise ValueError(t("error.themes.no_settings", key=theme_key))

    # Written outside the theme, because an update deletes the package: values saved
    # into it were reset by the next update, every time, with no backup and no warning.
    schema_options_by_key = {option["key"]: option for option in schema["options"]}
    folder = _folder_for(theme_key, registry)
    keep = dict(theme_options.load(folder))
    for key, raw_value in values.items():
        if key in schema_options_by_key:
            keep[key] = _coerce_theme_option_value(schema_options_by_key[key], raw_value)

    theme_options.save(folder, keep, preview=preview)


def get_theme_presets(theme_key: str, registry: ThemeRegistry | None = None) -> dict[str, Any]:
    """What the person kept beside the theme's own presets: `custom`, the values they had
    before a preset replaced them (or None), and `saved`, the presets they made."""
    return theme_options.presets(_folder_for(theme_key, registry))


def _checked_values(options: dict[str, dict[str, Any]], raw: Any) -> dict[str, Any]:
    """The values for settings the theme declares, each as that setting would keep it; a
    value it would refuse is left out."""
    values: dict[str, Any] = {}
    for key, value in (raw if isinstance(raw, dict) else {}).items():
        if key not in options:
            continue
        try:
            values[key] = _coerce_theme_option_value(options[key], value)
        except ValueError:
            continue
    return values


def _checked_kept(options: dict[str, dict[str, Any]], kept: Any) -> dict[str, Any]:
    """What a person kept for a theme, each value as its setting would keep it: `custom`,
    or None, and `saved`, one entry for each name."""
    kept = kept if isinstance(kept, dict) else {}
    custom = _checked_values(options, kept.get("custom")) if kept.get("custom") else None
    named: dict[str, dict[str, Any]] = {}
    for one in kept.get("saved") or []:
        if not isinstance(one, dict):
            continue
        name = str(one.get("name") or "").strip()
        values = _checked_values(options, one.get("values"))
        if name and values:
            named.pop(name, None)
            named[name] = values
    return {"custom": custom or None,
            "saved": [{"name": name, "values": values} for name, values in named.items()]}


def save_theme_presets(theme_key: str, kept: dict[str, Any],
                       registry: ThemeRegistry | None = None) -> dict[str, Any]:
    """Replace what the person kept beside the theme's presets. A saved preset needs a
    name and a value; one whose name repeats an earlier one in the list replaces it."""
    schema = load_theme_option_schema(theme_key, registry)
    if schema is None:
        raise ValueError(t("error.themes.no_settings", key=theme_key))
    options = {str(one["key"]): one for one in schema["options"]}
    theme_options.save_presets(_folder_for(theme_key, registry), _checked_kept(options, kept))
    return get_theme_presets(theme_key, registry)
