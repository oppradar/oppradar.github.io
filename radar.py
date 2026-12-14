#!/usr/bin/env python3
"""Opportunity Radar. Local SQLite storage and atomic handoffs for independent workers."""
import argparse
import concurrent.futures as futures
import csv
import fcntl
import re
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
from urllib.parse import urlsplit
from collections import defaultdict

import signals
import sources
import publish
from sources import iso,epoch
from rank import normal,assess,fingerprint,still_open

ROOT=Path(__file__).resolve().parent
STATES=('new','shortlisted','dismissed','contacted','won','lost')
LANES=('priority','review','watch')

def dump(obj):
    return json.dumps(obj,ensure_ascii=False,separators=(',',':'))

def save(path,txt):
    temp=path.with_suffix(path.suffix+'.tmp')
    temp.write_text(txt,encoding='utf8')
    temp.replace(path)

def connect(folder):
    folder.mkdir(parents=True,exist_ok=True)
    db=sqlite3.connect(folder/'radar.sqlite',timeout=10)
    db.row_factory=sqlite3.Row
    db.executescript("""
    CREATE TABLE IF NOT EXISTS posts (
     id TEXT PRIMARY KEY, data TEXT NOT NULL, published INTEGER, first_seen INTEGER,
     stage TEXT NOT NULL DEFAULT 'new');
    CREATE TABLE IF NOT EXISTS feeds (
     name TEXT PRIMARY KEY, due INTEGER, checked INTEGER, success INTEGER, failures INTEGER,
     etag TEXT, message TEXT, count INTEGER);
    """)
    return db

def ingest(db,rows,s,now,cfg):
    ok=bad=new=0
    for row in rows:
        try:
            src=s if s else dict(name=row['source'],kind='import')
            p=normal(row,src)
            when=epoch(p['published'])
            if when>now+360 or not p['source']:
                raise ValueError()
            ok+=1
            if when<now-cfg['watch_hours']*3600 and not still_open(p,now):
                continue  # older tenders are still stored while their deadline is ahead
            prev=db.execute('SELECT data FROM posts WHERE id=?',(p['id'],)).fetchone()
            if prev:
                old=json.loads(prev[0])
                if old.get('detailed') and not p.get('detailed'):
                    p['detailed']=True
                    p['text']=old['text']
                if len(old['text'])>len(p['text']) and not p['text']:
                    p['text']=old['text']
                if p['kind']=='import' and old['kind']!='import':
                    continue
            else:
                new+=1
            db.execute("""INSERT INTO posts(id,data,published,first_seen) VALUES(?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET data=excluded.data,published=excluded.published""",
                (p['id'],dump(p),when,now))
        except (TypeError,KeyError,AttributeError,ValueError,OverflowError,OSError):
            bad+=1
    if s and s['kind']=='switchyard' and not bad:
        # A request removed from the Public tab leaves the feed at once.
        listed={normal(r,s)['id'] for r in rows}
        for r in db.execute('SELECT id,data FROM posts').fetchall():
            post=json.loads(r[1])
            if post['kind']=='switchyard' and post['source']==s['name'] and r[0] not in listed and not post['inactive']:
                post['inactive']=True
                db.execute('UPDATE posts SET data=? WHERE id=?',(dump(post),r[0]))
    return ok,bad,new

def enrich(s,rows,now,known):
    """Look up a small number of recent original posts, never links in their bodies."""
    host=urlsplit(s['url']).netloc
    attempts=0
    for r in sorted(rows,key=lambda row:row['published'],reverse=True):
        if attempts>=4: break
        if r['url'] in known or r.get('inactive') or epoch(r['published'])<now-14*86400:
            continue
        ident=r['url'].rsplit('/',1)[-1]
        if not re.fullmatch('[0-9]+',ident): continue
        attempts+=1
        time.sleep(0.6)
        try:
            raw,_=sources.fetch('https://'+host+'/t/'+ident+'.json')
            topic=json.loads(raw)
            top=topic['post_stream']['posts'][0]
            if top['post_number']==1 and int(topic['id'])==int(ident):
                r['text']=top['cooked']
                r['detailed']=True
        except Exception as err:
            return err
    return None

