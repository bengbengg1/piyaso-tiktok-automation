"""Schedule untouched R2 videos for the evening slot on verified Buffer channels."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path

import buffer_setup
import instagram_delivery as delivery
import manual_copy as state
import storage_client

VIDEO_ROOT = 'ready-videos/'
RECEIPTS = 'state/piyaso/ready-video-v1/'
ROLES = {
    'cities': ('tiktok-istanbul', 'tiktok-ankara', 'tiktok-izmir'),
    'antalya': ('tiktok-antalya',),
    'instagram': ('instagram-piyasoo',),
}
FORMS = {
    'antalya': ('Antalya', 'Antalya’nın', 'Antalya’daki', 'Antalya’da'),
    'ankara': ('Ankara', 'Ankara’nın', 'Ankara’daki', 'Ankara’da'),
    'istanbul': ('İstanbul', 'İstanbul’un', 'İstanbul’daki', 'İstanbul’da'),
    'izmir': ('İzmir', 'İzmir’in', 'İzmir’deki', 'İzmir’de'),
}
MAX_BYTES = 100 * 1024**2


def files(store, role):
    prefix = VIDEO_ROOT + role + '/'
    for page in store.get_paginator('list_objects_v2').paginate(Bucket=state.BUCKET, Prefix=prefix):
        for item in page.get('Contents', ()):
            name = item['Key'][len(prefix):]
            if ('/' not in name and not name.startswith('.') and
                    Path(name).suffix.lower() in ('.mp4', '.mov') and 0 < item['Size'] <= MAX_BYTES):
                yield item


def fingerprint(item):
    return sha256(f"{item['ETag'].strip(chr(34))}:{item['Size']}".encode()).hexdigest()


def caption_for(role, index, config):
    templates = config['templates']
    if role == 'instagram-piyasoo':
        templates = [text for text in templates if '{' not in text]
        return templates[index % len(templates)]
    city = role.removeprefix('tiktok-')
    caption = templates[index % len(templates)].format(*FORMS[city])
    if city == 'antalya':
        caption += '\n\n#piyasa #antalya07 #eskilara #konyaaltı #fyp'
    return caption


def plan(store, role, captions):
    root = RECEIPTS + role + '/'
    used = {Path(key).stem for key, _ in state.keys(store, root + 'files/')}
    confirmed = state.keys(store, root + 'sent/')
    cursor = (captions['antalya_cursor'] if role == 'tiktok-antalya' else 0) + len(confirmed)
    for item in sorted(files(store, role), key=lambda entry: entry['Key']):
        if fingerprint(item) not in used:
            return item, caption_for(role, cursor, captions)
    return None


def send(store, role, channel, selected, due):
    item, caption = selected
    root = RECEIPTS + role + '/'
    file_id = fingerprint(item)
    day_key = root + 'days/' + due.date().isoformat() + '.json'
    if state.get(store, day_key):
        return
    slot = sha256(json.dumps([role, due.isoformat()]).encode()).hexdigest()[:28]
    platform = delivery.platform_for(role)
    regular = f'drafts/piyaso/ready/{slot}/{platform}-'
    if any(state.get(store, regular + suffix) for suffix in ('pending.json', 'confirmed.json')):
        print(role, '21:30 slot already assigned by daily publisher', flush=True)
        return
    download = store.get_object(Bucket=state.BUCKET, Key=item['Key'], IfMatch=item['ETag'])
    try:
        data = download['Body'].read(MAX_BYTES + 1)
    finally:
        download['Body'].close()
    if len(data) != item['Size']:
        raise RuntimeError('Video length changed')
    asset = delivery.upload(data, Path(item['Key']).name, channel['org_id'])
    record = dict(channel=channel['id'], source=item['Key'], asset=asset, due=due.isoformat())
    if not state.put_once(store, day_key, record):
        return
    if not state.put_once(store, root + 'files/' + file_id + '.json', record):
        raise RuntimeError('Video already reserved')
    due_utc = due.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')
    metadata = ({'instagram': {'type': 'reel', 'shouldShareToFeed': True}} if role == 'instagram-piyasoo'
                else {'tiktok': {'isBrandOrganic': True}})
    payload = dict(channelId=channel['id'], text=caption, mode='customScheduled',
                   schedulingType='automatic', saveToDraft=False, dueAt=due_utc,
                   assets=[{'video': {'id': asset}}], metadata=metadata)
    post = buffer_setup.query_buffer(delivery.MUTATION, {'input': payload})['createPost'].get('post')
    if (not post or post['channelId'] != channel['id'] or post['schedulingType'] != 'automatic'
            or post['status'] != 'scheduled'
            or datetime.fromisoformat(post['dueAt'].replace('Z', '+00:00')) != due):
        raise RuntimeError('Review Buffer before retrying')
    state.put_once(store, root + 'sent/' + file_id + '.json', post)


def main():
    group = os.environ['ACCOUNT_GROUP']
    publish = (os.getenv('READY_VIDEO_LIVE') == 'true' and os.getenv('GITHUB_EVENT_NAME') == 'schedule'
               and os.getenv('GITHUB_REF') == 'refs/heads/main')
    base = Path(__file__).parent
    config = json.loads((base / 'config.json').read_text())
    captions = json.loads((base / 'ready_video_captions.json').read_text())
    store = storage_client.client()
    channels = delivery.targets(store, group, config)
    now = datetime.now(delivery.TR)
    due = now.replace(hour=21, minute=30, second=0, microsecond=0)
    publish = publish and now.date().isoformat() >= os.environ['READY_VIDEO_START_DATE']
    if publish and (now.hour < 19 or (due - now).total_seconds() < 180):
        raise RuntimeError('Outside same-day scheduling window')
    errors = []
    for role in ROLES[group]:
        try:
            channel = channels[role]
            if not delivery.healthy(channel, delivery.platform_for(role)):
                raise RuntimeError('Buffer channel unavailable')
            selected = plan(store, role, captions)
            print(role, 'verified target', 'stock available' if selected else 'no ready video', flush=True)
            if publish and selected:
                send(store, role, channel, selected, due)
        except Exception as exc:
            print(role, type(exc).__name__, flush=True)
            errors.append(role)
    if errors:
        raise SystemExit('Ready video checks failed: ' + ', '.join(errors))


if __name__ == '__main__':
    main()
