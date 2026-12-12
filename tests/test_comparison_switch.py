import sys
import unittest
import tempfile
from unittest.mock import patch
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from cli.generate_wiki import add_comparison_links, run

class TestComparisonSwitch(unittest.TestCase):
    def test_nested_pages_and_missing_counterparts(self):
        def site(paths): return {'pages': [{'output_path': p, 'payload': {}} for p in paths]}
        retail = site(['index.html','items/example/index.html','mercenaries/removed/index.html'])
        bt = site(['index.html','items/example/index.html'])
        add_comparison_links(retail, bt)
        self.assertEqual(retail['pages'][1]['payload']['comparison_switch']['bt'], '../../compare-bt/items/example/index.html')
        self.assertEqual(bt['pages'][1]['payload']['comparison_switch']['retail'], '../../../items/example/index.html')
        self.assertEqual(retail['pages'][2]['payload']['comparison_switch']['bt'], '../../compare-bt/index.html')
        self.assertEqual(bt['pages'][0]['payload']['comparison_switch']['active'], 'bt')

    def test_dual_build_uses_shared_reports_and_distinct_baselines(self):
        from d2lib.wiki.analysis import AnalysisCounters

        with tempfile.TemporaryDirectory() as directory:
            output = str(Path(directory) / 'wiki')
            with patch('cli.generate_wiki.analyze_wiki_build') as analyze_mock, \
                 patch('cli.generate_wiki.project_wiki_site') as project_mock, \
                 patch('cli.generate_wiki.WikiPublisher') as publisher:
                analyze_mock.return_value.counters = AnalysisCounters(analysis_runs=1)
                project_mock.side_effect = [
                    {'pages': [{'output_path': 'index.html', 'payload': {}}]},
                    {'pages': [{'output_path': 'index.html', 'payload': {}}]},
                ]
                run('bk-items', 'skills', output, old_item_db_dir='retail-items',
                    retail_data_dir='retail-data', bt_item_db_dir=directory, bt_data_dir=directory)
                self.assertEqual(1, analyze_mock.call_count)
                ak = analyze_mock.call_args.kwargs
                self.assertEqual(ak['output_dir'], output)
                self.assertEqual(ak['old_item_db_dir'], 'retail-items')
                self.assertEqual(ak['retail_data_dir'], 'retail-data')
                self.assertEqual(ak['bt_item_db_dir'], directory)
                self.assertEqual(ak['bt_data_dir'], directory)
                self.assertEqual(ak['bt_old_label'], 'BTDiablo')
                self.assertEqual(2, project_mock.call_count)
                self.assertEqual('retail', project_mock.call_args_list[0].kwargs['baseline_key'])
                self.assertEqual('bt', project_mock.call_args_list[1].kwargs['baseline_key'])
                self.assertEqual([call.args[0] for call in publisher.call_args_list],
                                 [output, str(Path(output) / 'compare-bt')])
