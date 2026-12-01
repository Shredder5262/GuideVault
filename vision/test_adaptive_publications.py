import unittest
from unittest.mock import patch
from types import SimpleNamespace
from pathlib import Path
import tempfile
import time
import content_intelligence as ci
import editorial_regions as er

FP='b'*64

def page(n, rows=(), text=''):
    return dict(page=n,layout_size=[1677,2200,'pixels'],layout_lines=list(rows),cached_vision_lines=[],text=text)

# Selected literal rows from the late, marker-free PSM contents export.
NAV=[['> Legacy of Kain',108,983,203,27],['> Xenogears',108,1018,157,28],['> Colony Wars 2',108,1053,202,28],['> Test Drive 5',108,1088,168,24],['> Tai Fu',108,1124,97,23],['> Cool Boarders 3',108,1264,218,24],['> FFVIII',108,1335,93,23],['> Metal Gear Solid',108,1441,230,23],['> pg. 112 <',731,1511,119,28],['> Link-Up >» pg. 134 ~',103,1810,748,29],['> Pause > pg. 135 ~',104,1846,747,28],['> Fan Art » pg. [39 ~',104,1881,747,28]]

class AdaptivePublicationsTests(unittest.TestCase):
    def test_late_navigation_retains_unmapped_game_titles(self):
        pages=[page(n) for n in range(1,161)]
        pages[12]=page(13,NAV)
        rows=er.discover(pages,len(pages))
        self.assertIn(('Xenogears',None),[(r['heading'],r['printed_start']) for r in rows])
        self.assertIn(('Link-Up',134),[(r['heading'],r['printed_start']) for r in rows])
        self.assertIn(('Fan Art',None),[(r['heading'],r['printed_start']) for r in rows])
        self.assertEqual({r['contents_digital_page'] for r in rows},{13})
        self.assertIn(13,ci.toc_recovery_candidates(pages))

    def test_unlabelled_index_is_not_contents(self):
        self.assertEqual(er.navigation_list(page(13,NAV[:8]),'layout_lines',160),[])
        self.assertEqual(er.navigation_list(page(13,[['Game '+str(n),100,n*30,180,25] for n in range(10,20)]),'layout_lines',160),[])

    def test_readable_short_publication_does_not_run_toc_recovery(self):
        pages=[page(n,text='A short editorial article describing a game and its controls. '*4) for n in range(1,7)]
        with tempfile.TemporaryDirectory() as d, patch.object(ci,'independent_layout_recovery') as a,patch.object(ci,'targeted_toc_recovery') as b,patch.object(ci,'targeted_visual_toc') as c:
            plan=ci.front_matter_discovery(SimpleNamespace(source=Path('short.cbz'),visual=True,deadline=time.monotonic()+120),Path(d),pages,FP,'Example',1987)
            for mock in (a,b,c):mock.assert_not_called()
            self.assertEqual(plan['mode'],'direct_short_publication')
            self.assertEqual(plan['selected_pages'],list(range(1,7)))
            self.assertEqual(ci.read(Path(d)/'front-matter.json')['status'],'direct_reading')

    def test_unreadable_short_publication_keeps_recovery(self):
        pages=[page(n) for n in range(1,7)]
        with tempfile.TemporaryDirectory() as d, patch.object(ci,'independent_layout_recovery',return_value=False) as a,patch.object(ci,'targeted_toc_recovery',return_value=False):
            plan=ci.front_matter_discovery(SimpleNamespace(source=Path('short.cbz'),visual=False,deadline=time.monotonic()+120),Path(d),pages,FP,'Example',1987)
            a.assert_called_once()
            self.assertEqual(plan['mode'],'full_fallback')

    def test_printed_platform_metadata_not_catalog_guess(self):
        # Actual Beowulf heading and adjacent metadata coordinates.
        rows=[['Beowulf',528,1206,188,38],['PS3 AVAILABLE: November 13 GENRE: Action',525,1259,355,30],['PUBLISHER: Ubisoft',525,1290,390,15],['PSP AVAILABLE: December 3',1000,1259,355,30]]
        p=page(60,rows)
        platform,evidence=ci.article_platform_hint({'title_key':'beowulf'},p)
        self.assertEqual(platform,'Sony Playstation 3')
        self.assertTrue(any('PS3 AVAILABLE' in e['quote'] for e in evidence))
        self.assertNotIn('Sony PSP',{e['platform'] for e in evidence})
        self.assertEqual(ci.bounded_platform_label(rows)[0],'Sony Playstation 3')

    def test_conflicting_platform_labels_remain_ambiguous(self):
        rows=[['Example Game',100,200,300,40],['PS3 GENRE: Action',100,250,300,30],['PSP AVAILABLE: July',100,285,300,30]]
        platform,evidence=ci.article_platform_hint({'title_key':'example game'},page(20,rows))
        self.assertIsNone(platform)
        self.assertEqual({e['platform'] for e in evidence},{'Sony Playstation 3','Sony PSP'})

if __name__=='__main__':unittest.main()
