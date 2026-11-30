import unittest
import pathlib
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
import time
import test_content_intelligence_v30 as v30
ci=v30.ci
ROOT=pathlib.Path(__file__).resolve().parents[1]


def page(n, rows=(), text=None):
    return dict(page=n,layout_size=[1000,1400],layout_lines=list(rows),cached_vision_lines=[],text=text if text is not None else '\n'.join(r[0] for r in rows))


class TocDepartmentsTests(unittest.TestCase):
    def test_actual_turboplay_departments(self):
        r=v30.TocReviewTests().replay([dict(id='neutopia',title='Neutopia',platform='NEC TurboGrafx-16')])
        self.assertEqual(r['overview_discovery']['sectionsAndDepartments'],['SUPER STRATEGIES','TURBOCHIP GAME REVIEWS','TG-16 GAME PREVIEWS','TURBO TIPS'])
        self.assertEqual(r['overview_discovery']['featuredGames'],['Neutopia','Sidearms'])

    def test_nested_articles_not_departments_and_dedupe(self):
        rows=[dict(heading='Features',section_role='category'),dict(heading='Doom',section_role='article',parent_heading='Features'),dict(heading='Myst',section_role='article'),dict(heading='Game Reviews',section_role='article'),dict(heading='GAME REVIEWS',section_role='article'),dict(heading='Letters to the Editor',section_role='department')]
        self.assertEqual(ci.toc_department_names(rows),['Features','Game Reviews','Letters to the Editor'])

    def test_compact_numbered_entries_with_damaged_box_punctuation(self):
        p=page(3,[['IN THIS EDITION',20,20,500,40],['News 8]',50,120,105,30],['Game Reviews 16 |',50,210,180,30],['Reader Letters 32]',50,300,180,30]])
        rows=ci.printed_contents([p],'Example',1994,60)
        self.assertEqual({r['printed_start'] for r in rows if r['printed_start']},{8,16,32})
        self.assertEqual(set(ci.toc_department_names(rows)),{'News','Game Reviews','Reader Letters'})

    def test_compact_rows_without_contents_do_not_create_toc(self):
        p=page(3,[['Coming soon',20,20,500,40],['Adventure 8',50,120,105,30],['Game 16',50,210,180,30],['Action 32',50,300,180,30]])
        self.assertEqual(ci.printed_contents([p],'Example',1994,60),[])

    def test_recovery_uses_alternate_lines_without_mutating_page(self):
        p=page(3,[['In this issue',20,20,500,40],['garbled',50,120,105,30]])
        old=p['layout_lines'][:]
        alternate=[['Contents',20,20,500,40],['8 Game Reviews',50,120,250,30],['16 Reader Letters',50,210,250,30],['32 News',50,300,250,30]]
        self.assertEqual(ci.printed_contents([p],'Example',1994,60),[])
        r=ci.contents_with_recovery([p],[dict(page=3,lines=alternate)],'Example',1994,60)
        self.assertEqual({x['printed_start'] for x in r if x['printed_start']},{8,16,32})
        self.assertTrue(all(x.get('recovery_engine') for x in r if x['printed_start']))
        self.assertEqual(p['layout_lines'],old)
        self.assertEqual(p['cached_vision_lines'],[])

    def test_recovery_rank_is_bounded_and_skips_commercial_pages(self):
        pages=[page(n) for n in range(1,18)]
        pages[1]=page(2,text='Order yours today! $39.95. Call 800-555-1212.')
        pages[14]=page(15,[['Contents',20,20,500,40]])
        ids=ci.toc_recovery_candidates(pages)
        self.assertEqual(ids[0],15)
        self.assertEqual(len(ids),3)
        self.assertNotIn(1,ids);self.assertNotIn(2,ids)

    def test_sparse_tsv_groups_words_and_scales_coordinates(self):
        tsv='level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n5\t1\t1\t1\t1\t1\t10\t20\t20\t10\t90\tGame\n5\t1\t1\t1\t1\t2\t40\t20\t30\t10\t85\tReviews\n5\t1\t2\t1\t1\t1\t90\t20\t10\t10\t95\t8\n'
        self.assertEqual(ci.sparse_toc_lines(tsv,100,100,[200,200]),[['Game Reviews',20,40,120,20],['8',180,40,20,20]])

    def test_recovery_budget_status_does_not_modify_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=pathlib.Path(tmp);p=page(3,[['Contents',20,20,500,40]]);fp='a'*64
            evidence=dict(source_fingerprint=fp,source_pages=[p]);ci.save(out/'magazine-evidence.json',evidence)
            r=dict(source_fingerprint=fp,total_pages=20,label='Example',issue_year=1990)
            self.assertFalse(ci.targeted_toc_recovery(SimpleNamespace(deadline=time.monotonic(),source=out/'not-needed.cbz'),out,r))
            self.assertEqual(ci.read(out/'toc-recovery.json')['status'],'insufficient_budget')
            self.assertEqual(ci.read(out/'magazine-evidence.json'),evidence)

    def test_backend_uses_explicit_department_list(self):
        cs=(ROOT/'src/Guidevault.Web/GuidevaultDocumentIndex.cs').read_text(encoding='utf-8')
        self.assertIn('A(departmentDiscovery,"sectionsAndDepartments")',cs)
        self.assertIn('Offer("specialFeatures",merged',cs)

if __name__=='__main__':unittest.main()
