"""Read-only connectors. No API keys, paid requests, crawling or login automation."""
import csv
import datetime as dt
import email.utils
import html
import io
import json
import os
import re
import time
import urllib.parse as url
import urllib.request as http
import xml.etree.ElementTree as ET

UTC = dt.timezone.utc
REDDIT_ENV = ('RADAR_REDDIT_CLIENT_ID','RADAR_REDDIT_CLIENT_SECRET','RADAR_REDDIT_USER_AGENT')
_reddit = {}

def iso(ts):
    return dt.datetime.fromtimestamp(ts, UTC).isoformat(timespec='seconds').replace('+00:00','Z')

def epoch(raw):
    if isinstance(raw, (int,float)):
        return int(raw)
    try:
        date = dt.datetime.fromisoformat(raw.replace('Z','+00:00'))
    except ValueError:
        date = email.utils.parsedate_to_datetime(raw)
    if date.tzinfo is None:
        raise ValueError('timezone required')
    return int(date.timestamp())

def clean(s):
    s = re.sub(r'<[a-zA-Z/!][^>]{0,500}>', ' ', str(s or '')[:24000])
    return ' '.join(html.unescape(s).split())[:5000]

def canonical(raw):
    p = url.urlsplit(raw.strip())
    if p.scheme != 'https' or not p.hostname or p.username or re.search(r'[\s\\\x00-\x1f]', raw):
        raise ValueError('invalid HTTPS link')
    q = [(k,v) for k,v in url.parse_qsl(p.query,keep_blank_values=True)
         if not k.lower().startswith('utm_') and k.lower() not in ('fbclid','gclid','ref_src')]
    return url.urlunsplit(('https',p.netloc.lower(),p.path.rstrip('/') or '/',url.urlencode(q),''))
    
TENDER_LOOKBACK_DAYS=90

def jobs(cfg,now):
    since = iso(now-cfg['watch_hours']*3600)
    tender_since = iso(now-TENDER_LOOKBACK_DAYS*86400)  # tenders stay open past 14 days, so look further back
    for s in cfg['sources']:
        if not s.get('enabled',True):
            continue
        if s['kind']=='reddit' and not all(os.getenv(k) for k in REDDIT_ENV):
            continue  # off until approved Reddit API keys are configured
        for phrase in s.get('queries',['']):
            kind = s['kind']
            if kind == 'tenders':
                endpoint = 'https://www.contractsfinder.service.gov.uk/Published/Notices/OCDS/Search?' + url.urlencode(dict(
                    publishedFrom=tender_since[:-1],publishedTo=iso(now)[:-1],stages='tender',limit=100))
            elif kind == 'findtender':
                # UK Find a Tender OCDS API. Each entry reads one 3-hour slice of recent updates,
                # so a day of notices is covered every run without paging.
                start=int(phrase)
                endpoint = 'https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages?' + url.urlencode(dict(
                    limit=100,updatedFrom=iso(now-(start+3)*3600)[:-1],updatedTo=iso(now-start*3600)[:-1]))
            elif kind == 'ted':
                # EU TED search API (anonymous). fetch() sends this as the JSON body of a POST.
                endpoint = 'https://api.ted.europa.eu/v3/notices/search?' + url.urlencode(dict(
                    q='buyer-country='+phrase+' AND notice-type IN (cn-standard cn-social pin-cfc-standard) AND publication-date>='+since[:10].replace('-',''),
                    limit=250))
            elif kind == 'canadabuys':
                # Government of Canada open data: every open federal tender notice, as one CSV
                # (Open Government Licence - Canada). The file carries an ETag, so unchanged runs are cheap.
                endpoint = 'https://canadabuys.canada.ca/opendata/pub/openTenderNotice-ouvertAvisAppelOffres.csv'
            elif kind == 'github':
                endpoint = 'https://api.github.com/search/issues?' + url.urlencode(dict(
                    q='is:issue is:open no:assignee created:>='+since[:10]+' '+phrase,
                    sort='created',order='desc',per_page=100))
            elif kind == 'hn':
                params = dict(query=phrase,numericFilters='created_at_i>'+str(epoch(since)),hitsPerPage=70)
                if s.get('tags'):
                    params['tags'] = s['tags']
                endpoint = 'https://hn.algolia.com/api/v1/search_by_date?' + url.urlencode(params)
            elif kind == 'freelancer':
                params=dict(query=phrase,limit=100,full_description='true',owner_info='true')
                page=re.fullmatch(r'(?:all )?page ([1-9]|1[0-5])',phrase)
                if page:
                    # A keyword-free sweep (for example, every fixed-price project of $1,000 or more
                    # from the six markets), newest first, one page of 100 per entry.
                    params.update(query='',offset=(int(page[1])-1)*100)
                params.update(s.get('params',{}))
                endpoint = 'https://www.freelancer.com/api/projects/0.1/projects/active/?' + url.urlencode(params,doseq=True)
            elif kind == 'pph':
                # Public listing pages only (robots.txt allows these paths and ?page=).
                if not re.fullmatch(r'[a-z-]+(?:\?page=[2-5])?',phrase):
                    raise ValueError('unexpected PeoplePerHour path')
                endpoint = 'https://www.peopleperhour.com/freelance-jobs/'+phrase
            elif kind == 'reddit':
                base = 'https://oauth.reddit.com/r/'+url.quote(s['subreddits'],safe='+')
                endpoint = (base+'/search?'+url.urlencode(dict(q=phrase,restrict_sr=1,sort='new',t='week',limit=100,raw_json=1))
                            if phrase else base+'/new?limit=100&raw_json=1')
            elif kind == 'mastodon':
                endpoint = ('https://'+s.get('instance','mastodon.social')+'/api/v1/timelines/tag/'
                            + url.quote(phrase.lstrip('#'),safe='')+'?limit=40')
            elif kind == 'switchyard':
                # The published Public tab of Switchyard's moderation sheet, as CSV.
                endpoint = s.get('url','')
                if not re.match(r'https://docs\.google\.com/spreadsheets/d/e/[\w-]+/pub\?',endpoint):
                    continue  # not set up yet
            elif kind == 'bluesky':
                endpoint = 'https://api.bsky.app/xrpc/app.bsky.feed.searchPosts?' + url.urlencode(dict(
                    q=phrase,sort='latest',lang='en',since=since,limit=75))
            else:
                endpoint = s['url'].replace('{q}',url.quote(phrase,safe=''))
            if not endpoint.startswith('https://'):
                raise ValueError('Use HTTPS feed URLs only')
            yield s['name']+(' / '+phrase if phrase else ''),s,endpoint

