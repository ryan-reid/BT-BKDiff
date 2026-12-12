import csv
import os
import json
import sys
import re
from typing import List, Dict, Tuple, Optional, Any
from typing import Protocol, runtime_checkable
from d2lib.snapshot import TableSnapshot, get_source_snapshot, parse_tsv_bytes
from d2lib.strings import GameStringCatalog
from d2lib.utils import slugify, strip_d2_formatting, strip_json_comments

# Increase CSV field size limit for large D2 fields
csv.field_size_limit(1000000)

LOCALE_TO_BCP47: Dict[str, str] = {
    "enUS": "en",
    "deDE": "de",
    "esES": "es",
    "esMX": "es-MX",
    "frFR": "fr",
    "itIT": "it",
    "jaJP": "ja",
    "koKR": "ko",
    "plPL": "pl",
    "ptBR": "pt-BR",
    "ruRU": "ru",
    "zhCN": "zh-Hans",
    "zhTW": "zh-Hant",
}

_DIFFICULTY_STRING_KEYS: Dict[str, Tuple[str, str]] = {
    "1": ("strCreateGameNormalText", "Normal"),
    "normal": ("strCreateGameNormalText", "Normal"),
    "2": ("strCreateGameNightmareText", "Nightmare"),
    "nightmare": ("strCreateGameNightmareText", "Nightmare"),
    "3": ("strCreateGameHellText", "Hell"),
    "hell": ("strCreateGameHellText", "Hell"),
}

_ELEMENT_STRING_KEYS: Dict[str, Tuple[Tuple[str, ...], str]] = {
    "fire": (("strhirespecial7", "strskltree25", "ecfra"), "Fire"),
    "cold": (("strskltree23", "strhirespecial6"), "Cold"),
    "ltng": (("strskltree24", "strhirespecial5", "skillname49"), "Lightning"),
    "lightning": (("strskltree24", "strhirespecial5", "skillname49"), "Lightning"),
    "pois": (("strskltree17", "poison"), "Poison"),
    "poison": (("strskltree17", "poison"), "Poison"),
    "mag": (("strbsmagic",), "Magic"),
    "magic": (("strbsmagic",), "Magic"),
    "burn": (("burn",), "Burn"),
    "stun": (("skillname139",), "Stun"),
    "phys": (("physical",), "Physical"),
    "physical": (("physical",), "Physical"),
}

DAMAGE_TYPES: Tuple[Tuple[str, str], ...] = (
    ("physical", "ResDm(H)"),
    ("magic", "ResMa(H)"),
    ("fire", "ResFi(H)"),
    ("lightning", "ResLi(H)"),
    ("cold", "ResCo(H)"),
    ("poison", "ResPo(H)"),
)

_IMMUNITY_SPECS: Tuple[Dict[str, str], ...] = (
    {
        "code": "fire",
        "element_code": "fire",
        "scary_key": "strScaryMonDesc1",
        "fallback_element": "Fire",
        "fallback_immunity": "Immune to Fire",
        "toggle_class": "t-fire",
        "chip_class": "im-fire",
    },
    {
        "code": "cold",
        "element_code": "cold",
        "scary_key": "strScaryMonDesc2",
        "fallback_element": "Cold",
        "fallback_immunity": "Immune to Cold",
        "toggle_class": "t-cold",
        "chip_class": "im-cold",
    },
    {
        "code": "lightning",
        "element_code": "ltng",
        "scary_key": "strScaryMonDesc3",
        "fallback_element": "Lightning",
        "fallback_immunity": "Immune to Lightning",
        "toggle_class": "t-ltng",
        "chip_class": "im-lightning",
    },
    {
        "code": "poison",
        "element_code": "pois",
        "scary_key": "strScaryMonDesc4",
        "fallback_element": "Poison",
        "fallback_immunity": "Immune to Poison",
        "toggle_class": "t-pois",
        "chip_class": "im-poison",
    },
    {
        "code": "physical",
        "element_code": "phys",
        "scary_key": "strScaryMonDesc5",
        "fallback_element": "Physical",
        "fallback_immunity": "Immune to Physical",
        "toggle_class": "t-phys",
        "chip_class": "im-physical",
    },
    {
        "code": "magic",
        "element_code": "mag",
        "scary_key": "strScaryMonDesc6",
        "fallback_element": "Magic",
        "fallback_immunity": "Immune to Magic",
        "toggle_class": "t-magic",
        "chip_class": "im-magic",
    },
)

