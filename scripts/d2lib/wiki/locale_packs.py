"""Build-time DOM alignment and compact static locale pack emission."""
from __future__ import annotations

import hashlib
import html
import json
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union

from d2lib.repository import locale_to_html_lang
from d2lib.wiki.i18n import locale_display_name

VOID_TAGS: frozenset[str] = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img",
    "input", "link", "meta", "param", "source", "track", "wbr",
})

RAW_CONTAINER_TAGS: frozenset[str] = frozenset({"script", "style", "svg"})

INLINE_HTML_TAGS: frozenset[str] = frozenset({
    "strong", "em", "b", "i", "small", "code", "mark", "span",
    "br", "sub", "sup", "del", "ins", "time",
})

ATOMIC_HTML_CLASSES: frozenset[str] = frozenset({
    "sp-cell", "set-cell", "comparison-note",
})

LOCALIZABLE_ATTRS: Tuple[str, ...] = (
    "title",
    "placeholder",
    "alt",
    "aria-label",
    "label",
    "data-label",
    "data-runeword-title",
    "data-roll-search",
    "data-rune-terms",
    "data-affix-index",
    "data-immunity-meta",
)

LOCALIZABLE_ATTR_SET: frozenset[str] = frozenset(LOCALIZABLE_ATTRS)

_REVISIONS_PATH_RE = re.compile(r"^data/item-revisions/[^/]+/([^/]+)$")


@dataclass
class _Text:
    text: str


@dataclass
class _Raw:
    content: str


@dataclass
class _Elem:
    tag: str
    elem_id: int
    attrs: List[Tuple[str, Optional[str]]] = field(default_factory=list)
    children: List[Union["_Elem", _Text, _Raw]] = field(default_factory=list)

    def attr_dict(self) -> Dict[str, str]:
        return {k: ("" if v is None else v) for k, v in self.attrs}

    def has_attr(self, name: str) -> bool:
        return any(k == name for k, _ in self.attrs)

    def set_attr(self, name: str, value: Optional[str]) -> None:
        for idx, (k, _) in enumerate(self.attrs):
            if k == name:
                self.attrs[idx] = (name, value)
                return
        self.attrs.append((name, value))

    def classes(self) -> Set[str]:
        for k, v in self.attrs:
            if k == "class" and v:
                return set(v.split())
        return set()


@dataclass
class _Doc:
    children: List[Union[_Elem, _Text, _Raw]] = field(default_factory=list)
    by_id: Dict[int, _Elem] = field(default_factory=dict)


_Node = Union[_Elem, _Text, _Raw]


