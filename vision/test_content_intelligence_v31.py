import importlib.util
import pathlib
import tempfile
import unittest

ROOT=pathlib.Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('ci_v31',ROOT/'vision'/'content_intelligence.py')
ci=importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)


def page(n, text='', rows=()):
    return dict(page=n,text=text,layout_size=[1000,1400],layout_lines=list(rows),cached_vision_lines=[])


class EditorialEvidenceTests(unittest.TestCase):
    def test_retail_ad_with_ordering_and_price(self):
        p=page(6,'Order yours today! $39.95. Call 800-555-1212. The best action games.')
        self.assertEqual(ci.page_context(p)['kind'],'advertisement')

    def test_manufacturer_ad_with_legal_notice(self):
        p=page(8,'Experience the action like never before. Available now! All rights reserved.')
        self.assertTrue(ci.strong_promotion(p))

    def test_editorial_price_and_release_date_not_automatically_ad(self):
        p=page(8,'Available now for $39.95. We tested the game and found its controls accurate.')
        self.assertFalse(ci.strong_promotion(p))

    def test_local_ad_copy_not_classified_as_walkthrough(self):
        self.assertIsNone(ci.classify_region_article([['Order today for $49.95. Call 800-555-1212. Jump and shoot enemies through ten levels.']], 'unclassified'))

    def test_generic_long_copy_without_editorial_evidence(self):
        body='A fantastic new adventure awaits you. A colorful world filled with wonder will amaze you. This stunning release promises countless hours of excitement for everyone who loves a great adventure. Discover a whole new experience unlike anything you have ever seen.'
        self.assertIsNone(ci.classify_region_article([[body]],'unclassified'))

    def test_late_contents_with_spaced_heading(self):
        p=page(15,'T A B L E O F C O N T E N T S',[
            ['T A B L E O F C O N T E N T S',20,20,500,40],
            ['20  Adventure Island',20,100,400,35],
            ['24  Dragon Spirit',20,180,400,35],
        ])
        records=ci.printed_contents([page(i) for i in range(1,15)]+[p],'Example',1990,40)
        self.assertEqual({r['printed_start'] for r in records},{20,24})

    def test_indexed_fragment_with_neighbouring_tips_is_not_game_match(self):
        heading=['Crater Maze',40,100,300,40]
        body=['Press the button to unlock extra lives and enter the password.',40,160,800,20]
        game=dict(id='maze',title='Maze',platform='Atari 2600')
        record=dict(page=6,title_key='maze',catalog_candidates=[game],review_tier='priority_review',
                    status='unverified_mention',heading_evidence=[heading],
                    nearby_gameplay_text=[body[0]],kind_evidence=[dict(kind_hint='Passwords',quote=body[0])],
                    evidence=[dict(printed_title='Maze',source='ocr',quote=body[0])])
        with tempfile.TemporaryDirectory() as tmp:
            out=pathlib.Path(tmp);fp='a'*64
            ci.save(out/'content-candidates.json',dict(source_fingerprint=fp,total_pages=6,label='Example',issue_year=1990,complete_discovery=True,candidates=[]))
            ci.save(out/'magazine-evidence.json',dict(source_fingerprint=fp,source_pages=[page(6,heading[0]+'\n'+body[0],[heading,body])]))
            ci.save(out/'review-queue.json',dict(source_fingerprint=fp,records=[record]))
            report=ci.unified_review(out)
            self.assertFalse(report['games'])
            self.assertFalse(any(ci.substantive_kind(e['content_kind']) for e in report['unresolved_evidence']))

    def test_rejection_can_be_reconsidered_without_removing_evidence(self):
        js=(ROOT/'src/Guidevault.Web/wwwroot/app.js').read_text()
        body=js.split('function removeRejectedMatchInline',1)[1].split('async function rejectMatch',1)[0]
        self.assertNotIn('section.related_review_game_ids=',body)
        self.assertIn('Review rejected match:',js)
        self.assertIn('Reconfirm match',js)
        self.assertIn('showRejectedGames=true',js)

if __name__=='__main__':unittest.main()
