"""A game's Pictures section names a table only where the pictures come from more than one."""

from __future__ import annotations

import unittest
from typing import Any

from manager.kit import game_tables
from manager.library.pictures import table_names

TABLES: list[dict[str, Any]] = [{"id": "t1", "filename": "Example.vpx", "default": True},
                                {"id": "t2", "filename": "Example (Mod).vpx"}]


def _shot(name: str, table_id: str = "t1") -> dict:
    return {"name": name, "taken": "2026-09-28T21:04:05Z", "table_id": table_id,
            "size_bytes": 10, "width": 40, "height": 80, "version": "v1"}


def _context() -> dict:
    return {"lens": "", "tables": TABLES, "game_id": "g1"}


class PictureTableNamesTests(unittest.TestCase):
    def test_a_table_is_named_only_where_the_pictures_come_from_more_than_one(self) -> None:
        self.assertEqual(table_names(_context(), [_shot("a.png"), _shot("b.png")]), {})

        named = table_names(_context(), [_shot("a.png", "t1"), _shot("b.png", "t2")])

        self.assertEqual(named, {table["id"]: game_tables.name_among(table, TABLES)
                                 for table in TABLES})
        self.assertNotEqual(named["t1"], named["t2"])