class _DomHtmlParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.doc = _Doc()
        self.stack: List[Any] = [self.doc]
        self.next_elem_id: int = 0
        self.raw_depth: int = 0
        self.raw_container_tag: str = ""
        self.raw_parts: List[str] = []

    def _append_child(self, node: _Node) -> None:
        parent = self.stack[-1]
        if isinstance(node, _Text) and parent.children and isinstance(parent.children[-1], _Text):
            parent.children[-1].text += node.text
        else:
            parent.children.append(node)

    def handle_decl(self, decl: str) -> None:
        text = f"<!{decl}>"
        if self.raw_depth > 0:
            self.raw_parts.append(text)
        else:
            self._append_child(_Raw(text))

    def handle_comment(self, data: str) -> None:
        text = f"<!--{data}-->"
        if self.raw_depth > 0:
            self.raw_parts.append(text)
        else:
            self._append_child(_Raw(text))

    def handle_pi(self, data: str) -> None:
        text = f"<?{data}>"
        if self.raw_depth > 0:
            self.raw_parts.append(text)
        else:
            self._append_child(_Raw(text))

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        lower_tag = tag.lower()
        if self.raw_depth > 0:
            if lower_tag == self.raw_container_tag:
                self.raw_depth += 1
            self.raw_parts.append(self.get_starttag_text() or f"<{lower_tag}>")
            return

        decoded_attrs: List[Tuple[str, Optional[str]]] = [
            (k.lower(), None if v is None else html.unescape(v))
            for k, v in attrs
        ]
        elem = _Elem(tag=lower_tag, elem_id=self.next_elem_id, attrs=decoded_attrs)
        self.next_elem_id += 1
        self.doc.by_id[elem.elem_id] = elem
        self._append_child(elem)

        if lower_tag in VOID_TAGS:
            return

        self.stack.append(elem)
        if lower_tag in RAW_CONTAINER_TAGS:
            self.raw_depth = 1
            self.raw_container_tag = lower_tag
            self.raw_parts = []

    def handle_startendtag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        lower_tag = tag.lower()
        if self.raw_depth > 0:
            self.raw_parts.append(self.get_starttag_text() or f"<{lower_tag}/>")
            return

        decoded_attrs: List[Tuple[str, Optional[str]]] = [
            (k.lower(), None if v is None else html.unescape(v))
            for k, v in attrs
        ]
        elem = _Elem(tag=lower_tag, elem_id=self.next_elem_id, attrs=decoded_attrs)
        self.next_elem_id += 1
        self.doc.by_id[elem.elem_id] = elem
        self._append_child(elem)

    def handle_endtag(self, tag: str) -> None:
        lower_tag = tag.lower()
        if self.raw_depth > 0:
            if lower_tag == self.raw_container_tag:
                self.raw_depth -= 1
                if self.raw_depth == 0:
                    raw_body = "".join(self.raw_parts)
                    self.raw_parts = []
                    self.raw_container_tag = ""
                    if raw_body:
                        self.stack[-1].children.append(_Raw(raw_body))
                    if len(self.stack) > 1 and self.stack[-1].tag == lower_tag:
                        self.stack.pop()
                    return
            self.raw_parts.append(f"</{lower_tag}>")
            return

        if lower_tag in VOID_TAGS:
            return
        for idx in range(len(self.stack) - 1, 0, -1):
            if self.stack[idx].tag == lower_tag:
                del self.stack[idx:]
                break

    def handle_data(self, data: str) -> None:
        if not data:
            return
        if self.raw_depth > 0:
            self.raw_parts.append(data)
            return
        self._append_child(_Text(data))

    def handle_entityref(self, name: str) -> None:
        char = html.unescape(f"&{name};")
        if self.raw_depth > 0:
            self.raw_parts.append(f"&{name};")
        else:
            self._append_child(_Text(char))

    def handle_charref(self, name: str) -> None:
        char = html.unescape(f"&#{name};")
        if self.raw_depth > 0:
            self.raw_parts.append(f"&#{name};")
        else:
            self._append_child(_Text(char))


def parse_html(html_str: str) -> _Doc:
    parser = _DomHtmlParser()
    parser.feed(html_str or "")
    parser.close()
    return parser.doc


def _format_attrs(attrs: List[Tuple[str, Optional[str]]]) -> str:
    if not attrs:
        return ""
    parts: List[str] = []
    for k, v in attrs:
        if v is None:
            parts.append(k)
        else:
            escaped = html.escape(v, quote=True)
            parts.append(f'{k}="{escaped}"')
    return " " + " ".join(parts)


def serialize_children(nodes: Sequence[_Node]) -> str:
    parts: List[str] = []
    for node in nodes:
        if isinstance(node, _Text):
            parts.append(html.escape(node.text, quote=False))
        elif isinstance(node, _Raw):
            parts.append(node.content)
        else:
            attrs_str = _format_attrs(node.attrs)
            if node.tag in VOID_TAGS:
                parts.append(f"<{node.tag}{attrs_str}>")
            else:
                inner = serialize_children(node.children)
                parts.append(f"<{node.tag}{attrs_str}>{inner}</{node.tag}>")
    return "".join(parts)


def serialize_doc(doc: _Doc) -> str:
    return serialize_children(doc.children)


