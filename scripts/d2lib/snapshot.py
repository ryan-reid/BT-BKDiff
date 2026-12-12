"""Locale-neutral D2 Excel table snapshots and typed row adapters.

This module owns table *ingestion*: discovering and parsing each Diablo II
source table exactly once per source snapshot, and attaching provenance
(source path), a content fingerprint, and a schema version to the parsed
rows.  String localization lives in :mod:`d2lib.repository`; nothing in this
module reads translation resources, so parse inputs and their identity can be
reproduced independently of any locale.

A build constructs one :class:`SourceSnapshot` per source root (game data
directory) via :func:`get_source_snapshot`.  Every locale-specific
``D2Repository`` pointing at the same root shares that snapshot, so each
requested table is read and parsed once per process regardless of the locale
list.  (Spawned worker processes each parse their own copy; cross-process
sharing is the concern of later wiki-pipeline phases.)
"""

from __future__ import annotations

import csv
import hashlib
import os
import sys
import threading
from dataclasses import dataclass
from typing import Any, Dict, Iterator, List, Optional, Tuple

# Increase CSV field size limit for large D2 fields (mirrors repository.py).
try:
    csv.field_size_limit(1000000)
except (OverflowError, ValueError):
    pass

#: Bump when the on-disk parse contract changes (row shape, provenance, or
#: the semantics recorded in :meth:`TableSnapshot.identity`).
SCHEMA_VERSION = 1

#: Pilot tables and their primary identity column, matching the casing the
#: services already use when indexing these tables.
PILOT_KEY_COLUMNS: Dict[str, str] = {
    "armor": "code",
    "weapons": "code",
    "misc": "code",
    "itemtypes": "Code",
    "uniqueitems": "index",
    "setitems": "index",
    "sets": "name",
    "runes": "Name",
    "properties": "code",
    "itemstatcost": "Stat",
}


class TableRow(dict):
    """A raw D2 table row: a read-only ``dict`` with blank/zero-aware accessors.

    Rows are shared across every locale/repository in the process, so they are
    immutable.  Existing callers keep using them as plain ``dict`` values for
    reading (``row["code"]``, ``row.get(...)``, iteration, ``dict(row)``,
    ``json.dumps(row)``); the mutating methods raise to protect the shared
    cache.  ``dict(row)`` or ``row.copy()`` produce a plain mutable dict when a
    caller needs to modify a copy.
    """

    def _immutable(self, *args: Any, **kwargs: Any) -> Any:
        raise TypeError(f"{type(self).__name__} is read-only")

    __setitem__ = _immutable
    __delitem__ = _immutable
    clear = _immutable
    pop = _immutable
    popitem = _immutable
    setdefault = _immutable
    update = _immutable
    __ior__ = _immutable

    def copy(self) -> Dict[str, str]:
        """Return a plain, mutable ``dict`` copy."""
        return dict(self)

    def __reduce__(self) -> Tuple[Any, Tuple[Dict[str, str]]]:
        # Reconstruct via dict.__init__ (which bypasses __setitem__), keeping
        # pickling and copy.deepcopy working for a read-only dict subclass.
        return (self.__class__, (dict(self),))

    def is_blank(self, key: str) -> bool:
        """True when the cell is absent or an empty/whitespace string.

        ``"0"`` is *not* blank: it is an explicit zero.
        """
        return str(self.get(key, "")).strip() == ""

    def has_value(self, key: str) -> bool:
        """True when the cell is present and has non-whitespace content."""
        return key in self and str(self[key]).strip() != ""

    def int_value(self, key: str, default: Optional[int] = None) -> Optional[int]:
        """The cell parsed as an int, or ``default`` when blank/unparseable."""
        raw = str(self.get(key, "")).strip()
        if not raw:
            return default
        try:
            return int(raw)
        except ValueError:
            return default

    def float_value(self, key: str, default: Optional[float] = None) -> Optional[float]:
        """The cell parsed as a float, or ``default`` when blank/unparseable."""
        raw = str(self.get(key, "")).strip()
        if not raw:
            return default
        try:
            return float(raw)
        except ValueError:
            return default


