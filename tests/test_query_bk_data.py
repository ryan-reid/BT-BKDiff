"""Regression tests for bk-wiki-researcher query_bk_data CLI."""

from pathlib import Path
import sys
import unittest

SCRIPT_DIR = Path(__file__).resolve().parents[1] / '.agents' / 'skills' / 'bk-wiki-researcher' / 'scripts'
sys.path.insert(0, str(SCRIPT_DIR))

import query_bk_data as q  # noqa: E402


EXCEL = Path(__file__).resolve().parents[1] / 'mods' / 'BKDiablo' / 'bkdiablo.mpq' / 'data' / 'global' / 'excel'
WIKI_DATA = Path(__file__).resolve().parents[1] / 'output' / 'wiki' / 'data'


class QueryBkDataTests(unittest.TestCase):
    def test_skills_bowazon_and_permanent_sorc_buff(self):
        ama_bows = q.query_skills(EXCEL, charclass='ama', tree=0)
        names = {s['name'] for s in ama_bows}
        self.assertTrue({'Magic Arrow', 'Multiple Shot', 'Strafe', 'Freezing Arrow'} <= names)
        ts = q.query_skills(EXCEL, charclass='sor', name='Thunder Storm')
        self.assertEqual(len(ts), 1)
        self.assertTrue(ts[0]['permanent_buff'])

    def test_runewords_resolve_families_and_bk_mods(self):
        obsession = q.query_runewords(EXCEL, name='Obsession')
        self.assertEqual(obsession[0]['sockets'], 6)
        self.assertIn('allskills(7)', obsession[0]['mods'])
        lw = q.query_runewords(EXCEL, name='Last Wish')
        self.assertTrue(any(m.startswith('rep-dur(') for m in lw[0]['mods']))
        miss = {r['name'] for r in q.query_runewords(EXCEL, base_type='abow')}
        self.assertTrue({'Faith', 'Mist', 'Brand', 'Ice'} <= miss)

    def test_bases_show_bk_caps_and_automagic(self):
        uuc = q.query_bases(EXCEL, code='uuc')
        self.assertEqual(len(uuc), 1)
        self.assertEqual(uuc[0]['cap'], 4)
        self.assertEqual(uuc[0]['reqstr'], 77)
        archon = q.query_bases(EXCEL, code='6ws')
        self.assertEqual(archon[0]['cap'], 6)
        self.assertTrue(any('cast2(65-65)' in a for a in archon[0]['automagic']))

    def test_items_and_recipes(self):
        wf = q.query_items(EXCEL, WIKI_DATA, name='Windforce', kind='unique')
        self.assertEqual(len(wf), 1)
        self.assertEqual(wf[0]['base_code'], '6lw')
        sup_sock = q.query_recipes(EXCEL, WIKI_DATA, query='Socketed')
        self.assertTrue(sup_sock)


if __name__ == '__main__':
    unittest.main()
