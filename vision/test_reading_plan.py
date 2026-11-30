import json
import pathlib
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import content_intelligence as ci
from reading_plan import plan_reading
import recognition_benchmark as bench

FP='b'*64
KEY='a'*64+'/'+FP


def entry(heading,n,role='Game review',section='article',**extra):
    return dict(heading=heading,printed_start=n,contents_digital_page=3,
                section_role=section,coverage_role=role,digital_start={'digital':n,'method':'test','support':[]},locator_evidence=[heading],box=[10,10,60,10],source='layout_lines',**extra)


class ReadingPlanTests(unittest.TestCase):
    def test_selective_continuation_preserves_tips_and_unknown_tail(self):
        rows=[entry('First Game',12),entry('Second Game',17),entry('Third Game',20),entry('Tips and Cheats',25,'Strategy guide','department'),entry('Next Month',34,'department','department')]
        plan=plan_reading(rows,40)
        self.assertEqual(plan['deferred_pages'],[14,15,16,19,22,23,24])
        self.assertEqual(plan['selected_pages'][:10],list(range(1,11)))
        self.assertTrue(set(range(25,41))<=set(plan['selected_pages']))
        self.assertFalse(plan['exhaustive_page_search'])
        self.assertEqual(sorted(plan['selected_pages']+plan['deferred_pages']),list(range(1,41)))

    def test_no_contents_and_weak_mapping_are_full_fallback(self):
        for rows in ([],[entry('One',12),entry('Two',18)], [entry('One',12),entry('Two',18),entry('Three',24),entry('Four',30)]+[entry('Unmapped',None)]*4):
            plan=plan_reading(rows,40)
            self.assertEqual(plan['mode'],'full_fallback')
            self.assertEqual(set(plan['selected_pages']),set(range(1,41)))

    def test_unmapped_number_and_unknown_heading_are_not_skipped(self):
        rows=[entry('One',12),entry('Two',17),entry('Three',22,heading_unverified=True),entry('Four',27),entry('Five',32)]
        rows.append(dict(entry('Unmapped title',15),digital_start={'digital':None}))
        plan=plan_reading(rows,40)
        self.assertTrue(set(range(12,17))<=set(plan['selected_pages']))
        self.assertTrue(set(range(22,27))<=set(plan['selected_pages']))
        self.assertIn(19,plan['deferred_pages'])

    def test_generic_department_and_long_gap_are_deep(self):
        rows=[entry('Review round-up',12),entry('Named Game',16),entry('Other Game',28),entry('Main Feature',31,'Game feature / article'),entry('News',35,'department','department')]
        plan=plan_reading(rows,40)
        self.assertTrue(set(range(12,28))<=set(plan['selected_pages']))
        self.assertTrue(set(range(31,41))<=set(plan['selected_pages']))

    def test_actual_fixtures_keep_existing_opening_contents(self):
        directory=pathlib.Path(__file__).parent/'fixtures'
        for name,label,year in [('turboplay_001_ocr.json','TurboPlay | 001 | 1990',1990),('turboplay_014_ocr.json','TurboPlay | 014 | 1992',1992),('total_saturn_003_ocr.json','Total Saturn | 003 | 1996',1996)]:
            obj=json.loads((directory/name).read_text(encoding='utf-8'))
            pages=obj.get('source_pages',obj.get('pages'))
            with self.subTest(name=name),tempfile.TemporaryDirectory() as d:
                out=pathlib.Path(d)
                # Real indexed text and geometry; no source image OCR in this test.
                plan=ci.front_matter_discovery(SimpleNamespace(source=None,visual=False,deadline=time.monotonic()+120),out,pages,FP,label,year)
                front=ci.read(out/'front-matter.json')
                prior=ci.printed_contents(pages,label,year,len(pages))
                self.assertTrue(prior)
                self.assertEqual(front['records'],prior)
                self.assertIn(3,plan['contents_pages'])
                self.assertTrue(ci.read(out/'reading-plan.json')['source_fingerprint']==FP)

    def test_recovery_precedes_catalog_without_optional_florence(self):
        pages=[dict(page=n,text='',layout_lines=[],cached_vision_lines=[],layout_size=[100,100,'px']) for n in range(1,41)]
        rows=[entry('First Game',12),entry('Second Game',17),entry('Third Game',22),entry('Fourth Game',27)]
        with tempfile.TemporaryDirectory() as d:
            out=pathlib.Path(d)
            def layout(a,out,baseline):
                ci.save(out/'layout-discovery.json',dict(source_fingerprint=FP,status='recovered',records=rows));return True
            with patch.object(ci,'independent_layout_recovery',side_effect=layout),patch.object(ci,'targeted_toc_rows',return_value={}),patch.object(ci,'targeted_visual_toc') as visual:
                plan=ci.front_matter_discovery(SimpleNamespace(source=pathlib.Path('test.cbz'),visual=False,deadline=time.monotonic()+120),out,pages,FP,'Example',1997)
            visual.assert_not_called()
            self.assertEqual(ci.read(out/'front-matter.json')['method'],'independent_layout')
            self.assertEqual(plan['mode'],'toc_guided')

    def test_actual_discovery_obeys_plan_before_catalog_and_keeps_identity(self):
        import sys
        rows=[entry('First Game',12),entry('Second Game',17),entry('Third Game',22),entry('Fourth Game',27)]
        with tempfile.TemporaryDirectory() as d:
            root=pathlib.Path(d); idx=root/'index';idx.mkdir(); out=root/'output'
            ci.save(idx/'manifest.json',dict(fingerprint=FP,revision='v8.0-phase1',totalPages=40))
            for n in range(1,41):
                ci.save(idx/f'page-{n:06d}.json',dict(page=n,revision='v8.0-phase1',text='',width=100,height=100,units='px',lines=[]))
            catalog=root/'catalog.json';ci.save(catalog,[dict(id='game1',title='First Game',platform='Sega Saturn')])
            original_read=ci.read; original_scan=ci.scan_page; calls=[]; scanned=[]
            def read(path):
                if path==catalog:calls.append('catalog')
                return original_read(path)
            def printed(*args,**kwargs):
                calls.append('contents');return rows
            def scan(p,*args):
                scanned.append(p['page']);return original_scan(p,*args)
            args=['content_intelligence.py','--index-directory',str(idx),'--label','Example | 1 | 1997','--catalog',str(catalog),'--output',str(out),'--budget-seconds','120']
            with patch.object(sys,'argv',args),patch.object(ci,'read',side_effect=read),patch.object(ci,'printed_contents',side_effect=printed),patch.object(ci,'scan_page',side_effect=scan):
                directory=ci.discovery_main(SimpleNamespace(source=None,visual=False,reuse_report=None,deadline=time.monotonic()+120))
            self.assertLess(calls.index('contents'),calls.index('catalog'))
            plan=original_read(directory/'reading-plan.json')
            self.assertEqual(scanned,plan['selected_pages'])
            self.assertFalse(set(scanned)&set(plan['deferred_pages']))
            report=ci.unified_review(directory,KEY,catalog)
            self.assertFalse(report['complete_index_discovery'])
            self.assertTrue(report['complete_planned_discovery'])
            self.assertEqual(report['document_key'],KEY)
            bench.valid_report(report,KEY)

    def test_benchmark_accepts_completed_plan_and_rejects_missing_pages(self):
        plan=plan_reading([entry('One',12),entry('Two',17),entry('Three',22),entry('Four',27)],40)
        report=dict(document_key=KEY,source_fingerprint=FP,total_pages=40,complete_index_discovery=False,complete_planned_discovery=True,validated_index_pages=40,reading_plan=plan,searched_pages=plan['selected_pages'])
        bench.valid_report(report,KEY)
        with self.assertRaises(ValueError):bench.valid_report(dict(report,searched_pages=report['searched_pages'][:-1]),KEY)
        with self.assertRaises(ValueError):bench.valid_report(dict(report,complete_planned_discovery=False),KEY)
        with self.assertRaises(ValueError):bench.valid_report(dict(report,validated_index_pages=39),KEY)

if __name__=='__main__':unittest.main()