_IMMUNITY_SPEC_BY_KEY: Dict[str, Dict[str, str]] = {}
for _spec in _IMMUNITY_SPECS:
    _IMMUNITY_SPEC_BY_KEY[_spec["code"]] = _spec
    _IMMUNITY_SPEC_BY_KEY[_spec["element_code"]] = _spec


def locale_to_html_lang(locale: str) -> str:
    """Converts a D2R locale code (e.g. koKR, deDE) into a BCP-47 HTML lang attribute."""
    clean = str(locale or "").strip()
    if clean in LOCALE_TO_BCP47:
        return LOCALE_TO_BCP47[clean]
    if len(clean) >= 2 and clean[:2].isalpha():
        return clean[:2].lower()
    return "en"


@runtime_checkable
class D2RepositoryProtocol(Protocol):
    """Structural interface for D2 data access.

    Services and builders should type-hint against this Protocol rather than
    the concrete D2Repository class, keeping them decoupled from file I/O
    details and making unit-testing with lightweight fakes straightforward.
    """
    def get_excel_table(self, table_name: str) -> List[Dict[str, str]]: ...
    def get_string(self, key: str) -> str: ...
    def load_tsv(self, file_path: str) -> List[Dict[str, str]]: ...

def normalize_d2_value(val: Any) -> str:
    """Normalizes D2 data values for consistent comparison."""
    if val is None:
        return ""
    v = str(val).strip()
    if v.startswith('"') and v.endswith('"'):
        v = v[1:-1]
    return v.strip()

