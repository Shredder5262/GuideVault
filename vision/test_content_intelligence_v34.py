import json
import pathlib
import subprocess
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import test_content_intelligence_v33 as v33
ci=v33.ci
page=v33.page

ROWS=[['CONTENTS',30,30,500,55],['8 Game Reviews',50,150,350,35],['16 Reader Letters',50,300,350,35],['24 News',50,450,350,35]]

class VisualDiscoveryTests(unittest.TestCase):
    def test_rank_includes_early_page_without_text(self):
        pages=[page(n) for n in range(1,16)]
        pages[1]=page(2,text='Order yours today! $39.95. Call 800-555-1212.')
        ids=ci.visual_toc_candidates(pages)
        self.assertIn(3,ids);self.assertNotIn(2,ids);self.assertLessEqual(len(ids),3)

    def test_visual_regions_scale_and_clip(self):
        result=dict(width=100,height=200,regions=[dict(text='Heading',x=10,y=20,width=30,height=40),dict(text='bad',x=120,y=1,width=20,height=5),dict(text='bad',x=0,y=0,width=-1,height=1)])
        self.assertEqual(ci.visual_toc_lines(result,[1000,1400],(500,0,1000,1400)),[['Heading',550,140,150,280]])

    def test_recovers_page_with_no_original_ocr_and_preserves_input(self):
        p=page(3);before=json.dumps(p)
        rows=ci.visual_contents([p],[dict(page=3,lines=ROWS)],'Example',1994,32)
        self.assertEqual({r['printed_start'] for r in rows if r['printed_start']},{8,16,24})
        self.assertTrue(all(r['recovery_engine']=='Florence-2 regional OCR' for r in rows));self.assertEqual(json.dumps(p),before)

    def test_advertisement_and_unstructured_list_do_not_become_contents(self):
        p=page(3,text='Order yours today! $39.95. Call 800-555-1212.')
        self.assertFalse(ci.visual_contents([p],[dict(page=3,lines=ROWS)],'Example',1994,32))
        rows=[['Coming soon',30,30,500,55],['8 Adventure',50,150,350,35],['16 Action',50,300,350,35],['24 Sports',50,450,350,35]]
        self.assertFalse(ci.visual_contents([page(3)],[dict(page=3,lines=rows)],'Example',1994,32))

    def test_report_integration_uses_visual_only_when_original_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=pathlib.Path(tmp);fp='a'*64;p=page(3)
            ci.save(out/'content-candidates.json',dict(source_fingerprint=fp,total_pages=32,label='Example',issue_year=1994,complete_discovery=True,candidates=[]))
            ci.save(out/'magazine-evidence.json',dict(source_fingerprint=fp,source_pages=[p]))
            ci.save(out/'visual-toc.json',dict(source_fingerprint=fp,status='recovered',pages=[dict(page=3,lines=ROWS)]))
            r=ci.unified_review(out)
            self.assertEqual({x['printed_start'] for x in r['printed_contents'] if x['printed_start']},{8,16,24})
            self.assertEqual(r['visual_toc']['status'],'recovered')
            self.assertNotIn('pages',r['visual_toc'])
            self.assertFalse(r['games'])

    def test_no_budget_does_not_start_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=pathlib.Path(tmp);fp='a'*64
            ci.save(out/'magazine-evidence.json',dict(source_fingerprint=fp,source_pages=[page(3)]))
            baseline=dict(source_fingerprint=fp,total_pages=32,label='Example',issue_year=1994)
            with patch.object(ci,'source_reader',side_effect=AssertionError('must not open image')):
                self.assertFalse(ci.targeted_visual_toc(SimpleNamespace(deadline=time.monotonic(),source=out/'unused.cbz'),out,baseline))
            self.assertEqual(ci.read(out/'visual-toc.json')['status'],'insufficient_budget')

    @unittest.skipIf(sys.platform=='win32','Linux container pipe selector integration')
    def test_stream_worker_checkpoints_and_stops_on_valid_toc(self):
        try: from PIL import Image
        except ImportError: self.skipTest('Pillow not installed in local test runtime')
        with tempfile.TemporaryDirectory() as tmp:
            out=pathlib.Path(tmp);fp='a'*64
            ci.save(out/'magazine-evidence.json',dict(source_fingerprint=fp,source_pages=[page(3)]))
            baseline=dict(source_fingerprint=fp,total_pages=32,label='Example',issue_year=1994)
            result=dict(width=1000,height=1400,regions=[dict(text=t,x=x,y=y,width=w,height=h) for t,x,y,w,h in ROWS])
            raw=json.dumps(dict(index=0,result=result));actual_popen=subprocess.Popen
            def launch(args,**kw):
                self.assertEqual(kw['env']['HF_HUB_OFFLINE'],'1')
                self.assertEqual(kw['env']['TRANSFORMERS_OFFLINE'],'1')
                return actual_popen([sys.executable,'-c',f'import time; print({raw!r},flush=True); time.sleep(20)'],**kw)
            with patch.object(ci,'source_reader',return_value=(lambda n:(Image.new('RGB',(1000,1400)),'page'),lambda:None)),patch('subprocess.Popen',side_effect=launch):
                self.assertTrue(ci.targeted_visual_toc(SimpleNamespace(deadline=time.monotonic()+90,source=out/'unused.cbz'),out,baseline))
            r=ci.read(out/'visual-toc.json');self.assertEqual(r['status'],'recovered');self.assertEqual(len(r['attempts']),1)

if __name__=='__main__':unittest.main()
