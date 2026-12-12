from __future__ import annotations
import os
import difflib
import re
from markupsafe import Markup, escape
import shutil
from typing import AbstractSet, Any, Dict, Iterator, List, Optional, Sequence
from jinja2 import Environment, FileSystemLoader, select_autoescape

MODULE_DIR = os.path.dirname(os.path.abspath(__file__))
# Note: TEMPLATE_DIR and ASSET_SOURCE_DIR are relative to the original wiki.py location
# We need to adjust them to be relative to the repo root or the d2lib package.
D2LIB_DIR = os.path.dirname(MODULE_DIR)
TEMPLATE_DIR = os.path.join(D2LIB_DIR, "wiki_templates")
ASSET_SOURCE_DIR = os.path.join(D2LIB_DIR, "wiki_assets")

from d2lib.utils import slugify
from d2lib.wiki.i18n import WikiTranslator
from d2lib.wiki.locale_slots import (
    DIRECT_LOCALE_TEMPLATES, LocaleSlotEnvironment, LocaleSlots, PlainLocaleEnvironment, SlottedPage,
    plain_locale_slot,
)
from d2lib.wiki.publication import WikiPageDTO, WikiSiteDTO
from d2lib.wiki.routes import WikiRoutes

_TOKEN_RE = re.compile(r"\d+(?:[.\-]\d+)*%?|[^\W\d_]+|\s+|.", re.UNICODE)
_HIGHLIGHT_CACHE: dict[tuple[str, str, str], Markup] = {}
_EMPTY_MARKUP = Markup('<span class="diff-empty">&mdash;</span>')


def clear_highlight_cache() -> None:
    """Release cached comparison highlight Markup across sequential locale builds."""
    _HIGHLIGHT_CACHE.clear()


def highlight_comparison(value: str, other: str, side: str, status: str = "") -> Markup:
    text, baseline = str(value or ""), str(other or "")
    if not text:
        return _EMPTY_MARKUP
    if text == baseline or status == "same":
        return escape(text)
    cache_key = (text, baseline, side)
    cached = _HIGHLIGHT_CACHE.get(cache_key)
    if cached is not None:
        return cached
    tokens = _TOKEN_RE.findall(text)
    other_tokens = _TOKEN_RE.findall(baseline)
    parts = []
    for tag, i1, i2, _, _ in difflib.SequenceMatcher(None, tokens, other_tokens, autojunk=False).get_opcodes():
        chunk = str(escape("".join(tokens[i1:i2])))
        if tag in {"replace", "delete"} and chunk.strip():
            kind = "old" if side == "old" else "new"
            chunk = f'<mark class="diff-token diff-token-{kind}">{chunk}</mark>'
        parts.append(chunk)
    result = Markup("".join(parts))
    _HIGHLIGHT_CACHE[cache_key] = result
    return result


def format_history_value(value: Any) -> str:
    """Format scalar, list, or dict history diff values cleanly without raw Python repr."""
    if value is None or value == "" or value == [] or value == {}:
        return "—"
    if isinstance(value, dict):
        items = [(str(k), v) for k, v in value.items() if v not in (None, "")]
        non_zero = [(k, v) for k, v in items if str(v).strip() != "0"]
        chosen = non_zero or items
        if not chosen:
            return "—"
        return ", ".join(f"{k}: {format_history_value(v)}" for k, v in chosen)
    if isinstance(value, (list, tuple)):
        formatted = [format_history_value(item) for item in value if item not in (None, "")]
        sep = "; " if any(isinstance(item, dict) for item in value) else ", "
        return sep.join(formatted) if formatted else "—"
    return str(value)


def comparison_cell_content(label, value, other, side, note="", other_note="", *, always_label=False, status=""):
    if not label and not always_label and not note:
        return highlight_comparison(value, other, side, status)
    content = highlight_comparison(value, other, side, status)
    prefix = f"<strong>{escape(label)}:</strong> " if (label or always_label) else ""
    suffix = (
        f'<small class="comparison-note">{highlight_comparison(note, other_note, side, status)}</small>'
        if note
        else ""
    )
    return Markup(f"{prefix}{content}{suffix}")


