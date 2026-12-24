import io
import json
from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import patch

import av
from botocore.exceptions import ClientError
import numpy as np

import clean_queue as queue
import clean_video
import manual_copy as stock
import tiktok_title as titles


class NativeEmoji(unittest.TestCase):
    @unittest.skipUnless(os.getenv('CHECK_APPLE_ART'), 'requires network')
    def test_real_apple_emoji(self):
        for glyph in ('🤫', '🫣', '🙏🏻', '😭', '‼️'):
            pixels = np.array(titles.emoji(glyph))
            self.assertGreater(np.ptp(pixels[:,:,:3], axis=2).max(), 40)
        png = titles.prepare('Piyaso denemesi 🤫🤫')
        self.assertTrue(titles.place(png, 720, 1280, None)[1].any())


class Typography(unittest.TestCase):
    def test_font_and_grapheme_boundaries(self):
        self.assertEqual(titles.font(32).getname(), ('TikTok Sans', 'Bold'))
        self.assertEqual([v for v, icon in titles._runs('İyi‼️ 🤫🙏🏻💋') if icon],
                         ['‼️', '🤫', '🙏🏻', '💋'])

    def test_cannot_silently_substitute_another_emoji_font(self):
        with patch('tiktok_title.emoji', side_effect=RuntimeError('unavailable')):
            with self.assertRaisesRegex(RuntimeError, 'unavailable'):
                titles.prepare('Eski yazı gitti 🤫')

    def test_prepared_title_avoids_map(self):
        text = 'Türkçe başlık İĞÜŞÖÇ\nİkinci satır'
        png = titles.prepare(text)
        for w, h in [(360,640), (720,1280), (1080,1920)]:
            with self.subTest(w=w):
                bounds = (0, int(h*.30), int(w*.54), int(h*.91))
                rect, data = titles.place(png, w, h, bounds)
                self.assertLess(rect[3], bounds[1])
                self.assertGreaterEqual(rect[1], round(h/8))
                self.assertTrue(data[:,:,3].max() == 255)
                self.assertTrue(data[:,:,3].min() == 0)
        with self.assertRaises(ValueError):
            titles.place(png, 720, 1280, (0, 0, 720, 1200))

    def test_always_add_headline_even_with_empty_ocr(self):
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = Path(tmp)/'one.mp4', Path(tmp)/'final.mp4'
            clean_video._ffmpeg('-f', 'lavfi', '-i', 'color=black:s=360x640:r=6:d=1',
                                 '-vf', 'drawbox=40:240:90:140:green:fill', src)
            png = titles.prepare('Hazır harita üstünde yeni cümle')
            with patch('ai_text_removal.find_vsr', return_value=('backend', 'python')), \
                 patch('ai_text_removal.ensure_vsr_weights'), \
                 patch('clean_video.clean_or_detect_empty', return_value={'text_removal_applied':False}):
                report = clean_video.clean_video(src, dst, title_png=png)
            self.assertTrue(report['headline_added'])
            with av.open(dst) as f:
                frames = list(f.decode(video=0))
                self.assertEqual(len(frames), 6)
                for frame in frames:
                    pixels = frame.to_ndarray(format='bgr24')
                    self.assertGreater(pixels[80:181,:,:].max(), 240)
                    self.assertGreater(pixels[300,80,1], 95)
                    self.assertEqual(pixels[450:,:,:].max(), 0)


class MemoryStore:
    def __init__(self):
        self.data = {}
        self.meta = {}

    def get_paginator(self, name):
        return self

    def paginate(self, Bucket, Prefix):
        return [{'Contents':[dict(Key=k, LastModified=i) for i,k in enumerate(self.data)
                             if k.startswith(Prefix)]}]

    def head_object(self, Bucket, Key):
        if Key not in self.data:
            raise ClientError({'Error':{'Code':'404'}}, 'HeadObject')
        return {'ContentLength':len(self.data[Key]),'Metadata':self.meta.get(Key,{})}

    def get_object(self, Bucket, Key, **kwargs):
        return {**self.head_object(Bucket, Key), 'Body':io.BytesIO(self.data[Key])}

    def put_object(self, Bucket, Key, Body, IfNoneMatch, Metadata=None, **kwargs):
        assert Bucket == queue.BUCKET and IfNoneMatch == '*'
        if Key in self.data:
            raise ClientError({'Error':{'Code':'412'}}, 'PutObject')
        self.data[Key] = Body if isinstance(Body,bytes) else Body.read()
        self.meta[Key] = Metadata or {}

    def delete_object(self, Bucket, Key):
        assert Key.startswith(stock.STOCK)
        self.data.pop(Key,None)


