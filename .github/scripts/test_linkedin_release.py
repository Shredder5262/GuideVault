"""Offline regression coverage: no real GitHub or LinkedIn requests."""
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, MagicMock
from PIL import Image
from linkedin_banner import generate_banner, SIZE
spec = importlib.util.spec_from_file_location('linkedin_release', Path(__file__).with_name('linkedin-release.py'))
publisher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publisher)
RELEASE = {'tag_name':'v1.5.1','html_url':'https://github.com/example/GuideVault/releases/tag/v1.5.1',
           'body':'## Highlights\n- Example','draft':False,'prerelease':False,'id':100}
AUTHOR = 'urn:li:person:example'
ASSET = 'urn:li:digitalmediaAsset:example'
UPLOAD = 'https://www.linkedin.com/dms-uploads/example?sync=1'


class BannerTests(unittest.TestCase):
    def test_same_wallpaper_for_every_stable_version(self):
        with tempfile.TemporaryDirectory() as d:
            first = generate_banner('v1.5.1', Path(d)/'first.png')
            second = generate_banner('v1.5.2', Path(d)/'second.png')
            with Image.open(first) as im:
                self.assertEqual(im.size,SIZE)
                self.assertEqual(im.format,'PNG')
            self.assertEqual(first.read_bytes(),second.read_bytes())
            self.assertNotIn(b"v1.5.1", first.read_bytes())
            self.assertLess(first.stat().st_size,5*1024*1024)
            with self.assertRaises(ValueError):
                generate_banner('v1.5.1-beta',Path(d)/'bad.png')

    def test_image_payload_keeps_release_link(self):
        text = publisher.format_post('GuideVault',RELEASE)
        payload = publisher.image_post_payload(AUTHOR,text,ASSET,'GuideVault','v1.5.1')
        share = payload['specificContent']['com.linkedin.ugc.ShareContent']
        self.assertEqual(share['shareMediaCategory'],'IMAGE')
        self.assertEqual(share['media'][0]['media'],ASSET)
        self.assertIn(RELEASE['html_url'],share['shareCommentary']['text'])
        self.assertNotIn('originalUrl',share['media'][0])
        self.assertNotIn('v1.5.1',share['media'][0]['description']['text'])

    def test_registration_and_upload(self):
        def result(url):
            return (200,{}, {'value':{'asset':ASSET,'uploadMechanism':{
                'com.linkedin.digitalmedia.uploading.MediaUploadHttpRequest':{
                    'uploadUrl':url,'headers':{'media-type-family':'STILLIMAGE'}}}}})
        with patch.object(publisher,'request',return_value=result(UPLOAD)) as request, patch.object(publisher,'upload_image') as upload:
            self.assertEqual(publisher.register_and_upload_banner('test-token',AUTHOR,'fake.png'),ASSET)
            args=request.call_args.args
            self.assertIn('/v2/assets?action=registerUpload',args[0])
            self.assertEqual(args[3]['registerUploadRequest']['supportedUploadMechanism'],['SYNCHRONOUS_UPLOAD'])
            upload.assert_called_once_with(UPLOAD,'test-token','fake.png',{'media-type-family':'STILLIMAGE'})
        with patch.object(publisher,'request',return_value=result(UPLOAD.replace('sync=1','sync=0'))), patch.object(publisher,'upload_image') as upload:
            with self.assertRaises(RuntimeError):
                publisher.register_and_upload_banner('test-token',AUTHOR,'fake.png')
            upload.assert_not_called()

    def test_upload_host_validation_and_binary_put(self):
        with tempfile.TemporaryDirectory() as d:
            file = generate_banner('v1.5.1',Path(d)/'banner.png')
            for url in ['http://www.linkedin.com/x','https://www.linkedin.com.evil.test/x',
                        'https://evil.test/x','https://user@www.linkedin.com/x','https://www.linkedin.com:444/x']:
                with patch.object(publisher,'build_opener') as build:
                    with self.assertRaises(RuntimeError):
                        publisher.upload_image(url,'token',file,{})
                    build.assert_not_called()
            with patch.object(publisher,'build_opener') as build:
                response=MagicMock()
                response.__enter__.return_value.status=201
                build.return_value.open.return_value=response
                publisher.upload_image(UPLOAD,'token',file,{'media-type-family':'STILLIMAGE'})
                req=build.return_value.open.call_args.args[0]
                self.assertEqual(req.get_method(),'PUT')
                self.assertEqual(req.data,file.read_bytes())
                self.assertEqual(req.get_header('Authorization'),'Bearer token')

    def test_preview_no_linkedin_calls(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ,{'GITHUB_REPOSITORY':'example/GuideVault','GH_TOKEN':'fake','RELEASE_TAG':'v1.5.1','MODE':'preview','BANNER_PATH':str(Path(d)/'preview.png')},clear=True), patch.object(publisher,'request',return_value=(200,{},RELEASE)) as req:
            publisher.main()
            self.assertEqual(req.call_count,1)
            self.assertTrue((Path(d)/'preview.png').exists())

    def test_upload_failure_never_reserves_or_posts(self):
        env={'GITHUB_REPOSITORY':'example/GuideVault','GH_TOKEN':'fake','RELEASE_TAG':'v1.5.1','MODE':'publish','LINKEDIN_ACCESS_TOKEN':'fake','LINKEDIN_PERSON_URN':AUTHOR}
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{**env,'BANNER_PATH':str(Path(d)/'banner.png')},clear=True),patch.object(publisher,'request',side_effect=[(200,{},RELEASE),(200,{}, {'sub':'example'})]) as req,patch.object(publisher,'register_and_upload_banner',side_effect=RuntimeError('upload failed')):
            with self.assertRaisesRegex(RuntimeError,'upload failed'):
                publisher.main()
            self.assertEqual(req.call_count,2) # release read, account check; no PATCH or post

    def test_publish_reserves_after_upload_and_posts_image(self):
        env={'GITHUB_REPOSITORY':'example/GuideVault','GH_TOKEN':'fake','RELEASE_TAG':'v1.5.1','MODE':'publish','LINKEDIN_ACCESS_TOKEN':'fake','LINKEDIN_PERSON_URN':AUTHOR}
        order=[]
        def fake_request(url,token,method='GET',payload=None,linkedin=False):
            order.append(method+' '+url.rsplit('/',1)[-1])
            if '/tags/' in url:return (200,{},RELEASE)
            if url.endswith('userinfo'):return (200,{}, {'sub':'example'})
            if method=='PATCH':return (200,{},None)
            if method=='POST':
                self.assertEqual(payload['specificContent']['com.linkedin.ugc.ShareContent']['media'][0]['media'],ASSET)
                return (201,{'X-RestLi-Id':'urn:li:share:123'},None)
            return (200,{}, {**RELEASE,'body':RELEASE['body']+'\n'+publisher.PENDING})
        def upload(*args):
            order.append('UPLOAD');return ASSET
        with tempfile.TemporaryDirectory() as d,patch.dict(os.environ,{**env,'BANNER_PATH':str(Path(d)/'banner.png')},clear=True),patch.object(publisher,'request',side_effect=fake_request),patch.object(publisher,'register_and_upload_banner',side_effect=upload):
            publisher.main()
        self.assertLess(order.index('UPLOAD'),order.index('PATCH 100'))
        self.assertLess(order.index('PATCH 100'),order.index('POST ugcPosts'))
        self.assertEqual(order.count('POST ugcPosts'),1)

if __name__ == '__main__':
    unittest.main()
