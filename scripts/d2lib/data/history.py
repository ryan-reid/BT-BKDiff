"""Backend TSV loader, historical snapshot repository, and string resolver for History.

Strict Backend boundary: reads ``data/item-history.json``, decodes historical git TSV
blobs, and provides ``HistoricalRepository`` + fallback table loading without domain diff
logic or HTML/UI rendering.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
import io
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from d2lib.data.strings import resolve_string_keys, safe_excel_table
from d2lib.repository import D2Repository, D2RepositoryProtocol

HISTORY_TABLES: Tuple[str, ...] = (
    "uniqueitems",
    "setitems",
    "runes",
    "weapons",
    "armor",
    "misc",
    "itemtypes",
    "properties",
    "propertygroups",
    "itemstatcost",
    "sets",
    "gems",
    "skills",
    "automagic",
    "qualityitems",
)

PRESENTATION_TABLES = frozenset(HISTORY_TABLES) | frozenset({
    "skilldesc",
    "charstats",
    "monstats",
    "montype",
})

PRESENTATION_FALLBACK_TABLES: Tuple[str, ...] = (
    "charstats",
    "monstats",
    "montype",
    "skills",
    "skilldesc",
)


@dataclass(frozen=True)
class HistoryConfigRecord:
    """Immutable snapshot of ``data/item-history.json`` configuration."""

    aliases: Tuple[Tuple[str, str], ...] = ()
    raw: Tuple[Tuple[str, Any], ...] = ()

    def as_dict(self) -> Dict[str, Any]:
        return dict(self.raw)


class HistoricalRepository:
    """Read-only repository backed by reconstructed git-blob Excel tables and strings."""

    def __init__(
        self,
        tables: Mapping[str, List[Dict[str, str]]],
        strings: Mapping[str, str],
        locale: str = "enUS",
        canonical_strings: Optional[Mapping[str, str]] = None,
    ) -> None:
        self.tables = dict(tables or {})
        self.strings = dict(strings or {})
        self.locale = str(locale or "enUS").strip() or "enUS"
        self.canonical_strings = dict(canonical_strings) if canonical_strings is not None else {}

    def get_excel_table(self, name: str) -> List[Dict[str, str]]:
        return self.tables.get(name, [])

    # Current localization is presentation only; never read current gameplay data.
    get_string = D2Repository.get_string
    get_canonical_string = D2Repository.get_canonical_string


def load_history_config(config_path: Path | str) -> Dict[str, Any]:
    """Load and parse the item history configuration JSON file."""
    path = Path(config_path)
    if not path.is_file():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    return dict(raw) if isinstance(raw, Mapping) else {}


def load_history_config_record(config_path: Path | str) -> HistoryConfigRecord:
    """Load ``item-history.json`` into an immutable ``HistoryConfigRecord``."""
    raw = load_history_config(config_path)
    aliases_map = raw.get("aliases") if isinstance(raw.get("aliases"), Mapping) else {}
    aliases = tuple((str(k), str(v)) for k, v in sorted(aliases_map.items()))
    return HistoryConfigRecord(
        aliases=aliases,
        raw=tuple(raw.items()),
    )


def load_presentation_fallback_tables(
    repo: Optional[D2RepositoryProtocol],
) -> Dict[str, List[Dict[str, str]]]:
    """Load non-versioned presentation support tables safely from the active repo."""
    if repo is None:
        return {}
    fallback_tables: Dict[str, List[Dict[str, str]]] = {}
    for name in PRESENTATION_FALLBACK_TABLES:
        rows = safe_excel_table(repo, name)
        if rows:
            fallback_tables[name] = rows
    return fallback_tables


def parse_history_table(data: bytes) -> List[Dict[str, str]]:
    """Decode and validate one historical TSV blob from git history."""
    text = data.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text), delimiter="\t", quoting=csv.QUOTE_NONE)
    if not reader.fieldnames or len(reader.fieldnames) < 2:
        raise ValueError("Unsupported table header")
    rows: List[Dict[str, str]] = []
    for row in reader:
        overflow = row.pop(None, [])
        if any(cell.strip() for cell in overflow):
            raise ValueError("Row has more nonempty cells than its header")
        rows.append({key.strip(): (value or "").strip() for key, value in row.items()})
    return rows


def load_history_name_keys(
    repos: Sequence[Optional[D2RepositoryProtocol]],
) -> Tuple[Dict[str, str], Dict[str, str]]:
    """Return ``(base_code -> name_key, set_id -> name_key)`` from the given repositories."""
    base_name_keys: Dict[str, str] = {}
    set_name_keys: Dict[str, str] = {}
    for repo in repos:
        if repo is None:
            continue
        for table in ("weapons", "armor", "misc"):
            for row in safe_excel_table(repo, table):
                code = str(row.get("code") or "").strip()
                if not code or code in base_name_keys:
                    continue
                namestr = str(row.get("namestr") or "").strip()
                raw_name = str(row.get("name") or "").strip()
                key = namestr or raw_name
                if key:
                    base_name_keys[code] = key
        for row in safe_excel_table(repo, "sets"):
            name_key = str(row.get("name") or "").strip()
            index_key = str(row.get("index") or "").strip()
            target_key = name_key or index_key
            if not target_key:
                continue
            if index_key and index_key not in set_name_keys:
                set_name_keys[index_key] = target_key
            if name_key and name_key not in set_name_keys:
                set_name_keys[name_key] = target_key
    return base_name_keys, set_name_keys


def resolve_history_strings(
    repo: Optional[D2RepositoryProtocol],
    string_keys: Iterable[str],
    *,
    fallbacks: Optional[Mapping[str, str]] = None,
    fallback_repos: Sequence[D2RepositoryProtocol] = (),
) -> Dict[str, str]:
    """Resolve localized string keys used in history views via Backend lookup."""
    return resolve_string_keys(
        repo,
        string_keys,
        fallbacks=fallbacks,
        fallback_repos=fallback_repos,
    )
