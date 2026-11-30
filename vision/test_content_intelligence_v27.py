import importlib.util
import pathlib
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('ci_v27', pathlib.Path(__file__).with_name('content_intelligence.py'))
ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)


def turboplay_contents():
    # Transcribed from the supplied screenshot; approximate pixel coordinates.
    rows = [
        ['TURBOPLAY', 56, 72, 190, 40],
        ['Welcome to the exciting world of the TurboGrafx-16', 292, 63, 420, 18],
        ['IN THIS ISSUE:', 326, 237, 150, 20],
        ['SUPER STRATEGIES', 319, 287, 180, 30],
        ['NEUTOPIA', 319, 337, 80, 22], ['4', 699, 344, 10, 15],
        ["You'll never get lost again with our maps", 319, 362, 250, 15],
        ['and expert advice!', 319, 377, 130, 15],
        ['SIDEARMS', 319, 410, 85, 20], ['14', 699, 417, 13, 15],
        ['Blast through all ten levels with our game', 319, 434, 245, 15],
        ['maps and battle tactics.', 319, 449, 170, 15],
        ['TURBOCHIP GAME REVIEWS', 319, 529, 220, 22], ['22', 699, 537, 13, 15],
        ['We look at R-Type, Ordyne, Cratermaze', 319, 555, 240, 15],
        ['and Vigilante.', 319, 570, 90, 15],
        ['TG-16 GAME PREVIEWS', 319, 634, 200, 22], ['24', 699, 640, 13, 15],
        ['First look at Splatterhouse, TV Sports:', 319, 659, 245, 15],
        ['Football and Devils Crush. Also Klax, Cyber', 319, 674, 260, 15],
        ['Core, Double Dungeons and Bloody Wolf.', 319, 689, 240, 15],
        ['TURBO TIPS', 319, 750, 100, 22], ['26', 699, 757, 13, 15],
        ['Video-game expert and record holder', 319, 776, 240, 15],
        ['Donn Nauert gives his winning game', 319, 792, 240, 15],
        ['strategies for some of your favorite TG-16 games.', 319, 808, 290, 15],
        ['SUBSCRIPTIONS', 91, 714, 110, 16], ['Name Address', 90, 735, 110, 15],
        ['All rights reserved. U.S. subscription: $9.95', 52, 947, 500, 12],
    ]
    return dict(page=2, text='\n'.join(r[0] for r in rows), layout_size=[807,1080], layout_lines=rows, cached_vision_lines=[])


class TocMastheadTests(unittest.TestCase):
    def test_masthead_and_numbered_editorial_blocks(self):
        p=turboplay_contents()
        self.assertFalse(ci.strong_promotion(p))
        entries=ci.printed_contents([p], 'TurboPlay | 001 | June 1990', 1990, 32)
        by_page={r['printed_start']:r for r in entries if r['printed_start']}
        self.assertEqual(set(by_page), {4,14,22,24,26})
        self.assertEqual(by_page[4]['heading'], 'NEUTOPIA')
        self.assertEqual(by_page[14]['heading'], 'SIDEARMS')
        self.assertEqual(by_page[4]['coverage_role'], 'Strategy guide')
        self.assertEqual(by_page[22]['coverage_role'], 'Game review')
        self.assertEqual(by_page[22]['section_role'], 'article')
        self.assertIn('Vigilante', by_page[22]['description_text'])
        self.assertEqual(by_page[24]['coverage_role'], 'Game preview')
        self.assertIn('Cyber Core', by_page[24]['description_text'])
        self.assertEqual(by_page[26]['coverage_role'], 'Strategy guide')

    def test_unmapped_toc_preserves_game_leads(self):
        titles=['Neutopia','Sidearms','R-Type','Ordyne','Cratermaze','Vigilante','Splatterhouse','TV Sports Football',"Devil's Crush",'Klax','Cyber Core','Double Dungeons','Bloody Wolf']
        with tempfile.TemporaryDirectory() as tmp:
            out=pathlib.Path(tmp); fp='a'*64
            ci.save(out/'content-candidates.json',dict(source_fingerprint=fp,total_pages=32,label='TurboPlay | 001 | June 1990',issue_year=1990,complete_discovery=True,candidates=[]))
            ci.save(out/'magazine-evidence.json',dict(source_fingerprint=fp,source_pages=[turboplay_contents()]))
            catalog=out/'catalog.json'
            ci.save(catalog,[dict(id=str(i),title=t,platform='NEC TurboGrafx-16') for i,t in enumerate(titles)])
            report=ci.unified_review(out,catalog_path=catalog)
            self.assertEqual({c['title'] for r in report['unresolved_evidence'] for c in r['viable_catalog_candidates']}, set(titles))
            self.assertEqual(report['games'],[])
            self.assertTrue(all(r['source_status']=='unverified_contents_pagination' for r in report['unresolved_evidence']))

    def test_mapped_toc_builds_editorial_game_leads(self):
        titles=['Neutopia','Sidearms','R-Type','Ordyne','Cratermaze','Vigilante','Splatterhouse','TV Sports Football',"Devil's Crush",'Klax','Cyber Core','Double Dungeons','Bloody Wolf']
        with tempfile.TemporaryDirectory() as tmp:
            out=pathlib.Path(tmp); fp='b'*64
            pages=[dict(page=n,text='',layout_size=[807,1080],layout_lines=[[f'{n} TurboPlay',50,1030,140,15]],cached_vision_lines=[]) for n in range(1,33)]
            pages[1]=turboplay_contents()
            ci.save(out/'content-candidates.json',dict(source_fingerprint=fp,total_pages=32,label='TurboPlay | 001 | June 1990',issue_year=1990,complete_discovery=True,candidates=[]))
            ci.save(out/'magazine-evidence.json',dict(source_fingerprint=fp,source_pages=pages))
            catalog=out/'catalog.json'
            ci.save(catalog,[dict(id=str(i),title=t,platform='NEC TurboGrafx-16') for i,t in enumerate(titles)])
            report=ci.unified_review(out,catalog_path=catalog)
            self.assertEqual({g['title'] for g in report['games']},set(titles))
            self.assertEqual(report['unresolved_evidence'],[])
            by_title={g['title']:g for g in report['games']}
            self.assertEqual(by_title['Neutopia']['coverage_pages'],[4])
            self.assertEqual(by_title['Sidearms']['coverage_pages'],[14])
            self.assertEqual(by_title['Vigilante']['coverage_pages'],[22])
            self.assertEqual(by_title['Cyber Core']['coverage_pages'],[24])

if __name__=='__main__': unittest.main()
