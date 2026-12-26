"""Rotate channel videos and process legacy uploads once, preserving the previous raw footage library."""
from __future__ import annotations

import argparse
from contextlib import closing
from dataclasses import dataclass, asdict
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import tempfile
from zoneinfo import ZoneInfo

from botocore.exceptions import ClientError

import music_rotation
import manual_copy
from social_captions import scheduled_caption, channel_times
import storage_client
import tiktok_title
from clean_video import clean_video, parse_box, TYPES

INBOX = 'backgrounds/ready/'
DRAFTS = 'drafts/piyaso/ready/'
BUCKET = storage_client.bucket_name('assets')


@dataclass(frozen=True)
class Job:
    key: str
    size: int
    etag: str
    box: tuple | None
    channel: str = ''
    scheduled_at: str = ''

    @property
    def prefix(self):
        identity = json.dumps([self.key, self.size, self.etag, self.box], ensure_ascii=False)
        if self.channel:
            identity = json.dumps([self.channel, self.scheduled_at])
        return DRAFTS + sha256(identity.encode()).hexdigest()[:28] + '/'

    @property
    def output(self):
        return self.prefix + 'video' + ('.mp4' if self.channel else Path(self.key).suffix.lower())


def valid_key(key):
    if not key.startswith('backgrounds/') or '..' in key:
        return False
    try:
        storage_client.valid_path(key)
    except ValueError:
        return False
    return Path(key).parent.as_posix() in ('backgrounds', INBOX.rstrip('/')) and Path(key).suffix.lower() in TYPES


def _list(s3, prefix):
    pages = s3.get_paginator('list_objects_v2').paginate(Bucket=BUCKET, Prefix=prefix)
    for page in pages:
        yield from page.get('Contents', [])


def pending(s3, key='', box=None):
    if key:
        # Manual reruns can target one existing file without moving it.
        if not valid_key(key):
            raise ValueError('Geçersiz R2 video yolu')
        head = s3.head_object(Bucket=BUCKET, Key=key)
        rows = [dict(Key=key, Size=head['ContentLength'], ETag=head['ETag'])]
    else:
        if box:
            raise ValueError('Özel harita alanı için tek bir video seçin')
        rows = sorted(_list(s3, INBOX), key=lambda row: row['LastModified'])
    if not rows:
        return []
    existing = {item['Key'] for item in _list(s3, DRAFTS)}
    jobs = []
    for row in rows:
        if not valid_key(row['Key']) or not row['Size'] or not row.get('ETag'):
            if key:
                raise ValueError('Boş veya geçersiz R2 videosu')
            continue
        job = Job(row['Key'], row['Size'], row['ETag'], box)
        if job.prefix+'metadata.json' in existing or (not key and job.prefix+'failed.json' in existing):
            continue
        jobs.append(job)
    return jobs


ROTATION = 'backgrounds/rotation/'


def rotation_jobs(s3, config, day, save=False):
    channels = config['draft_channels']
    pools = {name: [] for name in channels}
    for row in _list(s3, ROTATION):
        key = row['Key']
        channel = Path(key).parent.name
        if channel not in pools or key != ROTATION + channel + '/' + Path(key).name:
            continue
        if not row.get('Size') or not row.get('ETag') or Path(key).suffix.lower() not in TYPES:
            continue
        storage_client.valid_path(key)
        pools[channel].append(row)
    existing = {row['Key'] for row in _list(s3, DRAFTS)}
    schedules = {c: channel_times(c, config, day) for c in channels}
    jobs = []
    for clock in sorted({t for times in schedules.values() for t in times}):
        for channel, pool in pools.items():
            times = schedules[channel]
            if not pool or clock not in times:
                continue
            index = times.index(clock)
            pool.sort(key=lambda r: r['Key'])
            row = pool[(day.toordinal() * len(times) + index) % len(pool)]
            job = Job(row['Key'], row['Size'], row['ETag'], None, channel,
                      f'{day.isoformat()}T{clock}:00+03:00')
            if any(job.prefix+flag in existing for flag in (
                    'metadata.json','tiktok-pending.json','tiktok-confirmed.json')):
                continue
            # Freeze the source across retries, including changes to the folder.
            key = job.prefix+'rotation.json'
            if key in existing or (save and not manual_copy.put_once(s3, key, asdict(job))):
                job = load_rotation(s3, job.prefix, channels)
            jobs.append(job)
    return jobs


