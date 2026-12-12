"""Locale translation catalog (wiki pipeline 3/6).

Loads wiki UI messages (``data/wiki_locales/<locale>.json``) and game-string
references into a single catalog with per-entry provenance, and resolves them
with safe interpolation while recording fallback and missing-key counts.

This is independent of gameplay analysis: a build can load and validate a
catalog without touching any Excel table.
"""

from __future__ import annotations

import json
import os
import string
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

_FORMATTER = string.Formatter()


class _SafeFormatDict(dict):
    def __missing__(self, key: str) -> str:
        return "{" + str(key) + "}"


@dataclass(frozen=True)
class CatalogMessage:
    """One catalog entry: a text or formatted message with provenance."""

    key: str
    value: str
    source: str

    @property
    def is_formatted(self) -> bool:
        """True when the value contains a real named placeholder (not escaped braces)."""
        return bool(self.placeholders())

    def placeholders(self) -> Tuple[str, ...]:
        """Named placeholders in the message, in first-occurrence order.

        Positional placeholders (``{}`` / ``{0}``) are excluded — they are not
        valid named bindings for ``format_map``.
        """
        try:
            fields = [
                field
                for _, field, _, _ in _FORMATTER.parse(self.value)
                if field and not field.isdigit()
            ]
        except ValueError:
            return ()
        seen: List[str] = []
        for name in fields:
            if name not in seen:
                seen.append(name)
        return tuple(seen)

    def format(self, **kwargs: Any) -> str:
        """Resolve the message with safe interpolation.

        Unknown placeholders are left verbatim (``{name}``) rather than raising,
        and positional-only or malformed templates raise ``ValueError``.
        """
        if not kwargs:
            return self.value
        return self.value.format_map(_SafeFormatDict(kwargs))


class TranslationCatalog:
    """Resolves locale messages with enUS fallback, provenance, and diagnostics."""

    def __init__(
        self,
        locale: str,
        locales_dir: str,
        game_strings: Optional[Dict[str, Tuple[str, str]]] = None,
        *,
        load_locale: bool = True,
    ) -> None:
        self.locale = str(locale or "enUS").strip() or "enUS"
        self.locales_dir = locales_dir
        self.entries: Dict[str, CatalogMessage] = {}
        self.missing_keys: set[str] = set()
        self.fallback_keys: set[str] = set()
        self._load_locale("enUS")
        self._enus_keys: set[str] = set(self.entries)
        # Game-string references override enUS but are overridden by the locale file.
        if game_strings:
            for key, (value, d2_key) in game_strings.items():
                self.add_game_string(key, value, d2_key)
        if load_locale and self.locale != "enUS":
            self._load_locale(self.locale)

    # -- loading --------------------------------------------------------

    def _load_locale(self, locale: str) -> None:
        path = os.path.join(self.locales_dir, f"{locale}.json")
        if not os.path.isfile(path):
            return
        with open(path, "r", encoding="utf-8-sig") as handle:
            raw = json.load(handle)
        if not isinstance(raw, dict):
            return
        for key, value in raw.items():
            clean_key = str(key)
            self.entries[clean_key] = CatalogMessage(
                clean_key, str(value), f"catalog:{locale}.json"
            )

    def add_game_string(self, key: str, value: str, d2_key: str) -> None:
        """Add a game-string reference, preserving its source identity/key."""
        self.entries[str(key)] = CatalogMessage(str(key), str(value), f"game:{d2_key}")

    def add_resolved(self, key: str, value: str) -> None:
        """Add a pre-resolved UI string (cache path), tagged with ``resolved``."""
        self.entries[str(key)] = CatalogMessage(str(key), str(value), "resolved")

    # -- resolution -----------------------------------------------------

    def resolve(self, key: str, **kwargs: Any) -> str:
        """Return the localized message, tracking missing keys and enUS fallback."""
        entry = self.entries.get(key)
        if entry is None:
            self.missing_keys.add(key)
            return str(key)
        if self.locale != "enUS" and entry.source == "catalog:enUS.json":
            self.fallback_keys.add(key)
        return entry.format(**kwargs)

    def resolve_or(self, key: str, fallback: str, **kwargs: Any) -> str:
        entry = self.entries.get(key)
        if entry is None:
            self.missing_keys.add(key)
            return fallback.format_map(_SafeFormatDict(kwargs)) if kwargs else fallback
        if self.locale != "enUS" and entry.source == "catalog:enUS.json":
            self.fallback_keys.add(key)
        return entry.format(**kwargs)

    def resolve_plural(self, key: str, count: int, **kwargs: Any) -> str:
        """Resolve a plural message, selecting ``<key>.one`` or ``<key>.other``.

        Falls back to the base ``key`` when no plural variants exist, and always
        exposes ``count`` to the template.
        """
        variant = f"{key}.one" if int(count) == 1 else f"{key}.other"
        entry = self.entries.get(variant) or self.entries.get(key)
        if entry is None:
            self.missing_keys.add(key)
            return str(key)
        if self.locale != "enUS" and entry.source == "catalog:enUS.json":
            self.fallback_keys.add(key)
        return entry.format(count=count, **kwargs)

    def validate_required(self, required_keys: Any) -> Dict[str, str]:
        """Return required keys missing from the catalog (actionable diagnostics)."""
        missing: Dict[str, str] = {}
        for key in required_keys:
            clean = str(key)
            if clean not in self.entries:
                missing[clean] = "missing"
        return missing

    def message(self, key: str) -> Optional[CatalogMessage]:
        return self.entries.get(key)

    # -- diagnostics ----------------------------------------------------

    def missing_count(self) -> int:
        return len(self.missing_keys)

    def fallback_count(self) -> int:
        return len(self.fallback_keys)

    def malformed_placeholders(self) -> Dict[str, str]:
        """Entries with unbalanced braces or positional placeholders.

        Positional placeholders (``{}`` / ``{0}``) are unsupported by
        ``str.format_map`` and are reported so they can be fixed to named
        bindings.
        """
        malformed: Dict[str, str] = {}
        for key, entry in sorted(self.entries.items()):
            try:
                parts = list(_FORMATTER.parse(entry.value))
            except ValueError as exc:
                malformed[key] = str(exc)
                continue
            if any(field is not None and (field == "" or field.isdigit()) for _, field, _, _ in parts):
                malformed[key] = "positional placeholder (unsupported by format_map)"
        return malformed

    def diagnostics(self) -> Dict[str, Any]:
        """A locale-neutral summary of catalog health for logging/CI."""
        return {
            "locale": self.locale,
            "entry_count": len(self.entries),
            "missing_count": self.missing_count(),
            "missing_keys": sorted(self.missing_keys),
            "fallback_count": self.fallback_count(),
            "fallback_keys": sorted(self.fallback_keys),
            "malformed_placeholders": self.malformed_placeholders(),
        }
