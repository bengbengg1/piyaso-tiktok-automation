"""Build the dashboard index in the application's private bucket. No public artifacts."""
from datetime import datetime, timezone, timedelta
from hashlib import sha256
from pathlib import Path
from zoneinfo import ZoneInfo
import json
import re
import os
import secrets
from urllib.parse import quote, urlparse
from urllib.request import build_opener, HTTPRedirectHandler, Request
from urllib.error import HTTPError

import storage_client as storage
from social_captions import channel_times
import panel_slides
import zernio_slide_music

BUCKET = storage.BUCKET
DEST = 'state/piyaso/dashboard-v1/catalog.json'
TITLES = 'state/manual-copy-v4/'
DRAFTS = 'drafts/piyaso/ready/'
VIDEOS = 'backgrounds/rotation/'
TRACKS = 'music/'
READY = 'ready-videos/'
READY_RECEIPTS = 'state/piyaso/ready-video-v1/'
READY_VIDEO_LIMIT = 100 * 1024**2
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


# Each signed upload can create one new object only. Existing library and
# state keys cannot be supplied by the panel or overwritten.
def upload_ticket(s, key):
    params = {'Bucket': BUCKET, 'Key': key}
    put = s.generate_presigned_url('put_object',Params=dict(params, IfNoneMatch='*'),
                                   ExpiresIn=TTL, HttpMethod='PUT')
    get = s.generate_presigned_url('get_object',Params=params,ExpiresIn=TTL,HttpMethod='GET')
    return {'key':key,'put':put,'get':get}


def upload_slots(s):
    out = {}
    for channel in CHANNELS + ('music',):
        root = TRACKS if channel == 'music' else VIDEOS + channel + '/'
        for ext in (('mp3',) if channel == 'music' else ('mp4','mov','mkv')):
            out[channel + '.' + ext] = [
                upload_ticket(s,root+'panel-'+secrets.token_hex(16)+'.'+ext) for _ in range(24)]
    for channel in CHANNELS[:-1]:
        for ext in ('mp4','mov'):
            out['ready-' + channel + '.' + ext] = [
                upload_ticket(s, READY + channel + '/panel-' + secrets.token_hex(16) + '.' + ext)
                for _ in range(24)]
    return out


def check_upload(s):
    # Disposable random probe outside every publishing prefix. Never echo its URLs.
    key = 'state/piyaso/dashboard-v1/checks/'+secrets.token_hex(16)+'.bin'
    ticket = upload_ticket(s,key)
    http = build_opener(NoRedirect)
    data = secrets.token_bytes(128)
    def send():
        req = Request(ticket['put'],data=data,method='PUT',
                      headers={'If-None-Match':'*','Content-Type':'application/octet-stream'})
        with http.open(req,timeout=30) as r:
            if r.status != 200:
                raise RuntimeError('upload test')
    send()
    try:
        try:
            send()
        except HTTPError as e:
            if e.code != 412:
                raise
        else:
            raise RuntimeError('overwrite test')
        with http.open(ticket['get'],timeout=30) as r:
            if r.read(129) != data:
                raise RuntimeError('readback')
    finally:
        s.delete_object(Bucket=BUCKET,Key=key)
    print('Isolated upload, overwrite protection and readback verified')


def ready_queue(s, items):
    queue = {}
    for path, size, etag, _ in items:
        role, name = path.split('/')
        if name.startswith('.') or size > READY_VIDEO_LIMIT:
            continue
        if role not in queue:
            prefix = READY_RECEIPTS + role + '/files/'
            used = {Path(key).stem for key, _ in listings(s, prefix)}
            queue[role] = [0, used]
        count, used = queue[role]
        # Same ETag/size fingerprint as the evening publisher's receipt names.
        file_id = sha256(f"{etag.strip(chr(34))}:{size}".encode()).hexdigest()
        if file_id not in used:
            used.add(file_id)
            queue[role][0] = count + 1
    return {role: count for role, (count, _) in queue.items()}


def tiktok_profiles():
    profiles = {}
    for key, handles in (('ZERNIO_API_KEY', zernio_slide_music.PRIMARY_HANDLES),
                         ('ZERNIO_CITY_API_KEY', zernio_slide_music.CITY_HANDLES)):
        if not os.getenv(key):
            continue
        try:
            accounts = zernio_slide_music.v1('accounts?platform=tiktok', key_name=key)['accounts']
            for role, handle in handles.items():
                matches = [row for row in accounts if row.get('platform') == 'tiktok'
                           and row.get('isActive') is True
                           and str(row.get('username', '')).lower().lstrip('@') == handle]
                if len(matches) != 1:
                    continue
                row = matches[0]
                avatar = next((url for field in ('profilePicture', 'profilePictureUrl', 'avatarUrl', 'avatar',
                                                 'profileImageUrl', 'profile_image_url')
                               if (url := zernio_slide_music.preview_url(row.get(field)))), '')
                profiles[role] = {'handle': handle, 'avatar': avatar}
        except (OSError, TypeError, ValueError, KeyError, RuntimeError) as exc:
            print('TikTok profile details unavailable:', type(exc).__name__)
    return profiles