def load_rotation(s3, prefix, channels):
    job = Job(**manual_copy.get(s3, prefix+'rotation.json'))
    if (job.prefix != prefix or job.channel not in channels or
            str(Path(storage_client.valid_path(job.key)).parent) != ROTATION + job.channel):
        raise ValueError('Kanal ile video klasörü uyuşmuyor')
    return job


def city_for(job):
    if job.channel.startswith('tiktok-'):
        city = job.channel.removeprefix('tiktok-')
        if city not in manual_copy.CITIES:
            raise ValueError('Tanımsız TikTok şehri')
        return city
    return ''


def _claim(s3, job):
    today = datetime.now(ZoneInfo('Europe/Istanbul')).date().isoformat()
    return manual_copy.reserve_for_day(s3, today, [{'name': job.key}], video_id=job.prefix, city=city_for(job))


def prepare_title(s3, job):
    item = _claim(s3, job)['items'][0]
    key = job.prefix+'title.png'
    try:
        saved = s3.head_object(Bucket=BUCKET, Key=key)
    except ClientError as exc:
        if not manual_copy.not_found(exc):
            raise
        png = tiktok_title.prepare(item['headline'])
        s3.put_object(Bucket=BUCKET, Key=key, Body=png, IfNoneMatch='*',
                      ContentType='image/png', Metadata={'library-id': item['library_id']})
    else:
        if saved['Metadata'].get('library-id') != item['library_id']:
            raise RuntimeError('Başlık ile cümle kaydı farklı')


def automatic_instagram(job):
    return (job.channel in ('instagram-piyasoo', 'instagram-influencer')
            and str(Path(job.key).parent) == ROTATION + job.channel
            and os.getenv('GITHUB_EVENT_NAME') == 'schedule'
            and os.getenv('GITHUB_REF') == 'refs/heads/main'
            and os.getenv('INSTAGRAM_AUTO') == 'true')


def automatic_delivery(job):
    if automatic_instagram(job):
        return 'instagram-automatic'
    if (job.channel in {'tiktok-'+city for city in manual_copy.CITIES}
            and str(Path(job.key).parent) == ROTATION + job.channel
            and os.getenv('GITHUB_EVENT_NAME') == 'schedule'
            and os.getenv('GITHUB_REF') == 'refs/heads/main'
            and os.getenv('TIKTOK_AUTO') == 'true'):
        return 'tiktok-automatic'
    return None


CANVA = 'backgrounds/rotation/tiktok-antalya/Canva.mp4'
CLEAN_SHA = '14949f59ae59a7f8b3799158c90de416b50985755852df48a4fba6d43e715e1e'


def compose(job, source, result, png):
    # Only the exact reviewed, silent Canva export may bypass OCR.
    if job.key == CANVA and sha256(source.read_bytes()).hexdigest() == CLEAN_SHA:
        from clean_video import _restore
        bounds = (390,590,930,1540)
        layer = tiktok_title.place(png,1080,1920,bounds)
        if _restore(source,None,None,result,bounds,layer) != 180:
            raise RuntimeError('Frame count mismatch')
        return dict(headline_added=True, map_protection='verified-canva',
                    protected_xyxy=bounds, title_xyxy=layer[0], text_detection_status='precleaned')
    return clean_video(source, result, job.box, title_png=png)


