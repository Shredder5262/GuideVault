import importlib.util
import pathlib
import tempfile
import unittest
from fixture_support import require_fixture

spec=importlib.util.spec_from_file_location('ci_v29',pathlib.Path(__file__).with_name('content_intelligence.py'))
ci=importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)
FIXTURE=pathlib.Path(__file__).parent/'local-fixtures'/'turboplay_001_ocr.json'
LABEL='TurboPlay | 001 | June/July 1990'

class RealOcrRegressionTests(unittest.TestCase):
    def setUp(self):
        self.evidence=ci.read(require_fixture(FIXTURE.name))
        self.pages=self.evidence['source_pages']

    def test_mixed_toc_from_actual_ocr(self):
        rows=ci.printed_contents(self.pages,LABEL,1990,32)
        by={r['heading']:r for r in rows}
        self.assertEqual(set(by),{'SUPER STRATEGIES','NEUTOPIA','SIDEARMS','TURBOCHIP GAME REVIEWS','TG-16 GAME PREVIEWS','TURBO TIPS'})
        self.assertEqual(by['SUPER STRATEGIES']['section_role'],'category')
        self.assertEqual(by['NEUTOPIA']['printed_start'],4)
        self.assertEqual(by['NEUTOPIA']['digital_start']['digital'],4)
        self.assertEqual(by['SIDEARMS']['digital_start']['digital'],14)
        self.assertEqual(by['TURBO TIPS']['digital_start']['digital'],26)
        self.assertIsNone(by['TURBOCHIP GAME REVIEWS']['printed_start'])
        self.assertIsNone(by['TG-16 GAME PREVIEWS']['printed_start'])

    def test_real_advertisements_are_not_toc(self):
        for n in (25,27,29):
            self.assertTrue(ci.strong_promotion(self.pages[n-1]),n)
            self.assertEqual(ci.mixed_contents_entries(self.pages[n-1],32),[])
        self.assertFalse(ci.strong_promotion(self.pages[2]))

    def test_real_ocr_with_small_catalog(self):
        titles=['Neutopia','Sidearms','R-Type','Ordyne','Cratermaze','Vigilante','Klax','Cyber Core','Double Dungeons',"Devil's Crush",'Bloody Wolf','Splatterhouse','TV Sports Football']
        cat=[dict(id=str(i),title=t,platform='NEC TurboGrafx-16') for i,t in enumerate(titles)]
        cat.extend([dict(id='arcade-r-type',title='R-Type',platform='Arcade'),dict(id='arcade-sidearms',title='Sidearms',platform='Arcade')])
        with tempfile.TemporaryDirectory() as tmp:
            out=pathlib.Path(tmp);fp=self.evidence['source_fingerprint']
            ci.save(out/'content-candidates.json',dict(source_fingerprint=fp,total_pages=32,label=LABEL,issue_year=1990,complete_discovery=True,candidates=[]))
            ci.save(out/'magazine-evidence.json',self.evidence)
            ci.save(out/'catalog.json',cat)
            report=ci.unified_review(out,catalog_path=out/'catalog.json')
            self.assertEqual(report['issue_platform_scope'],'NEC TurboGrafx-16')
            by={r['heading']:r for r in report['printed_contents']}
            self.assertEqual(by['TURBOCHIP GAME REVIEWS']['digital_start']['digital'],22)
            self.assertEqual(by['TG-16 GAME PREVIEWS']['digital_start']['digital'],24)
            self.assertIsNone(by['TG-16 GAME PREVIEWS']['printed_start'])
            games={g['title']:g for g in report['games']}
            for title,page in [('Neutopia',4),('Sidearms',14),('R-Type',22),('Ordyne',22),('Cratermaze',22),('Vigilante',22),('Klax',24),('Cyber Core',24),('Double Dungeons',24),("Devil's Crush",24)]:
                self.assertIn(title,games)
                self.assertIn(page,games[title]['coverage_pages'])
                self.assertEqual(games[title]['platform'],'NEC TurboGrafx-16')

if __name__=='__main__':unittest.main()
