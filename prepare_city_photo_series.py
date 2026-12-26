"""Convert the uploaded Piyasoo series into dated, private TikTok slide sets."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, datetime, timedelta
from io import BytesIO
import json
from pathlib import Path
import re

from botocore.exceptions import ClientError
from PIL import Image, ImageOps

from city_slides import LIMIT, noon
from instagram_delivery import TR
import manual_copy
import storage_client

BUCKET = storage_client.BUCKET
FIRST_DAY = date(2026, 12, 27)
ROLES = ('tiktok-ankara', 'tiktok-antalya', 'tiktok-istanbul', 'tiktok-izmir')
FILENUM = re.compile(r'^(\d{1,2})(?=\D)|-(\d{2})-')
RECEIPTS = ('tiktok-pending.json', 'tiktok-confirmed.json', 'rotation.json', 'metadata.json')


def entries(s3, prefix):
    for page in s3.get_paginator('list_objects_v2').paginate(Bucket=BUCKET, Prefix=prefix):
        yield from page.get('Contents', ())


def source_sets(s3, role):
    root = f'slides/{role}/'
    groups = {f'{n:02d}': [] for n in range(1, 31)}
    for item in entries(s3, root):
        parts = item['Key'][len(root):].split('/')
        if len(parts) != 2 or parts[0] not in groups or not parts[1].lower().endswith('.png'):
            continue
        match = FILENUM.search(parts[1])
        if not match:
            raise ValueError(f'Cannot determine photo order in {role}/{parts[0]}')
        groups[parts[0]].append((int(match[1] or match[2]), item))
    for series, rows in groups.items():
        rows.sort(key=lambda row: row[0])
        if not 2 <= len(rows) <= 10 or [n for n, _ in rows] != list(range(1, len(rows) + 1)):
            raise ValueError(f'Incomplete or ambiguous photo order in {role}/{series}')
    return groups


def jobs_for(role, cfg):
    day = FIRST_DAY
    found = []
    while len(found) < 30:
        job = noon(role, day, cfg)
        if job:
            found.append(job)
        day += timedelta(days=1)
    return found


def etag(item):
    return item['ETag'].strip('"')


def head(s3, key):
    try:
        return s3.head_object(Bucket=BUCKET, Key=key)
    except ClientError as error:
        if not manual_copy.not_found(error):
            raise
        return None


def check_output(s3, target, source):
    found = head(s3, target)
    if found is not None:
        if (not 0 < found['ContentLength'] <= LIMIT or found['ContentType'] != 'image/jpeg'
                or found['Metadata'].get('source-etag') != etag(source)):
            raise ValueError(f'Existing output differs from source {target}')
    return found


def convert(s3, folder, row):
    number, item = row
    target = f'{folder}{number:02d}.jpg'
    if check_output(s3, target, item):
        return
    obj = s3.get_object(Bucket=BUCKET, Key=item['Key'], IfMatch=item['ETag'])
    with closing(obj['Body']) as body, Image.open(BytesIO(body.read())) as png:
        if png.format != 'PNG':
            raise ValueError(f'Expected PNG at {item["Key"]}')
        image = ImageOps.exif_transpose(png).convert('RGBA')
        image.thumbnail((1080, 1920) if image.height >= image.width else (1920, 1080),
                        Image.Resampling.LANCZOS)
        rgb = Image.new('RGB', image.size, 'white')
        rgb.paste(image, mask=image.getchannel('A'))
        output = BytesIO()
        rgb.save(output, format='JPEG', quality=94, subsampling=0, optimize=True)
    data = output.getvalue()
    if not 0 < len(data) <= LIMIT:
        raise ValueError(f'JPEG size invalid {target}')
    s3.put_object(Bucket=BUCKET, Key=target, Body=data, ContentType='image/jpeg',
                  Metadata={'source-etag': etag(item)}, IfNoneMatch='*')
    if not check_output(s3, target, item):
        raise RuntimeError(f'JPEG verification failed {target}')


def import_role(s3, role, cfg):
    groups = source_sets(s3, role)
    assignments = []
    now = datetime.now(TR)
    for (series, rows), job in zip(groups.items(), jobs_for(role, cfg), strict=True):
        folder = f'slides/{role}/{job.scheduled_at[:10]}/'
        manifest = {'channel': role, 'scheduled_at': job.scheduled_at, 'count': len(rows),
                    'publish': True, 'source_series': series}
        current = manual_copy.get(s3, folder + 'ready.json')
        if current is not None and current != manifest:
            raise ValueError(f'Different series already assigned to {folder}')
        if current is None and (datetime.fromisoformat(job.scheduled_at) <= now
                                or any(head(s3, job.prefix + name) for name in RECEIPTS)):
            raise ValueError(f'Publishing slot has passed or is occupied {folder}')
        assignments.append((folder, rows, manifest, current))
    with ThreadPoolExecutor(max_workers=8) as pool:
        pending = [pool.submit(convert, s3, folder, row)
                   for folder, rows, _, _ in assignments for row in rows]
        for result in pending:
            result.result()
    for folder, rows, manifest, current in assignments:
        if current is None and not manual_copy.put_once(s3, folder + 'ready.json', manifest):
            raise RuntimeError(f'Slides already queued {folder}')
        if manual_copy.get(s3, folder + 'ready.json') != manifest:
            raise RuntimeError(f'Manifest verification failed {folder}')
    print(role, len(assignments), sum(len(rows) for _, rows, _, _ in assignments),
          assignments[0][2]['scheduled_at'], assignments[-1][2]['scheduled_at'], flush=True)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('role', choices=ROLES)
    args = parser.parse_args()
    cfg = json.loads(Path(__file__).with_name('config.json').read_text())
    import_role(storage_client.client(), args.role, cfg)
