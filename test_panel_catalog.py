import json
from datetime import datetime, timezone
from io import BytesIO
import unittest
import panel_catalog as app


class Storage:
    def __init__(self, day):
        self.day = day

    def get_paginator(self, name):
        assert name == 'list_objects_v2'
        return self

    def paginate(self, Bucket, Prefix):
        assert Bucket == app.BUCKET
        keys = [app.VIDEOS+'tiktok-antalya/izle.mp4', app.VIDEOS+'tiktok-antalya/../other.mp4',
                app.VIDEOS+'instagram-piyasoo/test.mov', app.VIDEOS+'unrelated/test.mov',
                app.READY+'tiktok-antalya/008.MP4', app.READY+'instagram-influencer/excluded.mp4',
                app.TRACKS+'test.mp3', app.TRACKS+'archived/test.mp3',app.TRACKS+'x.m4a',
                app.TITLES+'antalya/stock/'+'a'*32+'.json',app.TITLES+'stock/'+'b'*32+'.json',
                app.TITLES+'config.json',app.TITLES+'old/stock/'+'a'*32+'.json',
                app.DRAFTS+next(app.slots(self.day))+'/tiktok-confirmed.json',
                app.DRAFTS+next(app.slots(self.day))+'/video.mp4',app.DRAFTS+'other/metadata.json']
        for k in keys:
            if k.startswith(Prefix):
                yield {'Contents':[dict(Key=k,Size=128,ETag='"abcdef"',LastModified=self.day)]}

    def generate_presigned_url(self, method, Params, ExpiresIn, HttpMethod):
        if method=='put_object':
            assert HttpMethod=='PUT' and Params['IfNoneMatch']=='*'
            assert Params['Key'].startswith((app.TRACKS+'panel-',app.VIDEOS,app.READY,app.panel_slides.INBOX))
            return 'new-only'
        assert method=='get_object' and HttpMethod=='GET'
        assert Params['Bucket']==app.BUCKET and ExpiresIn <= 6*3600
        return 'mock-read'

    def put_object(self, Bucket, Key, Body, **kwargs):
        assert Bucket==app.BUCKET and Key==app.DEST and kwargs['CacheControl']=='private, no-store'
        self.data = Body

    def get_object(self, Bucket, Key):
        assert Bucket==app.BUCKET and Key==app.DEST
        return {'Body':BytesIO(self.data)}


class Dashboard(unittest.TestCase):
    def test_private_catalog(self):
        now = datetime(2026,12,24,23,tzinfo=timezone.utc)
        s = Storage(now)
        app.publish(s, now)
        index = json.loads(s.data)
        self.assertEqual([len(index['lists'][p]) for p in [app.VIDEOS,app.TRACKS,app.TITLES,app.DRAFTS]], [2,1,2,1])
        self.assertEqual([r[0] for r in index['lists'][app.READY]], ['tiktok-antalya/008.MP4'])
        self.assertEqual(len(index['reads']), 9)
        self.assertEqual(len(index['uploads']),29)
        self.assertEqual(set(index['slideUploads']), {'tiktok-antalya','tiktok-ankara','tiktok-izmir','tiktok-istanbul'})
        for role, batches in index['slideUploads'].items():
            self.assertEqual(len(batches), 3)
            for batch in batches:
                self.assertTrue(batch['claim']['key'].startswith(app.panel_slides.INBOX+role+'/'))
                self.assertEqual(len(batch['photos']), 10)
                self.assertTrue(batch['complete']['key'].endswith('/complete.json'))
        paths=set()
        for scope,slots in index['uploads'].items():
            channel,ext=scope.split('.')
            if channel.startswith('ready-'):
                role = channel.removeprefix('ready-')
                self.assertIn(role, app.CHANNELS[:-1])
                self.assertIn(ext, ('mp4', 'mov'))
                prefix = app.READY + role + '/'
            else:
                prefix = 'music/' if channel=='music' else app.VIDEOS+channel+'/'
            for ticket in slots:
                self.assertEqual(ticket['put'],'new-only')
                self.assertTrue(ticket['key'].startswith(prefix+'panel-'))
                self.assertTrue(ticket['key'].endswith('.'+ext))
                self.assertNotIn(ticket['key'],paths)
                paths.add(ticket['key'])
        self.assertFalse(any(k.startswith(app.DRAFTS) for k in index['reads']))
        self.assertFalse(any('archived' in k or 'other' in k or '..' in k for k in index['reads']))
        self.assertEqual(len(set(app.slots(now))), 13)
