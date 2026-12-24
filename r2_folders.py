"""Create missing R2 folder markers without modifying existing objects."""
import json
from pathlib import Path
import storage_client
from botocore.exceptions import ClientError


def setup(s3):
    bucket = storage_client.bucket_name('assets')
    folders = ['backgrounds/rotation/'+name+'/' for name in
               json.loads(Path('config.json').read_text())['draft_channels']]
    def inventory():
        pages = s3.get_paginator('list_objects_v2').paginate(Bucket=bucket, Prefix='backgrounds/')
        return {row['Key']: row['Size'] for page in pages for row in page.get('Contents', [])}
    before = inventory()
    for prefix in ['backgrounds/', 'backgrounds/ready/']:
        print('Legacy', prefix, sum(size > 0 and str(Path(key).parent)+'/' == prefix
                                     for key,size in before.items()))
    for folder in folders:
        if folder not in before:
            try:
                s3.put_object(Bucket=bucket, Key=folder, Body=b'', IfNoneMatch='*',
                              ContentType='application/x-directory')
            except ClientError as exc:
                if exc.response['Error']['Code'] not in ('412', 'PreconditionFailed'):
                    raise
    after = inventory()
    for folder in folders:
        if folder not in after:
            raise RuntimeError('Missing folder '+folder)
        print('Verified', folder, sum(size > 0 and key.startswith(folder)
                                      for key,size in after.items()))
    print('Other nested files', sum(size > 0 and key.count('/') > 1 and
          not key.startswith(tuple(folders+['backgrounds/ready/'])) for key,size in before.items()))


if __name__ == '__main__':
    setup(storage_client.client())
