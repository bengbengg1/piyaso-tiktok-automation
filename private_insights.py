"""Refresh private per-slot status and metrics only for this automation's receipts."""
import json
import math
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

import buffer_setup
import clean_queue as queue
import instagram_delivery as delivery
import manual_copy
import storage_client
from social_captions import channel_times

METRICS = {'views','reactions','comments','shares','saves','reach','averageTimeWatched'}
DEST = 'state/piyaso/insights-v1/'


def iso(d):
    return d.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def can_read_metrics(channels, now):
    # Check permission without fetching any aggregate values, even on empty accounts.
    for org in {c['org_id'] for c in channels.values()}:
        ids = [c['id'] for c in channels.values() if c['org_id']==org]
        query = ('query { aggregatedPostMetrics(input:{organizationId:'+json.dumps(org)+
                 ',channelIds:'+json.dumps(ids)+',startDateTime:"'+iso(now-timedelta(hours=1))+
                 '",endDateTime:"'+iso(now)+'"}) { metricsUpdatedAt } }')
        try:
            if not isinstance(buffer_setup.query_buffer(query).get('aggregatedPostMetrics'),dict):
                return False
        except Exception as exc:
            # Only fixed categories, never log a response body, identifier or token.
            reason=str(exc).lower()
            if any(word in reason for word in ('scope','insightsread','insights:read','permission','forbidden','unauthorized')) or getattr(exc,'code',0)==403:
                print('Insights access denied by Buffer')
            elif getattr(exc,'code',0)==429:
                print('Buffer rate limit')
            else:
                print('Insights check unavailable')
            return False
    return True


def receipts(s, channels, cfg, now):
    found = {x['Key'] for x in queue._list(s,queue.DRAFTS) if x['Key'].endswith('-confirmed.json')}
    seen = set()
    for offset in range(30):
        day = now.date()-timedelta(days=offset)
        for role,channel in channels.items():
            for time in channel_times(role,cfg,day):
                date = day.isoformat()+'T'+time+':00+03:00'
                slot = queue.Job('',0,'',None,role,date)
                key = slot.prefix+delivery.platform_for(role)+'-confirmed.json'
                if key not in found:
                    continue
                post = manual_copy.get(s,key)
                if (not post or post.get('channelId')!=channel['id'] or not post.get('id')
                        or post.get('schedulingType')!='automatic' or post['id'] in seen):
                    continue
                seen.add(post['id'])
                yield (role,date,post['id'],channel['id'],post.get('kind','video'))


def report_row(ref, post):
    role, date, identifier, channel = ref[:4]
    if (not post or post.get('id')!=identifier or post.get('channelId')!=channel
            or post.get('schedulingType')!='automatic'):
        return None
    row = dict(channel=role, kind='slide' if ref[4:]==('slide',) else 'video', due=date, status=post['status'], sent=post.get('sentAt'))
    if row['status']=='sent':
        link=post.get('externalLink') or ''
        url=urlsplit(link)
        if url.scheme=='https' and url.hostname in ('www.tiktok.com','tiktok.com','www.instagram.com','instagram.com'):
            row['url']=link
        if post.get('metrics') and post.get('metricsUpdatedAt'):
            row['metrics'] = {m['type']:m['value'] for m in post['metrics']
                              if m['type'] in METRICS and isinstance(m.get('value'),(int,float))
                              and math.isfinite(m['value']) and m['value']>=0}
            row['updated']=post['metricsUpdatedAt']
    return row


def read_batch(refs, metrics):
    fields='id channelId schedulingType status sentAt externalLink'
    if metrics:
        fields+=' metricsUpdatedAt metrics { type value }'
    selection=' '.join('p%d:post(input:{id:%s}){%s}'%(i,json.dumps(ref[2]),fields)
                       for i,ref in enumerate(refs))
    results=buffer_setup.query_buffer('query { '+selection+' }')
    return [report_row(ref,results.get('p'+str(i))) for i,ref in enumerate(refs)]


def refresh(s, group, now):
    cfg=json.loads(Path('config.json').read_text())
    channels=delivery.targets(s,group,cfg)
    if os.environ.get('INSIGHTS_ONLY_KEY','').strip():
        os.environ['BUFFER_API_KEY']=os.environ['INSIGHTS_ONLY_KEY'].strip()
    path=DEST+group+'.json'
    try:
        previous=json.loads(s.get_object(Bucket=queue.BUCKET,Key=path)['Body'].read(1024*1024))
    except Exception as exc:
        if not manual_copy.not_found(exc):
            raise
        previous={}
    old={(r['channel'],r['due']):r for r in previous.get('posts',[])}
    refs=list(receipts(s,channels,cfg,now))
    access=can_read_metrics(channels,now)
    items=[]
    todo=[]
    allow_history=previous.get('day')!=now.date().isoformat() or os.getenv('GITHUB_EVENT_NAME')!='schedule'
    for ref in refs:
        cached=old.get(ref[:2])
        if cached and not allow_history and ref[1][:10]!=now.date().isoformat() and cached['status']=='sent':
            items.append(cached)
        else:
            todo.append(ref)
    partial=False
    for i in range(0,len(todo),12):
        batch=todo[i:i+12]
        try:
            rows=read_batch(batch,True)
            if any(row and row.get('metrics') for row in rows):
                access=True
        except Exception:
            try:
                rows=read_batch(batch,False)
            except Exception:
                rows=[None]*len(batch)
            partial=True
        for ref,row in zip(batch,rows):
            cached=old.get(ref[:2])
            if row is None:
                partial=True
                row=cached or dict(channel=ref[0],due=ref[1],status='unknown')
            if cached and row.get('status')=='sent' and not row.get('metrics') and cached.get('metrics'):
                row.update(metrics=cached['metrics'],updated=cached['updated'])
            items.append(row)
    data=dict(checked=iso(now),day=now.date().isoformat(),posts=items,insights=access,partial=partial,
              connected={k:delivery.healthy(v,delivery.platform_for(k)) for k,v in channels.items()})
    s.put_object(Bucket=queue.BUCKET,Key=path,Body=json.dumps(data).encode(),
                 ContentType='application/json',CacheControl='private, no-store')
    check=s.get_object(Bucket=queue.BUCKET,Key=path)['Body'].read(1024*1024)
    if json.loads(check)!=data:
        raise RuntimeError('Report readback failed')
    print('Private report verified. Metrics query supported:',access)


if __name__=='__main__':
    try:
        refresh(storage_client.client(),os.environ['ACCOUNT_GROUP'],datetime.now(delivery.TR))
    except Exception as error:
        raise SystemExit('Private report refresh failed: '+type(error).__name__) from None