class WikiRenderer:
    def __init__(self, template_dir: str = TEMPLATE_DIR, *, environment_type=PlainLocaleEnvironment):
        self.environment = environment_type(
            loader=FileSystemLoader(template_dir),
            autoescape=select_autoescape(["html", "xml"]),
            trim_blocks=True,
            lstrip_blocks=True,
        )
        self.environment.filters["slugify"] = slugify
        self.environment.filters["comparison_highlight"] = highlight_comparison
        self.environment.filters["format_history_value"] = format_history_value
        default_translator = WikiTranslator("enUS")
        self.environment.globals["t"] = default_translator.t
        self.environment.globals["t_or"] = default_translator.t_or
        self.environment.globals["t_stat"] = default_translator.stat_label
        self.environment.globals["locale_slot"] = plain_locale_slot
        self.environment.globals["comparison_cell_content"] = comparison_cell_content
        self.environment.globals["new_label"] = "BKDiablo"
        self.environment.globals["old_label"] = "Retail"
        self.environment.globals["locale"] = "enUS"
        self.environment.globals["html_lang"] = "en"
        self.environment.globals["wiki_i18n_json"] = default_translator.js_json("BKDiablo", "Retail")

    def render(self, template_name: str, **context: Any) -> str:
        return self.environment.get_template(template_name).render(**context)


class HtmlWikiRenderer:
    """Renders format-neutral wiki page DTOs through the existing Jinja templates."""

    def __init__(self, template_dir: str = TEMPLATE_DIR):
        self.renderer = WikiRenderer(template_dir)
        self.template_dir = template_dir
        self._slot_html_renderer = None
        self._slot_renderer = None

    def render_page(self, page: WikiPageDTO, site: WikiSiteDTO) -> str:
        translator = self._site_translator(site)
        return self._render_page(page, site, translator, translator.js_json(site["new_label"], site["old_label"]))

    def render_pages(self, site: WikiSiteDTO) -> Iterator[tuple[str, str]]:
        translator = self._site_translator(site)
        catalog = translator.js_json(site["new_label"], site["old_label"])
        for page in site["pages"]:
            yield page["output_path"], self._render_page(page, site, translator, catalog)

    def render_packed_pages(
        self,
        site: WikiSiteDTO,
        *,
        primary: bool,
        skip_paths: Optional[AbstractSet[str]] = None,
    ) -> Iterator[tuple[str, str | SlottedPage]]:
        translator = self._site_translator(site)
        catalog = translator.js_json(site["new_label"], site["old_label"])
        for page in site["pages"]:
            path = page["output_path"]
            if skip_paths and path in skip_paths:
                continue
            if page["template_name"] not in DIRECT_LOCALE_TEMPLATES:
                yield path, self._render_page(page, site, translator, catalog)
                continue

            slots = LocaleSlots(primary=primary)
            if primary:
                if self._slot_html_renderer is None:
                    self._slot_html_renderer = WikiRenderer(self.template_dir, environment_type=Environment)
                renderer = self._slot_html_renderer
            else:
                if self._slot_renderer is None:
                    self._slot_renderer = WikiRenderer(self.template_dir, environment_type=LocaleSlotEnvironment)
                renderer = self._slot_renderer
            html = self._render_page(page, site, translator, catalog, renderer=renderer, locale_slot=slots)
            if not primary and html:
                raise ValueError(f"Locale collection emitted markup on '{path}'")
            yield path, SlottedPage(html if primary else None, slots.values)

    @staticmethod
    def _site_translator(site: WikiSiteDTO) -> WikiTranslator:
        return WikiTranslator(site.get("locale", "enUS"), resolved_strings=site.get("ui_strings") or None)

    def _render_page(self, page: WikiPageDTO, site: WikiSiteDTO, translator: WikiTranslator, catalog: str,
                     *, renderer=None, locale_slot=plain_locale_slot) -> str:
        output_path = page["output_path"]
        site_root = WikiRoutes.site_root_for_output_path(output_path)
        asset_prefix = str(site.get("asset_root_prefix", "") or "").strip().replace("\\", "/")
        if asset_prefix and not asset_prefix.endswith("/"):
            asset_prefix = f"{asset_prefix}/"
        asset_root = f"{site_root}{asset_prefix}"
        return (renderer or self.renderer).render(
            page["template_name"],
            title=page["title"],
            site_root=site_root,
            asset_root=asset_root,
            old_label=site["old_label"],
            new_label=site["new_label"],
            locale=site.get("locale", "enUS"),
            html_lang=site.get("html_lang", "en"),
            t=translator.t,
            t_or=translator.t_or,
            t_stat=translator.stat_label,
            locale_slot=locale_slot,
            wiki_i18n_json=catalog,
            **page["payload"],
        )


