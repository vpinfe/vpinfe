"""Whether the wheel offers every table of a game, or one row per game."""

from __future__ import annotations

from common.config.config_access import ConfigSource, cfg_get
from frontend import theme_api
from frontend.theme_contract import CURRENT_CONTRACT, declared_contract

SECTION = "behavior"
KEY = "tables_in_frontend"
ONE_PER_GAME = "one_per_game"
EVERY_TABLE = "every_table"


def every_table(ini_config: ConfigSource) -> bool:
    """True when the setting asks for a row per table and the running theme can draw one.

    A theme written against contract 1 reads a row per game, with the game's art on it,
    so a second row of the same game would be indistinguishable from the first.
    """
    if cfg_get(ini_config, SECTION, KEY, ONE_PER_GAME) != EVERY_TABLE:
        return False
    theme_dir = theme_api.resolve_theme_dir(theme_api.get_theme_name(ini_config.config))
    return (declared_contract(theme_dir) if theme_dir else CURRENT_CONTRACT) >= 2
