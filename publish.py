"""Static public site: index.html, feed.json and feed.xml. No accounts, no server, no tracking."""
import json
import os
import shutil
import re
from pathlib import Path
from xml.sax.saxutils import escape

ROOT=Path(__file__).resolve().parent
TOOLS={'Airtable':r'\bairtable\b','WordPress':r'\bwordpress\b','Webflow':r'\bwebflow\b','Wix':r'\bwix\b','Bubble':r'\bbubble(?:\.io)?\b','n8n':r'n8n','Make':r'make\.com|integromat','Zapier':r'zapier','GoHighLevel':r'gohighlevel|go ?high ?level|\bghl\b',
       'HubSpot':r'hubspot','Salesforce':r'salesforce','Zoho':r'zoho','Pipedrive':r'pipedrive',
       'OpenAI':r'openai|chatgpt|\bgpt','Claude':r'\bclaude\b|anthropic','Gemini':r'\bgemini\b','LangChain':r'langchain|langgraph',
       'Vapi':r'\bvapi\b','Retell':r'\bretell\b','Twilio':r'twilio','WhatsApp':r'whatsapp','Voiceflow':r'voiceflow',
       'Botpress':r'botpress','ManyChat':r'manychat','Shopify':r'shopify','Google Sheets':r'google sheets?',
       'Notion':r'\bnotion\b','Slack':r'\bslack\b','Calendly':r'calendly','Supabase':r'supabase','Power Automate':r'power automate',
       'UiPath':r'uipath','Apollo':r'apollo\.io|\bapollo\b','Clay':r'clay\.com'}
# Rough conversion for the budget filter only. Cards always show the original figures.
TO_USD={'$':1,'usd':1,'us$':1,'£':1.27,'gbp':1.27,'€':1.08,'eur':1.08,'₹':0.012,'inr':0.012,'cad':0.73,'aud':0.65,'nzd':0.60,'a$':0.65,'c$':0.73,'nz$':0.60}
CURRENCY=r'\b(?:us|nz|a|c)\$|[$£€₹]|\b(?:usd|gbp|eur|inr|cad|aud|nzd)\b'
MARKETPLACES=('freelancer.com','upwork.com','fiverr.com','peopleperhour.com','contra.com')

def budget_usd(amounts,code=''):
    '''Largest stated project budget in approximate US dollars, or None for rates and unknowns.'''
    best=None
    for a in amounts:
        if re.search(r'/|\bper\b',a,re.I):
            continue
        cur=re.search(CURRENCY,a,re.I)
        if not cur:
            continue
        for num,k in re.findall(r'(\d[\d,]*(?:\.\d+)?)\s?([kK])?\b',a):
            value=float(num.replace(',',''))*(1000 if k else 1)*TO_USD.get((code or '').lower(),TO_USD[cur.group().lower()])
            best=value if best is None else max(best,value)
    return None if best is None else round(best)
def budget_range(amounts,code=''):
    """Lowest and highest figure of the largest stated project budget, in approximate US dollars.
    Rates (per hour, per month) and figures without a currency give None."""
    best=None
    for a in amounts:
        if re.search(r'/|\bper\b',a,re.I):
            continue
        cur=re.search(CURRENCY,a,re.I)
        if not cur:
            continue
        rate=TO_USD.get((code or '').lower(),TO_USD.get(cur.group().lower(),1))
        values=[float(n.replace(',',''))*(1000 if k else 1)*rate for n,k in re.findall(r'(\d[\d,]*(?:\.\d+)?)\s?([kK])?\b',a)]
        if values and (best is None or max(values)>best[1]):
            best=(min(values),max(values))
    return None if best is None else (round(best[0]),round(best[1]))

HIGH_TICKET_USD=1000  # midpoint of the stated budget, in approximate US dollars

BADGES={'asking for recommendations':'Asking for recommendations','small business':'Small business','amount mentioned':'Budget stated','fast payment language':'Fast pay','urgent language':'Urgent',
        'bounded scope':'One-off','few replies':'Few replies'}
CAUTIONS={'check bounty funding and acceptance':'Bounty: paid only if accepted','slow payment terms':'Slow payment terms',
          'platform payout rules':'Marketplace: bidding and fees','rate may not be total':'Rate, not a total',
          'small amount':'Small amount','check payment method':'Crypto or unusual payment',
          'longer engagement':'Longer engagement','location or language restricted':'Location or language limits',
          'check eligibility and onboarding':'Onboarding required','preview only':'Short preview: open the post',
          'busy thread':'Busy thread','no pay evidence':'No budget stated'}
HIDDEN={'older post'}  # the card already shows the post's age

