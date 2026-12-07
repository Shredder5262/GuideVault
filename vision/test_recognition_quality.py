import json
import pathlib
import tempfile
import time
import unittest
from fixture_support import require_fixture
from types import SimpleNamespace
from unittest.mock import patch
import content_intelligence as ci
from editorial_regions import quality_gate

def load_case():
    return json.loads(require_fixture('quality_dreamcast.json').read_text(encoding='utf-8'))

class RecognitionQualityTests(unittest.TestCase):
    def test_real_fused_contents_are_quarantined(self):
        CASE=load_case()
        clean, quality=quality_gate(CASE['records'],CASE['pages'],CASE['total'])
        self.assertEqual(clean,[])
        self.assertEqual(len(quality['rejected_records']),10)
        self.assertEqual(quality['weak_pages'],[6])
        self.assertEqual(quality['continuation_candidates'],[7])

    def test_valid_title_words_and_unmapped_entries_survive(self):
        rows=[dict(heading='Production Line',printed_start=8,contents_digital_page=3),dict(heading='The Editor',printed_start=None,contents_digital_page=3)]
        clean,quality=quality_gate(rows,[],40)
        self.assertEqual(clean,rows)
        self.assertEqual(quality['status'],'structurally_clean')

    def test_clean_page_preserved_when_other_page_is_corrupted(self):
        CASE=load_case()
        good=dict(heading='Game Review',printed_start=16,contents_digital_page=5,region_structure=True)
        clean,quality=quality_gate([good,*CASE['records']],CASE['pages'],CASE['total'])
        self.assertEqual(clean,[good])
        self.assertEqual(quality['weak_pages'],[6])

    def test_quality_recovery_prioritized_even_with_existing_toc(self):
        CASE=load_case()
        pages=[dict(page=n,layout_lines=[],cached_vision_lines=[],text='') for n in range(1,126)]
        for p in CASE['pages']:pages[p['page']-1].update(p)
        with tempfile.TemporaryDirectory() as tmp, patch.object(ci,'printed_contents',return_value=CASE['records']),patch.object(ci,'editorial_region_contents',return_value=CASE['records']),patch.object(ci,'targeted_toc_recovery',return_value=False) as sparse,patch.object(ci,'independent_layout_recovery',return_value=False) as layout,patch.object(ci,'targeted_visual_toc',return_value=False) as visual:
            out=pathlib.Path(tmp)
            plan=ci.front_matter_discovery(SimpleNamespace(source=out/'example.cbz',visual=True,deadline=time.monotonic()+120),out,pages,'a'*64,CASE['label'],1999)
            for fn in (sparse,layout,visual):
                fn.assert_called_once();self.assertEqual(fn.call_args.args[0].quality_recovery_pages,[6,7])
            self.assertEqual(plan['deferred_pages'],[])
            report=ci.read(out/'front-matter.json')
            self.assertEqual(report['status'],'partial_quality')
            self.assertEqual(report['method'],'quality_rejected')
            self.assertEqual(report['records'],[])
            self.assertEqual(report['quality']['unresolved_pages'],[6,7])

if __name__=='__main__':unittest.main()