def _render(s3, job, item):
    # Never use user-controlled filenames on disk or as destination keys.
    with tempfile.TemporaryDirectory() as tmp:
        ext = Path(job.key).suffix.lower()
        source, result = Path(tmp)/('source'+ext), Path(tmp)/('video'+ext)
        title = s3.get_object(Bucket=BUCKET, Key=job.prefix+'title.png')
        with closing(title['Body']) as body:
            if title['Metadata'].get('library-id') != item['library_id']:
                raise RuntimeError('Başlık ile cümle kaydı farklı')
            png = body.read(2*1024*1024)
        obj = s3.get_object(Bucket=BUCKET, Key=job.key, IfMatch=job.etag)
        with closing(obj['Body']) as body, source.open('wb') as target:
            shutil.copyfileobj(body, target)
        if source.stat().st_size != job.size:
            raise RuntimeError('İndirme tamamlanmadı')
        report = compose(job,source,result,png)
        if not report['headline_added']:
            raise RuntimeError('Video cümlesi eklenmedi')
        metadata = {'source': json.dumps(job.key), 'library-id': item['library_id'],
                    'status': report['text_detection_status'], 'protection': report['map_protection'],
                    'protected-xyxy': json.dumps(report['protected_xyxy']),
                    'title-xyxy': json.dumps(report['title_xyxy']),
                    'review-required': 'true', 'publish-allowed': 'false'}
        if automatic_delivery(job):
            result, metadata['track'] = music_rotation.soundtrack(s3,job,result)
            metadata.update({'review-required': 'false', 'publish-allowed': 'true'})
        with result.open('rb') as stream:
            s3.put_object(Bucket=BUCKET, Key=job.output, Body=stream,
                          ContentType=TYPES[result.suffix], IfNoneMatch='*', Metadata=metadata)
        return metadata


def process(s3, job):
    doc = _claim(s3, job)
    item = doc['items'][0]
    # Resume after a partial upload without rendering twice or consuming another line.
    try:
        metadata = s3.head_object(Bucket=BUCKET, Key=job.output)['Metadata']
    except ClientError as exc:
        if not manual_copy.not_found(exc):
            raise
        metadata = _render(s3, job, item)
    if metadata.get('library-id') != item['library_id']:
        raise RuntimeError('Kayıtlı videonun cümlesi farklı')
    config = json.loads(Path(__file__).with_name('config.json').read_text(encoding='utf-8'))
    text = scheduled_caption(job.channel, job.scheduled_at, config) if job.channel else item['caption']
    caption = (text + ' ' + config['hashtags']).strip()
    body = (caption + '\n').encode()
    key = job.prefix+'caption.txt'
    try:
        s3.put_object(Bucket=BUCKET, Key=key, Body=body, ContentType='text/plain; charset=utf-8',
                      IfNoneMatch='*')
    except ClientError as exc:
        if not manual_copy.already_exists(exc):
            raise
        with closing(s3.get_object(Bucket=BUCKET, Key=key)['Body']) as obj:
            if obj.read(len(body)+1) != body:
                raise RuntimeError('Kayıtlı açıklama farklı') from exc
    manual_copy.finalize_day(s3, doc['date'], doc, city=city_for(job))
    receipt = dict(source_key=job.key, library_id=item['library_id'], headline=item['headline'],
                   caption=caption, manual_copy=True, headline_font='TikTok Sans Bold',
                   emoji_font='iamcal/emoji-data Apple 64' if tiktok_title.GLYPHS.search(item['headline']) else None,
                   text_detection_status=metadata['status'], map_protection=metadata['protection'],
                   human_quality_review_required=True, publish_allowed=False)
    if automatic_delivery(job) and metadata.get('publish-allowed') == 'true' and metadata.get('track'):
        receipt.update(delivery=automatic_delivery(job), track=metadata['track'], publish_allowed=True,
                       human_quality_review_required=False)
    if job.channel:
        receipt.update(channel=job.channel, scheduled_at=job.scheduled_at)
    key = job.prefix+'metadata.json'
    if not manual_copy.put_once(s3, key, receipt) and manual_copy.get(s3, key) != receipt:
        raise RuntimeError('Kayıtlı video bilgileri farklı')
    return receipt


