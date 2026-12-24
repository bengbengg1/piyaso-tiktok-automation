"""Read Buffer channels and pin verified Instagram IDs in private storage."""
import hashlib
import os
import buffer_setup
import manual_copy
import storage_client

KEY = 'state/piyaso/buffer/instagram-channels.json'
ROLES = {
    'instagram-piyasoo': '79c61fc0a957265d70b965bc11ecf934a0b0d40466b6c5d50d03608f6cba5db3',
    'instagram-influencer': '116b855210df70e0035c1a9c18225d2de5f7310d1f1ce68ce48531c01c095185',
}


def resolve(rows, saved=None):
    channels = {r['id']: str(r.get('name') or '').strip().lstrip('@').lower()
                for r in rows if r.get('id') and str(r.get('service')).lower() == 'instagram'}
    result = {}
    for role, digest in ROLES.items():
        if saved is None:
            matches = [k for k,name in channels.items() if hashlib.sha256(name.encode()).hexdigest()==digest]
        else:
            matches = [k for k in channels if k == saved.get(role)]
        if len(matches) != 1:
            raise ValueError('Instagram channel mismatch: '+role)
        result[role] = matches[0]
    if len(set(result.values())) != 2:
        raise ValueError('Duplicate Instagram channel')
    return result


def instagram_channels():
    query = buffer_setup.query_buffer
    orgs = query("query { account { organizations { id } } }")['account']['organizations']
    rows = []
    for org in orgs:
        data = query('query { channels(input: {organizationId: "' + org['id'] + '"}) { id name service type isQueuePaused } }')
        rows.extend(dict(r, org_id=org['id']) for r in data['channels'] if r['service'].lower() == 'instagram')
    return rows


if __name__ == '__main__':
    if not os.getenv('BUFFER_API_KEY'):
        raise SystemExit('Instagram key missing')
    try:
        rows = instagram_channels()
    except Exception as err:
        raise SystemExit('Buffer read failed: '+type(err).__name__) from None
    store = storage_client.client()
    saved = manual_copy.get(store, KEY)
    resolved = resolve(rows, saved)
    if saved is None:
        manual_copy.put_once(store, KEY, resolved)
    if manual_copy.get(store, KEY) != resolved:
        raise SystemExit('Instagram mapping conflict')
    for role, channel in resolved.items():
        row = next(r for r in rows if r.get('id') == channel)
        prefix = 'backgrounds/rotation/'+role+'/'
        pages = store.get_paginator('list_objects_v2').paginate(Bucket=manual_copy.BUCKET, Prefix=prefix)
        files = sum(1 for page in pages for obj in page.get('Contents', [])
                    if obj['Size'] and obj['Key'].lower().endswith(('.mp4','.mov')))
        print(role, 'type', row['type'], 'paused', row['isQueuePaused'], 'videos', files)
    print('Both Instagram roles verified. No posts.')