@dataclass(frozen=True)
class TableSnapshot:
    """One parsed table: an immutable container for headers, rows, provenance."""

    name: str
    source_path: str            # "" when the table was not found
    fingerprint: str            # sha256 of the raw bytes; "" when not found
    headers: Tuple[str, ...]
    rows: Tuple[TableRow, ...]
    found: bool
    source_kind: str            # "mod" | "supplemental"
    malformed_count: int = 0    # rows whose cell count exceeded the header
    schema_version: int = SCHEMA_VERSION

    @property
    def primary_key(self) -> Optional[str]:
        """The primary identity column for pilot tables, else ``None``."""
        return PILOT_KEY_COLUMNS.get(self.name)

    def column(self, key: str) -> List[str]:
        """Ordered cell values for ``key`` across all rows (blank → "")."""
        return [str(row.get(key, "")).strip() for row in self.rows]

    def __iter__(self) -> Iterator[TableRow]:
        return iter(self.rows)

    def __len__(self) -> int:
        return len(self.rows)

    def __getitem__(self, index: int) -> TableRow:
        return self.rows[index]

    def as_dicts(self) -> List[TableRow]:
        """The rows as dicts (adapter for legacy ``List[Dict[str, str]]`` APIs)."""
        return list(self.rows)

    def identity(self) -> Dict[str, Any]:
        """Parse identity independent of translation resources."""
        return {
            "schema_version": self.schema_version,
            "table": self.name,
            "source_path": self.source_path,
            "source_kind": self.source_kind,
            "fingerprint": self.fingerprint,
            "row_count": len(self.rows),
            "header": list(self.headers),
        }