def dump(obj):
    return json.dumps(obj,ensure_ascii=False,separators=(',',':'))

def save(path,txt):
    temp=path.with_suffix(path.suffix+'.tmp')
    temp.write_text(txt,encoding='utf8')
    temp.replace(path)

def site_url():
    if os.getenv('SITE_URL'):
        return os.environ['SITE_URL'].rstrip('/')+'/'
    repo=os.getenv('GITHUB_REPOSITORY','')
    if '/' in repo:
        owner,name=repo.split('/',1)
        return f'https://{owner.lower()}.github.io/{name}/' if name.lower()!=owner.lower()+'.github.io' else f'https://{name.lower()}/'
    return ''

def repo_key(url):
    parts=url.split('/')
    return '/'.join(parts[2:5]) if 'github.com' in parts[2] else None

def post_settings(cfg):
    """The business form and reply address, once the owner has created them. Until then nothing shows."""
    post=cfg.get('post') or {}
    form=(post.get('form') or '').strip()
    relay=(post.get('relay') or '').strip()
    if not re.match(r'https://(?:docs\.google\.com/forms/d/e/[\w-]+/viewform|forms\.gle/\w+)$',form):
        return None
    if not re.fullmatch(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+',relay):
        return None
    cap=next((int(s.get('cap',5)) for s in cfg['sources'] if s['kind']=='switchyard'),5)
    return dict(form=form,relay=relay,cap=cap)

def public(items,cfg):
    """Keep short excerpts and links only. Cap repetitive bounty repositories."""
    site=cfg.get('site',{})
    per_repo,seen,out=site.get('per_repo',3),{},[]
    for p in sorted(items,key=lambda a:-a['score']):
        key=repo_key(p['url'])
        if key:
            seen[key]=seen.get(key,0)+1
            if seen[key]>per_repo:
                continue
        excerpt=p.get('brief',p.get('evidence',''))
        excerpt=re.sub(r'(?i)\b[\w.%+-]+@[\w.-]+\.\w+\b','',excerpt)
        text=(p['title']+' '+p['text']).casefold()
        host=p['url'].split('/')[2]
        market=any(host==m or host.endswith('.'+m) for m in MARKETPLACES)
        badges=[BADGES[s] for s in p['signals'] if s in BADGES]
        if p.get('posted'):
            badges.insert(0,'Posted on Switchyard')
        elif p.get('deadline'):
            badges.insert(0,'Public tender')
        elif not market:
            badges.insert(0,'Direct request')
        if p.get('high_ticket'):
            badges.insert(0,'High ticket')
        out.append(dict(id=p['id'],marketplace=market,countries=p.get('countries',[]),budget_usd=budget_usd(p['amount_mentions'],p.get('currency')),currency=p.get('currency') or '',
                        deadline=p.get('deadline'),high_ticket=bool(p.get('high_ticket')),
                        tools=[k for k,v in TOOLS.items() if re.search(v,text)],title=p['title'],url=p['url'],source=p['source'].split(' / ')[0],
                        published=p['published'],score=p['score'],categories=[p['category']] if p.get('category') else p['skills'],  # first is the lead's section
                        amounts=p['amount_mentions'],timing=p['timing'],replies=p['replies'],
                        badges=badges,
                        cautions=[CAUTIONS.get(c,c) for c in p['checks'] if c not in HIDDEN],excerpt=excerpt))
        if p.get('posted'):
            out[-1]['posted']=p['posted']  # public fields only: see sources.POSTED_COLUMNS
    out.sort(key=lambda a:a['published'],reverse=True)
    return out[:site.get('max_items',500)]

def atom(items,status,base,title,self_href='feed.xml'):
    entries=[]
    for p in items[:60]:
        summary=' · '.join(filter(None,[', '.join(p['amounts']),', '.join(p['categories']),p['excerpt']]))
        if p['source']=='FreeTender':
            summary+=' · Data: FreeTender (freetender.net)'
        if p['source']=='TED':
            summary+=' · Data: TED (ted.europa.eu), shortened'
        if p['source']=='CanadaBuys':
            summary+=' · Contains information licensed under the Open Government Licence – Canada'
        entries.append(f"""<entry><id>urn:radar:{p['id']}</id><title>{escape(p['title'])}</title>
<link href="{escape(p['url'],{'"':'&quot;'})}"/><updated>{p['published']}</updated><published>{p['published']}</published>
<author><name>{escape(p['source'])}</name></author><summary>{escape(summary)}</summary></entry>""")
    self_link=f'<link rel="self" href="{escape(base)}{escape(self_href)}"/><link href="{escape(base)}"/>' if base else ''
    return (f'<?xml version="1.0" encoding="utf-8"?>\n<feed xmlns="http://www.w3.org/2005/Atom">'
            f'<id>{escape(base or "urn:radar:feed") if self_href=="feed.xml" else escape((base or "urn:radar:")+self_href)}</id><title>{escape(title)}</title>{self_link}'
            f'<updated>{status["generated"]}</updated>\n'+'\n'.join(entries)+'\n</feed>\n')

MARKET_SLUGS={'UK':'uk','US':'us','Canada':'canada','Australia':'australia','New Zealand':'new-zealand','Ireland':'ireland'}
ASSET_TYPES=('.txt','.woff2','.jpg','.png','.svg','.css','.js')

def slug(text):
    return re.sub(r'[^a-z0-9]+','-',text.lower()).strip('-')

def topic_feeds(rows,status,base,title,out):
    '''One Atom feed per category and per market, so agencies can follow just their niche.'''
    (out/'feeds').mkdir(exist_ok=True)
    listed=[dict(kind='all',name='All leads',href='feed.xml',count=len(rows))]
    groups=[('category',c,[p for p in rows if p['categories'][:1]==[c]]) for c in sorted({p['categories'][0] for p in rows if p['categories']})]  # main section only
    groups+=[('market',m,[p for p in rows if m in p['countries']]) for m in MARKET_SLUGS]
    groups.append(('high_ticket','High ticket',[p for p in rows if p.get('high_ticket')]))
    keep=set()
    for kind,name,picked in groups:
        name_slug=MARKET_SLUGS.get(name) if kind=='market' else slug(name)
        href=f'feeds/{name_slug}.xml'
        keep.add(name_slug+'.xml')
        save(out/href,atom(picked,status,base,f'{title}: {name}',self_href=href))
        listed.append(dict(kind=kind,name=name,href=href,count=len(picked)))
    for old in (out/'feeds').glob('*.xml'):
        if old.name not in keep:
            old.unlink()
    return listed

def publish(items,status,cfg,out):
    out.mkdir(parents=True,exist_ok=True)
    site=cfg.get('site',{})
    title=site.get('title','Radar by Switchyard')
    rows=public(items,cfg)
    feeds=status['feeds']
    families={}
    for f in feeds:
        name=f['name'].split(' / ')[0]
        ok=not f['failures'] and f['success']>0
        fam=families.setdefault(name,dict(name=name,ok=0,total=0,checked=0))
        if not ok and '429' in (f.get('message') or ''):
            fam['limited']=True
        fam['ok']+=ok
        fam['total']+=1
        fam['checked']=max(fam['checked'],f['checked'] or 0)
    meta=dict(generated=status['generated'],title=title,tagline=site.get('tagline',''),
              window_days=round(cfg['watch_hours']/24),count=len(rows),min_budget=site.get('min_budget_usd',0),
              healthy=status['healthy'],configured=status['configured'],sources=list(families.values()),
              last_success=max((f['success'] or 0 for f in feeds),default=0))
    meta['summaries']=site.get('summaries', True) is not False
    meta['high_ticket']=sum(p['high_ticket'] for p in rows)
    meta['high_ticket_usd']=HIGH_TICKET_USD
    meta['feeds']=topic_feeds(rows,status,site_url(),title,out)
    if status.get('signals'):
        meta['signals']=dict(count=status['signals']['count'],sources=status['signals']['sources'])
    post=post_settings(cfg)
    if post:
        meta['post']=post
    payload=dump(dict(meta=meta,items=rows))
    for ch in '<>&':  # keep listing text from closing the script element
        payload=payload.replace(ch,'\\u%04x'%ord(ch))
    page=(ROOT/'site.html').read_text(encoding='utf8')
    for asset in (ROOT/'assets').glob('*'):
        (out/'assets').mkdir(exist_ok=True)
        if asset.suffix in ASSET_TYPES and asset.name!='board.js':  # board.js is inlined below
            shutil.copyfile(asset,out/'assets'/asset.name)
    save(out/'index.html',page.replace('{{TITLE}}',escape(title)).replace('/*APPLICATION*/',(ROOT/'assets'/'board.js').read_text(encoding='utf8')).replace('/*PAYLOAD*/',payload))
    save(out/'feed.json',json.dumps(dict(meta=meta,items=rows),ensure_ascii=False,indent=1))
    save(out/'feed.xml',atom(rows,status,site_url(),title))
    save(out/'robots.txt','User-agent: *\nAllow: /\n')
    print('Site written:',out/'index.html',len(rows),'listings',flush=True)
    return rows
