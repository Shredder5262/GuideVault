import unittest
import test_content_intelligence_v30 as v30
ci = v30.ci


class CoverageTierTests(unittest.TestCase):
    def test_real_turboplay_ocr_featured_vs_mentioned(self):
        report = v30.TocReviewTests().replay([dict(id='neutopia', title='Neutopia', platform='NEC TurboGrafx-16')])
        discovery = report['overview_discovery']
        self.assertEqual(discovery['featuredGames'], ['Neutopia', 'Sidearms'])
        self.assertEqual(set(discovery['mentionedGames']), {'R-Type','Ordyne','Cratermaze','Vigilante','Klax','Cyber Core','Double Dungeons',"Devil's Crush",'Bloody Wolf','Splatterhouse','TV Sports Football'})
        self.assertEqual(len(report['games']), 13)
        self.assertEqual({g['title'] for g in report['games'] if g['magazine_role']=='featured'}, {'Neutopia','Sidearms'})
        self.assertTrue(discovery['hasMappedContents'])

    def test_tips_and_review_roundup_are_not_features(self):
        for heading, parent, role in [('Adventure','Game Cheats','Strategy guide'),('Game Reviews',None,'Game review'),('Adventure','Previews','Game preview'),('Turbo Tips',None,'Strategy guide')]:
            with self.subTest(heading=heading, parent=parent):
                self.assertFalse(ci.dedicated_contents_feature(dict(heading=heading, parent_heading=parent, coverage_role=role, section_role='article', digital_start={'digital':4})))

    def test_other_games_in_feature_description_not_featured(self):
        contents=[dict(heading='Adventure', parent_heading='Features', coverage_role='Game feature / article', section_role='article', digital_start={'digital':4}, related_review_game_ids=['a','b'])]
        def game(gid,title,collection):
            return dict(game_id=gid,title=title,platform='NES',evidence=[dict(content_kind='Game feature / article',digital_page=4,source_ref=dict(file='printed-contents.json',record_index=0),evidence=dict(collection=collection))])
        result=ci.overview_discovery([game('a','Adventure','printed_contents'),game('b','Another Game','printed_contents_article_reconciliation')],[],contents=contents)
        self.assertEqual(result['featuredGames'],['Adventure'])
        self.assertEqual(result['mentionedGames'],['Another Game'])

    def test_no_toc_short_coverage_and_unresolved_do_not_become_features(self):
        games=[dict(game_id='a',title='Adventure',platform='NES',evidence=[dict(content_kind='Cheats & Secrets')]),dict(game_id='b',title='Ad only',platform='NES',evidence=[dict(content_kind='Possible advertisement')])]
        result=ci.overview_discovery(games,[dict(content_kind='Game Feature',viable_catalog_candidates=[dict(title='Unverified',platform='NES')])])
        self.assertEqual(result['featuredGames'],[])
        self.assertEqual(result['mentionedGames'],['Adventure'])
        self.assertFalse(result['hasMappedContents'])

    def test_mapped_contents_without_feature_does_not_create_feature(self):
        row=dict(heading='Game Reviews',coverage_role='Game review',section_role='article',digital_start={'digital':4},related_review_game_ids=['a'])
        games=[dict(game_id='a',title='Adventure',platform='NES',evidence=[dict(content_kind='Game review',digital_page=4,source_ref=dict(file='printed-contents.json',record_index=0),evidence=dict(collection='printed_contents'))])]
        r=ci.overview_discovery(games,[],contents=[row]);self.assertEqual(r['featuredGames'],[]);self.assertEqual(r['mentionedGames'],['Adventure'])
        self.assertTrue(r['hasMappedContents'])

if __name__=='__main__':unittest.main()
