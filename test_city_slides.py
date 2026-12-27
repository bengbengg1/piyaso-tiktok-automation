import json
import unittest
from pathlib import Path
from datetime import date, datetime, timedelta
from unittest.mock import Mock, patch
import city_slides as cs
import private_insights
import zernio_slide_music as zernio

class CitySlides(unittest.TestCase):
    def setUp(self):
        self.cfg=json.loads(Path('config.json').read_text())
        self.day=date(2026,12,29)
        self.now=datetime(2026,12,29,8,10,tzinfo=cs.delivery.TR)
        self.job=cs.noon('tiktok-istanbul',self.day,self.cfg)
        self.channel=dict(service='tiktok',id='a',org_id='org',isLocked=False,isQueuePaused=False,isDisconnected=False)

    def test_four_patterns(self):
        patterns=set()
        channels=self.cfg['draft_channels']
        rows=[dict(Key=cs.queue.ROTATION+c+'/v.mp4',Size=12,ETag='e') for c in channels]
        counts={c:0 for c in channels}
        for c in channels[:4]:
            days=self.cfg['slide_iso_weekdays'][c]
            self.assertEqual(len(set(days)),3)
            self.assertEqual(sum(i>=6 for i in days),1)
            self.assertTrue(all(i%7+1 not in days for i in days))
            patterns.add(tuple(days))
        self.assertEqual(len(patterns),4)
        for i in range(7):
            day=self.day+timedelta(days=i)
            slides=[j for c in channels if (j:=cs.noon(c,day,self.cfg))]
            self.assertTrue(1<=len(slides)<=2)
            for flag in ('tiktok-pending.json','tiktok-confirmed.json'):
                with patch.object(cs.queue,'_list',side_effect=[rows,[dict(Key=j.prefix+flag) for j in slides]]):
                    videos=cs.queue.rotation_jobs(None,self.cfg,day)
                self.assertEqual(len(videos)+len(slides),13)
                self.assertEqual(len({j.prefix for j in videos+slides}),13)
                self.assertEqual(sum(j.channel.startswith('instagram') for j in videos),5)
                self.assertEqual(sum(j.channel.startswith('tiktok') and 'T18:30' in j.scheduled_at for j in videos),4)
            for v in videos:
                counts[v.channel]+=1
        self.assertEqual(list(counts.values()),[11]*4+[21,14])

    @patch('city_slides.delivery.buffer_setup.query_buffer')
    @patch('city_slides.delivery.upload',side_effect=['img1','img2'])
    def test_schedule_and_duplicate(self,upload,query):
        values={}
        def put(s,k,v):
            if k in values:return False
            values[k]=v
            return True
        post=dict(channelId='a',id='123',status='scheduled',schedulingType='automatic',dueAt='2026-12-29T09:30:00.000Z')
        query.return_value={'createPost':{'post':post}}
        with patch.object(cs.store,'get',side_effect=lambda s,k:values.get(k)),patch.object(cs.store,'put_once',side_effect=put):
            self.assertEqual(cs.schedule(None,self.job,self.channel,self.cfg,self.now),'video')
            query.assert_not_called()
            with patch.object(cs,'photos',return_value=[('01.jpg',b'1'),('02.jpg',b'2')]):
                self.assertEqual(cs.schedule(None,self.job,self.channel,self.cfg,self.now),'scheduled')
                self.assertEqual(cs.schedule(None,self.job,self.channel,self.cfg,self.now),'occupied')
        query.assert_called_once()
        payload=query.call_args.args[1]['input']
        self.assertEqual(payload['assets'],[{'image':{'id':'img1'}},{'image':{'id':'img2'}}])
        self.assertEqual(payload['dueAt'],post['dueAt'])
        self.assertEqual(private_insights.report_row((self.job.channel,self.job.scheduled_at,'123','a','slide'),post)['kind'],'slide')

    def test_unapproved(self):
        with patch.object(cs.store,'get',return_value=dict(publish=True,channel='tiktok-izmir',count=2,scheduled_at=self.job.scheduled_at)):
            with self.assertRaises(ValueError):
                list(cs.photos(Mock(),self.job))

    def test_zernio_recovery_publishes_a_missed_slide_once(self):
        now = self.now.replace(hour=13)
        destination = {
            'accountId': 'account', 'platform': 'tiktok', 'status': 'published',
            'platformPostUrl': 'https://www.tiktok.com/@piyasoo/photo/123',
        }
        values = {}

        def put_once(_, key, value):
            if key in values:
                return False
            values[key] = value
            return True

        responses = [
            {'canPostMore': True, 'privacyLevels': [{'value': 'PUBLIC_TO_EVERYONE'}],
             'commercialContentTypes': [{'value': 'brand_organic'}]},
            {'id': 'post_123', 'status': 'publishing', 'platforms': []},
            {'id': 'post_123', 'status': 'published', 'platforms': [destination]},
        ]
        with (patch.object(zernio.state, 'get', side_effect=lambda _, key: values.get(key)),
              patch.object(zernio.state, 'put_once', side_effect=put_once),
              patch.object(zernio, 'accounts', return_value={self.job.channel: 'account'}),
              patch.object(zernio, 'upload_image', side_effect=[{'type': 'image'}, {'type': 'image'}]),
              patch.object(zernio, 'v2', side_effect=responses) as api,
              patch.object(zernio, 'sleep')):
            photos = Mock(return_value=[('01.jpg', b'1'), ('02.jpg', b'2')])
            self.assertEqual(zernio.schedule(None, self.job, now, photos, 'Caption', [], publish_now=True),
                             'published https://www.tiktok.com/@piyasoo/photo/123')
            self.assertEqual(zernio.schedule(None, self.job, now, photos, 'Caption', [], publish_now=True),
                             'occupied')

        payload = api.call_args_list[1].args[1]
        self.assertTrue(payload['publishNow'])
        self.assertNotIn('scheduledFor', payload)
        self.assertEqual(api.call_count, 3)
        self.assertEqual(values[self.job.prefix+'tiktok-confirmed.json']['id'], 'post_123')