class LibraryWorkflow(unittest.TestCase):
    def setUp(self):
        self.s3 = MemoryStore()
        self.job = queue.Job('backgrounds/ready/şehrim.MOV', 3, '"v1"', None)
        self.s3.data[self.job.key] = b'raw'
        self.headline = 'Birinci cümle, Türkçe karakterlerle.'
        self.caption = 'Ayrı paylaşım açıklaması'

    def add(self):
        stock.import_batch(self.s3, self.headline + ' || ' + self.caption)

    def simulate(self, src, dest, box, *, title_png):
        self.assertEqual(src.read_bytes(), b'raw')
        self.assertEqual(title_png, titles.prepare(self.headline))
        dest.write_bytes(b'edited')
        return dict(headline_added=True, text_detection_status='text_inpainted',
                    map_protection='story', protected_xyxy=[4,8,20,90], title_xyxy=[2,2,20,6])

    def test_no_invented_copy_when_empty(self):
        with self.assertRaises(stock.StockEmpty):
            queue.prepare_title(self.s3, self.job)
        self.assertEqual(list(self.s3.data), [self.job.key])

    def test_private_video_caption_and_single_use(self):
        self.add()
        queue.prepare_title(self.s3, self.job)
        with patch('clean_queue.clean_video', side_effect=self.simulate) as render:
            receipt = queue.process(self.s3, self.job)
            self.assertEqual(receipt, queue.process(self.s3, self.job))
            render.assert_called_once()
        self.assertEqual(receipt['headline'], self.headline)
        self.assertIn(self.caption, self.s3.data[self.job.prefix+'caption.txt'].decode())
        self.assertFalse(receipt['publish_allowed'])
        self.assertEqual(self.s3.data[self.job.key], b'raw')
        self.assertEqual(self.s3.data[self.job.output], b'edited')
        self.assertEqual(stock.status(self.s3), dict(available=0,reserved=0,used=1))
        self.assertFalse(any(k.startswith('published/') for k in self.s3.data))

    def test_retry_after_failure_and_overnight(self):
        self.add()
        queue.prepare_title(self.s3, self.job)
        with patch('clean_queue.clean_video', side_effect=RuntimeError('VSR failed')), self.assertRaises(RuntimeError):
            queue.process(self.s3, self.job)
        self.assertEqual(stock.status(self.s3), dict(available=0,reserved=1,used=0))
        claim = stock.reserve_for_day(self.s3,'2099-11-01',[{'name':self.job.key}], video_id=self.job.prefix)
        self.assertEqual(claim['items'][0]['headline'], self.headline)
        with patch('clean_queue.clean_video', side_effect=self.simulate):
            queue.process(self.s3, self.job)
        self.assertEqual(stock.status(self.s3)['used'], 1)

    def test_two_uploads_do_not_reuse_a_line(self):
        self.add()
        stock.import_batch(self.s3,'Başka videoya gidecek ikinci cümle')
        other = queue.Job('backgrounds/ready/other.mp4', 2, '"v2"', None)
        for job in (self.job, other):
            queue.prepare_title(self.s3, job)
        self.assertNotEqual(queue._claim(self.s3,self.job)['items'][0]['library_id'],
                            queue._claim(self.s3,other)['items'][0]['library_id'])

    def test_city_isolation(self):
        self.add()
        for city in stock.CITIES:
            stock.import_batch(self.s3, 'Yeni şehir başlığı '+city, city=city)
        for city in stock.CITIES:
            job = queue.Job('backgrounds/rotation/tiktok-'+city+'/v.mp4',3,'v',None,'tiktok-'+city,'12:30')
            doc = queue._claim(self.s3,job)
            self.assertEqual(doc['items'][0]['headline'],'Yeni şehir başlığı '+city)
            self.assertEqual(doc,queue._claim(self.s3,job))
            self.assertEqual(stock.status(self.s3,city)['reserved'],1)
            with self.assertRaises(stock.StockEmpty):
                queue._claim(self.s3,queue.Job(job.key,3,'v',None,job.channel,'18:30'))
        self.assertEqual(stock.status(self.s3)['available'],1)
