import csv
import os
import json
import sys
import re
import threading
from typing import List, Dict, Tuple, Optional, Any
from typing import Protocol, runtime_checkable
from d2lib.utils import slugify, strip_d2_formatting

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

def strip_json_comments(text: str) -> str:
    """Removes C-style block (/* */) and single-line (//) comments from JSON text."""
    text = re.sub(r'/\*.*?\*/', '', text, flags=re.DOTALL)
    text = re.sub(r'(?m)^\s*//.*$', '', text)
    return text

class D2Repository:
    def __init__(self, mpq_path: str, locale: str = "enUS"):
        self.mpq_path: str = os.path.abspath(mpq_path)
        self.locale: str = str(locale or "enUS").strip() or "enUS"
        self.repo_root: str = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
        # Supplemental files should be placed in data/retail/ within the repo
        self.supplemental_path: str = os.path.join(self.repo_root, "data", "retail")
        self.strings: Dict[str, str] = {}
        self.exact_strings: Dict[str, str] = {}
        self.canonical_strings: Dict[str, str] = {}
        self.exact_canonical_strings: Dict[str, str] = {}
        self.fallback_to_en_keys: set[str] = set()
        self.excel_cache: Dict[str, List[Dict[str, str]]] = {}
        self.excel_sources: Dict[str, str] = {}
        self._raw_string_dirs: List[List[List[Dict[str, Any]]]] = []
        self._locale_views: Dict[str, "D2Repository"] = {self.locale: self}
        self._locale_lock = threading.RLock()
        self._load_strings()

    def _candidate_string_dirs(self) -> List[str]:
        return [
            os.path.join(self.mpq_path, "data", "local", "lng", "strings"),
            os.path.join(self.mpq_path, "local", "lng", "strings"),
            os.path.join(self.mpq_path, "strings"),
        ]

    def _candidate_excel_paths(self, table_name: str) -> List[str]:
        filename = f"{table_name}.txt"
        return [
            os.path.join(self.mpq_path, "data", "global", "excel", filename),
            os.path.join(self.mpq_path, "global", "excel", filename),
            os.path.join(self.mpq_path, "excel", filename),
        ]

    @staticmethod
    def _is_short_ascii_shorthand(text: str) -> bool:
        cleaned = strip_d2_formatting(str(text or "")).strip()
        return bool(cleaned) and cleaned.isascii() and len(cleaned) <= 2

    def _read_raw_string_dirs(self) -> List[List[List[Dict[str, Any]]]]:
        """Read parsed JSON string tables once in Mod > Retail directory precedence order."""
        ordered_dirs: List[str] = []

        # 1. Highest Priority: Mod strings (from MPQ path)
        for mod_string_dir in self._candidate_string_dirs():
            if os.path.exists(mod_string_dir):
                ordered_dirs.append(mod_string_dir)

        # 2. Supplemental Fallback: Retail strings
        retail_string_dirs = [
            os.path.join(self.supplemental_path, "local", "lng", "strings"),
            os.path.join(self.supplemental_path, "strings"),
        ]
        for retail_string_dir in retail_string_dirs:
            if os.path.exists(retail_string_dir):
                ordered_dirs.append(retail_string_dir)

        raw_dirs: List[List[List[Dict[str, Any]]]] = []
        for string_dir in ordered_dirs:
            dir_files: List[List[Dict[str, Any]]] = []
            filenames = sorted(
                os.listdir(string_dir),
                key=lambda fn: (0 if fn == "item-names.json" else 1, fn),
            )
            for filename in filenames:
                if not filename.endswith(".json"):
                    continue
                # Exclude localization overlays (e.g. chinese-overlay.json censorship overrides)
                if "overlay" in filename.lower():
                    continue
                filepath = os.path.join(string_dir, filename)
                try:
                    with open(filepath, 'r', encoding='utf-8-sig') as f:
                        content = f.read()
                        clean_content = strip_json_comments(content)
                        data = json.loads(clean_content)
                        if isinstance(data, list):
                            dir_files.append([entry for entry in data if isinstance(entry, dict) and "Key" in entry])
                except Exception as e:
                    print(f"Error loading strings from {filename}: {e}", file=sys.stderr)
            raw_dirs.append(dir_files)
        return raw_dirs

    def _populate_strings_from_raw(
        self,
        raw_dirs: List[List[List[Dict[str, Any]]]],
        *,
        populate_canonical: bool = True,
    ) -> None:
        """Populate locale string lookups from cached JSON entries with Mod > Retail precedence."""
        committed_lower_from_prev_dirs: set[str] = set()
        committed_exact_from_prev_dirs: set[str] = set()

        for dir_files in raw_dirs:
            dir_seen_lower: set[str] = set()
            dir_seen_exact: set[str] = set()
            for data in dir_files:
                # Within a single JSON file, later entries override earlier duplicates (last-wins).
                file_canonical_exact: Dict[str, str] = {}
                file_canonical_lower: Dict[str, str] = {}
                file_strings_exact: Dict[str, Tuple[str, bool]] = {}
                file_strings_lower: Dict[str, Tuple[str, bool]] = {}
                for entry in data:
                    raw_key = str(entry["Key"])
                    key_lower = raw_key.lower()
                    locale_val = entry.get(self.locale)
                    en_val = entry.get("enUS")
                    if populate_canonical and isinstance(en_val, str) and en_val.strip():
                        file_canonical_exact[raw_key] = en_val
                        file_canonical_lower[key_lower] = en_val
                    if isinstance(locale_val, str) and locale_val.strip():
                        file_strings_exact[raw_key] = (locale_val, False)
                        file_strings_lower[key_lower] = (locale_val, False)
                    elif isinstance(en_val, str):
                        is_en_fallback = self.locale != "enUS"
                        file_strings_exact[raw_key] = (en_val, is_en_fallback)
                        file_strings_lower[key_lower] = (en_val, is_en_fallback)

                if populate_canonical:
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

            committed_lower_from_prev_dirs.update(self.strings.keys())
            committed_exact_from_prev_dirs.update(self.exact_strings.keys())

    def _load_strings(self) -> None:
        """Loads string JSON files with Mod > Retail precedence, last-wins within a file, and exact-case tracking."""
        if not hasattr(self, "exact_strings"):
            self.exact_strings = {}
        if not hasattr(self, "canonical_strings"):
            self.canonical_strings = {}
        if not hasattr(self, "exact_canonical_strings"):
            self.exact_canonical_strings = {}
        if not hasattr(self, "fallback_to_en_keys"):
            self.fallback_to_en_keys = set()
        self._raw_string_dirs = self._read_raw_string_dirs()
        self._populate_strings_from_raw(self._raw_string_dirs, populate_canonical=True)

    def with_locale(self, locale: str) -> "D2Repository":
        """Return a repository view for *locale* sharing cached Excel tables and parsed string JSON."""
        clean_locale = str(locale or "enUS").strip() or "enUS"
        if clean_locale == self.locale:
            return self
        lock = getattr(self, "_locale_lock", None)
        views = getattr(self, "_locale_views", None)
        if lock is not None and views is not None:
            with lock:
                cached = views.get(clean_locale)
                if cached is not None:
                    return cached

        view = object.__new__(D2Repository)
        view.mpq_path = self.mpq_path
        view.locale = clean_locale
        view.repo_root = self.repo_root
        view.supplemental_path = self.supplemental_path
        view.strings = {}
        view.exact_strings = {}
        view.fallback_to_en_keys = set()
        view.canonical_strings = self.canonical_strings
        view.exact_canonical_strings = self.exact_canonical_strings
        # Excel tables are locale-independent: share the same dicts so a table
        # loaded through any view is parsed once for every locale.
        view.excel_cache = self.excel_cache
        view.excel_sources = self.excel_sources
        raw_dirs = getattr(self, "_raw_string_dirs", None)
        view._raw_string_dirs = raw_dirs if raw_dirs is not None else []
        view._locale_views = views if isinstance(views, dict) else {self.locale: self}
        view._locale_lock = lock if lock is not None else threading.RLock()
        if raw_dirs:
            view._populate_strings_from_raw(raw_dirs, populate_canonical=False)
        else:
            view._load_strings()

        with view._locale_lock:
            existing = view._locale_views.get(clean_locale)
            if existing is not None:
                return existing
            view._locale_views[clean_locale] = view
            view._locale_views.setdefault(self.locale, self)
            return view

    def load_tsv(self, file_path: str) -> List[Dict[str, str]]:
        """Loads a D2 TSV file and returns data rows."""
        if not os.path.exists(file_path):
            return []
        
        try:
            with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
                lines = [line.strip('\n\r') for line in f if line.strip('\n\r')]
                if not lines:
                    return []
                
                if lines[0].startswith('\ufeff'):
                    lines[0] = lines[0][1:]
                    
                reader = csv.DictReader(lines, delimiter='\t', quoting=csv.QUOTE_NONE)
                data: List[Dict[str, str]] = []
                for row in reader:
                    clean_row = {
                        (str(k).strip() if k else str(k)): (str(v).strip() if v else "") 
                        for k, v in row.items()
                    }
                    data.append(clean_row)
                return data
        except Exception as e:
            print(f"Error reading {file_path}: {e}", file=sys.stderr)
            return []

    def get_excel_table(self, table_name: str) -> List[Dict[str, str]]:
        """Retrieves data from a D2 Excel table with strict file-level precedence."""
        if table_name in self.excel_cache:
            return self.excel_cache[table_name]
        
        data = []
        source_path = ""
        for filepath in self._candidate_excel_paths(table_name):
            if not os.path.exists(filepath):
                continue
            data = self.load_tsv(filepath)
            if data:
                source_path = filepath
                break
        
        # 2. Try Supplemental Fallback ONLY if file is missing from mod
        if not data:
            supp_file = os.path.join(self.supplemental_path, "global", "excel", f"{table_name}.txt")
            if os.path.exists(supp_file):
                data = self.load_tsv(supp_file)
                if data:
                    source_path = supp_file
        
        self.excel_cache[table_name] = data
        self.excel_sources[table_name] = source_path
        return data

    def get_string(self, key: str) -> str:
        """Resolves a D2 string key to its localized value and strips formatting codes."""
        if not key:
            return ""
        exact = getattr(self, "exact_strings", {})
        if key in exact:
            return strip_d2_formatting(exact[key])
        raw = self.strings.get(key.lower(), key)
        return strip_d2_formatting(raw)

    def get_canonical_string(self, key: str) -> str:
        """Resolves a D2 string key to its canonical enUS text with formatting stripped."""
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
