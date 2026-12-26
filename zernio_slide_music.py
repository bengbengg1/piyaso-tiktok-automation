"""Account-scoped TikTok commercial music choices and scheduled photo delivery."""
from contextlib import closing
from datetime import datetime, timedelta
from hashlib import sha256
import json
import os
import re
from urllib.error import HTTPError
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.parse import urlsplit

import manual_copy as state

ROOT = 'state/piyaso/slide-music-v1/'
HANDLES = {'tiktok-antalya': 'piyasoo.com', 'tiktok-izmir': 'ihsankayaa0'}
CLIP = re.compile(r'[0-9]{8,32}')
ACCOUNT = re.compile(r'[a-f0-9]{24}')
PANEL_SHORTLIST = (
    "6930291170371995650",  # Beautiful and refreshing minimal electro company V(967272)
    "7618781552940828673",  # Sweet and cool city pop R&B(1687060)
    "6817547790831323138",  # Urban / Refreshing / R & B_No466_2
    "7055030359465052161",  # Gentle lo-fi, chill-out R & B(1160754)
    "7054952631143254018",  # Funky Western-style R & B(1029643)
    "6964535234368915457",  # Electro style jingle(99334)
    "6830459092805355521",  # 【Refresh】 Transparency, Hope, Corporate VP, Introduction V
    "7469112703342528528",  # MINHA BABY GIRL (INSTRUMENTAL)
)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


HTTP = build_opener(NoRedirect)


def api(base, path, body=None, request_id=None):
    headers = {'Authorization': 'Bearer ' + os.environ['ZERNIO_API_KEY']}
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


def v1(path, body=None):
    return api('https://zernio.com/api/v1/', path, body)


def v2(path, body=None, request_id=None):
    return api('https://api.zernio.com/v2/', path, body, request_id)


def accounts():
    rows = v1('accounts?platform=tiktok')['accounts']
    matched = {}
    for role, name in HANDLES.items():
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


def tracks(account_id):
    if not ACCOUNT.fullmatch(account_id):
        raise ValueError('Invalid Zernio account ID')
    result = {}
    for row in v1(f'accounts/{account_id}/tiktok/commercial-music?countryCode=TR')['tracks']:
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
    if not os.getenv('ZERNIO_API_KEY'):
        return {}
    from secrets import token_hex
    out = {}
    for role, account_id in accounts().items():
        available = tracks(account_id)
        approved = selected(s3,role) or []
        choices = dict.fromkeys((*PANEL_SHORTLIST, *approved))
        out[role] = {
            'tracks': [available[i] for i in choices if i in available],
            'selected': approved,
            'writes': [ticket(s3, ROOT+role+'/choices/'+token_hex(16)+'.json') for _ in range(12)],
        }
    return out


def upload_image(name, data):
    info = v1('media/presign', {'filename': name, 'contentType':'image/jpeg','size':len(data)})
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


def schedule(s3, job, now, photos, caption, ids):
    due = datetime.fromisoformat(job.scheduled_at)
    if due <= now+timedelta(minutes=15):
        raise ValueError('Outside the safe scheduling window')
    prefix = job.prefix
    if any(state.get(s3,prefix+name) is not None for name in
           ('tiktok-confirmed.json','tiktok-pending.json','rotation.json','metadata.json')):
        return 'occupied'
    account = accounts()[job.channel]
    clip = choose_track(ids, tracks(account), job.scheduled_at)
    if clip is None:
        state.put_once(s3,prefix+'tiktok-pending.json',
                       {'due':job.scheduled_at,'kind':'slide','provider':'zernio','status':'music-unavailable'})
        return 'no approved commercial music available'
    limits = v2(f'accounts/{account}/publishing-limits?mediaType=photo')
    if (limits.get('canPostMore') is not True or
            not any(x.get('value') == 'PUBLIC_TO_EVERYONE' for x in limits['privacyLevels']) or
            not any(x.get('value') == 'brand_organic' for x in limits['commercialContentTypes'])):
        raise ValueError('Zernio account cannot publish a public brand photo post')
    assets = [upload_image(name, data) for name,data in photos(s3,job)]
    if not 2 <= len(assets) <= 10:
        raise ValueError('Incomplete photo set')
    if due <= datetime.now(due.tzinfo)+timedelta(minutes=5):
        raise ValueError('Missed scheduling deadline')
    if state.get(s3,prefix+'rotation.json') or not state.put_once(s3,prefix+'tiktok-pending.json',
            {'channel':account,'due':job.scheduled_at,'kind':'slide','provider':'zernio','sound':clip}):
        return 'occupied'
    state.put_once(s3,prefix+'slide.json',{'count':len(assets)})
    options = {
        'privacyLevel':'PUBLIC_TO_EVERYONE','allowComment':True,'photoCoverIndex':0,
        'description':caption,'commercialContentType':'brand_organic',
        'musicSoundInfo':{'musicSoundId':clip},'autoAddMusic':False,
        'contentPreviewConfirmed':True,'expressConsentGiven':True,
    }
    payload = {'content':caption,'scheduledFor':job.scheduled_at,'timezone':'Europe/Istanbul',
               'mediaItems':assets,
               'platforms':[{'platform':'tiktok','accountId':account,'platformOptions':options}]}
    result = v2('posts',payload,sha256((job.channel+job.scheduled_at).encode()).hexdigest())
    post = result.get('post',result)
    if (not post.get('id') or post['status'] != 'scheduled' or
            datetime.fromisoformat(post['scheduledFor'].replace('Z','+00:00')) != due):
        raise RuntimeError('Review ambiguous Zernio submission before retrying')
    state.put_once(s3,prefix+'tiktok-confirmed.json',
                   {'id':post['id'],'channelId':account,'dueAt':job.scheduled_at,
                    'status':'scheduled','provider':'zernio','kind':'slide','sound':clip})
    return 'scheduled with approved commercial music'
