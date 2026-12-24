"""Generated files that stay in local builds but are left out of the published site.

The generator writes these for audits, tests and the bk-wiki-researcher tools
(``output/wiki/data``); no page fetches them. ``tests/test_published_files.py`` checks
that no wiki asset or template references one, so pruning can't break a page.
"""

from __future__ import annotations

import os
from typing import List

AUDIT_ONLY_DATA_FILES = (
    "catalog.json",
    "history-summary.json",
    "item-history.json",
    "recipes-all.json",
    "recipes-crafting.json",
    "recipes-overview.json",
    "recipes-raw.json",
    "references-affixes.json",
    "references-affixes-by-function.json",
    "references-area-structure.json",
    "references-automagic.json",
    "references-automagic-by-function.json",
    "references-economy.json",
    "references-monster-specials.json",
    "references-raw-coverage.json",
    "references-raw-coverage-page.json",
    "references-skill-support.json",
    "references-states-shrines.json",
)


def prune_audit_files(site_dir: str) -> List[str]:
    """Delete audit-only data files from a built site (and its compare-bt copy)."""
    removed: List[str] = []
    for data_dir in (os.path.join(site_dir, "data"), os.path.join(site_dir, "compare-bt", "data")):
        for name in AUDIT_ONLY_DATA_FILES:
            path = os.path.join(data_dir, name)
            if os.path.isfile(path):
                os.remove(path)
                removed.append(os.path.relpath(path, site_dir).replace(os.sep, "/"))
    return removed
