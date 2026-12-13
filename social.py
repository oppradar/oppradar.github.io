#!/usr/bin/env python3
"""Optional one-shot readers. The main monitor never invokes these."""
import argparse
import json
import os
from pathlib import Path
import sys
import time
import urllib.parse
import urllib.request
from urllib.error import HTTPError, URLError
import sources
from radar import ROOT,save,dump

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        raise ValueError('Unexpected redirect. Credentials were not forwarded.')

def decode(network,data):
    if network=='x':
        if data.get('errors') and not data.get('data'):
            raise ValueError('X returned errors')
        for post in data.get('data',[]):
            if not post['id'].isdigit(): continue
            yield dict(source='X',url='https://x.com/i/status/'+post['id'],
                       published=post['created_at'],text=post['text'],
                       replies=post.get('public_metrics',{}).get('reply_count'))
    else:
        for child in data['data']['children']:
            post=child['data']
            if post.get('stickied') or post.get('over_18') or post.get('removed_by_category') or post.get('locked'):
                continue
            if not post['permalink'].startswith('/r/'): continue
            yield dict(source='Reddit',url='https://www.reddit.com'+post['permalink'],
                       published=sources.iso(post['created_utc']),title=post['title'],
                       text=post.get('selftext',''),replies=post.get('num_comments'))

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('network',choices=['x','reddit'])
    ap.add_argument('--allow-paid-read',action='store_true',help='Approve ONE X search request of up to 10 posts')
    ap.add_argument('--approved-access',action='store_true',help='Confirm approved Reddit API access for this use')
    ap.add_argument('--data',type=Path,default=ROOT/'data')
    args=ap.parse_args()
    user_agent='OpportunityRadar/1.0'
    if args.network=='x':
        if not args.allow_paid_read: ap.error('X disabled. A paid search requires --allow-paid-read.')
        token=os.getenv('RADAR_X_BEARER')
        query=json.loads((ROOT/'settings.json').read_text())['connector_searches']['X']
        params={'query':'('+' OR '.join('('+q.split(' -is:retweet')[0]+')' for q in query)+') -is:retweet lang:en',
                'tweet.fields':'created_at,public_metrics','max_results':10,'sort_order':'recency',
                'start_time':sources.iso(int(time.time())-48*3600)}
        endpoint='https://api.x.com/2/tweets/search/recent?'
    else:
        if not args.approved_access: ap.error('Reddit disabled. Approved access required.')
        token=os.getenv('RADAR_REDDIT_TOKEN')
        user_agent=os.getenv('RADAR_REDDIT_USER_AGENT')
        params={'limit':100,'raw_json':1}
        endpoint='https://oauth.reddit.com/r/forhire+freelance_forhire+slavelabour+DoneDirtCheap/new?'
    if not token or not user_agent: ap.error('Missing credentials or user agent. See README.md.')
    req=urllib.request.Request(endpoint+urllib.parse.urlencode(params),
              headers={'Authorization':'Bearer '+token,'User-Agent':user_agent})
    try:
        with urllib.request.build_opener(NoRedirect()).open(req,timeout=15) as res:
            rows=list(decode(args.network,json.loads(res.read(4_000_000))))
    except HTTPError as exc:
        sys.exit('API returned HTTP '+str(exc.code)+'. Check access, limits and token expiry.')
    except (URLError,ValueError,KeyError,TimeoutError,OSError,TypeError):
        sys.exit('Read failed. Check network and response format before retrying.')
    inbox=args.data/'inbox'
    inbox.mkdir(parents=True,exist_ok=True)
    if rows:
        save(inbox/(args.network+'-'+str(time.time_ns())+'.jsonl'),''.join(dump(r)+'\n' for r in rows))
    print(len(rows),'posts received. The monitor processes the inbox on its next cycle.')

if __name__=='__main__': main()
