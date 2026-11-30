import os
import argparse
import sys
import json
from typing import List, Dict, Optional, Tuple, Any
from d2lib.repository import D2Repository
from d2lib.services import ItemAnalyzerService
from d2lib.services.item_data import ItemDataService
from d2lib.services.resolver import load_property_groups
from d2lib.exporters import MarkdownExporter, JsonExporter
from d2lib.wiki.item_helpers import should_include_item

class ExportOrchestrator:
    def __init__(self, repo: D2Repository, analyzer: ItemAnalyzerService, exporter: MarkdownExporter, json_exporter: JsonExporter):
        self.repo = repo
        self.analyzer = analyzer
        self.exporter = exporter
        self.json_exporter = json_exporter

    def run_export(self, output_dir: str, export_format: str):
        # Clear only the active format's files so Markdown and JSON exports persist side by side.
        ext = "md" if export_format == "markdown" else "json"
        for sub in ["uniques", "sets", "runewords"]:
            sub_path = os.path.join(output_dir, sub)
            if os.path.isdir(sub_path):
                for root, _dirs, files in os.walk(sub_path):
                    for name in files:
                        if name.endswith("." + ext):
                            os.remove(os.path.join(root, name))

        # 1. Uniques
        unique_data: Dict[str, Dict[str, Tuple[str, List[Any]]]] = {}
        for row in self.repo.get_excel_table('uniqueitems'):
            if row.get('disabled') == '1': continue
            item = self.analyzer.analyze_unique(row)
            if not should_include_item(item, "unique"):
                continue
            top_group, granular_code, granular_label = self.analyzer.get_unique_export_groups(row)

            by_category = unique_data.setdefault(top_group or "other", {})
            if granular_code not in by_category:
                by_category[granular_code] = (granular_label, [])
            by_category[granular_code][1].append(item)

        for top, by_category in unique_data.items():
            for granular_code, (granular_label, items) in by_category.items():
                safe_name = granular_code.lower().replace(" ", "_").replace("/", "_")
                path = os.path.join(output_dir, "uniques", top.lower(), f"{safe_name}.{'md' if export_format == 'markdown' else 'json'}")
                if export_format == "markdown": self.exporter.export_item_db(items, f"Unique {granular_label}", path)
                else: self.json_exporter.export(items, path)

        # 2. Runewords
        rw_data: Dict[str, Dict[str, Tuple[str, List[Any]]]] = {}
        for row in self.repo.get_excel_table('runes'):
            if row.get('complete') != '1': continue
            rw = self.analyzer.analyze_runeword(row)
            if not should_include_item(rw, "runeword"):
                continue
            group, base_code, base_label = self.analyzer.get_runeword_export_group(row)
            by_base = rw_data.setdefault(group or "other", {})
            if base_code not in by_base:
                by_base[base_code] = (base_label, [])
            by_base[base_code][1].append(rw)

        for group, by_base in rw_data.items():
            for base_code, (base_label, rws) in by_base.items():
                filename = base_code.lower().replace(" ", "_").replace("/", "_")
                path = os.path.join(output_dir, "runewords", group.lower(), f"{filename}.{'md' if export_format == 'markdown' else 'json'}")
                if export_format == "markdown": self.exporter.export_runewords(rws, f"{base_label} Runewords", path)
                else: self.json_exporter.export(rws, path)

        # 3. Sets
        set_data = {"normal": {}, "expansion": {}}
        for row in self.repo.get_excel_table('setitems'):
            item = self.analyzer.analyze_set_item(row)
            if not should_include_item(item, "set"):
                continue
            is_expansion = item.get('is_expansion', False)
            group = "expansion" if is_expansion else "normal"
            
            if item['item_type'] not in set_data[group]:
                set_data[group][item['item_type']] = []
            set_data[group][item['item_type']].append(item)

        for group in set_data:
            for cat, items in set_data[group].items():
                filename = cat.lower().replace(" ", "_").replace("/", "_")
                path = os.path.join(output_dir, "sets", group, f"{filename}.{'md' if export_format == 'markdown' else 'json'}")
                if export_format == "markdown": self.exporter.export_item_db(items, f"Set {cat}", path)
                else: self.json_exporter.export(items, path)

        print(f"Export to {output_dir} complete.")

def run(mpq_path: str, output_dir: str, export_format: str, repo: Optional[D2Repository] = None, property_groups: Optional[List[Dict[str, str]]] = None):
    if not repo:
        repo = D2Repository(mpq_path)
    
    if property_groups is None:
        scripts_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        prop_groups_path = os.path.join(os.path.dirname(scripts_dir), "data", "propertygroups.txt")
        property_groups = load_property_groups(repo, prop_groups_path)
    
    item_data = ItemDataService(repo, property_groups)
    analyzer = ItemAnalyzerService(repo, item_data.resolver)
    
    orchestrator = ExportOrchestrator(repo, analyzer, MarkdownExporter(), JsonExporter())
    orchestrator.run_export(output_dir, export_format)

def main() -> None: 
    parser = argparse.ArgumentParser(description="Diablo II Item Analyzer (Refactored)")
    parser.add_argument("--mpq", default="../mods/BKDiablo/bkdiablo.mpq", help="Path to the MPQ data directory")
    parser.add_argument("--type", choices=["runeword", "unique", "export"], required=True, help="Item type to analyze or 'export' all")
    parser.add_argument("--name", help="Name of the item to search for")
    parser.add_argument("--out", default="../exports/item_db", help="Output directory for export")
    parser.add_argument("--format", choices=["markdown", "json"], default="markdown", help="Output format")
    
    args = parser.parse_args()
    
    if args.type == "export":
        run(args.mpq, args.out, args.format)
    elif args.type == "unique" and args.name:
        repo = D2Repository(args.mpq)
        scripts_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        prop_groups_path = os.path.join(os.path.dirname(scripts_dir), "data", "propertygroups.txt")
        item_data = ItemDataService(repo, load_property_groups(repo, prop_groups_path))
        analyzer = ItemAnalyzerService(repo, item_data.resolver)
        for row in repo.get_excel_table('uniqueitems'):
            if args.name.lower() in row.get('index', '').lower():
                analyzed = analyzer.analyze_unique(row)
                if args.format == "markdown":
                    print(f"### {analyzed['display_name']} ({analyzed['id']})\n" + "\n".join([f"  * {p['resolved_text']}" for p in analyzed['properties']]))
                else: print(json.dumps(analyzed, indent=2))
                return

if __name__ == "__main__":
    main()
