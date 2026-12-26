"""Private panel slide catalog and promotion of complete upload batches."""
from collections import defaultdict
from contextlib import closing
from datetime import timedelta
from hashlib import sha256
from io import BytesIO
import re
import secrets
from zoneinfo import ZoneInfo

from PIL import Image
from botocore.exceptions import ClientError
import manual_copy as store
from social_captions import channel_times

ROOT = 'slides/'
INBOX = 'state/piyaso/panel-slide-inbox/'
CITIES = ('tiktok-istanbul', 'tiktok-ankara', 'tiktok-izmir', 'tiktok-antalya')
TR = ZoneInfo('Europe/Istanbul')
PHOTO = re.compile(r'(?:0[1-9]|10)\.jpg')
DAY = re.compile(r'\d{4}-\d{2}-\d{2}')
MAX_IMAGE = 2 * 1024 * 1024


def inventory(s3, prefix):
    for page in s3.get_paginator('list_objects_v2').paginate(Bucket=store.BUCKET, Prefix=prefix):
        yield from page.get('Contents', ())


def catalog(s3, register_read, ticket):
    groups = defaultdict(set)
    for item in inventory(s3, ROOT):
        parts = item['Key'].split('/')
        if (len(parts) == 4 and parts[1] in CITIES and DAY.fullmatch(parts[2])
                and item['Size'] and (PHOTO.fullmatch(parts[3]) or parts[3] == 'ready.json')):
            groups[tuple(parts[1:3])].add(parts[3])
    series = {role: [] for role in CITIES}
    for (role, day), names in sorted(groups.items()):
        photos = sorted(n for n in names if PHOTO.fullmatch(n))
        if 'ready.json' not in names or not 2 <= len(photos) <= 10:
            continue
        if photos != [f'{n:02d}.jpg' for n in range(1, len(photos)+1)]:
            continue
        series[role].append({'date': day, 'count': len(photos)})
        for photo in photos:
            register_read(f'{ROOT}{role}/{day}/{photo}')
    slots = {}
    for role in CITIES:
        batches = []
        for _ in range(3):
            prefix = f'{INBOX}{role}/{secrets.token_hex(16)}/'
            batches.append({'claim': ticket(s3, prefix+'claim.json'),
                            'complete': ticket(s3, prefix+'complete.json'),
                            'photos': [ticket(s3, prefix+f'{n:02d}.jpg') for n in range(1, 11)]})
        slots[role] = batches
    return series, slots


def find_date(s3, role, now, cfg):
    latest = max((item['Key'].split('/')[2] for item in inventory(s3, f'{ROOT}{role}/')
                  if item['Key'].endswith('/ready.json') and DAY.fullmatch(item['Key'].split('/')[2])),
                 default='')
    today = now.astimezone(TR).date()
    day = max(today, today.fromisoformat(latest) if latest else today)+timedelta(days=1)
    for _ in range(370):
        if (day.isoformat() > latest and day.isoweekday() in cfg['slide_iso_weekdays'][role]
                and '12:30' in channel_times(role, cfg, day)):
            return day.isoformat()
        day += timedelta(days=1)
    raise ValueError('No future slide day in the configured calendar')


def copy_jpeg(s3, source, target, batch):
    try:
        item = s3.head_object(Bucket=store.BUCKET, Key=target)
        if item['Metadata'].get('slide-batch') == batch:
            return
        raise ValueError('Slide output occupied')
    except ClientError as exc:
        if not store.not_found(exc):
            raise
    response = s3.get_object(Bucket=store.BUCKET, Key=source)
    with closing(response['Body']) as body:
        data = body.read(MAX_IMAGE+1)
    if not 0 < len(data) <= MAX_IMAGE:
        raise ValueError('Slide image size')
    with Image.open(BytesIO(data)) as image:
        short, long = sorted(image.size)
        if image.format != 'JPEG' or short > 1080 or long > 1920:
            raise ValueError('Slide image format')
        image.verify()
    s3.put_object(Bucket=store.BUCKET, Key=target, Body=data, ContentType='image/jpeg',
                  Metadata={'slide-batch': batch}, IfNoneMatch='*')


def import_batch(s3, prefix, now, cfg):
    _, _, _, role, batch, _ = (prefix+'complete.json').split('/')
    complete = store.get(s3, prefix+'complete.json')
    count = complete.get('count') if isinstance(complete, dict) else None
    if type(count) is not int or not 2 <= count <= 10:
        raise ValueError('Invalid slide count')
    allocation = store.get(s3, prefix+'allocation.json')
    if allocation is None:
        allocation = {'date': find_date(s3, role, now, cfg)}
        if not store.put_once(s3, prefix+'allocation.json', allocation):
            raise RuntimeError('Slide batch already assigned')
    day = allocation['date']
    if not DAY.fullmatch(day) or day <= now.astimezone(TR).date().isoformat():
        raise ValueError('Assigned slide day is no longer in the future')
    folder = f'{ROOT}{role}/{day}/'
    manifest = {'channel': role, 'scheduled_at': day+'T12:30:00+03:00',
                'count': count, 'publish': True, 'source_series': 'panel-'+batch}
    existing = store.get(s3, folder+'ready.json')
    if existing is not None and existing != manifest:
        raise ValueError('Slide date already occupied')
    if existing is None:
        for index in range(1, count+1):
            name = f'{index:02d}.jpg'
            copy_jpeg(s3, prefix+name, folder+name, batch)
        if not store.put_once(s3, folder+'ready.json', manifest):
            raise RuntimeError('Slide date already assigned')
    store.put_once(s3, prefix+'queued.json', {'date': day, 'count': count})


def import_pending(s3, now, cfg):
    if any(not cfg['slide_iso_weekdays'].get(role) for role in CITIES):
        raise ValueError('Incomplete TikTok slide calendar')
    entries = {item['Key']: item for item in inventory(s3, INBOX)}
    pattern = re.compile(re.escape(INBOX) + r'(?:' + '|'.join(CITIES) + r')/[a-f0-9]{32}/complete\.json')
    keys = [key for key in entries if pattern.fullmatch(key)]
    for key in sorted(keys, key=lambda item: (entries[item]['LastModified'], item)):
        prefix = key[:-len('complete.json')]
        if prefix+'queued.json' in entries:
            continue
        if prefix+'failed.json' in entries:
            continue
        try:
            import_batch(s3, prefix, now, cfg)
        except ValueError:
            store.put_once(s3, prefix+'failed.json', {'status': 'review'})
            print('Slide batch requires review', prefix.split('/')[3])