def build(s, now):
    """Keep only the four libraries, today's status flags and private analytics.
    Never read or include any Buffer receipt, raw drafts, setting or client secret.
    """
    listing = {p:[] for p in (VIDEOS, TRACKS, TITLES, DRAFTS, READY)}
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
    for path, item in listings(s, READY):
        parts = path.split('/')
        if len(parts) == 2 and parts[0] in CHANNELS[:-1] and Path(parts[1]).suffix.lower() in ('.mp4','.mov'):
            record(READY, path, item)
    for path, item in listings(s, TRACKS):
        if '/' not in path and path.lower().endswith('.mp3') and item['Size'] <= 104857600:
            record(TRACKS, path, item)
    for path, item in listings(s, TITLES):
        if (re.fullmatch(r'(?:(?:istanbul|izmir|antalya|ankara)/)?(?:stock|used|claims)/[a-f0-9]{32}\.json',path)
                and item['Size'] <= 24576):
            record(TITLES, path, item)
    today = set(slots(now))
    signals = {'slide.json','metadata.json','failed.json','title.png','tiktok-confirmed.json','instagram-confirmed.json',
               'tiktok-pending.json','instagram-pending.json'}
    for path, _ in listings(s, DRAFTS):
        job, _, name = path.partition('/')
        if job in today and name in signals:
            listing[DRAFTS].append([path,1,'',''])
    for group in ('cities','antalya','instagram'):
        allow(INSIGHTS + group + '.json')
    slide_series, slide_uploads = panel_slides.catalog(s, allow, upload_ticket)
    try:
        slide_music = zernio_slide_music.catalog(s, upload_ticket)
    except Exception as exc:
        print('Commercial music catalog unavailable:', type(exc).__name__)
        slide_music = {}
    return {'readyQueue':ready_queue(s, listing[READY]), 'tiktokProfiles':tiktok_profiles(),
            'slideMusic':slide_music,'slideSeries':slide_series, 'slideUploads':slide_uploads, 'version':1, 'at':iso(now),'expires':iso(now + timedelta(seconds=TTL-90)),
            'slideDays':json.loads(Path(__file__).with_name('config.json').read_text())['slide_iso_weekdays'],
            'lists':listing, 'reads':reads, 'uploads':upload_slots(s)}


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


SERVICE = 'https://piyasoo-github-sync.burak-esoy-7169.chatgpt.site'


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def notify(s):
    # Only a short-lived GET for the private index. No bucket keys or public artifacts.
    link = s.generate_presigned_url('get_object', Params={'Bucket': BUCKET, 'Key': DEST},
                                    ExpiresIn=TTL, HttpMethod='GET')
    aud = SERVICE + '/github/' + sha256(link.encode()).hexdigest()
    endpoint = os.environ['ACTIONS_ID_TOKEN_REQUEST_URL']
    if urlparse(endpoint).scheme != 'https' or not urlparse(endpoint).hostname.endswith('.actions.githubusercontent.com'):
        raise ValueError('unexpected issuer endpoint')
    request = Request(endpoint + ('&' if '?' in endpoint else '?') + 'audience=' + quote(aud,safe=''),
                      headers={'Authorization':'Bearer ' + os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']})
    http = build_opener(NoRedirect)
    with http.open(request,timeout=15) as r:
        token = json.load(r)['value']
    body = json.dumps({'url': link}).encode()
    upload = Request(SERVICE+'/github', data=body,
                     headers={'Content-Type':'application/json','X-GitHub-OIDC':token})
    try:
        with http.open(upload,timeout=25) as r:
            if r.status != 204:
                raise RuntimeError('Unconfirmed delivery')
    except HTTPError as exc:
        print('Panel service HTTP status:',exc.code)
        raise
    print('Private panel delivery confirmed')


if __name__=='__main__':
    try:
        client = storage.client()
        if os.getenv('GITHUB_EVENT_NAME')=='push':
            check_upload(client)
        now = datetime.now(timezone.utc)
        cfg = json.loads(Path(__file__).with_name('config.json').read_text())
        panel_slides.import_pending(client, now, cfg)
        publish(client, now)
        notify(client)
    except Exception as exc:
        raise SystemExit('Private index update failed: ' + type(exc).__name__) from None