class D2Repository:
    def __init__(self, mpq_path: str, locale: str = "enUS"):
        self.mpq_path: str = os.path.abspath(mpq_path)
        self.locale: str = str(locale or "enUS").strip() or "enUS"
        self.repo_root: str = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
        # Supplemental files should be placed in data/retail/ within the repo
        self.supplemental_path: str = os.path.join(self.repo_root, "data", "retail")
        # String catalog is loaded independently of the (locale-neutral) table snapshots.
        self.string_catalog = GameStringCatalog(self.mpq_path, self.supplemental_path, self.locale)
        self.strings: Dict[str, str] = self.string_catalog.strings
        self.exact_strings: Dict[str, str] = self.string_catalog.exact_strings
        self.canonical_strings: Dict[str, str] = self.string_catalog.canonical_strings
        self.exact_canonical_strings: Dict[str, str] = self.string_catalog.exact_canonical_strings
        self.fallback_to_en_keys: set[str] = self.string_catalog.fallback_to_en_keys
        self.excel_sources: Dict[str, str] = {}
        self._snapshot_cache = None

    def with_locale(self, locale: str) -> "D2Repository":
        """Return a lightweight locale view sharing this repo's TSV snapshot cache."""
        clean_locale = str(locale or "enUS").strip() or "enUS"
        if clean_locale == self.locale:
            return self
        views = getattr(self, "_locale_views", None)
        if views is None:
            views = {self.locale: self}
            self._locale_views = views
        cached = views.get(clean_locale)
        if cached is not None:
            return cached
        view = D2Repository.__new__(D2Repository)
        view.mpq_path = self.mpq_path
        view.locale = clean_locale
        view.repo_root = self.repo_root
        view.supplemental_path = self.supplemental_path
        view.string_catalog = GameStringCatalog(self.mpq_path, self.supplemental_path, clean_locale)
        view.strings = view.string_catalog.strings
        view.exact_strings = view.string_catalog.exact_strings
        view.canonical_strings = view.string_catalog.canonical_strings
        view.exact_canonical_strings = view.string_catalog.exact_canonical_strings
        view.fallback_to_en_keys = view.string_catalog.fallback_to_en_keys
        view.excel_sources = dict(self.excel_sources)
        view._snapshot_cache = self._snapshot()
        view._locale_views = views
        views[clean_locale] = view
        return view

    def _load_strings(self) -> None:
        """(Re)load the game-string catalog and refresh the dict views.

        Retained for the ``D2Repository.__new__`` construction used by tests;
        normal construction loads the catalog in ``__init__``.
        """
        self.string_catalog = GameStringCatalog(self.mpq_path, self.supplemental_path, self.locale)
        self.strings = self.string_catalog.strings
        self.exact_strings = self.string_catalog.exact_strings
        self.canonical_strings = self.string_catalog.canonical_strings
        self.exact_canonical_strings = self.string_catalog.exact_canonical_strings
        self.fallback_to_en_keys = self.string_catalog.fallback_to_en_keys

    def load_tsv(self, file_path: str) -> List[Dict[str, str]]:
        """Loads a D2 TSV file and returns plain (mutable) dict rows."""
        if not os.path.exists(file_path):
            return []
        
        try:
            with open(file_path, 'rb') as f:
                content = f.read()
            _, rows, _ = parse_tsv_bytes(content)
            return [dict(row) for row in rows]
        except Exception as e:
            print(f"Error reading {file_path}: {e}", file=sys.stderr)
            return []

    def _snapshot(self) -> Any:
        """Return the shared, locale-neutral SourceSnapshot for this repo's root."""
        snap = getattr(self, "_snapshot_cache", None)
        if snap is None:
            snap = get_source_snapshot(self.mpq_path, self.supplemental_path)
            self._snapshot_cache = snap
        return snap

    def get_table_snapshot(self, table_name: str) -> TableSnapshot:
        """Return the shared :class:`~d2lib.snapshot.TableSnapshot` for a table.

        This exposes provenance, the content fingerprint, headers, and schema
        version to builders, without going through the legacy row-dict adapter.
        """
        return self._snapshot().table(table_name)

    def get_excel_table(self, table_name: str) -> List[Dict[str, str]]:
        """Retrieves data from a D2 Excel table with strict file-level precedence.

        Delegates to the shared, locale-neutral snapshot (which caches by source
        + content fingerprint), so an ``invalidate()`` or an on-disk change is
        honored on the next call rather than a stale per-repo memo.
        """
        snapshot = self.get_table_snapshot(table_name)
        data: List[Dict[str, str]] = list(snapshot.rows)
        self.excel_sources[table_name] = snapshot.source_path
        return data

    def get_string(self, key: str) -> str:
        """Resolves a D2 string key to its localized value and strips formatting codes."""
        catalog = getattr(self, "string_catalog", None)
        if catalog is not None:
            return catalog.get(key)
        if not key:
            return ""
        exact = getattr(self, "exact_strings", {})
        if key in exact:
            return strip_d2_formatting(exact[key])
        raw = self.strings.get(key.lower(), key)
        return strip_d2_formatting(raw)

    def get_canonical_string(self, key: str) -> str:
        """Resolves a D2 string key to its canonical enUS text with formatting stripped."""
        catalog = getattr(self, "string_catalog", None)
        if catalog is not None:
            return catalog.get_canonical(key)
        if not key:
            return ""
        exact_canon = getattr(self, "exact_canonical_strings", {})
        if key in exact_canon:
            return strip_d2_formatting(exact_canon[key])
        raw = getattr(self, "canonical_strings", {}).get(key.lower(), "")
        return strip_d2_formatting(raw) if raw else ""


