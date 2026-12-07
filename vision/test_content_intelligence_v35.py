import pathlib
from functools import cached_property
import tempfile
import unittest
from fixture_support import require_fixture
import test_content_intelligence_v34 as v34
ci=v34.ci
FIXTURE=pathlib.Path(__file__).parent/'local-fixtures'/'turboplay_014_ocr.json'
DEPARTMENTS=['TURBOMAIL','TURBONEWS','TOKYO TOY SHOW 1992','TURBOTIPS','CLOSER LOOK','GAMES AROUND THE WORLD','COMING SOON','CONTEST PAGE']
CAT=[('Shapeshifter','NEC TurboGrafx-CD'),('Order of the Griffon','NEC TurboGrafx-16'),('Dead Moon','NEC TurboGrafx-16'),("Jackie Chan’s Action Kung Fu",'NEC TurboGrafx-16'),('Splash Lake','NEC TurboGrafx-CD'),('It Came From the Desert','NEC TurboGrafx-CD'),("Yo' Bro",'NEC TurboGrafx-16'),('Blazing Lazers','NEC TurboGrafx-16')]

class EditorialStructureTests(unittest.TestCase):
    @cached_property
    def evidence(self):
        return ci.read(require_fixture(FIXTURE.name))

    @property
    def pages(self):
        return self.evidence['source_pages']
    def replay(self, extra=()):
        cat=[dict(id=str(i),title=t,platform=p) for i,(t,p) in enumerate(CAT)]+list(extra)
        with tempfile.TemporaryDirectory() as tmp:
            out=pathlib.Path(tmp);ci.save(out/'content-candidates.json',dict(source_fingerprint=self.evidence['source_fingerprint'],total_pages=33,label='TurboPlay | 014 | 1992',issue_year=1992,complete_discovery=True,candidates=[]));ci.save(out/'magazine-evidence.json',self.evidence);ci.save(out/'catalog.json',cat)
            return ci.unified_review(out,catalog_path=out/'catalog.json')
    def test_actual_issue_014_unnumbered_contents(self):
        rows=ci.printed_contents(self.pages,'TurboPlay',1992,33)
        self.assertEqual([r['heading'] for r in rows],DEPARTMENTS)
        self.assertTrue(all(r['contents_digital_page']==3 and r['printed_start'] is None for r in rows))
        self.assertEqual(ci.toc_department_names(rows),DEPARTMENTS)
    def test_real_advertisements_not_contents_candidates(self):
        self.assertFalse(ci.strong_promotion(self.pages[2]))
        for n in (5,6,7,8,9):
            with self.subTest(page=n):self.assertTrue(ci.strong_promotion(self.pages[n-1]));self.assertFalse(ci.editorial_digest_entries(self.pages[n-1]))
        self.assertEqual(ci.toc_recovery_candidates(self.pages)[0],3)
        self.assertNotIn(9,ci.visual_toc_candidates(self.pages))
    def test_separate_article_pages_and_coverage_tiers(self):
        r=self.replay();rows={x['heading']:x for x in r['printed_contents']};games={g['title']:g for g in r['games']}
        self.assertEqual(r['overview_discovery']['sectionsAndDepartments'],DEPARTMENTS)
        self.assertEqual(r['overview_discovery']['featuredGames'],[])
        self.assertEqual(len(r['overview_discovery']['mentionedGames']),7)
        self.assertEqual(rows['TURBOTIPS']['digital_start']['digital'],15)
        self.assertEqual(rows['CLOSER LOOK']['digital_start']['digital'],16)
        self.assertEqual([m['digital_page'] for m in rows['CLOSER LOOK']['game_mentions']],[16,17,18,19,20])
        self.assertEqual(games['Splash Lake']['digital_pages'],[20])
        self.assertTrue(all(x['printed_start'] is None for x in rows.values()))
        self.assertTrue(any(u['printed_title'].replace('’',"'")=="Yo' Bro" for u in r['unresolved_evidence']))
    def test_platform_conflict_and_no_sequel_substitution(self):
        r=self.replay([dict(id='wrong',title='Shapeshifter',platform='NEC TurboGrafx-16'),dict(id='wrong2',title='Dead Moon',platform='Arcade'),dict(id='sequel',title='Dead Moon II',platform='NEC TurboGrafx-16')]);ids={g['game_id'] for g in r['games']}
        self.assertTrue({'0','2'}<=ids);self.assertFalse({'wrong','wrong2','sequel'}&ids)
    def test_same_layout_without_imprint_is_not_a_toc(self):
        p=dict(self.pages[2],text='A game catalog without publication information.')
        self.assertFalse(ci.editorial_digest_entries(p))
    def test_department_titles_not_hardcoded(self):
        p=dict(self.pages[2]);new=['LETTERS DESK','HARDWARE CORNER','SPECIAL REPORT','CHEAT DESK','RATING ROOM','WORLD REPORT','RELEASE CALENDAR','READER CHALLENGE'];p['layout_lines']=[[dict(zip(DEPARTMENTS,new)).get(r[0],r[0]),*r[1:]] for r in p['layout_lines']]
        self.assertEqual([r['heading'] for r in ci.editorial_digest_entries(p)],new)

if __name__=='__main__':unittest.main()
