import unittest
from unittest.mock import patch
import private_insights as p


class Reports(unittest.TestCase):
    def test_roles(self):
        ref=('tiktok-antalya','2026-12-25T12:30:00+03:00','id','ch')
        post=dict(id='id',channelId='ch',schedulingType='automatic',status='sent',
                  metricsUpdatedAt='2026-12-25T12:00:00Z',externalLink='https://www.tiktok.com/video/1',
                  metrics=[dict(type='views',value=20),dict(type='reactions',value=3),dict(type='likes',value=2)])
        self.assertEqual(p.report_row(ref,post)['metrics'],dict(views=20,reactions=3))
        for k in ['channelId','id','schedulingType']:
            self.assertIsNone(p.report_row(ref,dict(post,**{k:'other'})))
        self.assertNotIn('metrics',p.report_row(ref,dict(post,status='scheduled')))
        self.assertNotIn('metrics',p.report_row(ref,dict(post,metricsUpdatedAt=None)))
        self.assertNotIn('url',p.report_row(ref,dict(post,externalLink='https://x.test')))
        with patch.object(p.buffer_setup,'query_buffer',return_value={'p0':post}) as q:
            self.assertEqual(p.read_batch([ref],True)[0]['status'],'sent')
            self.assertTrue(q.call_args.args[0].startswith('query '))
