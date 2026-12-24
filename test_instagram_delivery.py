import io
import os
import json
import unittest
from unittest.mock import Mock,patch
from datetime import datetime
from pathlib import Path
import instagram_delivery as d
import clean_queue as q


class Reels(unittest.TestCase):
    def job(self,role):
        return q.Job(q.ROTATION+role+'/x.mp4',1,'etag',None,role,'2027-01-01T12:30:00+03:00')

    def test_scoped(self):
        with patch.dict(os.environ,GITHUB_EVENT_NAME='schedule',GITHUB_REF='refs/heads/main',INSTAGRAM_AUTO='true'):
            for role in json.loads(Path('config.json').read_text())['draft_channels']:
                self.assertEqual(q.automatic_instagram(self.job(role)),role in d.ig.ROLES)
            os.environ['GITHUB_EVENT_NAME']='workflow_dispatch'
            self.assertFalse(q.automatic_instagram(self.job('instagram-piyasoo')))

    @patch('instagram_delivery.buffer_setup.query_buffer')
    @patch('instagram_delivery.upload',return_value='asset')
    @patch('instagram_delivery.m.put_once',return_value=True)
    @patch('instagram_delivery.m.get',return_value=None)
    def test_schedule(self,get,put,upload,query):
        cfg=json.loads(Path('config.json').read_text())
        s=Mock()
        j=self.job('instagram-piyasoo')
        rec=dict(source_key=j.key,channel=j.channel,scheduled_at=j.scheduled_at,delivery='instagram-automatic',
                 publish_allowed=True,human_quality_review_required=False,track='test',caption='Test',library_id='x')
        ch=dict(id='ig',service='instagram',type='business',isQueuePaused=False,isDisconnected=False,isLocked=False,org_id='org')
        now=datetime(2027,1,1,10,tzinfo=d.TR)
        for bad in [dict(ch,service='tiktok'),dict(ch,type='profile'),dict(ch,isQueuePaused=True)]:
            with self.assertRaises(ValueError):
                d.deliver(s,j,rec,bad,cfg,now)
        with self.assertRaises(ValueError):
            d.deliver(s,self.job('tiktok-antalya'),rec,ch,cfg,now)
        with self.assertRaises(ValueError):
            d.deliver(s,j,rec,ch,cfg,now.replace(hour=13))
        upload.assert_not_called()
        s.get_object.return_value=dict(Body=io.BytesIO(b'x'),Metadata={'source':json.dumps(j.key),
            'track':'test','library-id':'x','review-required':'false','publish-allowed':'true'})
        query.return_value={'createPost':{'post':dict(channelId='ig',status='scheduled',schedulingType='automatic',dueAt='2027-01-01T09:30:00Z')}}
        d.deliver(s,j,rec,ch,cfg,now)
        payload=query.call_args.args[1]['input']
        self.assertEqual(payload['mode'],'customScheduled')
        self.assertFalse(payload['saveToDraft'])
        self.assertEqual(payload['dueAt'],'2027-01-01T09:30:00.000Z')
        get.return_value={'confirmed':True}
        d.deliver(s,j,rec,ch,cfg,now)
        query.assert_called_once()

    @patch('instagram_delivery.buffer_setup.query_buffer')
    @patch('instagram_delivery.upload',return_value='asset')
    @patch('instagram_delivery.m.put_once',return_value=True)
    @patch('instagram_delivery.m.get',return_value=None)
    def test_all_six_targets(self,get,put,upload,query):
        cfg=json.loads(Path('config.json').read_text())
        for role in cfg['draft_channels']:
            job=self.job(role)
            platform=role.split('-')[0]
            rec=dict(source_key=job.key,channel=role,scheduled_at=job.scheduled_at,
                     delivery=platform+'-automatic',publish_allowed=True,track='music',
                     human_quality_review_required=False,caption='Test',library_id='x')
            ch=dict(id=role,service=platform,type='business',org_id='org',
                    isQueuePaused=False,isDisconnected=False,isLocked=False)
            now=datetime(2027,1,1,10,tzinfo=d.TR)
            s=Mock()
            s.get_object.return_value=dict(Body=io.BytesIO(b'x'),Metadata={'source':json.dumps(job.key),
                'track':'music','library-id':'x','review-required':'false','publish-allowed':'true'})
            query.return_value={'createPost':{'post':dict(id='1',channelId=role,status='scheduled',
                schedulingType='automatic',dueAt='2027-01-01T09:30:00Z')}}
            for change in (dict(track=None),dict(publish_allowed=False),dict(channel='other')):
                with self.assertRaises(ValueError):
                    d.deliver(s,job,dict(rec,**change),ch,cfg,now)
            for flag in ('isDisconnected','isLocked','isQueuePaused'):
                with self.assertRaises(ValueError):
                    d.deliver(s,job,rec,dict(ch,**{flag:True}),cfg,now)
            d.deliver(s,job,rec,ch,cfg,now)
            payload=query.call_args.args[1]['input']
            self.assertEqual(payload['schedulingType'],'automatic')
            self.assertFalse(payload['saveToDraft'])
            self.assertEqual(payload['channelId'],role)
            self.assertEqual(list(payload['metadata']),[platform])
        self.assertEqual(query.call_count,6)

    def test_music(self):
        import music_rotation as music
        pool=list('abcdefg')
        for offset in range(6):
            history={}
            played=[]
            for i in range(14):
                track=music.next_track(pool,history,offset)
                history[track]=str(i).zfill(2)
                played.append(track)
            self.assertEqual(set(played[:7]),set(pool))
            self.assertEqual(played[:7],played[7:])
            self.assertEqual(music.next_track(pool+['new'],history,offset),'new')
        with self.assertRaises(RuntimeError):
            music.next_track([],{},0)
