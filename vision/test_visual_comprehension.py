import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import content_intelligence as ci
import visual_comprehension as vc


def game(title, platform='', role='featured', evidence=None):
    return dict(title=title,platform=platform,role=role,evidence=evidence if evidence is not None else title)


def entry(heading, games=(), start=None, kind='Game Review', section='Reviews'):
    return dict(heading=heading,section=section,kind=kind,printed_start=start,printed_end=None,description='',evidence=heading,games=list(games))


def image_record(n, kind, entries=(), folios=(), publication=None):
    return dict(digital_page=n,kind=kind,printed_folios=list(folios),entries=list(entries),publication=publication or {})


def page(n):
    return dict(page=n,text='',layout_size=[100,100,'px'],layout_lines=[],cached_vision_lines=[])


class VisualComprehensionTests(unittest.TestCase):
    def test_configuration_is_opt_in(self):
        with patch.dict(os.environ,{},clear=True):self.assertIsNone(vc.configuration())
        with patch.dict(os.environ,{'GUIDEVAULT_VISUAL_COMPREHENSION':'1'},clear=True):
            with self.assertRaises(ValueError):vc.configuration()
        with patch.dict(os.environ,{'GUIDEVAULT_VISUAL_COMPREHENSION':'1','GUIDEVAULT_VISUAL_ENDPOINT':'http://example.test/v1/chat/completions','GUIDEVAULT_VISUAL_MODEL':'example','GUIDEVAULT_VISUAL_API_KEY':'secret'},clear=True):
            with self.assertRaises(ValueError):vc.configuration()

    def test_wrong_or_missing_page_id_and_bad_folio_rejected(self):
        for raw in ({'pages':[image_record(2,'contents')]},{'pages':[]},{'pages':[image_record(1,'editorial',folios=[None])]}, {'pages':[image_record(1,'other'),image_record(1,'other')]}):
            with self.assertRaises(ValueError):vc.validate(raw,[1],5)

    def test_ads_and_unsupported_game_quote_excluded(self):
        record=entry('Review',[game('Alien Racer',evidence='another game'),game('Moon Patrol')],3)
        result=vc.validate({'pages':[image_record(1,'advertisement',[record]),image_record(2,'contents',[record])]},[1,2],6)
        self.assertEqual(result[0]['entries'],[])
        self.assertEqual([g['title'] for g in result[1]['entries'][0]['games']],['Moon Patrol'])

    def test_short_publication_uses_direct_reading_without_toc(self):
        calls=[];snapshots=[]
        def transport(c,images,timeout):
            calls.extend(n for n,_ in images)
            return {'pages':[image_record(n,'editorial') for n,_ in images]}
        result=vc.inspect({'model':'mock','limit':12},lambda n:(object(),'page'),[page(n) for n in range(1,7)],[],lambda n:{'digital':None},time.monotonic()+30,snapshots.append,transport)
        self.assertEqual(calls,list(range(1,7)));self.assertEqual(result['uninspected_pages'],[]);self.assertEqual(result['toc_pages'],[])
        self.assertEqual(result['status'],'completed');self.assertEqual(snapshots[-1]['status'],'completed')

    def test_late_toc_drives_real_destination_and_bounds(self):
        calls=[]
        def transport(c,images,timeout):
            calls.extend(n for n,_ in images)
            return {'pages':[image_record(n,'contents',[entry('Moon Patrol',[game('Moon Patrol')],19)]) if n==13 else image_record(n,'other') for n,_ in images]}
        result=vc.inspect({'model':'mock','limit':6},lambda n:(object(),'page'),[page(n) for n in range(1,31)],[13],lambda n:{'digital':20},time.monotonic()+30,lambda x:None,transport)
        self.assertIn(13,calls);self.assertIn(20,calls);self.assertLessEqual(len(calls),6);self.assertEqual(result['toc_pages'],[13]);self.assertEqual(sorted(result['inspected_pages']+result['uninspected_pages']),list(range(1,31)))

    def test_failed_batch_retains_checkpoint_but_not_success(self):
        calls=[]
        def transport(c,images,timeout):
            if calls:raise ValueError('bad response')
            calls.append(1);return {'pages':[image_record(n,'other') for n,_ in images]}
        result=vc.inspect({'model':'mock','limit':6},lambda n:(object(),'page'),[page(n) for n in range(1,7)],[],lambda n:{'digital':None},time.monotonic()+30,lambda x:None,transport)
        self.assertEqual(result['status'],'failed');self.assertEqual(result['inspected_pages'],[1,2])

    def test_direct_review_resolves_only_actual_article_platform_and_keeps_metadata(self):
        data=[image_record(1,'cover',publication={'title':'Example','platforms':['Sega CD']}),image_record(2,'contents',[entry('Dragon’s Lair',[game('Dragon’s Lair','Sega CD')],5),entry('Review roundup',[game('Unknown Game','Sega CD')],6)]),image_record(3,'editorial',[entry('Dragon’s Lair',[game('Dragon’s Lair','Sega CD')],kind='Walkthrough')],folios=[3]),image_record(4,'editorial',[entry('Beowulf',[game('Beowulf','PS3')])]),image_record(5,'other',folios=[5]),image_record(6,'advertisement',[entry('Advertisement',[game('Advertised Game')])])]
        observations=vc.validate({'pages':data},list(range(1,7)),6)
        result=dict(status='completed',model='mock',inspected_pages=list(range(1,7)),uninspected_pages=[],toc_pages=[2],observations=observations,attempts=[])
        fp='b'*64;key='a'*64+'/'+fp
        with tempfile.TemporaryDirectory() as d:
            out=Path(d);catalog=out/'catalog.json';catalog.write_text(json.dumps([dict(id='cd',title='Dragon’s Lair',platform='Sega CD'),dict(id='nes',title='Dragon’s Lair',platform='Nintendo Entertainment System'),dict(id='psp',title='Beowulf',platform='Sony PSP')]),encoding='utf-8')
            opts=SimpleNamespace(source=Path('example.cbz'),deadline=time.monotonic()+60)
            with patch.object(vc,'inspect',return_value=result),patch.object(ci,'source_reader',return_value=(lambda n:None,lambda:None)),patch.object(ci,'footer_map',return_value=({},lambda n:{'digital':n,'method':'test','support':[]})),patch.object(ci,'spread_footer_anchors',return_value={}):
                report=ci.direct_visual_review(opts,out,[page(n) for n in range(1,7)],{'fingerprint':fp},'Example | 1 | 1995',1995,catalog,{'model':'mock','limit':12},key)
            self.assertEqual([g['game_id'] for g in report['games']],['cd'])
            self.assertEqual(report['games'][0]['coverage_pages'],[3])
            self.assertEqual(report['printed_contents'][0]['printed_start'],5)
            self.assertEqual(report['printed_contents'][0]['digital_start']['digital'],3)
            self.assertEqual(report['printed_contents'][0]['digital_start']['method'],'visual_article_title_observation')
            self.assertIn('Unknown Game',report['overview_discovery']['featuredGames'])
            self.assertNotIn('Advertised Game',report['overview_discovery']['featuredGames'])
            self.assertTrue(any(e['printed_title']=='Beowulf' and not e['viable_catalog_candidates'] for e in report['unresolved_evidence']))
            self.assertTrue(all(e['content_kind']=='Contents reference' for e in report['unresolved_evidence'] if e['digital_page']==2))
            self.assertEqual(ci.read(out/'magazine-review.json'),report)


if __name__=='__main__':unittest.main()
