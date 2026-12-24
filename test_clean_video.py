from contextlib import ExitStack
from io import BytesIO
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch, MagicMock

import av
import numpy as np

import clean_queue as queue
import clean_video as edit


def timestamps(path):
    with av.open(path) as f:
        return [frame.time for frame in f.decode(video=0)]


def sound(path):
    return subprocess.check_output(['ffmpeg', '-loglevel', 'error', '-i', str(path),
                                    '-map', '0:a:0', '-c', 'copy', '-f', 'hash', '-'])


class PreparedVideo(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.source, self.output = root/'raw.mp4', root/'done.mp4'
        stack.enter_context(patch('ai_text_removal.find_vsr', return_value=('backend', 'python')))
        stack.enter_context(patch('ai_text_removal.ensure_vsr_weights'))
        self.vsr = stack.enter_context(patch('clean_video.clean_or_detect_empty'))

    def make_clip(self, variable=False, duration=2):
        # The test audio stream contains only silence. A green rectangle stands
        # for an embedded map. The captions are simulated by a white block.
        graph = ('drawbox=16:108:60:120:green:fill,drawbox=40:40:100:20:white:fill'
                 + (",select='not(eq(mod(n,3),1))'" if variable else ''))
        edit._ffmpeg('-f', 'lavfi', '-i', f'color=c=0x222222:s=180x320:r=6:d={duration}',
                     '-f', 'lavfi', '-i', f'anullsrc=r=44100:cl=mono:d={duration}', '-vf', graph,
                     '-fps_mode', 'passthrough', '-c:v', 'libx264', '-c:a', 'aac', self.source)

    def inpaint(self, python, backend, source, result):
        with av.open(source) as f:
            frame = next(f.decode(video=0)).to_ndarray(format='bgr24')
            self.assertLess(frame[170, 45].max(), 10)  # map hidden before OCR
            self.assertGreater(frame[50, 90].min(), 235)
            self.assertEqual(len(f.streams.audio), 0)
        # Simulate successful removal and a deliberately damaged map in the
        # model output. The result must still have the original green map.
        edit._ffmpeg('-i', source, '-vf', 'drawbox=40:40:100:20:0x222222:fill,'
                     'drawbox=16:108:60:120:red:fill', '-fps_mode', 'passthrough', result)
        return dict(text_removal_applied=True, text_detection_status='text_inpainted')

    def test_long_and_variable_rate_video_keep_timestamps_map_and_audio(self):
        self.make_clip(variable=True, duration=20)
        self.vsr.side_effect = self.inpaint
        report = edit.clean_video(self.source, self.output)
        self.assertEqual(report['map_protection'], 'previous_layouts')
        self.assertFalse(report['publish_allowed'])
        self.assertEqual(timestamps(self.source), timestamps(self.output))
        self.assertGreater(timestamps(self.output)[-1], 19)
        self.assertEqual(sound(self.source), sound(self.output))
        with av.open(self.output) as out, av.open(self.source) as src:
            self.assertEqual(src.duration, out.duration)
        with av.open(self.output) as f:
            for frame in f.decode(video=0):
                pixels = frame.to_ndarray(format='bgr24')
                self.assertEqual(pixels.shape, (320, 180, 3))
                self.assertGreater(pixels[170, 45, 1], 100)
                self.assertLess(pixels[50, 90].max(), 50)

    def test_mkv_audio_and_timestamp_rounding(self):
        self.source, self.output = self.source.with_suffix('.mkv'), self.output.with_suffix('.mkv')
        self.make_clip()
        self.vsr.side_effect = self.inpaint
        edit.clean_video(self.source, self.output)
        self.assertEqual(timestamps(self.source), timestamps(self.output))
        self.assertEqual(sound(self.source), sound(self.output))

    def test_model_failure_leaves_source_untouched(self):
        self.make_clip()
        original = self.source.read_bytes()
        self.vsr.side_effect = RuntimeError('model unavailable')
        with self.assertRaisesRegex(RuntimeError, 'model unavailable'):
            edit.clean_video(self.source, self.output)
        self.assertFalse(self.output.exists())
        self.assertEqual(self.source.read_bytes(), original)

    def test_no_text_is_a_byte_identical_copy(self):
        self.make_clip()
        self.vsr.return_value = dict(text_removal_applied=False, text_detection_status='no_text_detected')
        edit.clean_video(self.source, self.output)
        self.assertEqual(self.source.read_bytes(), self.output.read_bytes())
        with self.assertRaises(FileExistsError):
            edit.clean_video(self.source, self.source)
        with self.assertRaises(FileExistsError):
            edit.clean_video(self.source, self.output)

    def test_truncated_inference_never_emits_partial_output(self):
        self.make_clip()
        def truncate(python, backend, source, result):
            edit._ffmpeg('-i', source, '-frames:v', 1, result)
            return dict(text_removal_applied=True)
        self.vsr.side_effect = truncate
        with self.assertRaises(ValueError):
            edit.clean_video(self.source, self.output)
        self.assertFalse(self.output.exists())

    def test_position_validation_and_mask(self):
        box = edit.parse_box('60,10,30,40')
        self.assertEqual(edit.map_bounds(200, 400, box), (120, 40, 180, 200))
        for value in ('0,0,0,0', '60,80,60,30', '-1,0,1,1', 'a,b,c,d', '0,0,100,100'):
            with self.assertRaises(ValueError):
                edit.parse_box(value)
        source = np.full((400, 200, 3), 197, np.uint8)
        edit._merge_frame(source, source.copy(), np.zeros_like(source), (120, 40, 180, 200))
        self.assertTrue((source[40:200, 120:180] == 197).all())
        self.assertFalse(source[0, 0].any())

    def test_story_marker_tracks_different_position(self):
        image = np.zeros((1280, 720, 3), np.uint8)
        edit.cv2.circle(image, (446, 288), 11, (255, 183, 88), -1)
        self.assertEqual(list(edit._markers(image)), [])  # unrelated blue pin
        image[650:652, 440:570] = 240
        image[668:670, 440:570] = 240
        with patch('clean_video.cv2.VideoCapture') as cap:
            cap.return_value.read.return_value = True, image
            box, mode = edit.locate_map(self.source, None)
        self.assertEqual(mode, 'story')
        x, y, right, bottom = edit.map_bounds(720, 1280, box)
        self.assertTrue(x <= 420 and y <= 250 and right >= 660 and bottom >= 676)


class Queue(unittest.TestCase):
    def setUp(self):
        self.s3 = MagicMock()
        self.key = 'backgrounds/ready/şehrim.MOV'
        self.row = dict(Key=self.key, ETag='"v1"', Size=3, LastModified=1)
        self.job = queue.Job(self.key, 3, '"v1"', None)
        self.drafts = []
        def pages(Bucket, Prefix):
            self.assertEqual(Bucket, 'piyaso-tiktok-assets')
            if Prefix == queue.INBOX:
                return [{'Contents': [dict(self.row, Key=Prefix+'a.jpg')]}, {'Contents': [self.row]}]
            self.assertEqual(Prefix, queue.DRAFTS)
            return [{'Contents': self.drafts}]
        self.s3.get_paginator.return_value.paginate.side_effect = pages

    def test_one_video_only_and_idempotent_queue(self):
        self.assertEqual(queue.pending(self.s3), [self.job])
        self.drafts.append({'Key': self.job.prefix+'metadata.json'})
        self.assertEqual(queue.pending(self.s3), [])
        self.row['ETag'] = '"v2"'
        self.assertNotEqual(queue.pending(self.s3)[0].output, self.job.output)

    def test_unsafe_paths_and_override_for_batch_blocked(self):
        for key in ('app_recordings/map.mp4', '../file.mp4', 'backgrounds/ready/../foo.mov',
                    'drafts/piyaso/example.mp4', 'backgrounds/bad\nfile.mov', 'backgrounds/image.png'):
            with self.assertRaises(ValueError):
                queue.pending(self.s3, key)
        with self.assertRaises(ValueError):
            queue.pending(self.s3, box=(1, 2, 3, 4))

    def test_failed_job_needs_explicit_retry(self):
        self.s3.get_object.return_value = {'Body': BytesIO(b'x')}
        with patch('clean_queue.process', side_effect=RuntimeError()), self.assertRaises(RuntimeError):
            queue.run(self.s3, [self.job])
        self.assertEqual(self.s3.put_object.call_args.kwargs['Key'], self.job.prefix+'failed.json')
        self.drafts.append({'Key': self.job.prefix+'failed.json'})
        self.assertEqual(queue.pending(self.s3), [])
        self.s3.head_object.return_value = dict(ETag='"v1"', ContentLength=3)
        self.assertEqual(queue.pending(self.s3, self.key), [self.job])

    def test_manual_title_workflow_never_adds_a_map_or_publishes(self):
        path = Path(__file__).parent/'.github/workflows/piyaso-ready-video.yml'
        workflow = path.read_text(encoding='utf-8')
        self.assertIn('python clean_queue.py', workflow)
        self.assertIn('runs-on: ubuntu-latest', workflow)
        self.assertIn('python clean_queue.py --prepare', workflow)
        for word in ('app_recordings', 'render_day', 'publish.py', 'daily_copy'):
            self.assertNotIn(word, workflow)
        self.assertNotIn('schedule:', path.with_name('vsr-auto-r2.yml').read_text(encoding='utf-8'))