class WikiOutputWriter:
    def __init__(self, output_dir: str):
        self.output_dir = output_dir
        self.generated_paths: set[str] = set()

    def write_text(self, relative_path: str, content: str) -> None:
        normalized = relative_path.replace("\\", "/")
        full_path = os.path.join(self.output_dir, normalized)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        with open(full_path, "w", encoding="utf-8") as f:
            f.write(content)
        self.generated_paths.add(normalized)

    def write_bytes(self, relative_path: str, content: bytes) -> None:
        normalized = relative_path.replace("\\", "/")
        full_path = os.path.join(self.output_dir, normalized)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        with open(full_path, "wb") as f:
            f.write(content)
        self.generated_paths.add(normalized)

    def copy_asset(self, source_path: str, relative_path: str) -> None:
        normalized = relative_path.replace("\\", "/")
        full_path = os.path.join(self.output_dir, normalized)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        shutil.copyfile(source_path, full_path)
        self.generated_paths.add(normalized)

    def remove_stale_files(self, preserved_prefixes: Optional[Sequence[str]] = None) -> None:
        prefixes = tuple(
            prefix.replace("\\", "/").strip("/") + "/"
            for prefix in (preserved_prefixes or ())
            if str(prefix).strip("/")
        )
        for root, dirs, files in os.walk(self.output_dir, topdown=False):
            for filename in files:
                full_path = os.path.join(root, filename)
                rel_path = os.path.relpath(full_path, self.output_dir).replace("\\", "/")
                if rel_path in self.generated_paths or (prefixes and rel_path.startswith(prefixes)):
                    continue
                try:
                    os.remove(full_path)
                except OSError:
                    pass

            for dirname in dirs:
                dir_path = os.path.join(root, dirname)
                try:
                    os.rmdir(dir_path)
                except OSError:
                    pass


class WikiPublisher:
    """Writes a rendered wiki site to disk and handles stale-file cleanup."""

    def __init__(self, output_dir: str):
        self.output_dir = output_dir
        self.writer = WikiOutputWriter(output_dir)

    def publish(
        self,
        site: WikiSiteDTO,
        renderer: HtmlWikiRenderer,
        preserved_prefixes: Optional[Sequence[str]] = None,
    ) -> None:
        os.makedirs(self.output_dir, exist_ok=True)
        self.writer.generated_paths = set()

        for asset in site["assets"]:
            if "source_path" in asset:
                self.writer.copy_asset(asset["source_path"], asset["relative_path"])
            else:
                self.writer.write_bytes(asset["relative_path"], asset.get("content_bytes", b""))

        for data_file in site["data_files"]:
            self.writer.write_text(data_file["relative_path"], data_file["content"])

        for page in site["pages"]:
            self.writer.write_text(page["output_path"], renderer.render_page(page, site))

        self.writer.remove_stale_files(preserved_prefixes=preserved_prefixes)
