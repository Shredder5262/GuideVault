import importlib.util
import pathlib
import tempfile
import unittest
from fixture_support import require_fixture

spec=importlib.util.spec_from_file_location('ci_v30',pathlib.Path(__file__).with_name('content_intelligence.py'))
ci=importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)
FIXTURE=pathlib.Path(__file__).parent/'local-fixtures'/'turboplay_001_ocr.json'

class TocReviewTests(unittest.TestCase):
    def replay(self, neutopia):
        ev=ci.read(require_fixture(FIXTURE.name))
        titles=['Sidearms','R-Type','Ordyne','Cratermaze','Vigilante','Klax','Cyber Core','Double Dungeons',"Devil's Crush",'Bloody Wolf','Splatterhouse','TV Sports Football']
        cat=[dict(id=str(i),title=t,platform='NEC TurboGrafx-16') for i,t in enumerate(titles)]+neutopia
        with tempfile.TemporaryDirectory() as tmp:
            out=pathlib.Path(tmp)
            ci.save(out/'content-candidates.json',dict(source_fingerprint=ev['source_fingerprint'],total_pages=32,label='TurboPlay | 001 | June/July 1990',issue_year=1990,complete_discovery=True,candidates=[]))
            ci.save(out/'magazine-evidence.json',ev)
            ci.save(out/'catalog.json',cat)
            return ci.unified_review(out,catalog_path=out/'catalog.json')
    def row(self, report, name='NEUTOPIA'):
        return next(r for r in report['printed_contents'] if r['heading']==name)
    def test_neutopia_regional_catalog_title_and_wrong_platform(self):
        r=self.replay([dict(id='correct',title='Neutopia (USA)',platform='NEC TurboGrafx-16'),dict(id='wrong',title='Neutopia',platform='Arcade')])
        self.assertEqual(self.row(r)['related_review_game_ids'],['correct'])
        g=next(g for g in r['games'] if g['game_id']=='correct')
        self.assertIn(4,g['coverage_pages'])
        self.assertFalse(any(g['game_id']=='wrong' for g in r['games']))
    def test_wrong_platform_remains_unresolved(self):
        r=self.replay([dict(id='wrong',title='Neutopia',platform='Arcade')])
        self.assertTrue(self.row(r)['match_needs_review'])
        self.assertFalse(any(g['game_id']=='wrong' for g in r['games']))
        u=next(u for u in r['unresolved_evidence'] if u['printed_title'].lower()=='neutopia')
        self.assertEqual(u['digital_page'],4)
        self.assertEqual(u['viable_catalog_candidates'],[])
        self.assertEqual(u['catalog_candidates'][0]['id'],'wrong')
    def test_missing_title_remains_visible(self):
        r=self.replay([])
        self.assertEqual(self.row(r)['match_review_reason'],'No catalog title found')
        self.assertTrue(any(u['printed_title'].lower()=='neutopia' and u['digital_page']==4 for u in r['unresolved_evidence']))
    def test_reconcile_preview_games_from_destination(self):
        r=self.replay([dict(id='correct',title='Neutopia',platform='NEC TurboGrafx-16')])
        row=self.row(r,'TG-16 GAME PREVIEWS')
        games={g['game_id']:g['title'] for g in r['games']}
        self.assertEqual({games[id] for id in row['related_review_game_ids']},{'Splatterhouse','TV Sports Football',"Devil's Crush",'Klax','Cyber Core','Double Dungeons','Bloody Wolf'})
    def test_no_sequel_number_stripping(self):
        r=self.replay([dict(id='sequel',title='Neutopia II (USA)',platform='NEC TurboGrafx-16')])
        self.assertTrue(self.row(r)['match_needs_review'])
        self.assertFalse(any(g['game_id']=='sequel' for g in r['games']))

if __name__=='__main__':unittest.main()
