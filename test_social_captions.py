import json
import unittest
import regex
from datetime import date, timedelta
from pathlib import Path
from social_captions import CAPTIONS, scheduled_caption, channel_times


class Captions(unittest.TestCase):
    def test_daily_cycle(self):
        cfg = json.loads(Path('config.json').read_text())
        history = {c: [] for c in cfg['draft_channels']}
        for i in range(27):
            day = date(2027,1,1) + timedelta(days=i)
            today = set()
            for channel in history:
                for clock in channel_times(channel, cfg, day):
                    at = f'{day}T{clock}:00+03:00'
                    text = scheduled_caption(channel, at, cfg)
                    self.assertEqual(text, scheduled_caption(channel, at, cfg))
                    self.assertIn('Piyasoo', text)
                    self.assertNotIn('Kızlar uygulamanın adı', text)
                    self.assertIsNone(regex.search(r'[\p{Extended_Pictographic}\p{Regional_Indicator}\u20e3\ufe0f]', text))
                    self.assertLessEqual(len(text+' '+cfg['hashtags']),150)
                    if channel != 'instagram-piyasoo':
                        today.add(text)
                    history[channel].append(text)
            self.assertEqual(len(today),10)
        for rows in history.values():
            self.assertEqual(rows[:-27], rows[27:])
            self.assertEqual(len(set(rows[:27])),27)
            self.assertEqual(set(rows),set(CAPTIONS))
