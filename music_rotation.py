"""Private MP3 library. Persist a separate play order per channel and freeze retries."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import subprocess

import manual_copy as store

PREFIX = 'music/'
MAX_SIZE = 100 * 1024**2


def tracks(s3):
    result = {}
    pages = s3.get_paginator('list_objects_v2').paginate(Bucket=store.BUCKET, Prefix=PREFIX)
    for page in pages:
        for row in page.get('Contents', []):
            key = row['Key']
            if (key.startswith(PREFIX) and key.count('/') == 1 and key.lower().endswith('.mp3')
                    and 0 < row['Size'] <= MAX_SIZE):
                digest = sha256((key + '\0' + row['ETag']).encode()).hexdigest()
                result[digest] = row
    return result


def next_track(pool, previous, offset):
    # Oldest play first. Unplayed new additions enter ahead of repeats.
    order = sorted(pool)
    if not order:
        raise RuntimeError('No MP3 in private music folder')
    start = offset % len(order)
    order = order[start:] + order[:start]
    return min(order, key=lambda track: previous.get(track, ''))


def add_music(video, sound, output):
    def probe(path):
        return json.loads(subprocess.check_output([
            'ffprobe', '-v', 'error', '-show_entries', 'stream=codec_type,duration,codec_name',
            '-of', 'json', str(path)], timeout=30))['streams']
    duration = float(next(s for s in probe(video) if s['codec_type']=='video')['duration'])
    if not 0 < duration <= 3600:
        raise ValueError('Invalid duration')
    subprocess.run(['ffmpeg','-nostdin','-v','error','-xerror','-i',str(video),
                    '-stream_loop','-1','-i',str(sound),'-map','0:v:0','-map','1:a:0',
                    '-map_metadata','-1','-c:v','copy','-c:a','aac','-b:a','192k',
                    '-ar','48000','-ac','2','-t',str(duration),
                    '-af',f'afade=t=out:st={max(0,duration-0.25)}:d=0.25',
                    '-movflags','+faststart',str(output)],check=True,timeout=600)
    info = probe(output)
    if ([s['codec_type'] for s in info] != ['video','audio']
            or info[1]['codec_name'] != 'aac'
            or any(abs(float(s['duration'])-duration) > 0.12 for s in info)):
        raise RuntimeError('Audio/video duration mismatch')


def soundtrack(s3, job, video):
    pool = tracks(s3)
    roles = json.loads(Path(__file__).with_name('config.json').read_text())['draft_channels']
    offset = roles.index(job.channel)
    # One writer per channel via daily workflow concurrency. Never advance in a preview.
    root = 'state/piyaso/music-v1/' + job.channel + '/'
    key = root + job.scheduled_at + '.json'
    saved = store.get(s3, key)
    if saved:
        track = saved['track']
    else:
        prior = max((k for k,_ in store.keys(s3,root) if k < key), default=None)
        history = store.get(s3,prior)['history'] if prior else {}
        track = next_track(pool,history,offset)
    row = pool[track]
    sound = video.with_name('track.mp3')
    with closing(s3.get_object(Bucket=store.BUCKET,Key=row['Key'],IfMatch=row['ETag'])['Body']) as body:
        data = body.read(row['Size']+1)
    if len(data)!=row['Size']:
        raise RuntimeError('Incomplete download')
    sound.write_bytes(data)
    output = video.with_name('with-music.mp4')
    add_music(video,sound,output)
    if not saved:
        history = {k:v for k,v in history.items() if k in pool}
        history[track] = job.scheduled_at
        record = dict(track=track,history=history)
        if not store.put_once(s3,key,record) and store.get(s3,key)!=record:
            raise RuntimeError('Music reservation changed')
    return output,track
