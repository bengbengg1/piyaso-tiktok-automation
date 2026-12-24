"""Clean one prepared video, then composite the supplied headline in the same pass."""
from __future__ import annotations

import argparse
from contextlib import ExitStack
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import av
import cv2
import numpy as np

import ai_text_removal
import tiktok_title
from vsr_daily import clean_or_detect_empty

TYPES = {'.mp4': 'video/mp4', '.mov': 'video/quicktime', '.mkv': 'video/x-matroska'}
# Both previous Piyaso layouts fit in this area, including the original Canva example.
DEFAULT_MAP = (0, 30, 52, 61)


def parse_box(value):
    """Left, top, width, height as percentages of the displayed video."""
    if not value:
        return None
    try:
        x, y, w, h = map(float, value.split(','))
        if 0 <= x < x+w <= 100 and 0 <= y < y+h <= 100 and w*h < 10000:
            return x, y, w, h
    except ValueError:
        pass
    raise ValueError('Harita alanı yüzde olarak sol,üst,genişlik,yükseklik olmalı')


def map_bounds(width, height, box):
    x, y, w, h = box
    # Round outwards to cover the entire boundary on subsampled video.
    return (2*math.floor(width*x/200), 2*math.floor(height*y/200),
            min(width, 2*math.ceil(width*(x+w)/200)),
            min(height, 2*math.ceil(height*(y+h)/200)))


def _markers(frame):
    """The existing story card has a blue avatar at 10.4%, 8.9% of its size."""
    h, w = frame.shape[:2]
    mask = cv2.inRange(frame, (222, 153, 57), (255, 211, 119))
    for x, y, a, b, area in cv2.connectedComponentsWithStats(mask)[2][1:]:
        if min(a, b) < 6 or not (.77 < a/b < 1.3 and .58 < area/(a*b) < .91):
            continue
        size = math.sqrt(4*area/math.pi) / .086
        if not .16*w <= size <= .65*w or size*16/9 > .85*h:
            continue
        # Require the two horizontal edges of the reply field too. A blue
        # location pin or street light alone must not determine map placement.
        cx, cy = int(x+a/2), int(y+b/2)
        if cx + size*.47 >= w or cy + 1.44*size >= h:
            continue
        stripe = frame[:, cx:int(cx+.47*size)]
        profile = stripe.min(axis=2).mean(axis=1)
        d = max(1, round(.014*size))
        peaks = [i for i in range(int(cy+1.34*size), min(h-d, int(cy+1.78*size)))
                 if profile[i] > 110 and profile[i]-max(profile[i-d], profile[i+d]) > 15]
        if any(.055*size < j-i < .095*size for i in peaks for j in peaks):
            yield cx, cy, size


def locate_map(source, override):
    if override:
        return override, 'manual'
    cap = cv2.VideoCapture(str(source))
    try:
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        samples = []
        for pct in (.1, .5, .9):
            if n > 0:
                cap.set(cv2.CAP_PROP_POS_FRAMES, int(n*pct))
            ok, frame = cap.read()
            if ok:
                h, w = frame.shape[:2]
                samples.append(list(_markers(frame)))
    finally:
        cap.release()
    # Reject moving lights or ambiguous candidates. The margin includes avatar
    # size uncertainty from compression and the outer corners of the card.
    if len(samples) >= 2:
        stable = [(x, y, s) for x, y, s in samples[0] if all(
            any(abs(x-u) + abs(y-v) < .02*s and abs(t-s) < .1*s for u, v, t in group)
            for group in samples[1:])]
        if len(stable) == 1:
            x, y, s = stable[0]
            left, top = max(0, x-.16*s), max(0, y-.23*s)
            right, bottom = min(w, x+1.04*s), min(h, y+1.9*s)
            return (100*left/w, 100*top/h, 100*(right-left)/w, 100*(bottom-top)/h), 'story'
    return DEFAULT_MAP, 'previous_layouts'


def _ffmpeg(*args):
    subprocess.run(['ffmpeg', '-nostdin', '-v', 'error', '-xerror', *map(str, args)],
                   check=True, timeout=1800)


def _merge_frame(original, before, after, bounds):
    """Use the original frame except around actual model edits. Ignore codec noise."""
    if before.shape != after.shape:
        raise RuntimeError('VSR çıktı boyutu değişti')
    delta = cv2.absdiff(before, after)
    mask = cv2.threshold(cv2.cvtColor(delta, cv2.COLOR_BGR2GRAY), 22, 255, cv2.THRESH_BINARY)[1]
    mask = cv2.dilate(mask, np.ones((11, 11), np.uint8))
    h, w = original.shape[:2]
    mask = cv2.resize(mask, (w, h), interpolation=cv2.INTER_NEAREST)
    x, y, right, bottom = bounds
    mask[y:bottom, x:right] = 0
    if not cv2.countNonZero(mask):
        return False
    cv2.copyTo(cv2.resize(after, (w, h)), mask, original)
    return True


