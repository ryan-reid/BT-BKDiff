"""Locale game-string catalog, loaded independently of table snapshots.

Encapsulates the Mod > Retail string-JSON precedence, exact-key and canonical
(enUS) tracking, and the fallback-to-enUS key set that
:class:`~d2lib.repository.D2Repository` previously loaded inline.  Keeping this
separate from the table snapshots means a string-catalog load never triggers
table parsing (and vice versa).
"""

from __future__ import annotations

import json
import os
import sys
from typing import Dict, List, Tuple

from d2lib.utils import strip_d2_formatting, strip_json_comments


class GameStringCatalog:
    def __init__(self, mpq_path: str, supplemental_path: str, locale: str) -> None:
        self.mpq_path = os.path.abspath(mpq_path)
        self.supplemental_path = (
            os.path.abspath(supplemental_path) if supplemental_path else ""
        )
        self.locale = str(locale or "enUS").strip() or "enUS"
        self.strings: Dict[str, str] = {}
        self.exact_strings: Dict[str, str] = {}
        self.canonical_strings: Dict[str, str] = {}
        self.exact_canonical_strings: Dict[str, str] = {}
        self.fallback_to_en_keys: set[str] = set()
        self.load()

    def _candidate_string_dirs(self) -> List[str]:
        return [
            os.path.join(self.mpq_path, "data", "local", "lng", "strings"),
            os.path.join(self.mpq_path, "local", "lng", "strings"),
            os.path.join(self.mpq_path, "strings"),
        ]

    @staticmethod
    def _is_short_ascii_shorthand(text: str) -> bool:
        cleaned = strip_d2_formatting(str(text or "")).strip()
        return bool(cleaned) and cleaned.isascii() and len(cleaned) <= 2

    def load(self) -> None:
        """Load string JSON files with Mod > Retail precedence and exact-case tracking."""
        ordered_dirs: List[str] = []
        for mod_string_dir in self._candidate_string_dirs():
            if os.path.exists(mod_string_dir):
                ordered_dirs.append(mod_string_dir)
        if self.supplemental_path:
            for retail_string_dir in (
                os.path.join(self.supplemental_path, "local", "lng", "strings"),
                os.path.join(self.supplemental_path, "strings"),
            ):
                if os.path.exists(retail_string_dir):
                    ordered_dirs.append(retail_string_dir)

        committed_lower_from_prev_dirs: set[str] = set()
        committed_exact_from_prev_dirs: set[str] = set()

        for string_dir in ordered_dirs:
            dir_seen_lower: set[str] = set()
            dir_seen_exact: set[str] = set()
            filenames = sorted(
                os.listdir(string_dir),
                key=lambda fn: (0 if fn == "item-names.json" else 1, fn),
            )
            for filename in filenames:
                if not filename.endswith(".json"):
                    continue
                if "overlay" in filename.lower():
                    continue
                filepath = os.path.join(string_dir, filename)
                try:
                    with open(filepath, "r", encoding="utf-8-sig") as handle:
                        content = handle.read()
                        clean_content = strip_json_comments(content)
                        data = json.loads(clean_content)
                        file_canonical_exact: Dict[str, str] = {}
                        file_canonical_lower: Dict[str, str] = {}
                        file_strings_exact: Dict[str, Tuple[str, bool]] = {}
                        file_strings_lower: Dict[str, Tuple[str, bool]] = {}
                        for entry in data:
                            if not isinstance(entry, dict) or "Key" not in entry:
                                continue
                            raw_key = str(entry["Key"])
                            key_lower = raw_key.lower()
                            locale_val = entry.get(self.locale)
                            en_val = entry.get("enUS")
                            if isinstance(en_val, str) and en_val.strip():
                                file_canonical_exact[raw_key] = en_val
                                file_canonical_lower[key_lower] = en_val
                            if isinstance(locale_val, str) and locale_val.strip():
                                file_strings_exact[raw_key] = (locale_val, False)
                                file_strings_lower[key_lower] = (locale_val, False)
                            elif isinstance(en_val, str):
                                is_en_fallback = self.locale != "enUS"
                                file_strings_exact[raw_key] = (en_val, is_en_fallback)
                                file_strings_lower[key_lower] = (en_val, is_en_fallback)

                        for raw_key, en_val in file_canonical_exact.items():
                            if raw_key in committed_exact_from_prev_dirs:
                                continue
                            existing = self.exact_canonical_strings.get(raw_key, "")
                            if (
                                raw_key not in self.exact_canonical_strings
                                or (self._is_short_ascii_shorthand(existing) and not self._is_short_ascii_shorthand(en_val))
                            ):
                                self.exact_canonical_strings[raw_key] = en_val

                        for key_lower, en_val in file_canonical_lower.items():
                            if key_lower in committed_lower_from_prev_dirs:
                                continue
                            existing = self.canonical_strings.get(key_lower, "")
                            if (
                                key_lower not in self.canonical_strings
                                or (self._is_short_ascii_shorthand(existing) and not self._is_short_ascii_shorthand(en_val))
                            ):
                                self.canonical_strings[key_lower] = en_val

                        for raw_key, (val, _) in file_strings_exact.items():
                            if raw_key in committed_exact_from_prev_dirs:
                                continue
                            can_replace_shorthand = (
                                raw_key in dir_seen_exact
                                and self._is_short_ascii_shorthand(self.exact_strings.get(raw_key, ""))
                                and not self._is_short_ascii_shorthand(val)
                            )
                            if raw_key not in self.exact_strings or can_replace_shorthand:
                                self.exact_strings[raw_key] = val
                                dir_seen_exact.add(raw_key)

                        for key_lower, (val, is_en_fallback) in file_strings_lower.items():
                            if key_lower in committed_lower_from_prev_dirs:
                                continue
                            can_replace_shorthand = (
                                key_lower in dir_seen_lower
                                and self._is_short_ascii_shorthand(self.strings.get(key_lower, ""))
                                and not self._is_short_ascii_shorthand(val)
                            )
                            if key_lower not in self.strings or can_replace_shorthand:
                                self.strings[key_lower] = val
                                dir_seen_lower.add(key_lower)
                                if is_en_fallback:
                                    self.fallback_to_en_keys.add(key_lower)
                                else:
                                    self.fallback_to_en_keys.discard(key_lower)
                except Exception as exc:
                    print(f"Error loading strings from {filename}: {exc}", file=sys.stderr)

            committed_lower_from_prev_dirs.update(self.strings.keys())
            committed_exact_from_prev_dirs.update(self.exact_strings.keys())

    def get(self, key: str) -> str:
        if not key:
            return ""
        if key in self.exact_strings:
            return strip_d2_formatting(self.exact_strings[key])
        return strip_d2_formatting(self.strings.get(key.lower(), key))

    def get_canonical(self, key: str) -> str:
        if not key:
            return ""
        if key in self.exact_canonical_strings:
            return strip_d2_formatting(self.exact_canonical_strings[key])
        raw = self.canonical_strings.get(key.lower(), "")
        return strip_d2_formatting(raw) if raw else ""
