import json
import unittest
from datetime import date, timedelta
from pathlib import Path
from social_captions import CAPTIONS, scheduled_caption


class Captions(unittest.TestCase):
    def test_daily_cycle(self):
        cfg = json.loads(Path('config.json').read_text())
        history = {c: [] for c in cfg['draft_channels']}
        for i in range(14):
            day = date(2027,1,1) + timedelta(days=i)
            today = set()
            for channel in history:
                for clock in cfg['posting_times']['2']:
                    at = f'{day}T{clock}:00+03:00'
                    text = scheduled_caption(channel, at, cfg)
                    self.assertEqual(text, scheduled_caption(channel, at, cfg))
                    self.assertIn('Piyasoo', text)
                    self.assertNotIn('Kızlar uygulamanın adı', text)
                    self.assertFalse(set('🤫🫣👀😭💋💅💀📍😎🫠🙏') & set(text))
                    self.assertLessEqual(len(text+' '+cfg['hashtags']),150)
                    today.add(text)
                    history[channel].append(text)
            self.assertEqual(len(today),12)
        for rows in history.values():
            self.assertEqual(len(set(rows)),28)
            self.assertEqual(set(rows),set(CAPTIONS))