class HTTPSOnly(http.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        if not newurl.startswith('https://'):
            raise ValueError('blocked insecure redirect')
        new=super().redirect_request(req,fp,code,msg,headers,newurl)
        if new is not None and url.urlsplit(newurl).netloc!=url.urlsplit(req.full_url).netloc:
            new.remove_header('Authorization')
        return new

def reddit_token():
    '''Application-only OAuth token for Reddit's official API, cached until shortly before expiry.'''
    if _reddit.get('expires',0)>time.time():
        return _reddit['token']
    import base64
    pair=os.environ['RADAR_REDDIT_CLIENT_ID']+':'+os.environ['RADAR_REDDIT_CLIENT_SECRET']
    req=http.Request('https://www.reddit.com/api/v1/access_token',data=b'grant_type=client_credentials',
        headers={'User-Agent':os.environ['RADAR_REDDIT_USER_AGENT'],
                 'Authorization':'Basic '+base64.b64encode(pair.encode()).decode()})
    with http.build_opener(HTTPSOnly()).open(req,timeout=12) as r:
        data=json.loads(r.read(100_000))
    _reddit.update(token=data['access_token'],expires=time.time()+int(data.get('expires_in',3600))-120)
    return _reddit['token']

TED_FIELDS=['publication-number','notice-title','publication-date','notice-type','estimated-value-lot','estimated-value-cur-lot',
            'buyer-name','deadline-receipt-tender-date-lot','description-lot','classification-cpv','links']

def fetch(endpoint,etag=''):
    headers={'User-Agent':'OpportunityRadar/1.0 (personal feed reader)', 'Accept':'*/*'}
    if url.urlsplit(endpoint).netloc in ('freetender.net','www.peopleperhour.com'):
        headers['User-Agent']='SwitchyardRadar/1.0 (+https://github.com/oppradar/oppradar.github.io/issues)'
    if url.urlsplit(endpoint).netloc=='oauth.reddit.com':
        headers.update({'User-Agent':os.environ['RADAR_REDDIT_USER_AGENT'],'Authorization':'Bearer '+reddit_token()})
    if etag:
        headers['If-None-Match']=etag
    # The token Actions provides raises GitHub's search limit. It is only ever sent to GitHub's API.
    if os.getenv('GITHUB_TOKEN') and url.urlsplit(endpoint).netloc=='api.github.com':
        headers['Authorization']='Bearer '+os.environ['GITHUB_TOKEN']
    body=None
    if url.urlsplit(endpoint).netloc=='api.ted.europa.eu':
        query=dict(url.parse_qsl(url.urlsplit(endpoint).query))
        body=json.dumps(dict(query=query['q'],fields=TED_FIELDS,limit=int(query.get('limit',100)))).encode()
        headers.update({'Content-Type':'application/json','Accept':'application/json'})
        headers.pop('If-None-Match',None)
        endpoint=endpoint.split('?')[0]
    with http.build_opener(HTTPSOnly()).open(http.Request(endpoint,data=body,headers=headers),timeout=12) as r:
        cap=12_000_000 if url.urlsplit(endpoint).netloc=='canadabuys.canada.ca' else 4_000_000
        data=r.read(cap+1)
        if len(data)>cap:
            raise ValueError('over %d MB'%(cap//1_000_000))
        return data,r.headers.get('ETag','')

def contracts_finder_pages(data,limit=12):
    """Follow Contracts Finder's links.next (at most `limit` pages) and merge the releases.
    A later page that fails keeps the pages already read."""
    host='www.contractsfinder.service.gov.uk'
    merged=json.loads(data)
    releases=list(merged.get('releases') or [])
    nxt=(merged.get('links') or {}).get('next')
    for _ in range(limit):
        if not nxt or url.urlsplit(nxt).scheme!='https' or url.urlsplit(nxt).netloc!=host:
            break
        time.sleep(0.6)
        try:
            page=json.loads(fetch(nxt)[0])
        except Exception:
            break
        releases+=page.get('releases') or []
        nxt=(page.get('links') or {}).get('next')
    merged['releases']=releases
    return json.dumps(merged).encode()

def rss(data):
    if re.search(br'<!DOCTYPE|<!ENTITY',data.replace(b'\0',b''),re.I):
        raise ValueError('unsafe XML')
    root=ET.fromstring(data)
    for node in root.iter():
        node.tag=node.tag.rsplit('}',1)[-1]
    if root.tag not in ('rss','feed','RDF'):
        raise ValueError('not an RSS or Atom response')
    for el in root.iter():
        if el.tag not in ('entry','item'):
            continue
        def first(*tags):
            for tag in tags:
                item=el.find(tag)
                if item is not None and item.text:
                    return ''.join(item.itertext())
            return ''
        link=next((a.get('href') or a.text for a in el.findall('link')
                   if a.get('rel','alternate')=='alternate'),None)
        yield dict(title=first('title'),text=first('encoded','content','description','summary'),
                   published=first('pubDate','published','date','updated'),url=link or first('guid'))

# Only explicit build projects in the six supported markets. FreeTender's public
# JSON Feed carries date-only issue dates and ISO timestamps for closing times.
MARKETS={'GB':'United Kingdom','US':'United States','CA':'Canada','AU':'Australia','NZ':'New Zealand','IE':'Ireland'}
DIGITAL_PROJECT=re.compile(r'\b(?:web ?sites?|web design|web development|web portals?|crm|chatbots?|voice assistants?|(?:accounts payable|business process|workflow|invoice|document) automation|customer relationship management|ai (?:solution|chat|agent|assistant)s?|llms?)\b',re.I)

def free_tenders(obj):
    # Prefer the earliest issue date for syndicated notices.
    seen=set()
    for item in sorted(obj['items'],key=lambda i:i.get('date_published') or ''):
        t=item.get('_tender') or {}
        market=MARKETS.get(t.get('country'))
        link=item.get('url') or ''
        if not market or not re.fullmatch(r'https://freetender\.net/tender/[\w-]+',link):
            continue
        title=re.sub(r'^Ireland – World wide web \(www\) site design services – ','',item.get('title') or '',flags=re.I)
        if not DIGITAL_PROJECT.search(title) or re.search(r'\b(?:licen[cs]es?|renewal|staffing|vacancy|training courses|award notice)\b',title,re.I):
            continue
        if t.get('notice_type') not in ('rfp','rfq','itb','tender') or not t.get('closing_date') or not t.get('buyer'):
            continue
        amount,code=t.get('value'),t.get('currency')
        sign={'GBP':'£','USD':'$','EUR':'€','CAD':'$','AUD':'$','NZD':'$'}.get(code)
        if amount and (not sign or not isinstance(amount,(int,float)) or amount>1_000_000):
            continue  # exclude enterprise framework contracts
        budget=sign+format(amount,',.0f') if amount and amount>0 else ''
        day=item.get('date_published') or ''
        if re.fullmatch(r'\d{4}-\d\d-\d\d',day):
            day+='T00:00:00Z'
        key=(title.casefold(),t['buyer'],t['closing_date'][:10])
        if key in seen: continue
        seen.add(key)
        yield dict(title=title,text='Tender from '+t['buyer']+' in '+market+'. See the notice for eligibility and submission details.',
                   url=link,published=day,deadline=t['closing_date'],client_budget=budget,currency=code,client_market=market)


# PeoplePerHour renders each listing page with its data as one JSON object.
PPH_STATE=b'window.PPHReact.initialState='
PPH_LINK=re.compile(r'https://www\.peopleperhour\.com/freelance-jobs/[a-z0-9-]+/[a-z0-9-]+/[a-z0-9-]+-\d+')

def pph_time(raw):
    """Listing times are London local time without an offset."""
    when=dt.datetime.strptime(raw,'%Y-%m-%d %H:%M:%S')
    try:
        from zoneinfo import ZoneInfo
        return when.replace(tzinfo=ZoneInfo('Europe/London')).astimezone(UTC).isoformat()
    except Exception:
        return when.replace(tzinfo=UTC).isoformat()

def pph_jobs(data,allowed):
    start=data.find(PPH_STATE)
    if start<0:
        title=re.search(rb'<title[^>]*>([^<]{0,80})',data)
        raise ValueError('PeoplePerHour page without listing data ('+(title[1].decode('utf-8','replace').strip() if title else str(len(data))+' bytes')+')')
    state,_=json.JSONDecoder().raw_decode(data[start+len(PPH_STATE):].decode('utf-8','replace'))
    for item in (state.get('entities') or {}).get('projects',{}).values():
        a=item.get('attributes') or {}
        client=a.get('client') or {}
        country=client.get('country') or ''
        link=a.get('url') or ''
        if a.get('item_type')!='job' or a.get('item_state')!='open' or not a.get('open') or a.get('privacy')!='P':
            continue
        if not PPH_LINK.fullmatch(link) or (allowed and country not in allowed):
            continue
        sign={'GBP':'£','USD':'$','EUR':'€'}.get(a.get('currency'),'')
        hourly='/hr' if a.get('project_type')=='hourly' else ''
        budget=f"Budget: {sign}{a['budget']:g}{hourly} {a.get('currency','')}" if sign and a.get('budget') else ''
        where=', '.join(x for x in (client.get('city'),country) if x)
        yield dict(title=clean(a.get('title')),text=' '.join(x for x in (clean(a.get('proj_desc')),budget+'.' if budget else '','Client location: '+where+'.' if where else '') if x),
                   published=pph_time(a['posted_dt']),url=link,client_market=country,client_budget=budget,
                   currency=a.get('currency') or '',replies=a.get('proposalCount'))

# ---------- Projects posted on Switchyard ----------
# Businesses post through Switchyard's form. The owner copies approved requests, in their own
# words, into a Public tab. Only these columns may appear there. Anything else stops the import,
# so a name, email or phone number can never reach the feed by mistake.
POSTED_COLUMNS=('ref','date','needs','business','town','country','budget','timescale','details','status','replies')
POSTED_REQUIRED=('ref','date','needs','business','country','details')
POSTED_COUNTRIES={'uk':'United Kingdom','united kingdom':'United Kingdom','great britain':'United Kingdom','england':'United Kingdom',
    'scotland':'United Kingdom','wales':'United Kingdom','northern ireland':'United Kingdom','ireland':'Ireland',
    'us':'United States','usa':'United States','united states':'United States','united states of america':'United States',
    'canada':'Canada','australia':'Australia','new zealand':'New Zealand'}
POSTED_MONEY={'United Kingdom':('£','GBP'),'Ireland':('€','EUR'),'United States':('$','USD'),'Canada':('$','CAD'),
    'Australia':('$','AUD'),'New Zealand':('$','NZD')}
# What a business can tick on the form: (pattern, Radar section, words for the headline).
POSTED_NEEDS=((r'web ?site','Websites','a website'),(r'shop|store|e-?commerce','Online stores','an online shop'),
    (r'receptionist|phone|calls?\b','Chatbots & voice agents','an AI receptionist'),(r'chat ?bot','Chatbots & voice agents','a chatbot'),
    (r'automat','Workflow automation','a task automated'),(r'crm|booking','CRM & sales','a CRM or booking system'),
    (r'\bapps?\b|software','Apps & software','an app or software'),(r'not sure','','advice on what to build'))
PRIVATE_DETAIL=re.compile(r'(?:https?://|www\.)\S+|[\w.%+-]+@[\w.-]+\.\w+|\+?\d[\d ().-]{7,}\d',re.I)

def posted_time(raw):
    raw=raw.strip()
    for f in ('%Y-%m-%dT%H:%M:%S%z','%Y-%m-%dT%H:%M:%SZ','%Y-%m-%d %H:%M:%S','%Y-%m-%d %H:%M','%Y-%m-%d',
              '%d/%m/%Y %H:%M:%S','%d/%m/%Y %H:%M','%d/%m/%Y'):
        try:
            when=dt.datetime.strptime(raw,f)
            break
        except ValueError:
            continue
    else:
        raise ValueError('date not understood: '+raw[:20])
    if when.tzinfo:
        return when.astimezone(UTC).isoformat()
    try:
        from zoneinfo import ZoneInfo
        return when.replace(tzinfo=ZoneInfo('Europe/London')).astimezone(UTC).isoformat()
    except Exception:
        return when.replace(tzinfo=UTC).isoformat()

def posted_jobs(data,s):
    rows=list(csv.reader(io.StringIO(data.decode('utf-8-sig'))))
    if not rows:
        return
    head=[re.sub(r'[^a-z]','',h.casefold()) for h in rows[0]]
    for i,h in enumerate(head):
        if h not in POSTED_COLUMNS and (h or any(len(r)>i and r[i].strip() for r in rows[1:])):
            raise ValueError('Public tab has a column that is not allowed: '+rows[0][i][:30])
    missing=[c for c in POSTED_REQUIRED if c not in head]
    if missing:
        raise ValueError('Public tab is missing columns: '+', '.join(missing))
    link=s.get('link','https://oppradar.github.io/').rstrip('/')+'/'
    cap=int(s.get('cap',5))
    for r in rows[1:]:
        row={h:clean(r[i]) for i,h in enumerate(head) if h and i<len(r)}
        if not any(row.values()):
            continue
        ref=row['ref'].upper()
        if not re.fullmatch(r'SY-\d{1,6}',ref):
            raise ValueError('reference should look like SY-0001')
        country=POSTED_COUNTRIES.get(row['country'].casefold().strip(' .'))
        if not country:
            continue  # outside Radar's six markets
        replies=int(re.sub(r'\D','',row.get('replies','')) or 0)
        status=row.get('status','').casefold()
        needs=[]
        for part in re.split(r'[,;]',row['needs']):
            for pattern,section,words in POSTED_NEEDS:
                if part.strip() and re.search(pattern,part,re.I):
                    needs.append((section,words))
                    break
        needs=list(dict.fromkeys(needs))
        phrases=[w for _,w in needs] or ['help with a project']
        business=row['business'][:40].strip() or 'A business'
        town=row.get('town','')[:40].strip()
        title=(business[:1].upper()+business[1:]+' in '+(town or country)+' needs '+
               (', '.join(phrases[:-1])+' and '+phrases[-1] if len(phrases)>1 else phrases[0]))
        details=' '.join(PRIVATE_DETAIL.sub('',row['details']).split())[:1000]
        symbol,code=POSTED_MONEY[country]
        band=row.get('budget','')
        nums=[n for n in re.findall(r'\d[\d,]*',band) if n.replace(',','').isdigit() and int(n.replace(',',''))>0]
        if not nums:
            budget=''
        elif re.search(r'under|less|up to|below',band,re.I):
            budget='Under '+symbol+nums[0]
        elif len(nums)>1:
            budget=symbol+nums[0]+' – '+symbol+nums[1]
        else:
            budget=symbol+nums[0]+('+' if '+' in band or re.search(r'over|more',band,re.I) else '')
        yield dict(title=title,text=details,url=link+'?brief='+ref,published=posted_time(row['date']),
                   inactive=status not in ('','open') or replies>=cap,client_market=country,client_budget=budget,
                   currency=code,replies=replies,
                   posted=dict(ref=ref,business=business,town=town,timescale=row.get('timescale','')[:40],cap=cap,
                               skills=[x for x,_ in needs if x]))

# Tender titles that describe agency work: websites, CRMs, chatbots, apps and automation.
TENDER_SCOPE=re.compile(r'\b(?:website|web ?site|web design|web development|web portal|crm|customer relationship management|chatbot|voice assistant|conversational ai|ai conversation\w*|llm|large language model|workflow automation|digital forms?|booking system|client portal|customer portal|mobile app\w*|app development|digital platform)\b',re.I)

# Standing offers, supply arrangements, source lists, information requests and staffing
# vehicles are not one-off projects an agency can bid on.
CANADA_SKIP=re.compile(r'\b(?:supply arrangement|standing offer|source list|invitation to qualify|request for information|rfi|advance contract award|temporary help|ths|tsps|sbips|proservices|task-based|resource|resources|consultants? \(\d)',re.I)
CANADA_AI=re.compile(r'\b(?:ai|artificial intelligence)\b.{0,40}\b(?:agent|assistant|chatbot|voice|solution|platform|tool|implementation|development|software)\b|\b(?:agent|chatbot|voice)\b.{0,20}\b(?:ai|artificial intelligence)\b|\bweb-?based (?:platform|tool|application|portal|system)\b|\b(?:registry|case management|online booking) (?:solution|system|platform)\b',re.I)

def canada_tenders(data):
    '''Open federal tender notices from CanadaBuys open data. Contact names and emails are never copied.'''
    text=data.decode('utf-8-sig',errors='replace')
    for r in csv.DictReader(io.StringIO(text)):
        title=(r.get('title-titre-eng') or '').strip()
        ref=(r.get('referenceNumber-numeroReference') or '').strip()
        kind=(r.get('noticeType-avisType-eng') or '').strip()
        method=r.get('procurementMethod-methodeApprovisionnement-eng') or ''
        if not title or not re.fullmatch(r'[A-Za-z0-9-]{4,60}',ref):
            continue
        if CANADA_SKIP.search(title) or CANADA_SKIP.search(kind) or 'Competitive' not in method:
            continue
        if 'SRV' not in (r.get('procurementCategory-categorieApprovisionnement') or ''):
            continue  # goods and construction
        if not (TENDER_SCOPE.search(title) or CANADA_AI.search(title)):
            continue
        published=(r.get('publicationDate-datePublication') or '')[:10]
        closing=(r.get('tenderClosingDate-appelOffresDateCloture') or '')[:10]
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',published) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',closing):
            continue
        buyer=(r.get('contractingEntityName-nomEntitContractante-eng') or '').strip()
        body=(r.get('tenderDescription-descriptionAppelOffres-eng') or '').strip()
        yield dict(title=title,text=(buyer+'. ' if buyer else '')+body[:1500],
                   url='https://canadabuys.canada.ca/en/tender-opportunities/tender-notice/'+ref.lower(),
                   published=published+'T12:00:00Z',deadline=closing+'T12:00:00Z',inactive=(r.get('tenderStatus-appelOffresStatut-eng') or 'Open')!='Open',
                   client_budget='',currency='CAD',client_market='Canada')

def parse(s,data):
    kind=s['kind']
    if kind=='rss':
        for row in rss(data):
            if s.get('include_path') and not url.urlsplit(row.get('url') or '').path.startswith(s['include_path']):
                continue
            yield row
        return
    if kind=='pph':
        yield from pph_jobs(data,set(s.get('countries',[])))
        return
    if kind=='switchyard':
        yield from posted_jobs(data,s)
        return
    if kind=='canadabuys':
        yield from canada_tenders(data)
        return
    obj=json.loads(data)
    if kind=='freetender':
        yield from free_tenders(obj)
    elif kind=='tenders':
        seen=set()
        for release in sorted(obj['releases'],key=lambda r:r.get('date',''),reverse=True):
            t=release.get('tender') or {}
            ident=t.get('id') or release.get('ocid')
            if not ident or ident in seen:
                continue
            seen.add(ident)
            if not re.search(r'\b(?:website|web design|web development|web portal|crm|chatbot|voice assistant|workflow automation|digital forms?|customer relationship management)\b',t.get('title',''),re.I):
                continue
            link=next((d['url'] for d in t.get('documents',[]) if d.get('documentType')=='tenderNotice' and
                      d.get('url','').startswith('https://www.contractsfinder.service.gov.uk/Notice/')),None)
            end=(t.get('tenderPeriod') or {}).get('endDate')
            if not link or not end: continue
            value=t.get('value') or {}
            budget=('£'+format(value['amount'],',.0f')) if value.get('currency')=='GBP' and value.get('amount',0)>0 else ''
            eligible=(t.get('suitability') or {}).get('sme') is True and t.get('procurementMethod')=='open'
            yield dict(title=t['title'],text=t.get('description',''),url=link,published=t.get('datePublished') or release['date'],
                       inactive=not eligible or t.get('status')!='active',deadline=end,client_budget=budget,currency='GBP',client_market='United Kingdom')
    elif kind=='findtender':
        for release in obj.get('releases') or []:
            tags=release.get('tag') or []
            tags=[tags] if isinstance(tags,str) else tags
            if not {'tender','tenderUpdate'} & set(tags):
                continue
            t=release.get('tender') or {}
            if not TENDER_SCOPE.search(t.get('title','')):
                continue
            ident=str(release.get('id',''))
            end=(t.get('tenderPeriod') or {}).get('endDate')
            if not re.fullmatch(r'\d{6}-\d{4}',ident) or not end:
                continue
            value=t.get('value') or {}
            budget=('£'+format(value['amount'],',.0f')) if value.get('currency')=='GBP' and (value.get('amount') or 0)>0 else ''
            yield dict(title=t['title'],text=t.get('description',''),url='https://www.find-tender.service.gov.uk/Notice/'+ident,
                       published=t.get('datePublished') or release['date'],inactive=t.get('status') not in (None,'active'),
                       deadline=end,client_budget=budget,currency='GBP',client_market='United Kingdom')
    elif kind=='ted':
        for n in obj.get('notices') or []:
            def english(field):
                v=(n.get(field) or {}).get('eng') or ''
                return v if isinstance(v,str) else ' '.join(v)
            full=english('notice-title')
            # Titles read "Ireland – <category> – <the buyer's title>".
            if not full.startswith('Ireland – '):
                continue
            title=full.split(' – ',2)[-1].strip()
            cpv=n.get('classification-cpv') or []
            if not (TENDER_SCOPE.search(title) or any(str(c).startswith('72413') for c in cpv)):
                continue
            ident=str(n.get('publication-number',''))
            deadlines=sorted(str(d)[:10] for d in n.get('deadline-receipt-tender-date-lot') or [])
            if not re.fullmatch(r'\d{1,8}-\d{4}',ident) or not deadlines:
                continue
            values=[float(v) for v,c in zip(n.get('estimated-value-lot') or [],n.get('estimated-value-cur-lot') or []) if c=='EUR' and float(v)>0]
            yield dict(title=title,text=english('description-lot'),url='https://ted.europa.eu/en/notice/-/detail/'+ident,
                       published=str(n['publication-date'])[:10]+'T00:00:00Z',deadline=deadlines[-1]+'T12:00:00Z',
                       client_budget='€'+format(max(values),',.0f') if values else '',currency='EUR',client_market='Ireland')
    elif kind=='forum':
        root='https://'+url.urlsplit(s['url']).netloc
        for t in obj['topic_list']['topics']:
            if any(t.get(k) for k in ('archived','pinned','has_accepted_answer')) or t.get('visible') is False:
                continue
            yield dict(title=t['title'],text=t.get('excerpt',''),published=t['created_at'],
                       url=root+'/t/'+t['slug']+'/'+str(t['id']),inactive=t.get('closed',False) and not s.get('locked_board'),
                       replies=None if s.get('locked_board') else max(0,t.get('posts_count',1)-1))
    elif kind=='github':
        for t in obj['items']:
            if 'pull_request' in t or t.get('assignees') or t.get('state')!='open' or t.get('locked'):
                continue
            yield dict(title=t['title'],text=t.get('body'),url=t['html_url'],
                       published=t['created_at'],replies=t.get('comments'))
    elif kind=='hn':
        for t in obj['hits']:
            # Avoid matching a comment solely because of the parent story.
            body=t.get('comment_text') or t.get('story_text') or ''
            yield dict(title=t.get('title') or clean(body)[:110],text=body,
                       url='https://news.ycombinator.com/item?id='+str(t['objectID']),
                       published=t['created_at'],replies=t.get('num_comments'))
    elif kind=='bluesky':
        for t in obj['posts']:
            body=t['record']['text']
            yield dict(title=clean(body)[:110],text=body,published=t['record']['createdAt'],
                       url='https://bsky.app/profile/'+t['author']['did']+'/post/'+t['uri'].split('/')[-1],
                       replies=t.get('replyCount'))
    elif kind=='freelancer':
        allowed=set(s.get('countries',[]))
        for t in obj['result']['projects']:
            if t.get('status')!='active' or t.get('nonpublic') or t.get('deleted'):
                continue
            owner=t.get('owner_info') or {}
            country=(owner.get('country') or {}).get('name') or ''
            if allowed and country not in allowed:
                continue
            cur=(t.get('currency') or {}).get('sign') or '$'
            code=(t.get('currency') or {}).get('code') or ''
            b=t.get('budget') or {}
            hourly='/hr' if t.get('type')=='hourly' else ''
            budget=f"Budget: {cur}{b.get('minimum') or 0:g}"+(f" - {cur}{b['maximum']:g}" if b.get('maximum') else '')+f"{hourly} {code}" if b.get('minimum') or b.get('maximum') else ''
            where=', '.join(x for x in (owner.get('city'),country) if x)
            yield dict(title=t['title'],text=' '.join(x for x in (t.get('description') or t.get('preview_description') or '',budget+'.' if budget else '','Client location: '+where+'.' if where else '') if x),
                       published=t['time_submitted'],url='https://www.freelancer.com/projects/'+t['seo_url'],
                       client_market=country, client_budget=budget, currency=code,
                       replies=(t.get('bid_stats') or {}).get('bid_count'))
    elif kind=='reddit':
        for child in obj['data']['children']:
            t=child['data']
            if t.get('stickied') or t.get('over_18') or t.get('removed_by_category') or t.get('locked') or not t['permalink'].startswith('/r/'):
                continue
            yield dict(title=t['title'],text=t.get('selftext',''),published=iso(t['created_utc']),
                       url='https://www.reddit.com'+t['permalink'],replies=t.get('num_comments'))
    elif kind=='mastodon':
        for t in obj:
            if t.get('reblog') or t.get('visibility')!='public' or not str(t.get('url','')).startswith('https://'):
                continue
            body=t.get('content','')
            yield dict(title=clean(body)[:110],text=body,published=t['created_at'],url=t['url'],
                       replies=t.get('replies_count'))
    else:
        raise ValueError('unknown source type '+kind)

def wait_after(error,failures,now):
    headers=getattr(error,'headers',{}) or {}
    delay=min(6*3600,300*2**min(7,failures-1))
    if getattr(error,'code',0) in (401,403,429):
        delay=max(delay,3600)
    retry=headers.get('Retry-After')
    if retry:
        try:
            delay=max(delay,int(retry) if retry.isdigit() else epoch(retry)-now)
        except (TypeError, ValueError, OverflowError):
            pass
    reset=headers.get('X-RateLimit-Reset','')
    if reset.isdigit():
        delay=max(delay,int(reset)-now+1)
    return delay