def resolve_localized_string(repo: D2RepositoryProtocol, key: str) -> str:
    """Resolves a string key only when a non-empty localization entry exists."""
    clean_key = str(key or "").strip()
    if not clean_key:
        return ""
    localized = str(repo.get_string(clean_key) or "").strip()
    if not localized:
        return ""
    exact_map = getattr(repo, "exact_strings", None)
    if isinstance(exact_map, dict) and clean_key in exact_map:
        return localized
    strings_map = getattr(repo, "strings", None)
    if isinstance(strings_map, dict):
        if clean_key.lower() in strings_map or clean_key in strings_map:
            return localized
        if localized.casefold() != clean_key.casefold():
            return localized
        return ""
    return localized if localized.casefold() != clean_key.casefold() else ""


def resolve_difficulty_name(repo: D2RepositoryProtocol, difficulty: Any) -> str:
    """Resolves a numeric or canonical D2 difficulty key using strCreateGame*Text localization."""
    raw = str(difficulty or "").strip()
    if not raw:
        return ""
    entry = _DIFFICULTY_STRING_KEYS.get(raw.casefold())
    if entry is None:
        return resolve_localized_string(repo, raw) or raw
    string_key, fallback = entry
    return resolve_localized_string(repo, string_key) or fallback


def resolve_canonical_string(repo: D2RepositoryProtocol, key: str) -> str:
    """Resolves a string key to canonical enUS text when available, else falls back to localized text."""
    clean_key = str(key or "").strip()
    if not clean_key:
        return ""
    if hasattr(repo, "get_canonical_string"):
        canonical = str(repo.get_canonical_string(clean_key) or "").strip()
        if canonical:
            return canonical
    return resolve_localized_string(repo, clean_key)


def _extract_physical_name_from_immunity_strings(repo: D2RepositoryProtocol) -> str:
    """Derives the localized 'Physical' word by stripping the shared immunity phrase."""
    descs = [resolve_localized_string(repo, spec["scary_key"]) for spec in _IMMUNITY_SPECS]
    phys_desc = descs[4]
    non_empty = [text for text in descs if text]
    if not phys_desc or len(non_empty) < 2:
        return ""
    prefix = os.path.commonprefix(non_empty)
    if " " in phys_desc and prefix and prefix[-1].isalnum() and any(
        len(text) > len(prefix) and text[len(prefix)].isalnum()
        for text in non_empty
    ):
        last_space = prefix.rfind(" ")
        prefix = prefix[: last_space + 1] if last_space != -1 else ""
    raw_suffix = os.path.commonprefix([text[::-1] for text in non_empty])[::-1]
    suffix = ""
    if raw_suffix and (
        raw_suffix[0].isspace()
        or (len(raw_suffix.strip()) >= 2 and not raw_suffix[0].isascii())
    ):
        suffix = raw_suffix
    end = len(phys_desc) - len(suffix) if suffix else len(phys_desc)
    if end < len(prefix):
        return ""
    extracted = phys_desc[len(prefix):end].strip()
    extracted = re.sub(r"^(?:al|ai|aux|del|de|a|к)\s+", "", extracted, flags=re.IGNORECASE).strip()
    if extracted and extracted[0].islower():
        extracted = extracted[0].upper() + extracted[1:]
    return extracted


def _is_usable_element_fragment(text: str) -> bool:
    clean = str(text or "").strip()
    if not clean or "\n" in clean:
        return False
    return not bool(re.match(r"^(?:del|de)\s+", clean))


