import pathlib
from functools import cached_property
import tempfile
import unittest
from fixture_support import require_fixture
import test_content_intelligence_v35 as v35
ci=v35.ci
ROOT=pathlib.Path(__file__).resolve().parents[1]
FIXTURE=ROOT/'vision/local-fixtures/total_saturn_003_ocr.json'
SATURN='Sega Saturn'
TITLES=['Blast Chamber','Blazing Dragons','Command & Conquer','Die Hard Trilogy','Earthworm Jim 2','Fighting Vipers','Mighty Hits','Soviet Strike','Spot Goes to Hollywood','Tempest 2000']

class NumberedContentsTests(unittest.TestCase):
    @cached_property
    def evidence(self):
        return ci.read(require_fixture(FIXTURE.name))

    @property
    def pages(self):
        return self.evidence['source_pages']
    def replay(self, extra=(), platform=SATURN, records=(), document_key=None, base_key=None):
        catalog=[dict(id=str(i),title=t,platform=SATURN) for i,t in enumerate(TITLES)]+list(extra)
        with tempfile.TemporaryDirectory() as temp:
            out=pathlib.Path(temp);fp=self.evidence['source_fingerprint']
            ci.save(out/'content-candidates.json',dict(source_fingerprint=fp,total_pages=69,label='Total Saturn | 3 | 1996',issue_year=1996,publication_platform_hint=platform,complete_discovery=True,candidates=[],document_key=base_key))
            ci.save(out/'magazine-evidence.json',self.evidence)
            ci.save(out/'catalog.json',catalog)
            ci.save(out/'review-queue.json',dict(source_fingerprint=fp,records=list(records)))
            report=ci.unified_review(out,document_key=document_key,catalog_path=out/'catalog.json')
            self.assertEqual(ci.read(out/'magazine-review.json'),report)
            return report
    def test_report_preserves_explicit_document_identity(self):
        fingerprint=self.evidence['source_fingerprint']
        document_key='a'*64+'/'+fingerprint
        report=self.replay(document_key=document_key)
        self.assertEqual(report['document_key'],document_key)
        self.assertEqual(report['source_fingerprint'],fingerprint)
        self.assertEqual(report['revision'],'unified-magazine-review-v1')
        self.assertTrue(report['complete_index_discovery'])
        self.assertEqual(len(report['games']),10)
    def test_report_preserves_fallback_document_identity(self):
        document_key='b'*64+'/'+self.evidence['source_fingerprint']
        report=self.replay(platform=None,base_key=document_key)
        self.assertEqual(report['document_key'],document_key)
    def test_report_without_document_identity_does_not_invent_one(self):
        self.assertIsNone(self.replay()['document_key'])
    def test_report_rejects_mismatched_fingerprint(self):
        with self.assertRaisesRegex(ValueError,'Document key does not match report fingerprint'):
            self.replay(document_key='a'*64+'/'+'b'*64)
    def test_actual_damaged_dotted_contents(self):
        rows=ci.printed_contents(self.pages,'Total Saturn',1996,69)
        self.assertEqual(len(rows),30)
        self.assertEqual(ci.toc_department_names(rows),['Previews','Reviews','Regulars'])
        self.assertTrue(all(r['contents_digital_page']==3 for r in rows))
        self.assertEqual(sum(r['printed_start'] is not None for r in rows),25)
        by={r['heading']:r for r in rows}
        self.assertEqual(by['Die Hard Trilogy']['digital_start']['digital'],12)
        self.assertEqual(by['Earthworm Jim 2']['digital_start']['digital'],54)
        self.assertIsNone(by['Breakpoint Tennis']['printed_start'])
        self.assertIsNone(by['Breakpoint Tennis']['digital_start']['digital'])
        self.assertEqual(by['Crimewave Guide']['coverage_role'],'Strategy guide')
        self.assertTrue(any(r.get('heading_unverified') for r in rows))
    def test_actual_catalog_replay_and_wrong_platforms(self):
        extra=[dict(id='wrong',title='Die Hard Trilogy',platform='Sony Playstation'),dict(id='wrong2',title='Earthworm Jim 2',platform='Sega Genesis'),dict(id='sequel',title='Soviet Strike 2',platform=SATURN),dict(id='short',title='Daytona USA',platform=SATURN),dict(id='base',title='Virtua Cop',platform=SATURN)]
        report=self.replay(extra);games={g['title']:g for g in report['games']}
        self.assertEqual(set(games),set(TITLES))
        self.assertTrue(all(g['platform']==SATURN for g in games.values()))
        self.assertEqual(report['overview_discovery']['featuredGames'],[])
        self.assertEqual(set(report['overview_discovery']['mentionedGames']),set(TITLES))
        self.assertEqual(report['publication_platform_hint'],SATURN)
        rows={r['heading']:r for r in report['printed_contents']}
        self.assertEqual(rows['Soviet Strike']['original_heading_ocr'],'Soviet Strikes')
        self.assertEqual(rows['Command & Conquer']['original_heading_ocr'],'Command and Conquer')
        self.assertEqual(rows['Mighty Hits']['digital_start']['digital'],55)
        self.assertFalse(any(g['game_id'] in ('wrong','wrong2','sequel','short','base') for g in report['games']))
    def test_dedicated_guide_is_featured_when_catalog_identity_exists(self):
        r=self.replay([dict(id='crimewave',title='Crimewave',platform=SATURN),dict(id='wrongcrime',title='Crimewave II',platform=SATURN)])
        self.assertEqual(r['overview_discovery']['featuredGames'],['Crimewave'])
        self.assertEqual(next(g for g in r['games'] if g['game_id']=='crimewave')['primary_digital_page'],58)
    def test_same_geometry_with_commercial_solicitation_is_not_contents(self):
        p=dict(self.pages[2],text=self.pages[2]['text']+'\nOrder yours today! Mail order. Credit card number:')
        self.assertFalse(ci.aligned_numbered_contents(p,69))
    def test_no_folio_offset_from_a_single_coincidental_title(self):
        p=self.pages[2];rows=ci.aligned_numbered_contents(p,69)
        for r in rows:r['digital_start']={'digital':None,'method':'unresolved','support':[]}
        ci.corroborate_numbered_offsets(rows,[self.pages[11]],69)
        self.assertTrue(all(r['digital_start']['digital'] is None for r in rows))
    def test_cross_platform_ordinary_word_retained_in_diagnostics(self):
        rec=dict(page=5,title_key='ice hockey',catalog_candidates=[dict(id='ice',title='Ice Hockey',platform='Atari 2600')],review_tier='priority_review',status='unverified_mention',heading_evidence=[],nearby_gameplay_text=[],kind_evidence=[],evidence=[dict(printed_title='ice hockey',source='ocr',quote='Do we have any ice hockey fans in the house?')])
        r=self.replay(records=[rec]);self.assertTrue(any(x.get('reason')=='unanchored_cross_platform_mention' and x.get('printed_title')=='ice hockey' for x in r['suppressed_evidence']))
        self.assertFalse(any(e.get('printed_title')=='ice hockey' for e in r['unresolved_evidence']))
    def test_backend_passes_primary_system_and_ui_displays_unverified_titles(self):
        cs=(ROOT/'src/Guidevault.Web/GuidevaultContentIntelligence.cs').read_text(encoding='utf-8')
        js=(ROOT/'src/Guidevault.Web/wwwroot/app.js').read_text(encoding='utf-8')
        self.assertIn('Environment["GUIDEVAULT_PUBLICATION_PLATFORM"] = item.PrimarySystem',cs)
        self.assertIn('Title needs OCR review',js)
        self.assertIn('original_heading_ocr',js)

if __name__=='__main__':unittest.main()
