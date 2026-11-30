import importlib.util
import pathlib
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('guidevault_ci_v26', pathlib.Path(__file__).with_name('content_intelligence.py'))
ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci)


def page(n, text='', rows=(), vision=()):
    return dict(page=n, text=text, layout_size=[1000, 1400], layout_lines=list(rows), cached_vision_lines=list(vision))


def manufacturer_ad():
    return page(3, 'The hottest video games. Only on the TurboGrafx-16 system.\nValis II\nYs Book I & II\nThe Library\nComing Soon!\nLargest 16-bit library and more to come.', vision=[['TurboGrafx-CD sold separately', 30, 800, 400, 22]])


class EditorialRelevanceTests(unittest.TestCase):
    def test_manufacturer_ad_combines_ocr_sources(self):
        p = manufacturer_ad()
        self.assertEqual(ci.page_context(p, 35)['kind'], 'advertisement')
        self.assertIn('sales or availability', ci.strong_promotion(p))

    def test_preview_language_is_not_enough_to_exclude_editorial(self):
        p = page(5, 'Coming soon: our preview of the next adventure. Available now in Japan. The game library continues to grow.')
        self.assertFalse(ci.strong_promotion(p))

    def test_alternative_contents_heading_and_flat_entries(self):
        p = page(2, 'In This Issue', [
            ['In This Issue', 20, 20, 300, 35],
            ['4  Valis II', 20, 100, 300, 22],
            ['8  Ys Book I & II', 20, 150, 300, 22],
        ])
        records = ci.printed_contents([p], 'Test Magazine', 1990, 32)
        articles = {r['heading']: r['section_role'] for r in records}
        self.assertEqual(articles.get('Valis II'), 'article')
        self.assertEqual(articles.get('Ys Book I & II'), 'article')
        self.assertTrue(ci.explicit_contents_heading(page(2, "What's Inside")))

    def test_contents_without_literal_masthead(self):
        p = page(2, '', [
            ['Features', 20, 20, 300, 40],
            ['4  Valis II', 20, 100, 300, 22],
            ['8  Ys Book I & II', 20, 150, 300, 22],
            ['Reviews', 20, 220, 300, 40],
            ['12  R-Type', 20, 300, 300, 22],
            ['16  Neutopia', 20, 350, 300, 22],
        ])
        records = ci.printed_contents([p], 'Test Magazine', 1990, 32)
        self.assertEqual({r['printed_start'] for r in records if r['printed_start']}, {4,8,12,16})

    def test_advertisement_not_contents_even_with_numbered_rows(self):
        p = manufacturer_ad()
        p['layout_lines'] = [['Contents', 20, 20, 300, 35], ['4  Valis II', 20, 100, 300, 22], ['8  Ys Book I & II', 20, 150, 300, 22]]
        self.assertEqual(ci.printed_contents([p], 'Test Magazine', 1990, 32), [])

    def test_advertisement_removed_from_review_but_preserved_in_audit(self):
        with tempfile.TemporaryDirectory() as directory:
            out = pathlib.Path(directory)
            fp = 'a'*64
            game = dict(id='valis', title='Valis II', platform='NEC TurboGrafx-CD')
            ci.save(out/'content-candidates.json', dict(source_fingerprint=fp, total_pages=3, label='Test Magazine', issue_year=1990, complete_discovery=True, candidates=[]))
            ci.save(out/'magazine-evidence.json', dict(source_fingerprint=fp, source_pages=[page(1), page(2), manufacturer_ad()]))
            ci.save(out/'profile-leads.json', dict(source_fingerprint=fp, profiles=[dict(digital_page=3, heading_text='Valis II', catalog_candidates=[game], platform_supported_catalog_candidates=[game], identity_status='platform_supported_unique')]))
            ci.save(out/'review-queue.json', dict(source_fingerprint=fp, records=[dict(page=3, title_key='valis ii', catalog_candidates=[game])]))
            report = ci.unified_review(out)
            self.assertEqual(report['games'], [])
            self.assertEqual(report['unresolved_evidence'], [])
            self.assertEqual(len([r for r in report['suppressed_evidence'] if r['reason']=='commercial_advertisement']), 2)


if __name__ == '__main__':
    unittest.main()