def fetch_group(group,now,known):
    results=[]
    misses=0
    for i,(name,s,url,last) in enumerate(group):
        if i:
            time.sleep(float(s.get('spacing',0.55)))
        try:
            data,tag=sources.fetch(url,last.get('etag',''))
            if s['kind']=='tenders' and data:
                data=sources.contracts_finder_pages(data)
            rows=list(sources.parse(s,data))
            if s['kind']=='forum' and not s.get('no_enrich'):
                detail_error=enrich(s,rows,now,known)
                if detail_error:
                    last['detail_error']=detail_error
            results.append((name,s,tag,rows,None,last))
            misses=0
        except Exception as e:
            results.append((name,s,'',[],e,last))
            if isinstance(e,OSError) and not getattr(e,'code',0):
                misses+=1
            # One slow search is not an outage. Stop for this host on a rate limit or block,
            # or after two network errors in a row, and leave the rest for the next run.
            if getattr(e,'code',0) in (401,403,429) or misses>=2:
                for n,src,endpoint,prev in group[i+1:]:
                    results.append((n,src,'',[],e,prev))
                break
    return results

def collect(db,cfg,now):
    groups=defaultdict(list)
    known=set()
    incomplete=set()
    for r in db.execute('SELECT data FROM posts WHERE published>=?',(now-cfg['watch_hours']*3600,)):
        post=json.loads(r[0])
        if post.get('detailed'):
            known.add(post['url'])
        elif post['kind']=='forum' and not post.get('inactive') and not post.get('text'):
            incomplete.add(post['source'])
    for name,s,url in sources.jobs(cfg,now):
        last=dict(db.execute('SELECT * FROM feeds WHERE name=?',(name,)).fetchone() or {})
        # A few seconds' launch jitter must not turn a 15-minute feed into a 30-minute one.
        # Keep error backoff intact even on a fresh deployment.
        due = last.get('due',0)
        if last and not last['failures'] and 'topic details unavailable' not in last['message']:
            due=min(due,last['checked']+int(s['minutes']*60))-60
        if due<=now:
            # An unchanged forum index can still have briefs waiting for a first read.
            # Request that index again on the usual schedule until the backlog is read.
            if s['kind']=='forum' and not s.get('no_enrich') and name in incomplete:
                last['etag']=''
            groups[urlsplit(url).netloc].append((name,s,url,last))
    for host,group in groups.items():
        # A source with many searches can spread them over several runs: the longest
        # waiting go first and the rest stay due for the next run.
        cap=min((int(s['per_run']) for _,s,_,_ in group if s.get('per_run')),default=0)
        if cap and len(group)>cap:
            group.sort(key=lambda g:g[3].get('checked',0))
            del group[cap:]
    with futures.ThreadPoolExecutor(max_workers=6) as pool:
        for results in pool.map(lambda g:fetch_group(g,now,known),groups.values()):
            for name,s,tag,rows,error,last in results:
                delay=max(300,int(s['minutes']*60))
                count=last.get('count',0)
                failures=0
                success=now
                if not error:
                    ok,bad,new=ingest(db,rows,s,now,cfg)
                    count=ok
                    msg=f'{ok} parsed, {new} new in window, {bad} malformed'
                    if 'detail_error' in last:
                        msg+=' / topic details unavailable'
                        delay=max(delay,sources.wait_after(last['detail_error'],1,now))
                    if bad and not ok:
                        error=ValueError('all items malformed')
                if error:
                    tag=last.get('etag','')
                    if getattr(error,'code',None)==304:
                        msg='unchanged'
                    else:
                        failures=last.get('failures',0)+1
                        success=last.get('success',0)
                        delay=max(delay,sources.wait_after(error,failures,now))
                        msg=str(error)[:160]
                db.execute('INSERT OR REPLACE INTO feeds VALUES(?,?,?,?,?,?,?,?)',
                    (name,now+delay,now,success,failures,tag,msg,count))
                print(name,'ERROR' if failures else 'OK',msg,flush=True)
    db.commit()

