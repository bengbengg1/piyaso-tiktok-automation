"""Schedule only newly rendered, role-bound Instagram Reels and TikTok videos on the daily run."""
import base64
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

import buffer_instagram as ig
import buffer_cities as cities
import buffer_setup
import manual_copy as m
import storage_client
from clean_queue import load_rotation, DRAFTS
from social_captions import channel_times

TR = ZoneInfo('Europe/Istanbul')
MUTATION = """mutation Schedule($input: CreatePostInput!) {
  createPost(input:$input) {
    ... on PostActionSuccess { post { id channelId status dueAt schedulingType } }
    ... on MutationError { message }
  }
}"""


def upload(video, filename, org, kind='video'):
    if not 0 < len(video) <= 100*1024**2:
        raise ValueError('Buffer upload must be 1 byte to 100 MiB')
    def encode(s):
        return base64.b64encode(s.encode()).decode()
    req = Request('https://uploads.buffer.com/uploads', data=video, headers={
        'Authorization': 'Bearer '+os.environ['BUFFER_API_KEY'],
        'Tus-Resumable': '1.0.0', 'Content-Type': 'application/offset+octet-stream',
        'Upload-Length': str(len(video)),
        'Upload-Metadata': 'filename '+encode(filename)+',organizationId '+encode(org)})
    with urlopen(req,timeout=120) as response:
        asset = json.load(response)
    if asset.get('type') != kind or asset.get('status') != 'ready':
        raise RuntimeError('Media not ready')
    return asset['id']


def deliver(s, job, receipt, channel, config, now):
    platform = platform_for(job.channel)
    if (not platform or not healthy(channel, platform)
            or str(Path(job.key).parent) != 'backgrounds/rotation/' + job.channel
            or not receipt.get('track')
            or receipt.get('channel') != job.channel or receipt.get('source_key') != job.key
            or receipt.get('scheduled_at') != job.scheduled_at
            or receipt.get('delivery') != platform+'-automatic'
            or receipt.get('publish_allowed') is not True
            or receipt.get('human_quality_review_required') is not False):
        raise ValueError('Unauthorized slot')
    due = datetime.fromisoformat(job.scheduled_at).astimezone(TR)
    if (due.date()!=now.astimezone(TR).date() or due <= now + timedelta(minutes=2)
            or due.strftime('%H:%M') not in channel_times(job.channel, config, due)):
        raise ValueError('Outside scheduled slot')
    key = job.prefix+platform+'-'
    if m.get(s,key+'confirmed.json'):
        return
    if m.get(s,key+'pending.json'):
        raise RuntimeError('Check existing Buffer post before retrying')
    obj = s.get_object(Bucket=m.BUCKET,Key=job.output)
    meta = obj['Metadata']
    if (meta.get('track')!=receipt['track'] or meta.get('library-id')!=receipt['library_id'] or meta.get('publish-allowed')!='true'
            or meta.get('review-required')!='false' or json.loads(meta['source'])!=job.key):
        raise ValueError('Invalid media receipt')
    data = obj['Body'].read(100*1024**2+1)
    asset = upload(data,Path(job.output).name,channel['org_id'])
    payload = dict(channelId=channel['id'], text=receipt['caption'], mode='customScheduled',
                   schedulingType='automatic', saveToDraft=False, aiAssisted=True,
                   dueAt=due.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z'),
                   assets=[{'video':{'id':asset}}],
                   metadata=({'instagram':{'type':'reel','shouldShareToFeed':True}}
                             if platform=='instagram' else {'tiktok':{'isBrandOrganic':True}}))
    if not m.put_once(s,key+'pending.json',dict(channel=channel['id'],asset=asset,due=job.scheduled_at)):
        raise RuntimeError('Duplicate blocked')
    post = buffer_setup.query_buffer(MUTATION,{'input':payload})['createPost'].get('post')
    if (not post or post['channelId']!=channel['id'] or post['schedulingType']!='automatic'
            or post['status'] != 'scheduled'
            or datetime.fromisoformat(post['dueAt'].replace('Z','+00:00')) != due):
        raise RuntimeError('Review Buffer status')
    m.put_once(s,key+'confirmed.json',post)


def platform_for(role):
    if role in ig.ROLES:
        return 'instagram'
    if role in cities.TARGETS or role == 'tiktok-antalya':
        return 'tiktok'


def healthy(row, platform):
    return (row.get('service','').lower()==platform
            and (platform!='instagram' or row.get('type')=='business')
            and all(row.get(k) is False for k in ('isQueuePaused','isLocked','isDisconnected')))


def targets(s, group, cfg):
    query = buffer_setup.query_buffer
    orgs = query("query { account { organizations { id } } }")['account']['organizations']
    rows = []
    for org in orgs:
        data = query('query { channels(input: {organizationId: '+json.dumps(org['id'])+
                     '}) { id service type isQueuePaused isLocked isDisconnected } }')
        rows.extend(dict(r,org_id=org['id']) for r in data['channels'])
    if group == 'antalya':
        role = 'tiktok-antalya'
        target = cfg['buffer_targets'][role]['id']
        if target != os.environ['BUFFER_CHANNEL_ID'].strip() or target != '6b02c34a8541f09ecb620771':
            raise ValueError('Antalya mismatch')
        ids = {role:target}
    else:
        resolver = {'cities':cities,'instagram':ig}[group]
        saved = m.get(s,resolver.KEY)
        if not saved:
            raise ValueError('Missing private mapping')
        ids = resolver.resolve(rows,saved)
    return {role:next(r for r in rows if r['id']==target) for role,target in ids.items()}


def main():
    group = os.environ['ACCOUNT_GROUP']
    check = os.getenv('GITHUB_EVENT_NAME')=='push'
    if os.getenv('GITHUB_REF')!='refs/heads/main' or not (check or (
            os.getenv('GITHUB_EVENT_NAME')=='schedule' and os.getenv('AUTO_DELIVERY')=='true')):
        raise SystemExit('Daily main schedule only')
    s = storage_client.client()
    cfg = json.loads(Path('config.json').read_text())
    channels = targets(s, group, cfg)
    failed = False
    for role, row in channels.items():
        ok = healthy(row, platform_for(role))
        print(role, 'connected, unlocked and active:', ok)
        failed |= not ok
    if check:
        if failed:
            raise SystemExit('Channel unavailable')
        return
    for prefix in json.loads(os.environ['PREPARED_JOBS']):
        if not prefix.startswith(DRAFTS):
            raise ValueError('Invalid path')
        receipt = m.get(s,prefix+'metadata.json')
        if not receipt or receipt.get('channel') not in channels:
            continue
        role = receipt['channel']
        try:
            job = load_rotation(s,prefix,channels)
            deliver(s,job,receipt,channels[role],cfg,datetime.now(TR))
            print(role, job.scheduled_at, 'Buffer scheduled')
        except Exception as exc:
            print(role, type(exc).__name__)
            failed = True
    if failed:
        raise SystemExit('Check failed Buffer slots')


if __name__ == '__main__':
    main()