def _direct_segments_and_elems(elem: _Elem) -> Tuple[List[_Elem], List[str]]:
    """Return child elements alongside the text segment between each pair."""
    child_elems: List[_Elem] = []
    segments: List[str] = []
    buf: List[str] = []
    for child in elem.children:
        if isinstance(child, _Elem):
            segments.append("".join(buf))
            buf = []
            child_elems.append(child)
        elif isinstance(child, _Text):
            buf.append(child.text)
    segments.append("".join(buf))
    return child_elems, segments


def _only_inline_plain_descendants(elem: _Elem) -> bool:
    for child in elem.children:
        if isinstance(child, _Raw):
            return False
        if isinstance(child, _Elem):
            if child.tag not in INLINE_HTML_TAGS:
                return False
            if child.has_attr("id") or any(k.startswith("data-") for k, _ in child.attrs):
                return False
            if not _only_inline_plain_descendants(child):
                return False
    return True


def _reconstruct_inner_from_diffs(
    en_elem: _Elem,
    loc: str,
    text_diffs: Dict[int, Dict[str, str]],
    seg_diffs: Dict[Tuple[int, int], Dict[str, str]],
    html_diffs: Dict[int, Dict[str, str]],
    attr_diffs: Dict[Tuple[int, str], Dict[str, str]],
) -> str:
    eid = en_elem.elem_id
    if eid in html_diffs and loc in html_diffs[eid]:
        return html_diffs[eid][loc]

    child_elems, segments = _direct_segments_and_elems(en_elem)
    if not child_elems:
        if eid in text_diffs and loc in text_diffs[eid]:
            return html.escape(text_diffs[eid][loc], quote=False)
        return serialize_children(en_elem.children)

    out: List[str] = []
    for idx, child in enumerate(child_elems):
        seg_txt = seg_diffs.get((eid, idx), {}).get(loc, segments[idx])
        if seg_txt:
            out.append(html.escape(seg_txt, quote=False))
        child_attrs: List[Tuple[str, Optional[str]]] = []
        for k, v in child.attrs:
            if (child.elem_id, k) in attr_diffs and loc in attr_diffs[(child.elem_id, k)]:
                child_attrs.append((k, attr_diffs[(child.elem_id, k)][loc]))
            else:
                child_attrs.append((k, v))
        attrs_str = _format_attrs(child_attrs)
        if child.tag in VOID_TAGS:
            out.append(f"<{child.tag}{attrs_str}>")
        else:
            inner = _reconstruct_inner_from_diffs(child, loc, text_diffs, seg_diffs, html_diffs, attr_diffs)
            out.append(f"<{child.tag}{attrs_str}>{inner}</{child.tag}>")
    last_seg = seg_diffs.get((eid, len(child_elems)), {}).get(loc, segments[len(child_elems)])
    if last_seg:
        out.append(html.escape(last_seg, quote=False))
    return "".join(out)


def _subtree_elem_ids(elem: _Elem, include_self: bool = False) -> List[int]:
    ids: List[int] = [elem.elem_id] if include_self else []
    for child in elem.children:
        if isinstance(child, _Elem):
            ids.append(child.elem_id)
            ids.extend(_subtree_elem_ids(child, include_self=False))
    return ids


