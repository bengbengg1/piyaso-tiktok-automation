"""Schedule only newly rendered, role-bound Instagram Reels on the daily run."""
import base64
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

import buffer_instagram as ig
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


def upload(video, filename, org):
    if not 0 < len(video) <= 100*1024**2:
        raise ValueError('Instagram upload must be 1 byte to 100 MiB')
    def encode(s):
        return base64.b64encode(s.encode()).decode()
    req = Request('https://uploads.buffer.com/uploads', data=video, headers={
        'Authorization': 'Bearer '+os.environ['BUFFER_API_KEY'],
        'Tus-Resumable': '1.0.0', 'Content-Type': 'application/offset+octet-stream',
        'Upload-Length': str(len(video)),
        'Upload-Metadata': 'filename '+encode(filename)+',organizationId '+encode(org)})
    with urlopen(req,timeout=120) as response:
        asset = json.load(response)
    if asset.get('type') != 'video' or asset.get('status') != 'ready':
        raise RuntimeError('Video not ready')
    return asset['id']


def deliver(s, job, receipt, channel, config, now):
    if (job.channel not in ig.ROLES or channel.get('service','').lower()!='instagram'
            or channel.get('type') != 'business' or channel.get('isQueuePaused') is not False
            or receipt.get('channel') != job.channel or receipt.get('source_key') != job.key
            or receipt.get('scheduled_at') != job.scheduled_at
            or receipt.get('delivery') != 'instagram-automatic'
            or receipt.get('publish_allowed') is not True
            or receipt.get('human_quality_review_required') is not False):
        raise ValueError('Not an authorized Instagram slot')
    due = datetime.fromisoformat(job.scheduled_at).astimezone(TR)
    if (due.date()!=now.astimezone(TR).date() or due <= now + timedelta(minutes=2)
            or due.strftime('%H:%M') not in channel_times(job.channel, config, due)):
        raise ValueError('Outside scheduled slot')
    key = job.prefix+'instagram-'
    if m.get(s,key+'confirmed.json'):
        return
    if m.get(s,key+'pending.json'):
        raise RuntimeError('Check existing Buffer post before retrying')
    obj = s.get_object(Bucket=m.BUCKET,Key=job.output)
    meta = obj['Metadata']
    if (meta.get('library-id')!=receipt['library_id'] or meta.get('publish-allowed')!='true'
            or meta.get('review-required')!='false' or json.loads(meta['source'])!=job.key):
        raise ValueError('Invalid media receipt')
    data = obj['Body'].read(100*1024**2+1)
    asset = upload(data,Path(job.output).name,channel['org_id'])
    payload = dict(channelId=channel['id'], text=receipt['caption'], mode='customScheduled',
                   schedulingType='automatic', saveToDraft=False, aiAssisted=True,
                   dueAt=due.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z'),
                   assets=[{'video':{'id':asset}}],
                   metadata={'instagram':{'type':'reel','shouldShareToFeed':True}})
    if not m.put_once(s,key+'pending.json',dict(channel=channel['id'],asset=asset,due=job.scheduled_at)):
        raise RuntimeError('Duplicate blocked')
    post = buffer_setup.query_buffer(MUTATION,{'input':payload})['createPost'].get('post')
    if (not post or post['channelId']!=channel['id'] or post['schedulingType']!='automatic'
            or post['status'] != 'scheduled'
            or datetime.fromisoformat(post['dueAt'].replace('Z','+00:00')) != due):
        raise RuntimeError('Review Buffer status')
    m.put_once(s,key+'confirmed.json',post)


def main():
    if (os.getenv('GITHUB_EVENT_NAME')!='schedule' or os.getenv('GITHUB_REF')!='refs/heads/main'
            or os.getenv('INSTAGRAM_AUTO')!='true'):
        raise SystemExit('Daily Instagram schedule only')
    s = storage_client.client()
    cfg = json.loads(Path('config.json').read_text())
    jobs = []
    for prefix in json.loads(os.environ['PREPARED_JOBS']):
        if not prefix.startswith(DRAFTS):
            raise ValueError('Invalid draft path')
        receipt = m.get(s,prefix+'metadata.json')
        if receipt and receipt.get('channel') in ig.ROLES and receipt.get('delivery')=='instagram-automatic':
            jobs.append((load_rotation(s,prefix,ig.ROLES),receipt))
    if not jobs:
        return
    saved = m.get(s,ig.KEY)
    if not saved:
        raise SystemExit('Missing private bindings')
    rows = ig.instagram_channels()
    ids = ig.resolve(rows,saved)
    failed = False
    for job,receipt in jobs:
        try:
            channel = next(r for r in rows if r['id']==ids[job.channel])
            deliver(s,job,receipt,channel,cfg,datetime.now(TR))
        except Exception as exc:
            print(job.channel, job.scheduled_at, type(exc).__name__)
            failed = True
    if failed:
        raise SystemExit('Review failed Instagram slots')


if __name__ == '__main__':
    main()