def inbox(db,folder,cfg,now):
    # Copy files atomically into inbox. A partially invalid file stays for correction.
    errors=0
    for f in sorted((folder/'inbox').iterdir()):
        if f.suffix.lower() not in ('.csv','.jsonl') or f.is_symlink() or not f.is_file():
            continue
        try:
            if f.stat().st_size>8_000_000:
                raise ValueError('file larger than 8 MB')
            with f.open(encoding='utf-8-sig',newline='') as stream:
                rows=list(csv.DictReader(stream)) if f.suffix.lower()=='.csv' else [json.loads(x) for x in stream if x.strip()]
            ok,bad,new=ingest(db,rows,None,now,cfg)
            print(f.name,f'{ok} valid, {bad} invalid, {new} new in window')
            db.commit()
            if bad:
                errors+=1
            else:
                f.rename(folder/'processed'/(str(time.time_ns())+'-'+f.name))
        except (OSError,ValueError,csv.Error,RecursionError) as e:
            print('Input error',f.name,str(e)[:150],file=sys.stderr)
            errors+=1
    return errors

def ranked(db,cfg,now):
    records=[]
    off={x['name'] for x in cfg['sources'] if not x.get('enabled',True)}
    for r in db.execute('SELECT * FROM posts'):  # assess() applies the age limit, except to open tenders
        p=json.loads(r['data'])
        if p['source'] in off:
            continue  # stored before its source was switched off
        source=next((x for x in cfg['sources'] if x['name']==p['source']),None)
        if source:
            p['require']=source.get('require')
            p['board']=source.get('buyer_board',False)
        item=assess(p,now,cfg)
        if item:
            item.update(stage=r['stage'],first_seen=iso(r['first_seen']))
            records.append((item,fingerprint(p)))
    records.sort(key=lambda a:(a[0]['stage']=='new',LANES.index(a[0]['lane']),-a[0]['score'],a[0]['age_hours']))
    seen=set()
    out=[]
    # The same notice can appear on several tender services: keep the most official copy.
    order={'Contracts Finder':0,'Find a Tender':1,'TED':1,'FreeTender':2}
    def notice(p):
        return (re.sub(r'[^a-z0-9]+',' ',p['title'].casefold()).strip(),p['deadline'][:10])
    official={}
    for p,_ in records:
        if p['source'] in order and p.get('deadline'):
            official[notice(p)]=min(official.get(notice(p),9),order[p['source']])
    for item,fp in records:
        if item['source'] in order and item.get('deadline') and official[notice(item)]<order[item['source']]:
            continue
        if fp in seen: continue
        seen.add(fp)
        if item['stage'] in ('new','shortlisted'):
            out.append(item)
    return sorted(out,key=lambda a:(LANES.index(a['lane']),-a['score'],a['age_hours']))

def report(db,folder,cfg,now,errors=0,demo=False,site=None):
    names={n for n,_,_ in sources.jobs(cfg,now)}
    feeds=[dict(r) for r in db.execute('SELECT name,checked,success,due,failures,message,count FROM feeds ORDER BY name') if r['name'] in names]
    items=ranked(db,cfg,now)
    stats={lane:sum(p['lane']==lane for p in items) for lane in LANES}
    healthy=sum(not f['failures'] and f['success']>0 for f in feeds)
    status=dict(generated=iso(now),demo=demo,counts=stats,healthy=healthy,configured=len(names),
                import_errors=errors,feeds=feeds)
    out=folder/'out'
    save(out/'status.json',json.dumps(status,indent=2))
    for name,rows in [('leads',items),('queue',[p for p in items if p['stage']=='new' and p['lane']!='watch']),
                      ('watch',[p for p in items if p['lane']=='watch'])]:
        save(out/(name+'.jsonl'),''.join(dump(p)+'\n' for p in rows))
    save(out/'searches.json',json.dumps(cfg['connector_searches'],indent=2))
    payload=dump(dict(status=status,items=items)).replace('<',r'\u003c').replace('>',r'\u003e').replace('&',r'\u0026')
    save(out/'index.html',(ROOT/'dashboard.html').read_text(encoding='utf8').replace('/*PAYLOAD*/',payload))
    print(iso(now),stats,'| successful queries',healthy,'/',len(names),'|',out/'index.html',flush=True)
    if site and os.getenv('RADAR_NEW_BUSINESSES')=='1':
        try:
            # A separate cold-call list of newly opened businesses. It never enters the lead feed.
            # Set only by the update workflow, so tests and local runs stay offline.
            status['signals']=signals.build(db,site,now)
        except Exception as err:
            print('New businesses skipped:',err,flush=True)
    if site:
        publish.publish(items,status,cfg,site)
    return healthy