class LocalePackBuilder:
    """Aligns multi-locale wiki artifacts into one canonical build + static locale packs."""

    def __init__(self, primary_locale: str, target_locales: Sequence[str]):
        self.primary_locale = str(primary_locale or "enUS").strip() or "enUS"
        ordered: List[str] = []
        seen: Set[str] = set()
        for loc in target_locales:
            clean = str(loc or "").strip()
            if clean and clean.casefold() not in seen:
                seen.add(clean.casefold())
                ordered.append(clean)
        if self.primary_locale.casefold() not in seen:
            ordered.insert(0, self.primary_locale)
        self.target_locales: List[str] = ordered
        self.secondary_locales: List[str] = [loc for loc in ordered if loc != self.primary_locale]
        self._seen_locales: List[str] = []

        self._primary_docs: Dict[str, _Doc] = {}
        self._text_diffs: Dict[str, Dict[int, Dict[str, str]]] = {}
        self._seg_diffs: Dict[str, Dict[Tuple[int, int], Dict[str, str]]] = {}
        self._html_diffs: Dict[str, Dict[int, Dict[str, str]]] = {}
        self._attr_diffs: Dict[str, Dict[Tuple[int, str], Dict[str, str]]] = {}

        self._primary_areas: Dict[str, List[Dict[str, Any]]] = {}
        self._area_diffs: Dict[str, Dict[Tuple[Any, ...], Dict[str, str]]] = {}

        self._primary_revisions: Dict[str, Dict[str, Any]] = {}
        self._rev_title_diffs: Dict[str, Dict[str, str]] = {}

        self._ui_catalogs: Dict[str, Dict[str, str]] = {}

    def register_ui_catalog(self, locale: str, ui_catalog: Dict[str, str]) -> None:
        clean = str(locale or "").strip()
        if not clean:
            return
        existing = self._ui_catalogs.setdefault(clean, {})
        existing.update({str(k): str(v) for k, v in ui_catalog.items()})

    def set_primary_html(self, page_key: str, html_str: str) -> None:
        self._primary_docs[page_key] = parse_html(html_str)

    def align_locale_html(self, page_key: str, locale: str, html_str: str) -> None:
        if page_key not in self._primary_docs:
            raise ValueError(f"Unknown primary HTML page key '{page_key}' while aligning '{locale}'")
        if locale != self.primary_locale and locale not in self._seen_locales:
            self._seen_locales.append(locale)

        en_doc = self._primary_docs[page_key]
        loc_doc = parse_html(html_str)

        text_diffs = self._text_diffs.setdefault(page_key, {})
        seg_diffs = self._seg_diffs.setdefault(page_key, {})
        html_diffs = self._html_diffs.setdefault(page_key, {})
        attr_diffs = self._attr_diffs.setdefault(page_key, {})

        en_roots = [node for node in en_doc.children if isinstance(node, _Elem)]
        loc_roots = [node for node in loc_doc.children if isinstance(node, _Elem)]
        if [e.tag for e in en_roots] != [e.tag for e in loc_roots]:
            raise ValueError(
                f"Root element mismatch in '{page_key}' for locale '{locale}': "
                f"{[e.tag for e in en_roots]} != {[e.tag for e in loc_roots]}"
            )

        for en_root, loc_root in zip(en_roots, loc_roots):
            self._align_elems(
                page_key, locale, en_root, loc_root,
                text_diffs, seg_diffs, html_diffs, attr_diffs,
            )

    def _align_elems(
        self,
        page_key: str,
        locale: str,
        en_el: _Elem,
        loc_el: _Elem,
        text_diffs: Dict[int, Dict[str, str]],
        seg_diffs: Dict[Tuple[int, int], Dict[str, str]],
        html_diffs: Dict[int, Dict[str, str]],
        attr_diffs: Dict[Tuple[int, str], Dict[str, str]],
    ) -> None:
        if en_el.tag != loc_el.tag:
            raise ValueError(
                f"Tag mismatch in '{page_key}' for '{locale}' at elem {en_el.elem_id}: "
                f"<{en_el.tag}> != <{loc_el.tag}>"
            )

        en_attrs = en_el.attr_dict()
        loc_attrs = loc_el.attr_dict()
        for attr in LOCALIZABLE_ATTRS:
            ev = en_attrs.get(attr)
            lv = loc_attrs.get(attr)
            if ev is not None and lv is not None and ev != lv:
                attr_diffs.setdefault((en_el.elem_id, attr), {})[locale] = lv

        if en_el.tag in RAW_CONTAINER_TAGS:
            return

        eid = en_el.elem_id
        if eid in html_diffs or bool(en_el.classes() & ATOMIC_HTML_CLASSES):
            en_inner = serialize_children(en_el.children)
            loc_inner = serialize_children(loc_el.children)
            if en_inner != loc_inner:
                html_diffs.setdefault(eid, {})[locale] = loc_inner
            return

        en_children, en_segs = _direct_segments_and_elems(en_el)
        loc_children, loc_segs = _direct_segments_and_elems(loc_el)

        if not en_children and not loc_children:
            en_txt = "".join(en_segs)
            loc_txt = "".join(loc_segs)
            if en_txt != loc_txt:
                text_diffs.setdefault(eid, {})[locale] = loc_txt
            return

        if [c.tag for c in en_children] == [c.tag for c in loc_children]:
            for seg_idx, (en_seg, loc_seg) in enumerate(zip(en_segs, loc_segs)):
                if en_seg != loc_seg and (en_seg.strip() or loc_seg.strip()):
                    seg_diffs.setdefault((eid, seg_idx), {})[locale] = loc_seg
            for en_child, loc_child in zip(en_children, loc_children):
                self._align_elems(
                    page_key, locale, en_child, loc_child,
                    text_diffs, seg_diffs, html_diffs, attr_diffs,
                )
            return

        if _only_inline_plain_descendants(en_el) and _only_inline_plain_descendants(loc_el):
            desc_ids = set(_subtree_elem_ids(en_el, include_self=False))
            for prev_loc in self._seen_locales:
                if prev_loc == locale:
                    continue
                if prev_loc not in html_diffs.get(eid, {}):
                    reconstructed = _reconstruct_inner_from_diffs(
                        en_el, prev_loc, text_diffs, seg_diffs, html_diffs, attr_diffs
                    )
                    if reconstructed != serialize_children(en_el.children):
                        html_diffs.setdefault(eid, {})[prev_loc] = reconstructed
            # Clear child-level diffs subsumed by promoted HTML slot.
            for did in desc_ids:
                text_diffs.pop(did, None)
                html_diffs.pop(did, None)
            for key in [k for k in seg_diffs if k[0] == eid or k[0] in desc_ids]:
                seg_diffs.pop(key, None)
            for key in [k for k in attr_diffs if k[0] in desc_ids]:
                attr_diffs.pop(key, None)

            en_inner = serialize_children(en_el.children)
            loc_inner = serialize_children(loc_el.children)
            if en_inner != loc_inner:
                html_diffs.setdefault(eid, {})[locale] = loc_inner
            return

        raise ValueError(
            f"Structural DOM mismatch in '{page_key}' for '{locale}' inside <{en_el.tag}> (elem {eid}): "
            f"{[c.tag for c in en_children]} != {[c.tag for c in loc_children]}"
        )

    def set_primary_areas(self, variant_key: str, areas: List[Dict[str, Any]]) -> None:
        self._primary_areas[variant_key] = json.loads(json.dumps(areas))
        self._area_diffs.setdefault(variant_key, {})

    def align_locale_areas(self, variant_key: str, locale: str, loc_areas: List[Dict[str, Any]]) -> None:
        en_areas = self._primary_areas.get(variant_key)
        if en_areas is None:
            raise ValueError(f"Primary areas not registered for '{variant_key}'")
        en_by_id = {int(a["level_id"]): a for a in en_areas}
        loc_by_id = {int(a["level_id"]): a for a in loc_areas}
        if set(en_by_id) != set(loc_by_id):
            raise ValueError(f"Area level_id mismatch in '{variant_key}' for '{locale}'")

        diffs = self._area_diffs[variant_key]
        for level_id, ea in en_by_id.items():
            la = loc_by_id[level_id]
            for field_name in ("display_name", "act"):
                if str(ea.get(field_name, "")) != str(la.get(field_name, "")):
                    diffs.setdefault((level_id, field_name), {})[locale] = str(la.get(field_name, ""))
            for map_field in ("immunity_labels", "immunity_descriptions"):
                e_map = ea.get(map_field) or {}
                l_map = la.get(map_field) or {}
                for code, ev in e_map.items():
                    lv = l_map.get(code, ev)
                    if str(ev) != str(lv):
                        diffs.setdefault((level_id, map_field, code), {})[locale] = str(lv)
            e_pool = ea.get("monster_pool") or []
            l_pool = la.get("monster_pool") or []
            if len(e_pool) != len(l_pool):
                raise ValueError(f"Monster pool length mismatch in '{variant_key}' area {level_id} for '{locale}'")
            l_mon_by_id = {str(m.get("id", "")): m for m in l_pool}
            for idx, em in enumerate(e_pool):
                mid = str(em.get("id", ""))
                lm = l_mon_by_id.get(mid) or l_pool[idx]
                if str(em.get("name", "")) != str(lm.get("name", "")):
                    diffs.setdefault((level_id, "monster", mid or idx), {})[locale] = str(lm.get("name", ""))

    def set_primary_revisions(self, rev_files: Dict[str, str]) -> None:
        for fn, content in sorted(rev_files.items()):
            data = json.loads(content)
            self._primary_revisions[fn] = data
            for idx, rev in enumerate(data.get("revisions", [])):
                self.set_primary_html(f"rev:{fn}:{idx}", rev.get("html", ""))

    def align_locale_revisions(self, locale: str, rev_files: Dict[str, str]) -> None:
        if set(rev_files) != set(self._primary_revisions):
            raise ValueError(
                f"Revision file set mismatch for '{locale}': "
                f"{len(rev_files)} != {len(self._primary_revisions)}"
            )
        for fn, en_data in self._primary_revisions.items():
            loc_data = json.loads(rev_files[fn])
            en_title = str(en_data.get("title", ""))
            loc_title = str(loc_data.get("title", ""))
            if en_title != loc_title:
                self._rev_title_diffs.setdefault(fn, {})[locale] = loc_title
            en_revs = en_data.get("revisions", [])
            loc_revs = loc_data.get("revisions", [])
            if len(en_revs) != len(loc_revs):
                raise ValueError(
                    f"Revision count mismatch in '{fn}' for '{locale}': {len(en_revs)} != {len(loc_revs)}"
                )
            for idx, loc_rev in enumerate(loc_revs):
                self.align_locale_html(f"rev:{fn}:{idx}", locale, loc_rev.get("html", ""))

    def finalize(self) -> Dict[str, Any]:
        """Deduplicate all differing translations into sparse packs and stamp canonical artifacts."""
        tuple_to_id: Dict[Tuple[str, ...], str] = {}
        tuples_list: List[Tuple[str, ...]] = []

        def intern(en_val: str, loc_map: Dict[str, str]) -> Optional[str]:
            if not loc_map:
                return None
            vec = tuple(
                en_val if loc == self.primary_locale else loc_map.get(loc, en_val)
                for loc in self.target_locales
            )
            if all(v == en_val for v in vec):
                return None
            tid = tuple_to_id.get(vec)
            if tid is None:
                tid = str(len(tuples_list))
                tuple_to_id[vec] = tid
                tuples_list.append(vec)
            return tid

        stamped_pages: Dict[str, str] = {}
        stamped_revisions: Dict[str, str] = {}

        # Stamp main HTML pages and revision HTML fragments
        for page_key, doc in self._primary_docs.items():
            text_diffs = self._text_diffs.get(page_key, {})
            seg_diffs = self._seg_diffs.get(page_key, {})
            html_diffs = self._html_diffs.get(page_key, {})
            attr_diffs = self._attr_diffs.get(page_key, {})

            self._stamp_doc(doc, text_diffs, seg_diffs, html_diffs, attr_diffs, intern)

        for fn, en_data in self._primary_revisions.items():
            title_diffs = self._rev_title_diffs.get(fn, {})
            title_tid = intern(str(en_data.get("title", "")), title_diffs)
            out_data = dict(en_data)
            if title_tid is not None:
                out_data["title_tid"] = int(title_tid)
            out_revs = []
            for idx, rev in enumerate(en_data.get("revisions", [])):
                r_copy = dict(rev)
                rev_key = f"rev:{fn}:{idx}"
                if rev_key in self._primary_docs:
                    r_copy["html"] = serialize_doc(self._primary_docs[rev_key])
                out_revs.append(r_copy)
            out_data["revisions"] = out_revs
            stamped_revisions[fn] = json.dumps(out_data, ensure_ascii=False)

        # Stamp areas-index.json per variant
        stamped_areas: Dict[str, str] = {}
        for variant_key, en_areas in self._primary_areas.items():
            diffs = self._area_diffs.get(variant_key, {})
            for area in en_areas:
                level_id = int(area["level_id"])
                for field_name in ("display_name", "act"):
                    tid = intern(str(area.get(field_name, "")), diffs.get((level_id, field_name), {}))
                    if tid is not None:
                        area[f"{field_name}_tid"] = int(tid)
                for map_field in ("immunity_labels", "immunity_descriptions"):
                    e_map = area.get(map_field) or {}
                    tids: Dict[str, int] = {}
                    for code, ev in e_map.items():
                        tid = intern(str(ev), diffs.get((level_id, map_field, code), {}))
                        if tid is not None:
                            tids[code] = int(tid)
                    if tids:
                        area[f"{map_field}_tid"] = tids
                for idx, mon in enumerate(area.get("monster_pool") or []):
                    mid = str(mon.get("id", ""))
                    m_diffs = diffs.get((level_id, "monster", mid or idx), {})
                    tid = intern(str(mon.get("name", "")), m_diffs)
                    if tid is not None:
                        mon["name_tid"] = int(tid)
            stamped_areas[variant_key] = json.dumps(en_areas, indent=2)

        # Build compact locale pack JSONs
        locale_packs: Dict[str, str] = {}
        primary_idx = self.target_locales.index(self.primary_locale)
        for loc_idx, loc in enumerate(self.target_locales):
            is_primary = loc == self.primary_locale
            strings_dict: Dict[str, str] = {}
            for sid, vec in enumerate(tuples_list):
                val = vec[loc_idx]
                if is_primary or val != vec[primary_idx]:
                    strings_dict[str(sid)] = val
            pack = {
                "locale": loc,
                "html_lang": locale_to_html_lang(loc),
                "label": locale_display_name(loc),
                "ui": self._ui_catalogs.get(loc, {}),
                "s": strings_dict,
            }
            locale_packs[f"{loc}.json"] = json.dumps(pack, ensure_ascii=False, separators=(",", ":"))

        hasher = hashlib.sha256()
        for pack_name in sorted(locale_packs):
            hasher.update(pack_name.encode("utf-8"))
            hasher.update(b"\0")
            hasher.update(locale_packs[pack_name].encode("utf-8"))
            hasher.update(b"\0")
        pack_version = hasher.hexdigest()[:12]

        manifest = {
            "default": self.primary_locale,
            "version": pack_version,
            "locales": [
                {
                    "code": loc,
                    "html_lang": locale_to_html_lang(loc),
                    "label": locale_display_name(loc),
                }
                for loc in self.target_locales
            ],
        }
        locale_packs["manifest.json"] = json.dumps(manifest, ensure_ascii=False, separators=(",", ":"))

        for page_key, doc in self._primary_docs.items():
            if page_key.startswith("rev:"):
                continue
            for elem in doc.by_id.values():
                if elem.tag == "body":
                    elem.set_attr("data-locale-v", pack_version)
                    break
            stamped_pages[page_key] = serialize_doc(doc)

        return {
            "pages": stamped_pages,
            "areas": stamped_areas,
            "revisions": stamped_revisions,
            "locale_packs": locale_packs,
            "string_count": len(tuples_list),
            "pack_version": pack_version,
        }

    def _stamp_doc(
        self,
        doc: _Doc,
        text_diffs: Dict[int, Dict[str, str]],
        seg_diffs: Dict[Tuple[int, int], Dict[str, str]],
        html_diffs: Dict[int, Dict[str, str]],
        attr_diffs: Dict[Tuple[int, str], Dict[str, str]],
        intern,
    ) -> None:
        for node in doc.children:
            if isinstance(node, _Elem):
                self._stamp_elem(node, text_diffs, seg_diffs, html_diffs, attr_diffs, intern)

    def _stamp_elem(
        self,
        elem: _Elem,
        text_diffs: Dict[int, Dict[str, str]],
        seg_diffs: Dict[Tuple[int, int], Dict[str, str]],
        html_diffs: Dict[int, Dict[str, str]],
        attr_diffs: Dict[Tuple[int, str], Dict[str, str]],
        intern,
    ) -> None:
        # Normalize locale-specific revision paths to the shared canonical location.
        for idx, (k, v) in enumerate(elem.attrs):
            if k == "data-revisions-path" and v:
                match = _REVISIONS_PATH_RE.match(v)
                if match:
                    elem.attrs[idx] = (k, f"assets/item-revisions/{match.group(1)}")

        eid = elem.elem_id
        attr_map = elem.attr_dict()
        ta_entries: List[str] = []
        for attr in LOCALIZABLE_ATTRS:
            diff_map = attr_diffs.get((eid, attr))
            if diff_map and attr in attr_map:
                tid = intern(attr_map[attr], diff_map)
                if tid is not None:
                    ta_entries.append(f"{attr}:{tid}")
        if ta_entries:
            elem.set_attr("data-ta", ",".join(ta_entries))

        if elem.tag in RAW_CONTAINER_TAGS:
            return

        if eid in html_diffs:
            tid = intern(serialize_children(elem.children), html_diffs[eid])
            if tid is not None:
                elem.set_attr("data-th", tid)
            return

        if eid in text_diffs:
            en_txt = "".join(c.text for c in elem.children if isinstance(c, _Text))
            tid = intern(en_txt, text_diffs[eid])
            if tid is not None:
                elem.set_attr("data-t", tid)
            return

        child_elems, segments = _direct_segments_and_elems(elem)
        if child_elems:
            # Stamp child elements recursively first
            for child in child_elems:
                self._stamp_elem(child, text_diffs, seg_diffs, html_diffs, attr_diffs, intern)
            # Rebuild children list wrapping any differing bare text segments in <span data-t="...">
            has_any_seg_diff = any((eid, s_idx) in seg_diffs for s_idx in range(len(segments)))
            if has_any_seg_diff:
                new_children: List[_Node] = []
                seg_idx = 0
                buf: List[_Node] = []

                def flush_buf(cur_idx: int) -> None:
                    if not buf:
                        return
                    seg_map = seg_diffs.get((eid, cur_idx))
                    seg_txt = "".join(n.text for n in buf if isinstance(n, _Text))
                    raw_nodes = [n for n in buf if isinstance(n, _Raw)]
                    if seg_map and seg_txt and not raw_nodes:
                        tid = intern(seg_txt, seg_map)
                        if tid is not None:
                            new_children.append(_Elem(
                                tag="span",
                                elem_id=-1,
                                attrs=[("data-t", tid)],
                                children=[_Text(seg_txt)],
                            ))
                            buf.clear()
                            return
                    new_children.extend(buf)
                    buf.clear()

                for ch in elem.children:
                    if isinstance(ch, _Elem):
                        flush_buf(seg_idx)
                        seg_idx += 1
                        new_children.append(ch)
                    else:
                        buf.append(ch)
                flush_buf(seg_idx)
                elem.children = new_children