def resolve_element_name(repo: Optional[D2RepositoryProtocol], etype: Any) -> str:
    """Resolves a canonical D2 EType or damage code to a localized element name."""
    raw = str(etype or "").strip()
    if not raw:
        return ""
    normalized = raw.casefold()
    entry = _ELEMENT_STRING_KEYS.get(normalized)
    if entry is None:
        return (resolve_localized_string(repo, raw) if repo is not None else "") or raw
    string_keys, fallback = entry
    if repo is not None:
        fallback_en_keys = getattr(repo, "fallback_to_en_keys", set())
        english_fallback = ""
        for string_key in string_keys:
            localized = resolve_localized_string(repo, string_key).rstrip("/").strip()
            if not _is_usable_element_fragment(localized):
                continue
            if string_key.lower() in fallback_en_keys:
                if not english_fallback:
                    english_fallback = localized
                continue
            return localized
        if english_fallback:
            return english_fallback
        if normalized in {"phys", "physical"}:
            derived = _extract_physical_name_from_immunity_strings(repo)
            if derived:
                return derived
    return fallback


def resolve_immunity_label(repo: Optional[D2RepositoryProtocol], damage_type: Any) -> str:
    """Resolves a canonical damage type or EType code to localized strScaryMonDesc* text."""
    raw = str(damage_type or "").strip()
    if not raw:
        return ""
    spec = _IMMUNITY_SPEC_BY_KEY.get(raw.casefold())
    if spec is None:
        return (resolve_localized_string(repo, raw) if repo is not None else "") or raw
    if repo is not None:
        localized = resolve_localized_string(repo, spec["scary_key"])
        if localized:
            return localized
    return spec["fallback_immunity"]


def resolve_act_name(repo: Optional[D2RepositoryProtocol], act_id: Any) -> str:
    """Resolves a 0-based D2 Act integer (0..4) using Act1..Act5 localization keys."""
    if act_id is None or isinstance(act_id, bool):
        return "Unknown"
    try:
        act_index = int(str(act_id).strip())
    except ValueError:
        return "Unknown"
    if act_index < 0:
        return "Unknown"
    act_num = act_index + 1
    if repo is not None:
        for key in (f"Act{act_num}", f"strAct{act_num}"):
            localized = resolve_localized_string(repo, key)
            if localized:
                return localized
    return f"Act {act_num}"


def damage_type_options(repo: Optional[D2RepositoryProtocol]) -> List[Dict[str, str]]:
    """Returns canonical immunity filter options with localized element and immunity labels."""
    return [
        {
            "code": spec["code"],
            "label": resolve_element_name(repo, spec["element_code"]) or spec["fallback_element"],
            "immunity_label": resolve_immunity_label(repo, spec["code"]),
            "toggle_class": spec["toggle_class"],
            "chip_class": spec["chip_class"],
        }
        for spec in _IMMUNITY_SPECS
    ]


def get_charstats_class_rows(repo: D2RepositoryProtocol) -> List[Dict[str, str]]:
    """Returns non-separator class rows from charstats.txt in table order."""
    return [
        row for row in repo.get_excel_table("charstats")
        if str(row.get("class", "")).strip()
        and str(row.get("class", "")).strip().casefold() != "expansion"
    ]


def get_class_name_maps(repo: D2RepositoryProtocol) -> Tuple[Dict[str, str], Dict[str, str]]:
    """Maps canonical class indices and 3-letter codes from charstats.txt to localized names."""
    by_index: Dict[str, str] = {}
    by_abbr: Dict[str, str] = {}
    for index, row in enumerate(get_charstats_class_rows(repo)):
        raw_class = str(row.get("class", "")).strip()
        localized = str(repo.get_string(raw_class) or "").strip() or raw_class
        by_index[str(index)] = localized
        by_abbr[raw_class[:3].casefold()] = localized
    return by_index, by_abbr


def get_class_slug_map(repo: D2RepositoryProtocol) -> Dict[str, str]:
    """Maps 3-letter class codes from charstats.txt to locale-stable URL slugs."""
    return {
        str(row.get("class", "")).strip()[:3].casefold(): slugify(str(row.get("class", "")).strip())
        for row in get_charstats_class_rows(repo)
    }