def example(now):
    for i,(source,title,text,replies,age) in enumerate([
      ('Example A','Excel reconciliation needed today','Hiring someone for a one-off Excel reconciliation. Budget £550. Payment on delivery.',1,1),
      ('Example B','Need help with a workflow','Looking to hire a freelancer for a Make.com integration.',5,10),
      ('Example C','Python bounty','£800 bounty for a Python CSV importer. Paid after merge.',12,22),
      ('Example D','For hire','I build websites. £500 per project.',0,1)]):
        yield dict(source=source,title=title,text=text,replies=replies,
                   published=iso(now-age*3600),url='https://example.org/demo/'+str(i))

def step(args,folder,cfg):
    now=int(time.time())
    for sub in ('inbox','processed','out'):
        (folder/sub).mkdir(exist_ok=True,parents=True)
    with (folder/'.lock').open('a') as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit('Scan already in progress. Try again in a moment.')
        db=connect(folder)
        try:
            demo=args.command=='demo'
            if demo:
                db.execute('DELETE FROM posts')
                ingest(db,example(now),None,now,cfg)
            if args.command=='mark':
                if len(args.values)!=2 or args.values[1] not in STATES:
                    raise SystemExit('mark ID '+'|'.join(STATES))
                if not db.execute('UPDATE posts SET stage=? WHERE id=?',(args.values[1],args.values[0])).rowcount:
                    raise SystemExit('Unknown lead ID')
            if args.command in ('scan','watch','site'):
                collect(db,cfg,now)
            errors=0 if demo else inbox(db,folder,cfg,now)
            cutoff=now-max(168,cfg['watch_hours'])*3600
            for r in db.execute('SELECT id,published,data FROM posts WHERE published < ?',(cutoff,)).fetchall():
                if not still_open(json.loads(r[2]),now):
                    db.execute('DELETE FROM posts WHERE id=?',(r[0],))
            db.commit()
            site=args.out.resolve() if args.command=='site' else (folder/'site' if demo else None)
            healthy=report(db,folder,cfg,now,errors,demo,site)
            if args.command=='site':
                # Keep the previous public deployment if the scan failed completely.
                return 0 if healthy or not cfg['sources'] else 2
            return 2 if errors or (args.command in ('scan','watch') and not healthy) else 0
        finally:
            db.close()

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('command',nargs='?',default='scan',choices=['scan','watch','refresh','mark','demo','site'])
    ap.add_argument('values',nargs='*')
    ap.add_argument('--hours',type=float,default=48,help='watch duration (default 48)')
    ap.add_argument('--data',type=Path,default=ROOT/'data')
    ap.add_argument('--config',type=Path,default=ROOT/'settings.json')
    ap.add_argument('--out',type=Path,default=ROOT/'public',help='site output folder for the site command')
    args=ap.parse_args()
    folder=args.data.resolve()
    if args.command=='demo':
        folder=folder/'demo'
    if args.command=='watch' and not 0<args.hours<=8760:
        ap.error('Set a positive duration up to 8760 hours')
    end=time.monotonic()+args.hours*3600
    while True:
        cfg=json.loads(args.config.read_text(encoding='utf8'))
        result=step(args,folder,cfg)
        if args.command!='watch' or time.monotonic()>=end:
            return result
        time.sleep(min(60,max(0,end-time.monotonic())))
        if time.monotonic()>=end:
            return result

if __name__=='__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print('Stopped. Saved progress retained.')
