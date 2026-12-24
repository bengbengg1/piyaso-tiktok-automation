"""Build the dashboard index in the application's private bucket. No public artifacts."""
from datetime import datetime, timezone, timedelta
from hashlib import sha256
from pathlib import Path
from zoneinfo import ZoneInfo
import json
import re

import storage_client as storage
from social_captions import channel_times

BUCKET = storage.BUCKET
DEST = 'state/piyaso/dashboard-v1/catalog.json'
TITLES = 'state/manual-copy-v4/'
DRAFTS = 'drafts/piyaso/ready/'
VIDEOS = 'backgrounds/rotation/'
TRACKS = 'music/'
INSIGHTS = 'state/piyaso/insights-v1/'
CHANNELS = ('tiktok-istanbul','tiktok-ankara','tiktok-izmir','tiktok-antalya',
            'instagram-piyasoo','instagram-influencer')
TR = ZoneInfo('Europe/Istanbul')
TTL = 6 * 3600
MAX_BYTES = 8 * 1024 * 1024


def listings(s, prefix):
    for page in s.get_paginator('list_objects_v2').paginate(Bucket=BUCKET, Prefix=prefix):
        for item in page.get('Contents', []):
            key = item['Key']
            if not key.startswith(prefix) or not item.get('Size'):
                continue
            rel = key[len(prefix):]
            if re.search(r'[\x00-\x1f\x7f\\]', rel) or any(p in ('','.','..') for p in rel.split('/')):
                continue
            yield rel, item


def slots(now):
    cfg = json.loads(Path(__file__).with_name('config.json').read_text())
    day = now.astimezone(TR).date()
    for channel in CHANNELS:
        for time in channel_times(channel, cfg, day):
            due = day.isoformat() + 'T' + time + ':00+03:00'
            yield sha256(json.dumps([channel, due]).encode()).hexdigest()[:28]


def iso(t):
    return t.astimezone(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')


def build(s, now):
    """Keep only the four libraries, today's status flags and private analytics.
    Never read or include any Buffer receipt, raw drafts, setting or client secret.
    """
    listing = {p:[] for p in (VIDEOS, TRACKS, TITLES, DRAFTS)}
    reads = {}

    def allow(key):
        reads[key] = s.generate_presigned_url('get_object', Params={'Bucket': BUCKET, 'Key': key},
                                               ExpiresIn=TTL, HttpMethod='GET')

    def record(prefix, path, item, readable=True):
        listing[prefix].append([path, item['Size'], item.get('ETag',''), iso(item['LastModified'])])
        if readable:
            allow(prefix + path)

    for path, item in listings(s, VIDEOS):
        parts = path.split('/')
        if len(parts)==2 and parts[0] in CHANNELS and Path(parts[1]).suffix.lower() in ('.mp4','.mov','.mkv'):
            record(VIDEOS, path, item)
    for path, item in listings(s, TRACKS):
        if '/' not in path and path.lower().endswith('.mp3') and item['Size'] <= 104857600:
            record(TRACKS, path, item)
    for path, item in listings(s, TITLES):
        if (re.fullmatch(r'(?:(?:istanbul|izmir|antalya|ankara)/)?(?:stock|used|claims)/[a-f0-9]{32}\.json',path)
                and item['Size'] <= 24576):
            record(TITLES, path, item)
    today = set(slots(now))
    signals = {'metadata.json','failed.json','title.png','tiktok-confirmed.json','instagram-confirmed.json',
               'tiktok-pending.json','instagram-pending.json'}
    for path, _ in listings(s, DRAFTS):
        job, _, name = path.partition('/')
        if job in today and name in signals:
            listing[DRAFTS].append([path,1,'',''])
    for group in ('cities','antalya','instagram'):
        allow(INSIGHTS + group + '.json')
    return {'version':1, 'at':iso(now),'expires':iso(now + timedelta(seconds=TTL-90)),
            'lists':listing, 'reads':reads}


def publish(s, now):
    doc = build(s, now)
    data = json.dumps(doc, ensure_ascii=False, separators=(',',':')).encode()
    if not 0 < len(data) <= MAX_BYTES:
        raise ValueError('Dashboard index size limit')
    s.put_object(Bucket=BUCKET, Key=DEST, Body=data, ContentType='application/json', CacheControl='private, no-store')
    result = s.get_object(Bucket=BUCKET, Key=DEST)['Body'].read(MAX_BYTES+1)
    if data != result:
        raise RuntimeError('Private index verification failed')
    print('Private index stored and verified')


if __name__=='__main__':
    try:
        publish(storage.client(), datetime.now(timezone.utc))
    except Exception as exc:
        raise SystemExit('Private index update failed: ' + type(exc).__name__) from None
