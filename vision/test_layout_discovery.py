import copy
from functools import cached_property
import json
import pathlib
import tempfile
import unittest
from fixture_support import require_fixture
from types import SimpleNamespace
from unittest.mock import patch
import content_intelligence as ci
import layout_discovery as ld


class IndependentLayoutTests(unittest.TestCase):
    @cached_property
    def fixture(self):
        return json.loads(require_fixture('total_saturn_004_layout.json').read_text(encoding='utf-8'))

    @property
    def pages(self):
        return self.fixture['pages']

    @property
    def observations(self):
        return self.fixture['observations']

    @property
    def total(self):
        return self.fixture['total_pages']

    def test_actual_ocr_columns_and_page_evidence(self):
        rows=ld.validated_columns(self.observations)
        self.assertEqual(len(rows),77)
        actual=ld.corroborate(rows,self.pages,self.total)
        self.assertEqual(len(actual),77)
        self.assertGreaterEqual(sum(not r['heading_unverified'] for r in actual),50)
        for title,n in [('Actua Golf',8),('3D Lemmings',8),('Virtua Cop 2',63),('Virtua Fighter Kids',63),('Panzer Dragoon 2',42),('Panzer Dragoon',42)]:
            row=next(r for r in actual if r['heading']==title)
            self.assertEqual(row['printed_start'],n);self.assertEqual(row['digital_start']['digital'],n)
        self.assertTrue(all(r['source']=='independent_layout_ocr' for r in actual))

    def test_never_accept_isolated_page_or_unrelated_directory(self):
        self.assertEqual(ld.validated_columns(self.observations[:1]),[])
        rows=ld.validated_columns(self.observations)
        self.assertEqual(ld.corroborate(rows,[dict(page=p['page'],text='unrelated') for p in self.pages],self.total),[])

    def test_conflicting_offsets_rejected(self):
        rows=ld.validated_columns(self.observations)
        pages=[dict(page=p['page'],text=p['text']) for p in self.pages]
        by={p['page']:p for p in pages}
        for p in self.pages:
            if p['page']+1 in by:by[p['page']+1]['text']+='\n'+p['text']
        self.assertEqual(ld.corroborate(rows,pages,self.total),[])

    def test_ranking_independent_of_catalog(self):
        self.assertEqual(ld.candidate_pages(self.pages)[:2],[5,4])

    def test_worker_integrates_without_optional_vision(self):
        with tempfile.TemporaryDirectory() as d:
            out=pathlib.Path(d);fp='b'*64
            baseline=dict(source_fingerprint=fp,complete_index_discovery=True,printed_contents=[])
            a=SimpleNamespace(source=pathlib.Path('test.cbz'),reuse_report=None,visual=False)
            def discovery(a,out,baseline):
                ci.save(out/'layout-discovery.json',dict(source_fingerprint=fp,status='recovered',records=[{'heading':'Example'}],observations=[],attempts=[]));return True
            def row(a,out,baseline):
                r=dict(source_fingerprint=fp,status='not_needed',attempts=[]);ci.save(out/'toc-row-recovery.json',r);return r
            with patch.object(ci,'independent_layout_recovery',side_effect=discovery) as layout,patch.object(ci,'targeted_toc_recovery') as old,patch.object(ci,'targeted_visual_toc') as visual,patch.object(ci,'targeted_toc_rows',side_effect=row),patch.object(ci,'unified_review',return_value=dict(baseline,printed_contents=[{'heading':'Example'}])):
                report=ci.automatic_contents_recovery(a,out,None,None,baseline)
            layout.assert_called_once();old.assert_not_called();visual.assert_not_called();self.assertEqual(report['layout_discovery']['status'],'recovered')

    def test_unified_review_retains_report_identity_and_structural_rows(self):
        rows=ld.corroborate(ld.validated_columns(self.observations),self.pages,self.total)
        fp='b'*64;key='a'*64+'/'+fp
        catalog=[dict(id=str(i),title=r['heading'],platform='Sega Saturn') for i,r in enumerate(rows) if not r['heading_unverified']]
        with tempfile.TemporaryDirectory() as d:
            out=pathlib.Path(d)
            ci.save(out/'content-candidates.json',dict(source_fingerprint=fp,total_pages=self.total,label='Example | 004 | 1997',issue_year=1997,publication_platform_hint='Sega Saturn',complete_discovery=True,candidates=[]))
            ci.save(out/'magazine-evidence.json',dict(source_fingerprint=fp,total_pages=self.total,source_pages=self.pages))
            ci.save(out/'layout-discovery.json',dict(source_fingerprint=fp,status='recovered',records=rows))
            ci.save(out/'catalog.json',catalog)
            r=ci.unified_review(out,key,out/'catalog.json')
            self.assertEqual(r['document_key'],key);self.assertEqual(len(r['structural_contents']),77)
            self.assertEqual(len(r['printed_contents']),77);self.assertGreaterEqual(len(r['games']),50)
            self.assertEqual(r['overview_discovery']['featuredGames'],[])

    def test_repeated_folios_not_deduplicated(self):
        rows=ld.validated_columns(self.observations)
        self.assertGreater(sum(r['printed_start']==42 for r in rows),1)

if __name__=='__main__':unittest.main()
