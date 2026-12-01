import time
import unittest
import content_intelligence as ci


def page(n, rows=(), text=''):
    return dict(page=n,layout_size=[1701,2200,'pixels'],layout_lines=list(rows),cached_vision_lines=[],text=text)


class EditorialEvidenceTests(unittest.TestCase):
    def test_alternating_footer_direction(self):
        pages=[page(n) for n in range(1,50)]
        # Actual observed footer forms from the exported Mega Play issue.
        for n,t in [(8,'8..MEGA PLAY'),(10,'10..MEGA PLAY'),(20,'20..MEGA PLAY'),(21,'MEGA PLAY..21'),(47,'MEGA PLAY..47')]:
            pages[n-1]=page(n,[[t,85,2138,214,22]])
        ev,locate=ci.footer_map(pages,'Mega Play | 003 | 1991',1991,time.monotonic()+3)
        self.assertEqual(locate(33)['digital'],33)
        self.assertEqual(locate(40)['digital'],40)
        self.assertEqual(locate(46)['digital'],46)
        self.assertEqual(locate(47)['method'],'footer_anchor')
        self.assertIsNone(locate(48)['digital'])

    def test_offset_outlier_blocks_interpolation(self):
        pages=[page(n) for n in range(1,21)]
        for n,t in [(8,'8..EXAMPLE'),(10,'10..EXAMPLE'),(13,'EXAMPLE..12'),(18,'EXAMPLE..18')]:
            pages[n-1]=page(n,[[t,85,2138,214,22]])
        _,locate=ci.footer_map(pages,'Example | 001 | 1991',1991,time.monotonic()+3)
        self.assertIsNone(locate(14)['digital'])

    def test_local_platform_for_exact_and_wrapped_titles(self):
        # Actual bounding boxes from the Mega Play diagnostic export.
        rows=[['COLUMNS',431,1071,255,32],['(Sega/Genesis)',465,1114,205,28],['SUPER',1263,1675,180,31],['MONACO GP',1192,1724,323,32],['(Sega/Genesis)',1261,1766,205,28]]
        section=dict(region_structure=True,printed_start=10,digital_start={'digital':10})
        later=dict(printed_start=14,digital_start={'digital':14})
        for title in ('Columns','Super Monaco GP'):
            options=[dict(id='genesis',title=title,platform='Sega Genesis'),dict(id='sms',title=title,platform='Sega Master System')]
            actual=ci.region_mention_destination(section,[section,later],{10:page(10,rows)},{},{'key':ci.region_key(title)},options)
            self.assertEqual(actual[0]['id'],'genesis');self.assertEqual(actual[1],10)
            self.assertIsNone(ci.region_mention_destination(section,[section,later],{14:page(14,rows)},{},{'key':ci.region_key(title)},options))
            self.assertIsNone(ci.region_mention_destination(section,[section,dict(later,digital_start={'digital':None})],{10:page(10,rows)},{},{'key':ci.region_key(title)},options))
            self.assertIsNone(ci.region_mention_destination(section,[section,later],{10:page(10,rows)},{},{'key':ci.region_key(title)},options,deadline=0))

    def test_explicit_title_specific_editorial_scope(self):
        # Short excerpt from Nintendo Power's opening editorial.
        text='Metal Gear, Operation Wolf and Skate or Die (check out the wild fold-out poster) are just a few more feature stories that will keep you on the edge of your seat and itching to get your hands on your NES controls.'
        hint,ev=ci.opening_editorial_title_platform('Operation Wolf',[page(5,text=text)],{6,7})
        self.assertEqual(hint,'Nintendo Entertainment System');self.assertEqual(ev[0]['digital_page'],5)
        self.assertIsNone(ci.opening_editorial_title_platform('Friday the 13th',[page(5,text=text)],{6,7})[0])
        self.assertIsNone(ci.opening_editorial_title_platform('Operation Wolf',[page(5,text=text)],{5})[0])
        self.assertIsNone(ci.opening_editorial_title_platform('Operation Wolf',[page(5,text=text+' In this issue, Operation Wolf uses Master System controls.')],{6,7})[0])

    def test_super_nes_not_nested_nes(self):
        hint,_=ci.opening_editorial_title_platform('Magic Sword',[page(2,text='In this issue, Magic Sword uses Super NES controls.')],set())
        self.assertEqual(hint,'Super Nintendo Entertainment System')

    def test_dangling_colon_not_a_complete_game(self):
        self.assertIsNone(ci.article_heading_key('Code name:',{'code name':{'id':'viper'}}))
        self.assertEqual(ci.article_heading_key('Code Name: Viper',{'code name viper':{'id':'viper'}}),'code name viper')


if __name__=='__main__':unittest.main()
