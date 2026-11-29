import os
import sys
import json
import glob
import shutil
import argparse
from typing import Any, Dict, List
from d2lib.services import ItemComparisonService
from d2lib.exporters import HtmlReportExporter, JsonExporter
from d2lib.wiki.item_helpers import index_items_by_identity

_DB_FAMILY_MAP = {'uniques': 'unique', 'sets': 'set', 'runewords': 'runeword'}


def remove_stale_markdown_reports(report_dir: str) -> None:
    if not os.path.isdir(report_dir):
        return
    for root, _, files in os.walk(report_dir):
        for filename in files:
            if filename.lower().endswith(".md"):
                os.remove(os.path.join(root, filename))


def remove_stale_html_reports(report_dir: str) -> None:
    if not os.path.isdir(report_dir):
        return
    for sub in ("added", "modified", "removed"):
        sub_path = os.path.join(report_dir, sub)
        if os.path.isdir(sub_path):
            shutil.rmtree(sub_path)

def load_json_db_lists(db_dir: str) -> Dict[str, List[Dict[str, Any]]]:
    types: Dict[str, List[Dict[str, Any]]] = {'uniques': [], 'sets': [], 'runewords': []}
    for t in types:
        pattern = os.path.join(db_dir, t, "**", "*.json")
        for filepath in sorted(glob.glob(pattern, recursive=True)):
            try:
                with open(filepath, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    if isinstance(data, list):
                        types[t].extend(data)
                    elif isinstance(data, dict):
                        for v in data.values():
                            if isinstance(v, list):
                                types[t].extend(v)
                            else:
                                types[t].append(v)
            except Exception as e:
                print(f"Error loading {filepath}: {e}", file=sys.stderr)
    return types


def load_json_db(db_dir: str) -> Dict[str, Dict[str, Any]]:
    lists = load_json_db_lists(db_dir)
    return {
        t: index_items_by_identity(lists[t], _DB_FAMILY_MAP[t])
        for t in ('uniques', 'sets', 'runewords')
    }


def run(new_db_dir: str, old_db_dir: str, out_dir: str):
    remove_stale_markdown_reports(out_dir)
    remove_stale_html_reports(out_dir)

    print("Loading Item Databases...")
    bk_lists = load_json_db_lists(new_db_dir)
    bt_lists = load_json_db_lists(old_db_dir)
    bk_db = {
        t: index_items_by_identity(bk_lists[t], _DB_FAMILY_MAP[t], peer_entries=bt_lists[t])
        for t in ('uniques', 'sets', 'runewords')
    }
    bt_db = {
        t: index_items_by_identity(bt_lists[t], _DB_FAMILY_MAP[t], peer_entries=bk_lists[t])
        for t in ('uniques', 'sets', 'runewords')
    }

    service = ItemComparisonService()
    
    # We'll aggregate into a single ItemDiffDTO but keep track of counts for the summary
    combined_added = {}
    combined_removed = {}
    combined_modified = {}
    
    type_counts = {}

    for t in ['uniques', 'sets', 'runewords']:
        diff = service.compare_item_lists(bk_db[t], bt_db[t])
        combined_added.update(diff['added'])
        combined_removed.update(diff['removed'])
        combined_modified.update(diff['modified'])
        type_counts[t] = {
            'added': len(diff['added']),
            'removed': len(diff['removed']),
            'modified': len(diff['modified'])
        }

    combined_diff = {
        'added': combined_added,
        'removed': combined_removed,
        'modified': combined_modified
    }

    json_exporter = JsonExporter()
    json_exporter.export(
        {
            "schema": "bt-bkdiff.item-diff.v1",
            "type_counts": type_counts,
            "diff": combined_diff,
        },
        os.path.join(out_dir, "diff.json"),
    )

    html_exporter = HtmlReportExporter()
    html_exporter.export_item_diff(combined_diff, out_dir, type_counts=type_counts)

    print(f"Reports generated in {out_dir}")

def main() -> None:
    parser = argparse.ArgumentParser(description="Compare two exported item databases and generate JSON and HTML reports.")
    parser.add_argument("--new-db", default="../exports/item_db", help="Path to the new/target exported JSON item database")
    parser.add_argument("--old-db", default="../exports/item_db_bt", help="Path to the old/base exported JSON item database")
    parser.add_argument("--out", default="../output/item_diff_report", help="Output directory for generated diff reports")
    args = parser.parse_args()

    run(args.new_db, args.old_db, args.out)

if __name__ == "__main__":
    main()
