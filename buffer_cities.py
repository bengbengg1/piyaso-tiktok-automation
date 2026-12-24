"""Match verified stable channel IDs independently of account names. Never publish."""
import hashlib
import os
import buffer_setup
import manual_copy
import storage_client

KEY = 'state/piyaso/buffer/city-channels.json'
TARGETS = {
    "tiktok-istanbul": "77be32e3ac82b8e1f9dc80eea47bdd78c3e9c6bd64ad0b272be0f03531b5ee7a",
    "tiktok-izmir": "61358347c02186713877a9ff14622a84dadbc4d731c6b8b9ebe431532b7880e3",
    "tiktok-ankara": "807f9acb394de0a175c62e5d7df0de9649b44c6ed3e1f4ddc58a7afbb0f40e61"
}


def resolve(rows, saved=None):
    channels = {r['id'] for r in rows if r.get('id') and str(r.get('service')).lower() == 'tiktok'}
    mapping = {}
    for city, digest in TARGETS.items():
        matches = [k for k in channels if hashlib.sha256(k.encode()).hexdigest() == digest
                   and (saved is None or saved.get(city) == k)]
        if len(matches) == 1 and matches[0] != '6ae4e4cd2f1f5ed648245667':
            mapping[city] = matches[0]
    if len(set(mapping.values())) != len(TARGETS):
        raise SystemExit(f'TikTok channels visible: {len(channels)}, matched: {len(mapping)}. No changes.')
    return mapping


def main():
    if not os.getenv('BUFFER_API_KEY'):
        raise SystemExit('Buffer key missing')
    try:
        rows = buffer_setup.list_channels()
    except Exception as exc:
        raise SystemExit('Buffer read failed: '+type(exc).__name__) from None
    s = storage_client.client()
    saved = manual_copy.get(s, KEY)
    mapping = resolve(rows, saved)
    if saved is None:
        manual_copy.put_once(s, KEY, mapping)
    if manual_copy.get(s, KEY) != mapping:
        raise SystemExit('Mapping conflict')
    for city, channel_id in mapping.items():
        paused = next(r.get('isQueuePaused') for r in rows if r.get('id') == channel_id)
        print(city, 'verified, queue paused:', paused)
    print('Verified three private channel IDs. No posts.')


if __name__ == '__main__':
    main()
