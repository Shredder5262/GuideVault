import pathlib
from functools import cached_property
import tempfile
import time
import unittest
from fixture_support import require_fixture
import copy
import test_content_intelligence_v36 as v36
ci=v36.ci
ROOT=v36.ROOT
SATURN=v36.SATURN

class TargetedRowTests(unittest.TestCase):
    @cached_property
    def evidence(self):
        return ci.read(require_fixture(v36.FIXTURE.name))

    @cached_property
    def crop(self):
        return ci.read(require_fixture('total_saturn_003_row_recovery.json'))
    def replay(self, crop=True, extras=(), records=(), crop_override=None):
        catalog=[dict(id=str(i),title=t,platform=SATURN) for i,t in enumerate(v36.TITLES)]
        catalog += [dict(id='sat-'+t,title=t,platform=SATURN) for t in ['Reloaded','Return Fire','Hardcore 4x4','Tunnel B1','Virtua Cop 2','Casper','Guardian Heroes','The Horde','Virtua Fighter 2','Nights into Dreams']]
        catalog += [dict(id='break',title='Break Point',platform=SATURN,alternateTitles=['Breakpoint Tennis']),dict(id='crime',title='Crime Wave',platform=SATURN,alternateTitles=['Crimewave']),dict(id='daytona',title='Daytona USA: Championship Circuit Edition',platform=SATURN,alternateTitles=['Daytona USA CCE']),dict(id='night',title="Night Warriors: Darkstalkers' Revenge",platform=SATURN,alternateTitles=['Night Warriors'])]
        catalog += list(extras)
        with tempfile.TemporaryDirectory() as temp:
            out=pathlib.Path(temp);fp=self.evidence['source_fingerprint'];key='a'*64+'/'+fp
            ci.save(out/'content-candidates.json',dict(source_fingerprint=fp,total_pages=69,label='Total Saturn | 3 | 1996',issue_year=1996,publication_platform_hint=SATURN,complete_discovery=True,candidates=[]))
            ci.save(out/'magazine-evidence.json',self.evidence);ci.save(out/'catalog.json',catalog)
            ci.save(out/'review-queue.json',dict(source_fingerprint=fp,records=list(records)))
            if crop:ci.save(out/'toc-row-recovery.json',crop_override or self.crop)
            r=ci.unified_review(out,key,out/'catalog.json');self.assertEqual(r['document_key'],key);self.assertEqual(r['source_fingerprint'],fp)
            return r
    def test_actual_crop_replay_preserves_structure_and_recovers_missing_titles(self):
        r=self.replay(extras=[dict(id='wrong-virtua',title='Virtua Cop',platform=SATURN),dict(id='wrong-reloaded',title='Reloaded',platform='Sony Playstation')])
        rows=r['printed_contents'];self.assertEqual(len(rows),30)
        by={q['heading']:q for q in rows}
        for title,n in [('Reloaded',16),('Return Fire',22),('Tunnel B1',30),('Hardcore 4x4',42),('Virtua Cop 2',46),('Breakpoint Tennis',52),('Mini Tips',60)]:
            self.assertEqual(by[title]['digital_start']['digital'],n,title)
            self.assertFalse(by[title].get('heading_unverified'),title)
        self.assertEqual(by['Breakpoint Tennis']['printed_start'],52)
        self.assertEqual(by['Breakpoint Tennis']['printed_locator_recovery'],'targeted_row_ocr')
        self.assertEqual(by['Tunnel B1']['title_recovery'],'targeted_row_ocr_and_destination_title')
        self.assertEqual(r['overview_discovery']['featuredGames'],['Crime Wave'])
        self.assertEqual(len(r['games']),24)
        self.assertEqual(sum(any(e['evidence'].get('collection')=='printed_contents' for e in g['evidence']) for g in r['games']),19)
        self.assertTrue(all(g['platform']==SATURN for g in r['games']))
        self.assertFalse(any(g['game_id'].startswith('wrong-') for g in r['games']))
        for title in ['Casper','Guardian Heroes','The Horde','Virtua Fighter 2','Nights into Dreams','Break Point','Reloaded','Return Fire','Tunnel B1','Hardcore 4x4','Virtua Cop 2']:
            self.assertIn(title,r['overview_discovery']['mentionedGames'])
    def test_cached_ocr_without_image_recovers_prefix_only(self):
        r=self.replay(crop=False);rows={q['heading']:q for q in r['printed_contents']}
        self.assertIn('Reloaded',rows);self.assertFalse(rows['Reloaded']['heading_unverified'])
        self.assertNotIn('Return Fire',rows)
        self.assertIsNone(rows['Breakpoint Tennis']['printed_start'])
    def test_conflicting_crop_folio_is_not_used(self):
        crop=copy.deepcopy(self.crop)
        for q in crop['attempts']:
            if q.get('text','').startswith('Return Fire'):q['text']='Return Fire ........ 23'
        r=self.replay(crop_override=crop);self.assertFalse(any(q['heading']=='Return Fire' for q in r['printed_contents']))
        self.assertNotIn('Return Fire',r['overview_discovery']['mentionedGames'])
    def test_wrong_missing_locator_outside_neighbors_is_not_used(self):
        crop=copy.deepcopy(self.crop)
        for q in crop['attempts']:
            if q.get('text','').startswith('Breakpoint Tennis'):q['text']='Breakpoint Tennis ........ 12'
        r=self.replay(crop_override=crop);row=next(q for q in r['printed_contents'] if q['heading']=='Breakpoint Tennis')
        self.assertIsNone(row['printed_start']);self.assertIsNone(row['digital_start']['digital'])
    def test_row_reader_preserves_numerals(self):
        self.assertEqual(ci.toc_row_reading('Virtua Cop 2 .............- 46'),('Virtua Cop 2',46))
        self.assertEqual(ci.toc_row_reading('Breakpoint Tennis .........52'),('Breakpoint Tennis',52))
        self.assertIsNone(ci.toc_row_reading('Game 2'))
    def test_tip_subheading_does_not_promote_wrong_platform(self):
        r=self.replay(extras=[dict(id='bubble',title='Bubble Bobble',platform='Nintendo Game Boy')]);self.assertFalse(any(g['game_id']=='bubble' for g in r['games']))
    def test_duplicate_same_page_keeps_secondary_evidence(self):
        rec=dict(page=53,title_key='fighting vipers',catalog_candidates=[dict(id=str(v36.TITLES.index('Fighting Vipers')),title='Fighting Vipers',platform=SATURN)],review_tier='priority_review',status='unverified_mention',heading_evidence=[],nearby_gameplay_text=[],kind_evidence=[],evidence=[dict(printed_title='Fighting Vipers',source='layout_lines',quote='Fighting Vipers')])
        r=self.replay(records=[rec]);game=next(g for g in r['games'] if g['title']=='Fighting Vipers')
        self.assertTrue(any(e.get('source_ref',{}).get('file')=='review-queue.json' for e in game['evidence']))
        self.assertFalse(any(e['digital_page']==53 and ci.region_key(e['printed_title'])=='fighting vipers' for e in r['unresolved_evidence']))
    def test_budget_skips_crop_work(self):
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as temp:
            out=pathlib.Path(temp);baseline={'source_fingerprint':'abc','printed_contents':[{'numbered_structure':True,'section_role':'article','heading_unverified':True}]}
            r=ci.targeted_toc_rows(SimpleNamespace(deadline=time.monotonic()+1),out,baseline)
            self.assertEqual(r['status'],'insufficient_budget');self.assertEqual(r['attempts'],[])

if __name__=='__main__':unittest.main()
