import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch, Mock
import tiktok_delivery as d


class Delivery(unittest.TestCase):
    def test_four_accounts(self):
        db=sqlite3.connect(':memory:')
        sounds=list('abcd')
        self.assertEqual([d.reserve(db,a,'draft',sounds) for a in '1234'],sounds)
        self.assertEqual(d.reserve(db,'1','draft',sounds),'a')
        db.execute("UPDATE jobs SET status='pending'")
        db.commit()
        with self.assertRaises(ValueError):
            d.reserve(db,'1','draft',sounds)

    def test_ready(self):
        storage=Mock()
        data={'metadata.json':json.dumps(dict(manual_copy=True,library_id='foo',caption='test',source_key='file.MP4')).encode(),
              'caption.txt':b'test\n','video.mp4':b'fixture'}
        storage.download.side_effect=lambda bucket,key:data[Path(key).name]
        with patch.dict(sys.modules,storage_client=storage),TemporaryDirectory() as temp:
            video,caption,_=d.read_draft('a'*28,temp)
            self.assertEqual(video.read_bytes(),b'fixture')
            self.assertEqual(caption,'test')
            data['caption.txt']=b'wrong'
            with self.assertRaises(ValueError):
                d.read_draft('a'*28,temp)

    def test_missing(self):
        page=Mock()
        page.locator.return_value.count.return_value=0
        with patch.object(d.uploader.time,'sleep'),self.assertRaises(d.uploader.TikTokUploadError):
            d.uploader._add_sound_from_upload_page(page,'missing','mix',d.Controls,False,True,'favorites')
        page.click.assert_called_once_with('button:has-text("Favorites")')

    def test_closed(self):
        with patch.object(sys,'argv',['test','account','a'*28,'--favorite','test','--publish']),patch.object(d,'read_draft',return_value=(None,'text',{'publish_allowed':False})),patch.dict(d.os.environ,PUBLISH_ENABLED='true'),self.assertRaises(SystemExit):
            d.main()
