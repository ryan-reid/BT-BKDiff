"""Regression tests for bk-wiki-researcher query_bk_data CLI."""

import json
from pathlib import Path
import sys
import tempfile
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

    def test_drops_areas_mercs_affixes_history_fixtures(self):
        with tempfile.TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            excel_dir = tdir / 'excel'
            wiki_dir = tdir / 'wiki'
            excel_dir.mkdir()
            wiki_dir.mkdir()

            (excel_dir / 'itemtypes.txt').write_text(
                'Code\tEquiv1\tEquiv2\tTreasureClass\tMaxSockets3\n'
                'weap\t\t\t0\t6\n'
                'bow\tweap\t\t1\t6\n'
                'abow\tbow\t\t1\t5\n',
                encoding='utf-8',
            )
            (excel_dir / 'weapons.txt').write_text(
                'code\tname\ttype\tlevel\tgemsockets\n'
                'amc\tGrand Matron Bow\tabow\t78\t5\n',
                encoding='utf-8',
            )
            (excel_dir / 'armor.txt').write_text('code\tname\ttype\tlevel\n', encoding='utf-8')
            (excel_dir / 'uniqueitems.txt').write_text('index\tcode\t*ItemName\tlvl\tlvl req\n', encoding='utf-8')
            (excel_dir / 'setitems.txt').write_text('index\titem\t*ItemName\tlvl\tlvl req\n', encoding='utf-8')

            (wiki_dir / 'drop-weights.json').write_text(
                json.dumps([
                    {
                        'id': 'unique-6lw',
                        'quality_label': 'Unique',
                        'base_code': '6lw',
                        'base_name': 'Hydra Bow',
                        'candidates': [{'id': 'Windforce', 'name': 'Windforce', 'chance_display': '88.9%', 'level': '80'}],
                    }
                ]),
                encoding='utf-8',
            )
            (wiki_dir / 'drop-sources.json').write_text(
                json.dumps({
                    'rows': [
                        {
                            'name': 'Act 5 (H) Bow A',
                            'level': '84',
                            'picks': '1',
                            'no_drop': '0',
                            'entries': [{'code': 'bow78', 'label': 'bow78', 'prob': '10'}],
                            'parents': [{'name': 'Baal (H)', 'prob': '1'}],
                            'monster_sources': [],
                            'superunique_sources': [],
                        },
                        {
                            'name': 'Baal (H)',
                            'level': '99',
                            'picks': '7',
                            'no_drop': '0',
                            'entries': [],
                            'parents': [],
                            'monster_sources': [],
                            'superunique_sources': [{'name': 'Baal', 'label': 'Hell'}],
                        },
                    ]
                }),
                encoding='utf-8',
            )
            (wiki_dir / 'areas-index.json').write_text(
                json.dumps([
                    {
                        'display_name': 'Chaos Sanctuary',
                        'internal_name': 'Chaos',
                        'level_id': 108,
                        'act_id': 3,
                        'act': 'Act 4',
                        'area_level': 88,
                        'monster_density': 1500,
                        'elite_avg': 8.0,
                        'possible_immunities': ['fire'],
                        'has_super_chest': False,
                        'super_chest_count': 0,
                        'farm_score': 92,
                        'search_text': 'Chaos Sanctuary Act 4',
                    },
                    {
                        'display_name': 'Low Zone',
                        'internal_name': 'Low',
                        'level_id': 2,
                        'act_id': 0,
                        'act': 'Act 1',
                        'area_level': 12,
                        'monster_density': 100,
                        'elite_avg': 1.0,
                        'possible_immunities': ['cold'],
                        'has_super_chest': True,
                        'super_chest_count': 2,
                        'farm_score': 20,
                        'search_text': 'Low Zone',
                    },
                ]),
                encoding='utf-8',
            )
            (wiki_dir / 'mercenaries.json').write_text(
                json.dumps({
                    'rows': [
                        {
                            'act': 3,
                            'name': 'Iron Wolf',
                            'canonical_group': 'Iron Wolf',
                            'variant': 'Lightning',
                            'difficulty': 'Insanity',
                            'difficulty_slug': 'hell',
                            'level': '79',
                            'status': 'changed',
                            'current': {
                                'HP': '1224',
                                'Defense': '907',
                                'ResistFire': '155',
                                'ResistCold': '155',
                                'ResistLightning': '155',
                                'ResistPoison': '155',
                                'Skill1': 'Static Field',
                                'Level1': '20',
                                'Chance1': '50',
                            },
                            'changed_fields': ['Level1'],
                        }
                    ]
                }),
                encoding='utf-8',
            )
            (wiki_dir / 'references-affixes-by-function.json').write_text(
                json.dumps({
                    'sections': [
                        {
                            'title': 'All Skill Levels',
                            'rows': [
                                {
                                    'kind': 'Prefix',
                                    'name': 'Archon',
                                    'level': '45',
                                    'roll_ranges': ['+2 to Bow and Crossbow Skills'],
                                    'item_types': {'bow': 'Bows (bow)'},
                                    'excludes': [],
                                    'can_roll_on_rares': True,
                                },
                                {
                                    'kind': 'Suffix',
                                    'name': 'Excluded',
                                    'level': '10',
                                    'roll_ranges': ['+1 Light Radius'],
                                    'item_types': {'bow': 'Bows (bow)'},
                                    'excludes': ['abow'],
                                    'can_roll_on_rares': False,
                                },
                            ],
                        }
                    ]
                }),
                encoding='utf-8',
            )
            (wiki_dir / 'items-index.json').write_text(
                json.dumps([{'title': 'Obsession', 'history': {'id': 'runeword:Runeword94'}}]),
                encoding='utf-8',
            )
            (wiki_dir / 'item-history.json').write_text(
                json.dumps({
                    'items': {
                        'runeword:Runeword94': {
                            'coverage': 'complete',
                            'events': [
                                {
                                    'date': '2026-09-06',
                                    'short_commit': '0abf893',
                                    'kind': 'changed',
                                    'changes': [{'field': 'allskills', 'before': '6', 'after': '7'}],
                                }
                            ],
                        }
                    }
                }),
                encoding='utf-8',
            )

            drops = q.query_drops(excel_dir, wiki_dir, 'amc', top=5)
            self.assertIn('bow78', drops['tc_tokens'])
            self.assertEqual(drops['sources'][0]['tc'], 'Act 5 (H) Bow A')
            self.assertIn('Baal (Hell)', drops['sources'][0]['superunique_sources'])

            areas = q.query_areas(wiki_dir, min_alvl=85, no_immune='cold')
            self.assertEqual([a['display_name'] for a in areas], ['Chaos Sanctuary'])

            mercs = q.query_mercs(wiki_dir, diff='hell', changed_only=True)
            self.assertEqual(len(mercs), 1)
            self.assertIn('Static Field(lv=20,ch=50%)', mercs[0]['skills'])

            affixes = q.query_affixes(excel_dir, wiki_dir, query='Bow', item_type='abow', rare_only=True)
            self.assertEqual([a['name'] for a in affixes], ['Archon'])

            hist = q.query_history(wiki_dir, 'Obsession')
            self.assertEqual(hist[0]['id'], 'runeword:Runeword94')
            self.assertIn('allskills: 6->7', hist[0]['events'][0]['changes'])


if __name__ == '__main__':
    unittest.main()
