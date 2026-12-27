"""Account-scoped TikTok commercial music choices and scheduled photo delivery."""
from contextlib import closing
from datetime import datetime, timedelta
from hashlib import sha256
import json
import os
import re
from time import sleep
from urllib.error import HTTPError
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.parse import urlsplit

import manual_copy as state

ROOT = 'state/piyaso/slide-music-v1/'
PRIMARY_HANDLES = {'tiktok-antalya': 'piyasoo.com', 'tiktok-izmir': 'ihsankayaa0'}
CITY_HANDLES = {'tiktok-ankara': 'nurayyildizz06', 'tiktok-istanbul': 'inceselinn'}
HANDLES = PRIMARY_HANDLES | CITY_HANDLES


def workspace(role):
    return 'ZERNIO_CITY_API_KEY' if role in CITY_HANDLES else 'ZERNIO_API_KEY'
CLIP = re.compile(r'[0-9]{8,32}')
ACCOUNT = re.compile(r'[a-f0-9]{24}')
PANEL_SHORTLIST = (
    "6930291170371995650",  # Beautiful and refreshing minimal electro company V(967272)
    "7618781552940828673",  # Sweet and cool city pop R&B(1687060)
    "6817547790831323138",  # Urban / Refreshing / R & B_No466_2
    "7055030359465052161",  # Gentle lo-fi, chill-out R & B(1160754)
    "7054952631143254018",  # Funky Western-style R & B(1029643)
    "7469112703342528528",  # MINHA BABY GIRL (INSTRUMENTAL)
)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


HTTP = build_opener(NoRedirect)


def api(base, path, body=None, request_id=None, key_name='ZERNIO_API_KEY'):
    headers = {'Authorization': 'Bearer ' + os.environ[key_name]}
    if request_id:
        headers['Idempotency-Key'] = request_id
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers['Content-Type'] = 'application/json'
    try:
        with HTTP.open(Request(base + path, data=data, headers=headers), timeout=35) as response:
            return json.load(response)
    except HTTPError as exc:
        raise RuntimeError(f'Zernio HTTP {exc.code}') from None


def v1(path, body=None, *, key_name='ZERNIO_API_KEY'):
    return api('https://zernio.com/api/v1/', path, body, key_name=key_name)


def v2(path, body=None, request_id=None, *, key_name='ZERNIO_API_KEY'):
    return api('https://api.zernio.com/v2/', path, body, request_id, key_name)


def accounts(key_name='ZERNIO_API_KEY'):
    rows = v1('accounts?platform=tiktok',key_name=key_name)['accounts']
    matched = {}
    handles = CITY_HANDLES if key_name == 'ZERNIO_CITY_API_KEY' else PRIMARY_HANDLES
    for role, name in handles.items():
        candidates = [r['_id'] for r in rows if r.get('platform') == 'tiktok'
                      and r.get('isActive') is True and r.get('username', '').lower().lstrip('@') == name
                      and ACCOUNT.fullmatch(r.get('_id', ''))]
        if len(candidates) != 1:
            raise ValueError('Zernio account identity mismatch: ' + role)
        matched[role] = candidates[0]
    return matched


def preview_url(value):
    if not isinstance(value, str) or len(value) > 2000:
        return ''
    u = urlsplit(value)
    host = u.hostname or ''
    suffixes = ('tiktok.com','tiktokcdn.com','tiktokcdn-us.com','tiktokcdn-eu.com','tiktokcdn.net','byteoversea.com')
    if (u.scheme == 'https' and not u.username and not u.password and not u.port
            and any(host == suffix or host.endswith('.'+suffix) for suffix in suffixes)):
        return value
    return ''