def parse_tsv_text(text: str) -> Tuple[Tuple[str, ...], List[TableRow], int]:
    """Parse D2 TSV text into ``(headers, rows, malformed_count)``.

    Mirrors the historical ``D2Repository.load_tsv`` behavior: blank lines are
    skipped, a leading BOM is stripped, keys and values are whitespace-trimmed,
    empty cells become ``""`` (so ``"0"`` stays an explicit zero), and duplicate
    rows are preserved in source order.  Unlike the legacy parser, cells beyond
    a row's header are dropped (and counted as malformed) rather than kept
    under a synthetic ``"None"`` key.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line for line in text.split("\n") if line]
    if not lines:
        return (), [], 0
    if lines[0].startswith("\ufeff"):
        lines[0] = lines[0][1:]

    reader = csv.DictReader(lines, delimiter="\t", quoting=csv.QUOTE_NONE)
    headers = tuple(
        (str(h).strip() if h else str(h)) for h in (reader.fieldnames or [])
    )
    rows: List[TableRow] = []
    malformed = 0
    for row in reader:
        overflow = row.pop(None, [])
        if any(str(cell).strip() for cell in overflow):
            malformed += 1
        clean = {
            (str(k).strip() if k else str(k)): (str(v).strip() if v else "")
            for k, v in row.items()
        }
        rows.append(TableRow(clean))
    return headers, rows, malformed


def parse_tsv_bytes(content: bytes) -> Tuple[Tuple[str, ...], List[TableRow], int]:
    """Decode and parse raw table bytes (see :func:`parse_tsv_text`)."""
    return parse_tsv_text(content.decode("utf-8", errors="ignore"))


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class SourceSnapshot:
    """Parses D2 Excel tables once per source directory.

    Tables are discovered with the same file-level precedence as
    ``D2Repository`` (mod ``data/global/excel`` → ``global/excel`` → ``excel``,
    then the supplemental fallback), and a candidate file only "wins" when it
    parses to non-empty rows — mirroring the legacy ``get_excel_table``
    fall-through so an empty mod file still falls back to the supplemental
    root.  A parsed table is cached and only re-read/re-parsed when the stat
    signature of any candidate changes, so a table is parsed once per distinct
    content state within a process.
    """

    def __init__(self, source_root: str, supplemental_root: str = "") -> None:
        self.source_root = os.path.abspath(source_root)
        self.supplemental_root = (
            os.path.abspath(supplemental_root) if supplemental_root else ""
        )
        self.schema_version = SCHEMA_VERSION
        self._tables: Dict[str, TableSnapshot] = {}
        self._signatures: Dict[str, Tuple[Tuple[str, Optional[Tuple[int, int]]], ...]] = {}
        self.read_counts: Dict[str, int] = {}
        self.parse_counts: Dict[str, int] = {}
        self._lock = threading.Lock()

    # -- discovery -------------------------------------------------------

    def _candidate_paths(self, table_name: str) -> List[Tuple[str, str]]:
        filename = f"{table_name}.txt"
        paths: List[Tuple[str, str]] = [
            ("mod", os.path.join(self.source_root, "data", "global", "excel", filename)),
            ("mod", os.path.join(self.source_root, "global", "excel", filename)),
            ("mod", os.path.join(self.source_root, "excel", filename)),
        ]
        if self.supplemental_root:
            paths.append(
                ("supplemental", os.path.join(self.supplemental_root, "global", "excel", filename))
            )
        return paths

    @staticmethod
    def _stat_signature(path: str) -> Optional[Tuple[int, int]]:
        try:
            stat = os.stat(path)
        except OSError:
            return None
        return (stat.st_mtime_ns, stat.st_size)

    def _candidate_signature(
        self, table_name: str
    ) -> Tuple[Tuple[str, Optional[Tuple[int, int]]], ...]:
        return tuple(
            (path, self._stat_signature(path)) for _, path in self._candidate_paths(table_name)
        )

    # -- parsing ---------------------------------------------------------

    def table(self, table_name: str) -> TableSnapshot:
        """Return the parsed table, reusing the cache when candidates are unchanged."""
        with self._lock:
            signature = self._candidate_signature(table_name)
            cached = self._tables.get(table_name)
            if cached is not None and self._signatures.get(table_name) == signature:
                return cached
            snapshot = self._load(table_name)
            self._signatures[table_name] = signature
            return snapshot

    def _read(self, path: str) -> Optional[bytes]:
        try:
            with open(path, "rb") as handle:
                return handle.read()
        except OSError as exc:
            print(f"Error reading {path}: {exc}", file=sys.stderr)
            return None

    def _load(self, table_name: str) -> TableSnapshot:
        """Parse using the legacy fall-through precedence, recording provenance."""
        for kind, path in self._candidate_paths(table_name):
            if not os.path.isfile(path):
                continue
            content = self._read(path)
            if content is None:
                # Transient read error: do not count as a read/parse and do not
                # fall through silently — try the next candidate.
                continue
            self.read_counts[table_name] = self.read_counts.get(table_name, 0) + 1
            headers, rows, malformed = parse_tsv_bytes(content)
            self.parse_counts[table_name] = self.parse_counts.get(table_name, 0) + 1
            if rows:
                return self._make(
                    table_name, path, kind, content, headers, rows, malformed, True
                )
        return self._make(table_name, "", "", b"", (), [], 0, False)

    def _make(
        self,
        name: str,
        path: str,
        kind: str,
        content: bytes,
        headers: Tuple[str, ...],
        rows: List[TableRow],
        malformed: int,
        found: bool,
    ) -> TableSnapshot:
        fingerprint = _sha256(content) if content else ""
        snapshot = TableSnapshot(
            name=name,
            source_path=path,
            fingerprint=fingerprint,
            headers=headers,
            rows=tuple(rows),
            found=found,
            source_kind=kind,
            malformed_count=malformed,
        )
        self._tables[name] = snapshot
        return snapshot

    def fingerprint(self, table_name: str) -> str:
        """Content fingerprint for a table (empty when not yet parsed/missing)."""
        return self.table(table_name).fingerprint

    def invalidate(self, table_name: Optional[str] = None) -> None:
        """Drop cached parse(s) so the next request re-reads from disk."""
        with self._lock:
            if table_name is None:
                self._tables.clear()
                self._signatures.clear()
            else:
                self._tables.pop(table_name, None)
                self._signatures.pop(table_name, None)


class _SourceSnapshotRegistry:
    """Per-process registry keyed by ``(source_root, supplemental_root)``."""

    def __init__(self) -> None:
        self._snapshots: Dict[Tuple[str, str], SourceSnapshot] = {}
        self._lock = threading.Lock()

    def get(self, source_root: str, supplemental_root: str = "") -> SourceSnapshot:
        key = (
            os.path.abspath(source_root),
            os.path.abspath(supplemental_root) if supplemental_root else "",
        )
        with self._lock:
            snapshot = self._snapshots.get(key)
            if snapshot is None:
                snapshot = SourceSnapshot(source_root, supplemental_root)
                self._snapshots[key] = snapshot
            return snapshot

    def clear(self) -> None:
        with self._lock:
            self._snapshots.clear()


_source_snapshots = _SourceSnapshotRegistry()


def get_source_snapshot(source_root: str, supplemental_root: str = "") -> SourceSnapshot:
    """Return the shared :class:`SourceSnapshot` for a source root."""
    return _source_snapshots.get(source_root, supplemental_root)


def reset_source_snapshots() -> None:
    """Drop every cached snapshot (used by tests to isolate parse counters)."""
    _source_snapshots.clear()
