"""Bind once by exact handle, then check only stable IDs. Never publish."""
import hashlib
import os
import buffer_setup
import manual_copy
import storage_client

KEY = 'state/piyaso/buffer/city-channels.json'
TARGETS = {
    'tiktok-istanbul': 'e545c03a4db1b725762c46ebc299fb257478147c0d72f7bc7ed198a28cd4e1a6',
    'tiktok-izmir': '36fb22d72101b849e99b3c2b6ada9bd5928089204bc834cb348d7756810acaad',
    'tiktok-ankara': '211aa759839e5a8aaf5362dcbaa78006a8a2e4cb1350271fed46894f1bfa475f',
}


def resolve(rows, saved=None):
    channels = {r['id']: r for r in rows if r.get('id') and str(r.get('service')).lower() == 'tiktok'}
    mapping = {}
    for city, digest in TARGETS.items():
        if saved is not None:
            matches = [saved.get(city)] if saved.get(city) in channels else []
        else:
            matches = [k for k,r in channels.items() if hashlib.sha256(
                str(r.get('name','')).strip().lstrip('@').lower().encode()).hexdigest() == digest]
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
    print('Verified three private channel IDs. No posts.')


if __name__ == '__main__':
    main()