def tracks(account_id, key_name='ZERNIO_API_KEY'):
    if not ACCOUNT.fullmatch(account_id):
        raise ValueError('Invalid Zernio account ID')
    result = {}
    for row in v1(f'accounts/{account_id}/tiktok/commercial-music?countryCode=TR',key_name=key_name)['tracks']:
        clip = row.get('clip') or {}
        track_id = str(clip.get('id') or '')
        if not CLIP.fullmatch(track_id) or track_id in result:
            continue
        name = str(row.get('name') or 'İsimsiz parça')[:140]
        artist = str(row.get('artist') or '')[:120]
        result[track_id] = {
            'id': track_id, 'name': name, 'artist': artist,
            'preview': preview_url(clip.get('previewUrl')) or preview_url(row.get('previewUrl')),
        }
    return result


def selected(s3, role):
    prefix = ROOT + role + '/choices/'
    entries = state.keys(s3, prefix)
    if not entries:
        return None
    key, _ = entries[-1]
    doc = state.get(s3, key)
    ids = doc.get('ids', []) if isinstance(doc, dict) else []
    if not isinstance(ids, list) or len(ids) > 100 or any(not isinstance(i,str) or not CLIP.fullmatch(i) for i in ids):
        raise ValueError('Invalid slide music choices')
    return list(dict.fromkeys(ids))


def choose_track(ids, available, scheduled_at):
    eligible = [i for i in ids if i in available]
    if not eligible:
        return None
    offset = int(sha256(scheduled_at.encode()).hexdigest()[:8], 16) % len(eligible)
    return eligible[offset]


def catalog(s3, ticket):
    from secrets import token_hex
    out = {}
    for key_name in ('ZERNIO_API_KEY','ZERNIO_CITY_API_KEY'):
        if not os.getenv(key_name):
            continue
        try:
            matched = accounts(key_name)
        except (RuntimeError, ValueError, KeyError) as exc:
            print(key_name, 'account check unavailable:', type(exc).__name__)
            continue
        for role, account_id in matched.items():
            try:
                available = tracks(account_id,key_name)
            except (RuntimeError, ValueError, KeyError) as exc:
                print(role, 'commercial music unavailable:', type(exc).__name__)
                continue
            approved = selected(s3,role) or []
            choices = dict.fromkeys((*PANEL_SHORTLIST, *approved))
            out[role] = {
                'tracks': [available[i] for i in choices if i in available],
                'selected': approved,
                'writes': [ticket(s3, ROOT+role+'/choices/'+token_hex(16)+'.json') for _ in range(12)],
            }
    return out


def upload_image(name, data, key_name='ZERNIO_API_KEY'):
    info = v1('media/presign', {'filename': name, 'contentType':'image/jpeg','size':len(data)},key_name=key_name)
    upload, public = info['uploadUrl'], info['publicUrl']
    for url in (upload, public):
        p = urlsplit(url)
        if p.scheme != 'https' or not p.hostname or p.username or p.password or p.port:
            raise ValueError('Invalid media upload URL')
    if urlsplit(public).hostname != 'media.zernio.com':
        raise ValueError('Unexpected Zernio media origin')
    with closing(HTTP.open(Request(upload,data=data,method='PUT',
                                  headers={'Content-Type':'image/jpeg'}),timeout=90)):
        pass
    return {'type':'image','url':public}


def wait_for_publication(post, account, key_name):
    post_id = post['id']
    for attempt in range(15):
        for destination in post.get('platforms', []):
            if destination.get('accountId') != account or destination.get('platform') != 'tiktok':
                continue
            if destination.get('status') == 'published':
                url = urlsplit(destination.get('platformPostUrl') or '')
                if url.scheme == 'https' and url.netloc in ('www.tiktok.com', 'tiktok.com'):
                    return f'published {url.scheme}://{url.netloc}{url.path}'
                return 'published on TikTok'
            if destination.get('status') == 'failed':
                raise RuntimeError('Zernio reported TikTok publication failed')
        if post.get('status') in ('failed', 'cancelled'):
            raise RuntimeError('Zernio reported publication failed')
        if attempt < 14:
            sleep(10)
            result = v2(f'posts/{post_id}', key_name=key_name)
            post = result.get('post', result)
    raise RuntimeError('Zernio accepted the post, but TikTok publication is still unconfirmed')


