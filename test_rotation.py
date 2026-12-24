from datetime import date, timedelta
import json
from pathlib import Path
import unittest
from unittest.mock import patch
import clean_queue as q


class Rotation(unittest.TestCase):
    def setUp(self):
        self.config = json.loads(Path('config.json').read_text())
        self.day = date(2026, 10, 30)
        self.rows = [dict(Key=f'{q.ROTATION}{channel}/{n}.mp4', Size=99, ETag='x')
                     for channel in self.config['draft_channels'] for n in range(3)]
        self.saved = {}
        self.done = []

    def plan(self, delta=0):
        with patch.object(q, '_list', side_effect=[self.rows, self.done]), \
             patch.object(q.manual_copy, 'put_once', side_effect=lambda s,k,v: self.saved.setdefault(k,v) is v), \
             patch.object(q.manual_copy, 'get', side_effect=lambda s,k: self.saved[k]):
            return q.rotation_jobs(None,self.config,self.day+timedelta(days=delta),True)

    def test_rotation(self):
        today = self.plan()
        self.assertEqual(len(today),13)
        self.assertEqual(len({j.prefix for j in today+self.plan(1)}),26)
        for channel in self.config['draft_channels']:
            items = [j for j in today+self.plan(1) if j.channel == channel]
            self.assertEqual([j.scheduled_at[11:16] for j in items[:2]], ['12:30','18:30'])
            self.assertTrue(all(Path(j.key).parent.name == channel for j in items))
            self.assertEqual(len({j.key for j in items[:3]}),3)
            self.assertEqual(items[0].key,items[3].key)
        self.done.append(dict(Key=today[0].prefix+'metadata.json'))
        self.rows.reverse()
        self.assertEqual(self.plan(),today[1:])

    def test_single_clip(self):
        self.rows = self.rows[:1]
        a,b = self.plan()
        self.assertEqual(a.key,b.key)
        self.assertNotEqual(a.prefix,b.prefix)
        with patch.object(q.manual_copy,'reserve_for_day',side_effect=q.manual_copy.StockEmpty()), \
             patch.object(q.tiktok_title,'prepare') as render:
            with self.assertRaises(q.manual_copy.StockEmpty):
                q.prepare_title(None,a)
            render.assert_not_called()

    def test_antalya_only(self):
        self.assertNotIn('tiktok-piyasoo-app',self.config['draft_channels'])
        self.assertEqual(self.config['buffer_targets']['tiktok-antalya']['handle'],'piyasoo.app')
        self.assertEqual([q.city_for(j) for j in self.plan() if j.channel=='tiktok-antalya'],['antalya']*2)

    def test_instagram_roles(self):
        jobs = [j for j in self.plan() if j.channel.startswith('instagram-')]
        self.assertEqual(len(jobs),5)
        self.assertEqual({j.channel for j in jobs}, {'instagram-piyasoo','instagram-influencer'})
        for channel, clocks in [('instagram-piyasoo',['12:30','18:30','21:30']),
                                ('instagram-influencer',['12:30','18:30'])]:
            self.assertEqual([j.scheduled_at[11:] for j in jobs if j.channel == channel],
                             [clock+':00+03:00' for clock in clocks])
        for j in jobs:
            self.assertTrue(j.key.startswith(q.ROTATION+j.channel+'/'))
        self.assertEqual(len({j.prefix for j in jobs}),5)

    def test_influencer_week(self):
        self.day = date(2026, 10, 26)
        for day in range(7):
            jobs = self.plan(day)
            self.assertEqual(len(jobs), 13)
            clocks = [j.scheduled_at[11:16] for j in jobs if j.channel == 'instagram-influencer']
            expected = ['15:30','20:30'] if day in (1,3) else ['16:00','21:00'] if day == 5 else ['12:30','18:30']
            self.assertEqual(clocks, expected)