def _restore(source, proxy, cleaned, silent, bounds, layer=None):
    # VSR writes a constant-rate file. Pair by frame number, retaining the
    # source's timestamps even for variable-rate phone recordings.
    changes = 0
    with ExitStack() as stack:
        raw = stack.enter_context(av.open(source))
        out = stack.enter_context(av.open(silent, 'w'))
        video = raw.streams.video[0]
        encoder = out.add_stream('libx264', rate=video.average_rate or 30)
        encoder.time_base = encoder.codec_context.time_base = video.time_base
        encoder.options = {'crf': '16', 'preset': 'veryfast', 'bf': '0'}
        streams = [raw.decode(video=0)]
        if cleaned is not None:
            for path in (proxy, cleaned):
                streams.append(stack.enter_context(av.open(path)).decode(video=0))
        # libx264 defaults the last packet to 1/average_rate. For VFR this
        # can extend or shorten the last frame, even when all PTS match.
        durations = {}

        def mux(packets):
            for packet in packets:
                duration = durations.pop(packet.pts, 0)
                if duration:
                    packet.duration = duration
                out.mux(packet)

        count = 0
        for frame, *comparison in zip(*streams, strict=True):
            pixels = np.ascontiguousarray(np.rot90(frame.to_ndarray(format='bgr24'), frame.rotation//90))
            if not count:
                encoder.height, encoder.width = pixels.shape[:2]
                encoder.pix_fmt = 'yuv420p' if not (encoder.width%2 or encoder.height%2) else 'yuv444p'
            if comparison:
                a, b = comparison
                changes += _merge_frame(pixels, a.to_ndarray(format='bgr24'),
                                        b.to_ndarray(format='bgr24'), bounds)
            if layer is not None:
                tiktok_title.apply(pixels, layer)
            result = av.VideoFrame.from_ndarray(pixels, format='bgr24')
            result.pts, result.time_base = frame.pts, frame.time_base
            durations[frame.pts] = frame.duration
            mux(encoder.encode(result))
            count += 1
        mux(encoder.encode())
    if cleaned is not None and not changes:
        raise RuntimeError('VSR yazı bildirdi ancak korunan alan dışında değişiklik bulunamadı')
    return count


def clean_video(source, output, map_box=None, *, headline=None, title_png=None):
    source, output = Path(source).resolve(), Path(output).resolve()
    if output.exists():
        raise FileExistsError('Kaynak veya mevcut dosya üzerine yazılamaz')
    if source.suffix.lower() not in TYPES or output.suffix.lower() != source.suffix.lower():
        raise ValueError('Giriş ve çıkış aynı uzantıda MP4, MOV veya MKV olmalı')
    backend, python = ai_text_removal.find_vsr()
    ai_text_removal.ensure_vsr_weights(mode='sttn-det')
    box, method = locate_map(source, map_box)
    with av.open(source) as raw:
        first = next(raw.decode(video=0))
        w, h = first.width, first.height
        if first.rotation % 180:
            w, h = h, w
        audio = len(raw.streams.audio)
    bounds = map_bounds(w, h, box)
    layer = None
    if title_png is not None:
        layer = tiktok_title.place(title_png, w, h, bounds)
    elif headline is not None:
        layer = tiktok_title.title_layer(headline, w, h, bounds)
    scale = min(1, 960/max(w, h))
    pw, ph = 2*round(w*scale/2), 2*round(h*scale/2)
    x, y, right, bottom = map_bounds(pw, ph, box)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        root = Path(tmp)
        proxy, cleaned, silent = root/'scan.mp4', root/'vsr.mp4', root/'silent.mp4'
        final = root/('result'+output.suffix.lower())
        # Assign a uniform clock only to the disposable scan. This avoids timestamp
        # rounding and dropped frames on VFR/MKV sources. _restore uses the source clock.
        _ffmpeg('-i', source, '-map', '0:v:0', '-an', '-vf',
                f'scale={pw}:{ph},setsar=1,drawbox={x}:{y}:{right-x}:{bottom-y}:black:fill,'
                'settb=1/24,setpts=N', '-enc_time_base', '1:24',
                '-fps_mode', 'passthrough', '-c:v', 'libx264', '-preset', 'veryfast',
                '-crf', '13', '-pix_fmt', 'yuv420p', proxy)
        report = clean_or_detect_empty(python, backend, proxy, cleaned)
        if report['text_removal_applied'] or layer is not None:
            repaired = cleaned if report['text_removal_applied'] else None
            count = _restore(source, proxy, repaired, silent, bounds, layer)
            _ffmpeg('-copyts', '-i', silent, '-i', source, '-map', '0:v:0', '-map', '1:a?',
                    '-c', 'copy', '-avoid_negative_ts', 'disabled', final)
            with av.open(final) as check:
                video = check.streams.video[0]
                if ((video.width, video.height) != (w, h) or len(check.streams.audio) != audio
                        or sum(1 for _ in check.decode(video=0)) != count):
                    raise RuntimeError('Çıktı boyutu, ses veya kare sayısı hatalı')
        else:
            shutil.copyfile(source, final)
        os.link(final, output)  # Atomic, cannot overwrite a concurrent result.
    return dict(report, map_protection=method, protected_xyxy=bounds,
                title_xyxy=layer[0] if layer else None, headline_added=layer is not None,
                width=w, height=h, audio_streams=audio, publish_allowed=False)


def main(*, require_headline=False):
    parser = argparse.ArgumentParser(description='Hazır videodaki eski yazıyı temizle ve verilen cümleyi ekle')
    parser.add_argument('--headline', required=require_headline, help='Videoya eklenecek cümle')
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--map-box', type=parse_box, help='Harita yüzdeleri (sol,üst,genişlik,yükseklik)')
    args = parser.parse_args()
    print(json.dumps(clean_video(args.source, args.output, args.map_box, headline=args.headline), ensure_ascii=False))


if __name__ == '__main__':
    main()