def schedule(s3, job, now, photos, caption, ids, *, publish_now=False):
    due = datetime.fromisoformat(job.scheduled_at)
    if publish_now and due > now:
        raise ValueError('Immediate publishing is only for a missed slot')
    if not publish_now and due <= now+timedelta(minutes=15):
        raise ValueError('Outside the safe scheduling window')
    prefix = job.prefix
    if any(state.get(s3,prefix+name) is not None for name in
           ('tiktok-confirmed.json','tiktok-pending.json','rotation.json','metadata.json')):
        return 'occupied'
    key_name = workspace(job.channel)
    account = accounts(key_name)[job.channel]
    clip = choose_track(ids, tracks(account, key_name), job.scheduled_at) if ids else None
    if clip is None and (ids or not publish_now):
        if publish_now:
            raise RuntimeError('Approved commercial music is unavailable in Zernio')
        state.put_once(s3,prefix+'tiktok-pending.json',
                       {'due':job.scheduled_at,'kind':'slide','provider':'zernio','status':'music-unavailable'})
        return 'no approved commercial music available'
    limits = v2(f'accounts/{account}/publishing-limits?mediaType=photo',key_name=key_name)
    if (limits.get('canPostMore') is not True or
            not any(x.get('value') == 'PUBLIC_TO_EVERYONE' for x in limits['privacyLevels']) or
            not any(x.get('value') == 'brand_organic' for x in limits['commercialContentTypes'])):
        raise ValueError('Zernio account cannot publish a public brand photo post')
    assets = [upload_image(name, data,key_name) for name,data in photos(s3,job)]
    if not 2 <= len(assets) <= 10:
        raise ValueError('Incomplete photo set')
    if not publish_now and due <= datetime.now(due.tzinfo)+timedelta(minutes=5):
        raise ValueError('Missed scheduling deadline')
    if state.get(s3,prefix+'rotation.json') or not state.put_once(s3,prefix+'tiktok-pending.json',
            {'channel':account,'due':job.scheduled_at,'kind':'slide','provider':'zernio','sound':clip}):
        return 'occupied'
    state.put_once(s3,prefix+'slide.json',{'count':len(assets)})
    options = {
        'privacyLevel':'PUBLIC_TO_EVERYONE','allowComment':True,'photoCoverIndex':0,
        'description':caption,'commercialContentType':'brand_organic',
        'autoAddMusic':False,
        'contentPreviewConfirmed':True,'expressConsentGiven':True,
    }
    if clip is not None:
        options['musicSoundInfo'] = {'musicSoundId': clip}
    payload = {'content':caption,'timezone':'Europe/Istanbul','mediaItems':assets,
               'platforms':[{'platform':'tiktok','accountId':account,'platformOptions':options}]}
    if publish_now:
        payload['publishNow'] = True
    else:
        payload['scheduledFor'] = job.scheduled_at
    result = v2('posts',payload,sha256((job.channel+job.scheduled_at).encode()).hexdigest(),key_name=key_name)
    post = result.get('post',result)
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,120}', post.get('id') or ''):
        raise RuntimeError('Review ambiguous Zernio submission before retrying')
    if not publish_now and (post['status'] != 'scheduled' or
            datetime.fromisoformat(post['scheduledFor'].replace('Z','+00:00')) != due):
        raise RuntimeError('Review ambiguous Zernio submission before retrying')
    state.put_once(s3,prefix+'tiktok-confirmed.json',
                   {'id':post['id'],'channelId':account,'dueAt':job.scheduled_at,
                    'status':post['status'],'provider':'zernio','kind':'slide','sound':clip})
    if publish_now:
        return wait_for_publication(post, account, key_name)
    return 'scheduled with approved commercial music'

