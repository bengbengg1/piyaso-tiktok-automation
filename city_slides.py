"""One ordered photo set per city and date. All inputs stay in private R2."""
import json
import os
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from PIL import Image
import clean_queue as queue
import instagram_delivery as delivery
import manual_copy as store
import storage_client
import zernio_slide_music
from social_captions import channel_times, scheduled_caption

LIMIT = 20_000_000
CLOCK = '12:30'


def noon(role, day, cfg):
    if (role not in cfg['draft_channels'] or delivery.platform_for(role) != 'tiktok'
            or day.isoweekday() not in cfg['slide_iso_weekdays'].get(role, [])
            or CLOCK not in channel_times(role, cfg, day)):
        return None
    return queue.Job('', 0, '', None, role, f'{day}T{CLOCK}:00+03:00')


def photos(s, job):
    folder = f'slides/{job.channel}/{job.scheduled_at[:10]}/'
    manifest = store.get(s, folder+'ready.json')
    if manifest is None:
        return
    n = manifest.get('count')
    if (manifest.get('publish') is not True or manifest.get('channel') != job.channel
            or manifest.get('scheduled_at') != job.scheduled_at or type(n) is not int or not 2 <= n <= 10):
        raise ValueError('Unapproved set or invalid photo count')
    for i in range(1, n+1):
        name = f'{i:02d}.jpg'
        obj = s.get_object(Bucket=store.BUCKET, Key=folder+name)
        data = obj['Body'].read(LIMIT+1)
        if not 0 < len(data) <= LIMIT:
            raise ValueError('Image size')
        with Image.open(BytesIO(data)) as image:
            w,h=sorted(image.size)
            if image.format != 'JPEG' or w > 1080 or h > 1920:
                raise ValueError('Image format')
            image.load()
        yield name, data


def schedule(s, job, channel, cfg, now):
    due = datetime.fromisoformat(job.scheduled_at)
    if (job != noon(job.channel, now.astimezone(delivery.TR).date(), cfg)
            or due <= now + timedelta(minutes=5) or not delivery.healthy(channel,'tiktok')):
        raise ValueError('Unavailable slot')
    prefix = job.prefix
    if any(store.get(s, prefix+name) is not None for name in
           ('tiktok-confirmed.json','tiktok-pending.json','rotation.json','metadata.json')):
        return 'occupied'
    assets = [{'image':{'id':delivery.upload(data,name,channel['org_id'],'image')}}
              for name,data in photos(s,job)]
    if not assets:
        return 'video'
    payload = dict(channelId=channel['id'], mode='customScheduled', schedulingType='automatic',
                   text=scheduled_caption(job.channel,job.scheduled_at,cfg)+' '+cfg['hashtags'],
                   saveToDraft=False, assets=assets, metadata={'tiktok':{'isBrandOrganic':True}},
                   dueAt=due.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z'))
    # The existing video sender must acquire this same receipt before createPost.
    pending = dict(channel=channel['id'], due=job.scheduled_at, kind='slide')
    if store.get(s,prefix+'rotation.json') or not store.put_once(s,prefix+'tiktok-pending.json',pending):
        return 'occupied'
    store.put_once(s,prefix+'slide.json',{'count':len(assets)})
    post=delivery.buffer_setup.query_buffer(delivery.MUTATION,{'input':payload})['createPost'].get('post')
    if (not post or not post.get('id') or post['channelId'] != channel['id']
            or post['schedulingType'] != 'automatic' or post['status'] != 'scheduled'
            or datetime.fromisoformat(post['dueAt'].replace('Z','+00:00')) != due):
        raise RuntimeError('Unconfirmed Buffer receipt')
    store.put_once(s,prefix+'tiktok-confirmed.json',dict(post, kind='slide'))
    return 'scheduled'


def main():
    event = os.getenv('GITHUB_EVENT_NAME')
    if os.getenv('GITHUB_REF') != 'refs/heads/main' or event not in ('schedule', 'workflow_dispatch', 'push'):
        raise SystemExit('Run city slides on the main branch')
    group=os.environ['ACCOUNT_GROUP']
    if group not in ('cities','antalya'):
        raise SystemExit('TikTok only')
    cfg=json.loads(Path('config.json').read_text())
    now=datetime.now(delivery.TR)
    recovery_date = os.getenv('PUBLISH_SLIDES_DATE', '')
    recovery_cities = os.getenv('PUBLISH_SLIDE_CITIES', '')
    publish_now = bool(recovery_date or recovery_cities)
    if publish_now:
        roles = {f'tiktok-{city.strip()}' for city in recovery_cities.split(',')}
        if (event == 'schedule' or recovery_date != now.date().isoformat()
                or not roles <= zernio_slide_music.HANDLES.keys()
                or any(noon(role, now.date(), cfg) is None for role in roles)):
            raise SystemExit('Specify today in Turkey and only cities with a slide slot today')
    else:
        if event == 'push':
            raise SystemExit('A push is only allowed for the dated slide recovery')
        roles = cfg['slide_iso_weekdays']
    s=storage_client.client()
    failed=False
    channels=None
    for role in cfg['slide_iso_weekdays']:
        if role not in roles:
            continue
        if (role=='tiktok-antalya') != (group=='antalya'):
            continue
        job=noon(role,now.date(),cfg)
        if not job:
            continue
        try:
            if store.get(s,f'slides/{role}/{now.date()}/ready.json') is None:
                if publish_now:
                    print(role, 'no approved slide set for today')
                    failed = True
                    continue
                print(role, 'no set, retain video')
                continue
            if role in zernio_slide_music.HANDLES:
                approved_music = zernio_slide_music.selected(s,role)
                if publish_now or approved_music is not None:
                    if not os.getenv(zernio_slide_music.workspace(role)):
                        raise RuntimeError('Zernio key unavailable')
                    caption = scheduled_caption(role, job.scheduled_at, cfg)+' '+cfg['hashtags']
                    result = zernio_slide_music.schedule(s, job, datetime.now(delivery.TR), photos,
                                                        caption, approved_music, publish_now=publish_now)
                    print(role, result)
                    failed |= publish_now and result == 'occupied'
                    continue
            if channels is None:
                channels=delivery.targets(s,group,cfg)
            print(role,schedule(s,job,channels[role],cfg,datetime.now(delivery.TR)))
        except Exception as exc:
            print(role,type(exc).__name__)
            if publish_now and isinstance(exc, RuntimeError) and str(exc).startswith(('Zernio ', 'Approved commercial music')):
                print(role, str(exc))
            failed=True
    if failed:
        raise SystemExit('Check private receipts before retrying')


if __name__=='__main__':
    main()