def run(s3, jobs):
    failures = 0
    for job in jobs:
        try:
            report = process(s3, job)
        except manual_copy.StockEmpty:
            # Nothing is generated, published or marked bad while stock is empty.
            raise
        except Exception as error:
            failures += 1
            # Leave failed inputs for explicit retry. Don't starve later uploads.
            print(f'Hata {job.prefix} ({type(error).__name__})', flush=True)
            failure = {'source': job.key, 'error': type(error).__name__}
            try:
                s3.put_object(Bucket=BUCKET, Key=job.prefix+'failed.json', IfNoneMatch='*',
                              Body=json.dumps(failure).encode(), ContentType='application/json')
            except ClientError as conflict:
                if conflict.response['Error']['Code'] not in ('412', 'PreconditionFailed'):
                    raise
            continue
        status = 'Kütüphanedeki cümle ve açıklama eklendi'
        line = f'- {status} · `{job.output}` · Harita koruması `{report["map_protection"]}`'
        print(line, flush=True)
        if os.getenv('GITHUB_STEP_SUMMARY'):
            with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as log:
                log.write(line+'\n')
    if failures:
        raise RuntimeError(f'{failures} video işlenemedi')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--check', action='store_true')
    parser.add_argument('--prepare', action='store_true')
    args = parser.parse_args()
    s3 = storage_client.client()
    source = os.getenv('SOURCE_KEY', '')
    box = parse_box(os.getenv('MAP_BOX', ''))
    if box and not source:
        raise ValueError('Özel harita alanı için tek bir video seçin')
    jobs = pending(s3, source, box) if source else []
    config = json.loads(Path(__file__).with_name('config.json').read_text(encoding='utf-8'))
    day = datetime.now(ZoneInfo('Europe/Istanbul')).date()
    if not source and (args.check or args.prepare):
        jobs = rotation_jobs(s3, config, day, save=args.prepare)
    print(f'Bekleyen video sayısı {len(jobs)}', flush=True)
    if args.check:
        print('Music count',len(music_rotation.tracks(s3)))
        for role in config['draft_channels']:
            folder = ROTATION+role+'/'
            print(role, 'videos', sum(1 for row in _list(s3,folder) if row['Size']
                and Path(row['Key']).suffix.lower() in TYPES and str(Path(row['Key']).parent)+'/' == folder))
        for city in manual_copy.CITIES:
            print(city, manual_copy.status(s3, city))
        counts = manual_copy.status(s3)
        print('Kullanılabilir cümle sayısı', counts['available'])
        print('Ayrılmış cümle sayısı', counts['reserved'])
        print('Kullanılmış cümle sayısı', counts['used'])
        print('Tamamlanmış taslak sayısı', sum(
            row['Key'].endswith('/metadata.json') for row in _list(s3, DRAFTS)))
        return
    if args.prepare:
        if any(automatic_delivery(job) for job in jobs) and not music_rotation.tracks(s3):
            raise RuntimeError('Private music folder empty')
        prepared = []
        for job in jobs:
            try:
                prepare_title(s3, job)
            except manual_copy.StockEmpty:
                print(job.channel or 'Genel', 'yeni cümle bekliyor.')
                continue
            prepared.append(job.prefix)
        if os.getenv('GITHUB_OUTPUT'):
            canva_only = bool(prepared) and all(j.key==CANVA for j in jobs if j.prefix in prepared)
            if canva_only:
                canva_only = sha256(s3.get_object(Bucket=BUCKET, Key=CANVA)['Body'].read()).hexdigest()==CLEAN_SHA
            with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as log:
                log.write(f'precleaned={str(canva_only).lower()}\n')
                log.write(f'prepared={json.dumps(prepared)}\n')
        return
    # Match exactly the jobs selected before model installation, even if new
    # files appeared in the meantime. Use the prepared title unchanged.
    selected = json.loads(os.environ['PREPARED_JOBS'])
    by_prefix = {job.prefix: job for job in jobs}
    for prefix in selected:
        if prefix not in by_prefix and prefix.startswith(DRAFTS) and prefix.endswith('/'):
            if manual_copy.get(s3, prefix+'rotation.json') is not None and manual_copy.get(s3, prefix+'metadata.json') is None:
                by_prefix[prefix] = load_rotation(s3, prefix, config['draft_channels'])
    run(s3, [by_prefix[key] for key in selected if key in by_prefix])


if __name__ == '__main__':
    main()
