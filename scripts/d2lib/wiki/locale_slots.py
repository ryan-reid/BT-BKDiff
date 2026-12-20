"""Collect resolved page values using the same template that renders the HTML."""

from typing import Any, NamedTuple

from jinja2 import Environment, nodes
from jinja2.visitor import NodeTransformer
from markupsafe import Markup


DIRECT_LOCALE_TEMPLATES = frozenset({
    "items_index.html",
    "sets_index.html",
    "runewords_index.html",
    "bases_index.html",
    "mercenaries_index.html",
    "mercenary.html",
    "mechanics.html",
    "bestiary_index.html",
    "areas_index.html",
    "drops_index.html",
    "drop_sources.html",
    "misc_index.html",
    "gems_runes_index.html",
    "classes_index.html",
    "class_compact.html",
    "class.html",
    "recipes_index.html",
    "recipes_crafting.html",
    "recipes_corruptions.html",
    "recipes_pierce.html",
    "recipes_reforge_upgrade.html",
    "recipes_materials.html",
    "recipes_all.html",
    "recipes_raw.html",
    "references_index.html",
    "reference_table.html",
    "affix_functions.html",
    "home.html",
    "patch_notes.html",
    "reports_index.html",
})
SlotKey = tuple[Any, ...]
SlotValues = dict[SlotKey, str]


class SlottedPage(NamedTuple):
    html: str | None
    values: SlotValues


def plain_locale_slot(value, *key, kind="text"):
    return value


class LocaleSlots:
    def __init__(self, *, primary: bool):
        self.primary = primary
        self.values: SlotValues = {}

    def __call__(self, value, *key, kind="text"):
        slot = (kind, *key)
        if slot in self.values:
            raise ValueError(f"Duplicate locale slot {slot!r}")
        if kind == "html" and not isinstance(value, Markup):
            raise ValueError(f"HTML locale slot {slot!r} must contain escaped markup")
        marker = f"\ue000wiki-locale-{len(self.values)}\ue001" if self.primary else ""
        self.values[slot] = str(value)
        return marker


class _KeepLocaleOutputs(NodeTransformer):
    # These macros contain slot declarations of their own. Other rendered
    # expressions and literal markup are irrelevant to the locale catalogs.
    _SLOT_CALLS = frozenset({"locale_slot", "item_history", "comparison_cell", "comparison_rows", "properties"})

    def visit_Output(self, node, *args, **kwargs):
        node.nodes = [
            part for part in node.nodes
            if isinstance(part, nodes.Call) and isinstance(part.node, nodes.Name)
            and part.node.name in self._SLOT_CALLS
        ]
        return node if node.nodes else None

    def visit_For(self, node, *args, **kwargs):
        self.generic_visit(node, *args, **kwargs)
        return node if node.body or node.else_ else None


class LocaleSlotEnvironment(Environment):
    def _parse(self, source, name, filename):
        return _KeepLocaleOutputs().visit(super()._parse(source, name, filename))


class _InlineLocaleValues(NodeTransformer):
    def visit_Call(self, node, *args, **kwargs):
        if isinstance(node.node, nodes.Name) and node.node.name == "locale_slot":
            return self.visit(node.args[0], *args, **kwargs)
        return self.generic_visit(node, *args, **kwargs)


class PlainLocaleEnvironment(Environment):
    def _parse(self, source, name, filename):
        return _InlineLocaleValues().visit(super()._parse(source, name, filename))
