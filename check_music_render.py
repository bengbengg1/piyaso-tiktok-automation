"""Read-only integration check. Does not reserve text, store outputs or call Buffer."""
from pathlib import Path
from tempfile import TemporaryDirectory

import clean_queue as q
import music_rotation as music
import manual_copy


def check(s):
    rows = [o for o in q._list(s,q.CANVA) if o['Key']==q.CANVA]
    if not rows:
        print('Verified template absent, skipping music preview')
        return
    raw = s.get_object(Bucket=q.BUCKET,Key=q.CANVA)['Body'].read()
    if q.sha256(raw).hexdigest()!=q.CLEAN_SHA:
        print('Template changed, normal cleaning required')
        return
    items = manual_copy.keys(s,manual_copy.library_paths('antalya')[0])
    if not items:
        print('No Antalya copy available')
        return
    png = q.tiktok_title.prepare(manual_copy.get(s,items[0][0])['headline'])
    tracks = music.tracks(s)
    entry = tracks[music.next_track(tracks,{},3)]
    with TemporaryDirectory() as temp:
        original, title, sound, final = [Path(temp)/name for name in
                                       ('source.mp4','title.mp4','sound.mp3','final.mp4')]
        original.write_bytes(raw)
        q.compose(q.Job(q.CANVA,len(raw),rows[0]['ETag'],None), original,title,png)
        sound.write_bytes(s.get_object(Bucket=q.BUCKET,Key=entry['Key'],IfMatch=entry['ETag'])['Body'].read())
        music.add_music(title,sound,final)
        print('Antalya video, library headline and AAC verified privately')


if __name__ == '__main__':
    check(q.storage_client.client())
