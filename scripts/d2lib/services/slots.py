"""Generic property-slot reader for D2 txt tables.

Collapses the repeated ``mod1code``/``mod1param``/``mod1min``/``mod1max``
(and their many per-table variants) into a single iterator, so callers stop
hand-rolling the loop and its skip rules.
"""

from __future__ import annotations

from typing import Any, Dict, Iterator, Tuple

PropertySlot = Tuple[str, str, str, str]

_DEFAULT_SKIP = ("xxx",)


def iter_property_slots(
    row: Dict[str, Any],
    code_key: str,
    param_key: str,
    min_key: str,
    max_key: str,
    count: int,
    *,
    skip: Tuple[str, ...] = _DEFAULT_SKIP,
) -> Iterator[PropertySlot]:
    """Yield ``(code, param, min, max)`` for 1-based property slots.

    Keys are ``str.format`` templates where ``{i}`` is the slot index, e.g.
    ``iter_property_slots(row, "mod{i}code", "mod{i}param", "mod{i}min", "mod{i}max", 6)``.
    Empty codes and codes in ``skip`` are omitted.
    """
    for i in range(1, count + 1):
        code = str(row.get(code_key.format(i=i), "") or "").strip()
        if not code or code in skip:
            continue
        yield (
            code,
            str(row.get(param_key.format(i=i), "") or "").strip(),
            str(row.get(min_key.format(i=i), "") or "").strip(),
            str(row.get(max_key.format(i=i), "") or "").strip(),
        )
