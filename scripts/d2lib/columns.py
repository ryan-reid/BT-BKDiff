"""Rules for numbered column series in the game's txt tables."""

from __future__ import annotations

from typing import Any, Dict, Tuple


def leading_values(row: Dict[str, Any], key: str, count: int) -> Tuple[Tuple[str, ...], Tuple[str, ...]]:
    """``(read, ignored)`` values of a numbered column series the game reads up to its first empty column.

    The game stops at the first empty column of a magic affix's item types, excluded
    types and properties, and of a runeword's item types, excluded types and
    properties (D2MOO ``ITEMMODS_CanItemHaveMagicAffix``, ``ITEMMODS_AssignProperty``,
    ``Items.cpp`` runeword checks). Values after that column are ``ignored``.
    Uniques and set items read every column. ``key`` is a template such as ``"itype{i}"``.
    """
    values = [str(row.get(key.format(i=i), "") or "").strip() for i in range(1, count + 1)]
    first_empty = next((index for index, value in enumerate(values) if not value), len(values))
    read = tuple(value for value in values[:first_empty] if value != "xxx")
    ignored = tuple(value for value in values[first_empty:] if value and value != "xxx")
    return read, ignored
