import copy
import pathlib
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch
import recognition_benchmark as b
import test_content_intelligence_v38 as v38

ci=b.ci
FP='b'*64
KEY='a'*64+'/'+FP

class BenchmarkTests(unittest.TestCase):
    def case(self):
        rows=[dict(heading='Previews',section_role='category',contents_digital_page=3),dict(heading='Loaded',parent_heading='Previews',section_role='article',contents_digital_page=3,printed_start=16,digital_start={'digital':16})]
        report=dict(document_key=KEY,source_fingerprint=FP,complete_index_discovery=True,total_pages=3,label='Example',engine_revision=ci.REV,printed_contents=rows,structural_contents=copy.deepcopy(rows),games=[dict(title='Loaded',platform='Sega Saturn')])
        case=dict(schema=b.SCHEMA,document_key=KEY,partition='holdout',label='Example',engine_revision=ci.REV,report=report)
        truth=dict(b.truth_template(case),verified=True,verification_note='Checked printed contents',toc_pages=[3],categories=['Previews'],entries=[dict(section='Previews',title='Reloaded',printed_page=16,digital_page=16)],games=[dict(title='Reloaded',platform='Sega Saturn')])
        return case,truth
    def test_sequel_is_not_correct_even_with_same_page(self):
        case,truth=self.case();r=b.score(case,truth)
        self.assertEqual(r['final_recognition']['toc_pages']['recall'],1)
        self.assertEqual(r['final_recognition']['entry_titles']['correct'],0)
        self.assertEqual(r['game_matches']['false_positive'],1)
        self.assertEqual(r['game_matches']['missed'],1)
    def test_truth_is_not_predictions(self):
        case,truth=self.case();blank=b.truth_template(case)
        self.assertIsNone(blank['entries']);self.assertFalse(blank['verified'])
        with self.assertRaises(ValueError):b.score(case,blank)
        truth['games']=None; self.assertIsNone(b.score(case,truth)['game_matches'])
    def test_fingerprint_and_partition_are_checked(self):
        case,truth=self.case();truth['partition']='development'
        with self.assertRaises(ValueError):b.score(case,truth)
        truth['partition']='holdout';case['report']['source_fingerprint']='c'*64
        with self.assertRaises(ValueError):b.score(case,truth)
    def test_capture_uses_exact_published_report(self):
        case,_=self.case()
        with tempfile.TemporaryDirectory() as d:
            root=pathlib.Path(d);target=root/'content-intelligence-results/managed'/KEY;target.mkdir(parents=True)
            report=case['report'];ci.save(target/'magazine-review.json',report)
            run=target/'runs/one/gv-ci-catalog-test';run.mkdir(parents=True)
            ci.save(run/'magazine-review.json',report)
            ci.save(run/'magazine-evidence.json',dict(source_fingerprint=FP,total_pages=3,source_pages=[{'page':i} for i in range(1,4)]))
            ci.save(run/'toc-row-recovery.json',dict(source_fingerprint='c'*64,status='wrong'))
            actual=b.capture(root,KEY,'holdout');self.assertEqual(actual['evidence_provenance'],'matching_published_run');self.assertEqual(actual['diagnostics'],{})
            self.assertEqual(list(b.list_cases(root,'Example'))[0]['key'],KEY)
    def test_automatic_ocr_without_optional_vision(self):
        with tempfile.TemporaryDirectory() as d:
            out=pathlib.Path(d);a=SimpleNamespace(source=pathlib.Path('test.cbz'),reuse_report=None,visual=False)
            baseline=dict(source_fingerprint=FP,complete_index_discovery=True,printed_contents=[{'heading':'Unclear'}])
            def rows(a,out,baseline):
                r=dict(source_fingerprint=FP,status='completed',attempts=[{'status':'read'}]);ci.save(out/'toc-row-recovery.json',r);return r
            with patch.object(ci,'targeted_toc_rows',side_effect=rows) as worker,patch.object(ci,'targeted_visual_toc') as vision,patch.object(ci,'unified_review',return_value=baseline):
                r=ci.automatic_contents_recovery(a,out,KEY,None,baseline)
            worker.assert_called_once();vision.assert_not_called();self.assertEqual(r['toc_row_recovery']['status'],'completed');self.assertEqual(r['visual_toc']['status'],'not_requested')
    def test_no_source_has_explicit_skip(self):
        with tempfile.TemporaryDirectory() as d:
            r=ci.automatic_contents_recovery(SimpleNamespace(source=None,reuse_report=None,visual=False),pathlib.Path(d),KEY,None,dict(source_fingerprint=FP,complete_index_discovery=True,printed_contents=[]))
            self.assertEqual(r['toc_row_recovery']['status'],'source_unavailable')
    def test_real_ocr_crop_must_not_shorten_title(self):
        t=v38.TargetedRowTests();t.setUpClass();crop=copy.deepcopy(t.crop)
        for q in crop['attempts']:
            if q.get('text','').startswith('Reloaded'):q['text']='Loaded ........ 16'
        r=t.replay(extras=[dict(id='loaded',title='Loaded',platform='Sega Saturn')],crop_override=crop)
        row=next(q for q in r['printed_contents'] if q.get('printed_start')==16)
        self.assertEqual(row['heading'],'Reloaded');self.assertNotIn('loaded',{g['game_id'] for g in r['games']})
        self.assertNotEqual(row['heading'],next(q for q in r['structural_contents'] if q.get('printed_start')==16)['heading'])

if __name__=='__main__':unittest.main()
