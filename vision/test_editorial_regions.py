import json
from functools import lru_cache
import pathlib
import tempfile
import time
import unittest
from fixture_support import require_fixture
from types import SimpleNamespace
import content_intelligence as ci
from editorial_regions import discover
from reading_plan import plan_reading

@lru_cache(maxsize=1)
def cases():
    return json.loads(require_fixture('editorial_region_cases.json').read_text(encoding='utf-8'))

def case(prefix):return next(c for c in cases() if c['label'].startswith(prefix))
def read(prefix):
    c=case(prefix);return discover(c['pages'],c['total'])
def pairs(rows):return {(r['heading'],r['printed_start']) for r in rows}

class EditorialRegionTests(unittest.TestCase):
    def test_stacked_columns_and_bounded_synopses(self):
        rows=read('Mega Play'); expected={('EDITORIAL',4),('MEGA MAIL',6),('HI-TECH SEGA',8),('MEGA TRICKS',10),('FROM JAPAN',14),('SEGA FEATURES',20),('MEGA PREVIEWS',33),('REVIEW CREW',40),('GAME OVER',46)}
        self.assertTrue(expected<=pairs(rows));by={r['printed_start']:r for r in rows}
        self.assertIn('Moonwalker; Columns; Super Monaco GP',by[10]['description_text'])
        self.assertIn('Arrow Flash',by[20]['description_text']);self.assertNotIn('Gaiares',by[20]['description_text'])
        self.assertIn('Star Cruiser',by[33]['description_text']);self.assertNotIn('Shadow Dancer',by[33]['description_text'])
    def test_continuation_and_staff_exclusion(self):
        rows=read('Nintendo Power');self.assertTrue({('HOWARD AND NESTER',46),('COUNSELORS’ CORNER',48),('CLASSIFIED INFORMATION',52),('NINTENDO POWER BOWL',64)}<=pairs(rows))
        self.assertEqual({r['contents_digital_page'] for r in rows},{6,7});self.assertEqual(len(rows),10)
        self.assertFalse(any('Publisher' in r['heading'] or 'rights' in r['heading'] for r in rows))
    def test_fused_staff_column_extracts_only_observed_editorial_block(self):
        rows=read('Super NES');self.assertEqual(pairs(rows),{('FUTURE PLAY',14),('SUPER NES TRICKS',22),('SUPER NES REVIEWS',60)})
        self.assertIn('AXELAY',rows[0]['description_text']);self.assertNotIn('Sendai',rows[0]['description_text'])
        self.assertEqual(ci.contents_section_platform('SUPER NES TRICKS'),'Super Nintendo Entertainment System')
    def test_florence_unlocated_headings_are_not_assigned_adjacent_folios(self):
        rows=read('Pure Nintendo');self.assertEqual(len(rows),7)
        self.assertTrue({('Renegade Kid Interview',None),('30S Conference Reactions',None),('Reviews',14),('Upcoming Releases',16)}<=pairs(rows))
    def test_no_marker_or_adjacent_validated_contents_no_regions(self):
        c=case('Nintendo Power');self.assertEqual(discover([c['pages'][1]],c['total']),[])
    def test_footer_only_empty_and_no_index_mutation(self):
        p=dict(page=2,layout_size=[100,100],layout_lines=[['CONTENTS',0,97,80,2]],cached_vision_lines=[])
        self.assertEqual(discover([p],40),[])
        c=case('Mega Play');before=json.dumps(c);discover(c['pages'],c['total']);self.assertEqual(json.dumps(c),before)
    def test_region_navigation_retains_unknown_sections(self):
        c=case('Mega Play');rows=ci.editorial_region_contents(c['pages'],c['label'],c['year'],c['total'],[])
        self.assertTrue(all('digital_start' in r for r in rows));plan=plan_reading(rows,c['total']);self.assertEqual(set(plan['selected_pages']),set(range(1,c['total']+1)))
    def test_conflicting_vision_does_not_replace_folio(self):
        r=read('Super NES')[0];fresh=dict(r,printed_start=19,description_text='Other content')
        self.assertEqual(ci.merge_editorial_region_vision([r],[fresh]),[r])
    def test_region_section_pages_prioritized_without_deferral(self):
        rows=[]
        for n,kind in [(14,'Game feature / article'),(21,'department'),(27,'Strategy guide'),(34,'department')]:
            rows.append(dict(heading=kind,contents_digital_page=3,printed_start=n,digital_start={'digital':n},section_role='article',coverage_role=kind,region_structure=True,department_heading=True))
        plan=plan_reading(rows,40);self.assertEqual(plan['selected_pages'][:10],list(range(1,11)));self.assertLess(plan['selected_pages'].index(28),plan['selected_pages'].index(11));self.assertEqual(plan['deferred_pages'],[])

if __name__=='__main__':unittest.main()
