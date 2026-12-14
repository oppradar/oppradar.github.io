import re
import contextlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
import radar, rank, sources, publish

NOW=sources.epoch('2026-12-13T20:00:00Z')
CFG=json.loads((radar.ROOT/'settings.json').read_text())
SRC={'name':'External','kind':'import'}

def row(text='Need someone to automate Excel today. Budget £550. Payment on delivery.', age=1, link='https://example.org/1'):
    return dict(source='X',url=link,title=text,text=text,published=sources.iso(NOW-age*3600))

def score(*args,**kwargs):
    return rank.assess(rank.normal(row(*args,**kwargs),SRC),NOW,CFG)

class Ranking(unittest.TestCase):
    def test_fast(self):
        p=score()
        self.assertEqual((p['lane'],p['timing'],p['amount_mentions']),('priority','fast terms mentioned',['£550']))
    def test_urgent_only(self):
        p=score('Need someone to build an n8n workflow today')
        self.assertEqual((p['timing'],p['lane']),('unknown','review'))
    def test_delayed(self):
        self.assertEqual(score('Hiring a Zapier expert today for £550, net 30')['lane'],'watch')
        self.assertEqual(score(link='https://www.upwork.com/jobs/123')['lane'],'watch')
        self.assertEqual(score('Paid bounty $800 to automate our invoice workflow, after merge')['lane'],'watch')
    def test_sellers_and_exclusions(self):
        for text in ('[For hire] Python developer £550 today','Need someone to fix this Excel spreadsheet for free only','Need a full-time developer £550','Need someone for a Python bug bounty £550','Looking to hire an Excel freelancer but found someone'):
            self.assertIsNone(score(text),text)
    def test_focus(self):
        self.assertIsNone(score('Need someone to walk my dog today, will pay £550'))
        p=score('Looking to hire someone to build a RAG chatbot with OpenAI for our clinic. Budget $800')
        self.assertEqual(p['skills'],['Chatbots & voice agents','AI agents & integrations'])
        self.assertEqual(score('Need a GoHighLevel expert to set up follow-up automation. $1,000')['skills'],['CRM & sales','Workflow automation'])
        self.assertIn('location or language restricted',score('Hiring an n8n developer £550 today, US only')['checks'])
        self.assertIsNone(score('[Bounty Proposal] automation importer $300'))
        for text in ('Need someone for data entry into Excel, $300','Hiring an appointment setter for our agency, $500'):
            self.assertIsNone(score(text),text)  # out of scope for automation agencies
        self.assertIsNotNone(score('Need someone to automate our data entry from PDFs into Airtable. $400'))
        tagged='Need help building a promo site. (Budget: $250 - $750 USD, Jobs: Automation, Web Development)'
        self.assertIsNone(score(tagged))  # the marketplace tag list alone does not count
        self.assertIsNone(score('Need help with PLC automation for a factory line. $900'))
        self.assertIsNone(score('AI automation lead-gen partnership: 30% of revenue, need n8n help'))
    def test_one_section_per_lead(self):
        # The headline decides the section, so a voice job that mentions a website is not a website lead.
        voice=score('Need an AI voice agent to answer calls for our clinic website. Budget $900')
        self.assertEqual(voice['skills'][0],'Chatbots & voice agents')
        self.assertIn('Websites',voice['skills'])
        self.assertEqual(score('Need a Shopify store built for my candle business. Budget $800')['skills'][0],'Online stores')
        self.assertEqual(score('Need a booking app built for my salon, iOS and Android. Budget $2,000')['skills'][0],'Apps & software')
        self.assertEqual(score('Looking for someone to redesign my plumbing website. Budget $600')['skills'],['Websites'])
        # Without a headline match, the body decides by its mentions.
        p=score('Need help this week. Budget $700',)
        self.assertIsNone(p)
    def test_staffing_and_games(self):
        for text in ('Hiring: long-term Make + AI voice developer for a US agency. Budget $1,500',
                     '[Hiring] n8n developer for our digital marketing agency, white label work. $900',
                     'Need a Roblox game developer for my game. Budget $500',
                     'Build a crypto trading bot for MT5. Budget $700',
                     'FileMaker Password Recovery. Need access to our database today, $300',
                     'Enter Christmas Card Addresses into our database. $250',
                     'Organize office projects and deadlines. Our team uses a web app and database. $400',
                     'Novani Mobile App Usability Review. $300'):
            self.assertIsNone(score(text),text)
        self.assertIsNotNone(score('Need a web developer for my real estate agency website. Budget $1,200'))
    def test_small_business_markets(self):
        p=score('Can anyone recommend a good web designer? I run a small plumbing business in Leeds and need a simple website.')
        self.assertEqual((p['skills'],p['countries'],p['local']),(['Websites'],['UK'],True))
        self.assertIn('asking for recommendations',p['signals'])
        self.assertFalse(score('Can anyone recommend a website builder for my shop?')['local'] is None)
        self.assertIsNotNone(score('Does anyone know an AI receptionist that books appointments? Our dental practice misses calls.'))
        for text in ('Need an n8n automation for my shop in Dubai, $500',
                     'Need a website for my business, budget ₹20000',
                     'Necesito automatizar mi negocio con n8n y un chatbot para clientes, presupuesto $500'):
            self.assertIsNone(score(text),text)
    def test_rate_and_small(self):
        self.assertIn('rate may not be total',score('Hiring a Make.com developer today at £75/hour')['checks'])
        self.assertEqual(score('Need someone today to automate my emails £5')['lane'],'watch')
    def test_age(self):
        self.assertIsNone(score(age=CFG['watch_hours']+1))
        self.assertIsNone(score(age=-24))
        self.assertEqual(score(age=50)['lane'],'watch')
    def test_safe_url(self):
        with self.assertRaises(ValueError): score(link='javascript:alert(1)')
        self.assertEqual(score()['id'],score(link='https://example.org/1/?utm_campaign=X#foo')['id'])
    def test_replies(self):
        a=rank.normal(row(),SRC)
        a['replies']=1
        b=dict(a,replies=22)
        self.assertGreater(rank.assess(a,NOW,CFG)['score'],rank.assess(b,NOW,CFG)['score'])

class Readers(unittest.TestCase):
    def test_xml(self):
        data=b'<rss><channel><item><title>Test</title><pubDate>Sun, 13 Dec 2026 20:00:00 GMT</pubDate><link>https://example.org</link></item></channel></rss>'
        self.assertEqual(sources.epoch(next(sources.rss(data))['published']),NOW)
        atom=b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>A</title><link href="https://example.org/1"/><updated>2026-12-13T20:00:00Z</updated></entry></feed>'
        self.assertEqual(next(sources.rss(atom))['url'],row()['url'])
        with self.assertRaises(ValueError): list(sources.rss(b'<!DOCTYPE rss><rss/>'))
    def test_github(self):
        t=dict(title='Python importer',body='$800 bounty',html_url='https://github.com/demo/test/issues/2',state='open',created_at=sources.iso(NOW))
        src=dict(kind='github',name='GH')
        result=list(sources.parse(src,json.dumps(dict(items=[t,dict(t,assignees=['a']),dict(t,pull_request={})]))))
        self.assertEqual(len(result),1)
        self.assertEqual(rank.assess(rank.normal(result[0],src),NOW,CFG)['lane'],'watch')
    def test_social(self):
        b=dict(author=dict(did='did:plc:abc'),record=dict(text=row()['text'],createdAt=sources.iso(NOW)),uri='at://abc/post/xyz')
        self.assertTrue(next(sources.parse(dict(kind='bluesky'),json.dumps(dict(posts=[b]))))['url'].endswith('/post/xyz'))
        h=dict(comment_text='<p>test</p>',objectID='3',created_at=sources.iso(NOW))
        self.assertEqual(next(sources.parse(dict(kind='hn'),json.dumps(dict(hits=[h]))))['title'],'test')
    def test_closed_forum(self):
        t=dict(id=1,title='Automation expert needed',slug='job',created_at=sources.iso(NOW),closed=True)
        data=json.dumps(dict(topic_list=dict(topics=[t,dict(t,pinned=True)])))
        for s in CFG['sources'][:2]:
            rows=list(sources.parse(s,data))
            self.assertEqual(len(rows),1)
            self.assertEqual(rows[0]['inactive'],s['name']!='n8n')
    def test_skip_body_links(self):
        t=dict(post_stream=dict(posts=[dict(post_number=1,cooked='<p>Budget £500</p>')]),id=77)
        r=row(link='https://community.make.com/t/demo/77')
        with patch('sources.fetch',return_value=(json.dumps(t),'')) as fetch, patch('time.sleep'):
            radar.enrich(CFG['sources'][0],[r],NOW,set())
            fetch.assert_called_once_with('https://community.make.com/t/77.json')
            self.assertTrue(r['detailed'])
    def test_mastodon(self):
        t=dict(content='<p>Hiring an n8n expert</p>',created_at=sources.iso(NOW),url='https://mastodon.social/@a/1',visibility='public',replies_count=0)
        rows=list(sources.parse(dict(kind='mastodon'),json.dumps([t,dict(t,reblog={'id':'2'}),dict(t,visibility='unlisted')])))
        self.assertEqual([r['title'] for r in rows],['Hiring an n8n expert'])
        jobs=list(sources.jobs(dict(CFG,sources=[dict(kind='mastodon',name='M',queries=['#fedihire'])]),NOW))
        self.assertEqual(jobs[0][2],'https://mastodon.social/api/v1/timelines/tag/fedihire?limit=40')
    def test_feed_template(self):
        jobs=list(sources.jobs(dict(CFG,sources=[dict(kind='rss',name='F',url='https://example.org/job_{q}.xml',queries=['machine-learning'])]),NOW))
        self.assertEqual((jobs[0][0],jobs[0][2]),('F / machine-learning','https://example.org/job_machine-learning.xml'))
    def test_reddit(self):
        cfg=dict(CFG,sources=[dict(kind='reddit',name='R',subreddits='smallbusiness+HVAC',queries=['website recommend',''])])
        with patch.dict('os.environ',{k:'' for k in sources.REDDIT_ENV}):
            self.assertEqual(list(sources.jobs(cfg,NOW)),[])
        with patch.dict('os.environ',{k:'x' for k in sources.REDDIT_ENV}):
            urls=[j[2] for j in sources.jobs(cfg,NOW)]
        self.assertTrue(urls[0].startswith('https://oauth.reddit.com/r/smallbusiness+HVAC/search?q=website+recommend&restrict_sr=1&sort=new'))
        self.assertEqual(urls[1],'https://oauth.reddit.com/r/smallbusiness+HVAC/new?limit=100&raw_json=1')
        post=dict(permalink='/r/HVAC/comments/a/b/',title='Can anyone recommend a web designer?',selftext='',created_utc=NOW,num_comments=2)
        data=json.dumps(dict(data=dict(children=[dict(data=post),dict(data=dict(post,stickied=True))])))
        rows=list(sources.parse(dict(kind='reddit'),data))
        self.assertEqual((len(rows),rows[0]['url']),(1,'https://www.reddit.com/r/HVAC/comments/a/b/'))
    def test_freelancer_api(self):
        proj=dict(status='active',title='Website for my plumbing business',description='Need a simple website.',time_submitted=NOW,
                  seo_url='websites/plumbing-site',currency=dict(sign='$',code='USD'),budget=dict(minimum=250,maximum=750),
                  bid_stats=dict(bid_count=4),owner_info=dict(city='Austin',country=dict(name='United States')))
        other=dict(proj,seo_url='x/y',owner_info=dict(city='Pune',country=dict(name='India')))
        src=dict(kind='freelancer',name='F',countries=['United States'])
        rows=list(sources.parse(src,json.dumps(dict(result=dict(projects=[proj,other])))))
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['url'],'https://www.freelancer.com/projects/websites/plumbing-site')
        self.assertIn('Budget: $250 - $750 USD. Client location: Austin, United States.',rows[0]['text'])
        p=rank.assess(rank.normal(rows[0],dict(src,buyer_board=True)),NOW,CFG)
        self.assertEqual((p['countries'],p['local'],p['amount_mentions'][0]),(['US'],True,'$250 - $750'))
    def test_freelancer_uses_only_the_page_sweeps(self):
        """The keyword-free sweeps list every open project from the six markets, so the keyword
        searches were removed: in a measured run every project they returned was already in the sweep."""
        fl=[s for s in CFG['sources'] if s['kind']=='freelancer' and s.get('enabled',True)]
        queries=[q for s in fl for q in s['queries']]
        self.assertTrue(queries)
        self.assertTrue(all(re.fullmatch(r'(?:all )?page [0-9]+',q) for q in queries),queries)
        self.assertEqual(sum(q.startswith('all page') for q in queries),13)
        self.assertTrue(all(s['minutes']<=15 for s in fl))  # a new Freelancer project shows within about 15 minutes
        jobs=[u for _,s,u in sources.jobs(CFG,NOW) if s['kind']=='freelancer']
        self.assertEqual(len(jobs),len(queries))
        self.assertTrue(all('query=&' in u or u.endswith('query=') for u in jobs))
    def test_freelancer_high_budget_sweep(self):
        s=next(x for x in CFG['sources'] if x['kind']=='freelancer' and x.get('params'))
        urls=[u for n,src,u in sources.jobs(dict(CFG,sources=[s]),NOW)]
        self.assertEqual(len(urls),2)
        self.assertIn('min_price=1000',urls[0])
        self.assertIn('project_types%5B%5D=fixed',urls[0])
        self.assertIn('countries%5B%5D=nz',urls[0])
        self.assertIn('query=&',urls[0])
        self.assertIn('offset=100',urls[1])
        self.assertTrue(all(u.startswith('https://www.freelancer.com/api/') for u in urls))
    def test_find_a_tender(self):
        s=next(x for x in CFG['sources'] if x['kind']=='findtender')
        urls=[u for n,src,u in sources.jobs(dict(CFG,sources=[s]),NOW)]
        self.assertEqual(len(urls),8)
        self.assertTrue(all(u.startswith('https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages?') for u in urls))
        tender=dict(title='Lowestoft Town Hall Website Design and Development',description='The council needs a new website built and hosted.',status='active',
                    datePublished='2026-12-13T09:00:00Z',tenderPeriod=dict(endDate='2027-01-12T12:00:00Z'),value=dict(amount=20000,currency='GBP'))
        data=json.dumps(dict(releases=[dict(id='118200-2026',date='2026-12-13T09:00:00Z',tag=['tender'],tender=tender),
            dict(id='118201-2026',date='2026-12-13T09:00:00Z',tag=['award','contract'],tender=dict(tender,title='Website award')),
            dict(id='118202-2026',date='2026-12-13T09:00:00Z',tag=['tender'],tender=dict(tender,title='Construction works for houses'))])).encode()
        rows=list(sources.parse(s,data))
        self.assertEqual([r['url'] for r in rows],['https://www.find-tender.service.gov.uk/Notice/118200-2026'])
        self.assertEqual((rows[0]['client_budget'],rows[0]['client_market'],rows[0]['inactive']),('£20,000','United Kingdom',False))
        lead=rank.assess(rank.normal(rows[0],s),NOW,CFG)
        self.assertEqual((lead['countries'],lead['high_ticket'],lead['skills'][0]),(['UK'],True,'Websites'))
    def test_ted_ireland(self):
        s=next(x for x in CFG['sources'] if x['kind']=='ted')
        [(name,src,endpoint)]=list(sources.jobs(dict(CFG,sources=[s]),NOW))
        self.assertIn('buyer-country%3DIRL',endpoint)
        notice=lambda num,title,value='292500':{'publication-number':num,'notice-title':{'eng':title},'publication-date':'2026-12-12+01:00',
            'deadline-receipt-tender-date-lot':['2027-01-17Z'],'estimated-value-lot':[value],'estimated-value-cur-lot':['EUR'],
            'description-lot':{'eng':['Design and build of a new website with a content system.']},'classification-cpv':['72413000']}
        data=json.dumps(dict(notices=[notice('792900-2026','Ireland – World wide web (www) site design services – OPW Heritage Ireland Website Development'),
            dict(notice('792901-2026','Ireland – Railway equipment – Passenger Information Display Systems'),**{'classification-cpv':['34632000']}),
            notice('792902-2026','Belgium, Ireland – Website services – Joint EU website')])).encode()
        rows=list(sources.parse(s,data))
        self.assertEqual([r['title'] for r in rows],['OPW Heritage Ireland Website Development'])
        self.assertEqual((rows[0]['url'],rows[0]['client_budget'],rows[0]['deadline']),('https://ted.europa.eu/en/notice/-/detail/792900-2026','€292,500','2027-01-17T12:00:00Z'))
        lead=rank.assess(rank.normal(rows[0],s),NOW,CFG)
        self.assertEqual((lead['countries'],lead['high_ticket']),(['Ireland'],True))
        class Reply:
            headers={}
            def __enter__(self): return self
            def __exit__(self,*a): return False
            def read(self,n): return b'{"notices":[]}'
        with patch('urllib.request.OpenerDirector.open',return_value=Reply()) as opened:
            sources.fetch(endpoint)
        req=opened.call_args[0][0]
        self.assertEqual((req.get_method(),req.full_url),('POST','https://api.ted.europa.eu/v3/notices/search'))
        self.assertIn('buyer-country=IRL',json.loads(req.data)['query'])
    def test_peopleperhour_page(self):
        def job(i,country,state='open',posted='2026-12-13 18:30:00'):
            return {str(i):dict(attributes=dict(proj_id=i,title=f'Website for my bakery {i}',proj_desc='Need a simple website with an order form.',
                budget=600,currency='GBP',project_type='fixed_price',posted_dt=posted,item_type='job',item_state=state,open=True,privacy='P',
                url=f'https://www.peopleperhour.com/freelance-jobs/technology-programming/website-development/website-for-my-bakery-{i}',
                proposalCount=7,client=dict(country=country,city='Leeds')))}
        projects={**job(1,'United Kingdom'),**job(2,'India'),**job(3,'United Kingdom',state='closed')}
        page=b'<html><script>window.PPHReact={};window.PPHReact.initialState='+json.dumps(dict(entities=dict(projects=projects))).encode()+b';</script></html>'
        src=dict(kind='pph',name='PeoplePerHour',countries=['United Kingdom'])
        rows=list(sources.parse(src,page))
        self.assertEqual(len(rows),1)
        self.assertEqual((rows[0]['published'][:16],rows[0]['client_budget'],rows[0]['replies']),('2026-12-13T18:30','Budget: £600 GBP',7))
        p=rank.assess(rank.normal(rows[0],dict(src,buyer_board=True)),NOW,CFG)
        self.assertEqual((p['countries'],p['amount_mentions'],p['skills'][0]),(['UK'],['£600'],'Websites'))
        self.assertEqual(rank.normal(rows[0],src)['source'],'PeoplePerHour')
        with self.assertRaises(ValueError):
            list(sources.parse(src,b'<html>maintenance</html>'))
        with self.assertRaises(ValueError):
            list(sources.jobs(dict(CFG,sources=[dict(src,queries=['../login'])]),NOW))
    def test_posted_on_switchyard(self):
        src=next(s for s in CFG['sources'] if s['kind']=='switchyard')
        sheet=('Ref,Date,Needs,Business,Town,Country,Budget,Timescale,Details,Status,Replies\r\n'
               'SY-0001,13/12/2026 18:30:00,"Website, AI receptionist or phone answering",plumber,Leeds,UK,"1,000-5,000",Within a month,'
               '"We are a 3-van firm. Our site is old and we miss calls. Call 07700 900123 or bob@example.com, see www.bob.example",,2\r\n'
               'SY-0002,2026-12-13,Online shop,salon,,Ireland,Under 250,As soon as possible,Need to sell gift cards online.,full,1\r\n'
               'SY-0003,2026-12-13,Website,bakery,Pune,India,Not sure,Just exploring,Need a website.,,0\r\n'
               'SY-0004,2026-12-13,Automate a task,estate agent,Perth,Australia,5000+,Just exploring,Copy enquiries into our CRM.,open,5\r\n'
               ',,,,,,,,,,\r\n').encode()
        rows=list(sources.parse(src,sheet))
        self.assertEqual([r['url'].rsplit('=',1)[1] for r in rows],['SY-0001','SY-0002','SY-0004'])  # India is outside the six markets
        self.assertEqual([r['inactive'] for r in rows],[False,True,True])  # marked full, or reply cap reached
        first=rows[0]
        self.assertEqual(first['title'],'Plumber in Leeds needs a website and an AI receptionist')
        self.assertEqual(first['published'][:16],'2026-12-13T18:30')
        self.assertNotRegex(first['text'],r'07700|@|www\.')
        p=rank.assess(rank.normal(first,src),NOW,CFG)
        self.assertEqual((p['countries'],p['amount_mentions'],p['skills'],p['lane']),(['UK'],['£1,000 – £5,000'],['Websites','Chatbots & voice agents'],'priority'))
        self.assertIsNone(rank.assess(rank.normal(rows[1],src),NOW,CFG))
        item=publish.public([p],CFG)[0]
        self.assertEqual(item['posted'],dict(ref='SY-0001',business='plumber',town='Leeds',timescale='Within a month',cap=5))
        self.assertEqual((item['badges'][0],item['categories'][0],item['budget_usd']),('Posted on Switchyard','Websites',round(5000*publish.TO_USD['gbp'])))
        self.assertEqual(rows[1]['client_budget'],'Under €250')
        self.assertEqual(rows[2]['client_budget'],'$5000+')
        # A private column stops the whole import, so contact details never reach the feed.
        for column in ('Email','Your name','Phone','Business name','Email address'):
            with self.assertRaises(ValueError):
                list(sources.parse(src,sheet.replace(b'Replies\r\n',b'Replies,'+column.encode()+b'\r\n',1)))
        with self.assertRaises(ValueError):
            list(sources.parse(src,b'Ref,Date,Needs,Business,Country\r\nSY-1,2026-12-13,Website,cafe,UK\r\n'))  # no details column
        with self.assertRaises(ValueError):
            list(sources.parse(src,sheet.replace(b'SY-0001',b'0001',1)))
        # Nothing is fetched or shown until the owner sets up the sheet and form.
        self.assertFalse([j for j in sources.jobs(dict(CFG,sources=[src]),NOW)])
        self.assertEqual(len(list(sources.jobs(dict(CFG,sources=[dict(src,url='https://docs.google.com/spreadsheets/d/e/2PACX-abc/pub?gid=1&single=true&output=csv')]),NOW))),1)
        self.assertIsNone(publish.post_settings(CFG))
        good=dict(CFG,post=dict(form='https://forms.gle/abc123',relay='projects@example.com'))
        self.assertEqual(publish.post_settings(good),dict(form='https://forms.gle/abc123',relay='projects@example.com',cap=5))
        self.assertIsNone(publish.post_settings(dict(CFG,post=dict(form='https://evil.example/forms',relay='projects@example.com'))))
    def test_posted_withdrawn(self):
        src=dict(next(s for s in CFG['sources'] if s['kind']=='switchyard'))
        head='Ref,Date,Needs,Business,Town,Country,Budget,Timescale,Details,Status,Replies\r\n'
        line='SY-000{0},2026-12-13 18:00,Website,cafe,Bath,UK,,,Need a new website for the cafe.,,0\r\n'
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        db=radar.connect(Path(tmp.name))
        radar.ingest(db,list(sources.parse(src,(head+line.format(1)+line.format(2)).encode())),src,NOW,CFG)
        radar.ingest(db,list(sources.parse(src,(head+line.format(2)).encode())),src,NOW,CFG)
        live={json.loads(r[0])['url'].rsplit('=',1)[1]:json.loads(r[0])['inactive'] for r in db.execute('SELECT data FROM posts')}
        self.assertEqual(live,{'SY-0001':True,'SY-0002':False})
    def test_social_sellers(self):
        src=dict(kind='bluesky',name='B')
        def social(text): return rank.assess(rank.normal(dict(row(text),source='B'),src),NOW,CFG)
        self.assertIsNone(social('Why every business needs a website. Do I need a new website before SEO? Book a free call.'))
        self.assertIsNone(social('Need a website? We build fast sites for trades. #webdesign #smallbusiness #seo'))
        self.assertIsNotNone(social('We need a new website for our dental practice in Dublin, can anyone recommend a web designer?'))
        self.assertIsNone(social('"We need a new website" is usually a symptom. Score every template first.'))
        for text in ('Launch Houston Flat Tire Ads for my website, $250','SEO Blog Content for New Customers, website, $750'):
            self.assertIsNone(score(text),text)
        self.assertIsNotNone(score('Need someone to build a website and set up SEO for my roofing business, $900'))
    def test_paid_build_requests_only(self):
        cfg=json.loads((radar.ROOT/'settings.json').read_text())
        src=next(x for x in cfg['sources'] if x['name']=='Activepieces')
        need=re.compile(src['require'],re.I)
        self.assertIsNone(need.search('Template rejected twice as too basic: invoice checker with code-based checks'))
        self.assertIsNone(need.search('Automating SERP keyword clustering in n8n: caching top-10 URLs'))
        self.assertTrue(need.search('Happy to pay for someone to build this n8n workflow'))
        self.assertTrue(need.search('Budget is $300 for a lead routing flow'))
    def test_github_token_only_to_github(self):
        seen=[]
        class Fake:
            def open(self,req,timeout): seen.append(req.get_header('Authorization')); raise OSError()
        with patch.dict('os.environ',{'GITHUB_TOKEN':'t'}),patch('urllib.request.build_opener',return_value=Fake()):
            for u in ('https://api.github.com/search/issues','https://hn.algolia.com/api'):
                with self.assertRaises(OSError): sources.fetch(u)
        self.assertEqual(seen,['Bearer t',None])
    def test_wait(self):
        e=HTTPError('x',429,'limit',{'Retry-After':'5000'},None)
        self.assertGreaterEqual(sources.wait_after(e,1,NOW),5000)

class Workflow(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        for d in ('inbox','processed','out'): (self.root/d).mkdir()
        self.db=radar.connect(self.root)
        self.addCleanup(self.db.close)
        c=contextlib.redirect_stdout(io.StringIO())
        c.__enter__()
        self.addCleanup(c.__exit__,None,None,None)
    def test_deliverable_over_keywords(self):
        src=dict(name='Board',kind='rss',buyer_board=True)
        for title,body in (
            ('Need 100 bad Google reviews', 'Use automated tools for a website. Budget $750'),
            ('50 five-star reviews needed', 'I need a chatbot to generate ratings. Budget $400'),
            ('Manual Photoshop edit', 'No AI tools, images for my website. Budget $500'),
            ('Translate from English to French', 'I need a human translator for our website. $900'),
            ('Photo retouching for a Shopify shop','I need website images without AI. $500'),
            ('Automate machine assembly','I need conveyor controls and automation. $800'),
            ('Virtual assistant for our CRM','Hiring someone for data entry, $450'),
            ('Reseller wanted','Resell our AI chatbot to website owners. $600'),
            ('New job opening: CRM administrator','Join our team and manage workflows, $900'),
            ('Write my article','Need help editing. Do not use ChatGPT. $600')):
            with self.subTest(title=title):
                self.assertIsNone(rank.assess(rank.normal(dict(row(title),text=body),src),NOW,CFG))
        for title in ('I need someone to automate translation workflow in n8n for $700',
                      'Build an AI chatbot to handle negative reviews on our website for $950',
                      'I need a developer to build a CRM integration for my shop for $800',
                      'Can anyone recommend a web developer to build my website and set up SEO?'):
            self.assertIsNotNone(rank.assess(rank.normal(row(title),src),NOW,CFG),title)
    def test_direct_request_with_replies(self):
        src=dict(kind='bluesky',name='Bluesky')
        for text in ("I'm looking for a human web designer to make a new design for our site, please reach out!",
                     "Working on a small project. Anyone got a web developer they’d recommend?"):
            item=rank.assess(rank.normal(dict(row(text,age=100),replies=14),src),NOW,CFG)
            self.assertIn('Websites',item['skills'])
            self.assertIn('busy thread',item['checks'])
        self.assertIsNone(rank.assess(rank.normal(row("Need a website? We build fast websites for businesses. Book a free call."),src),NOW,CFG))
    def test_commissions_and_false_matches(self):
        src=dict(kind='bluesky',name='Bluesky')
        for msg in ('Anyone know of a web designer who has time to work on two non-profit sites?',
                    'Looking for someone to revamp my very old Squarespace site for the choir.'):
            self.assertIsNotNone(rank.assess(rank.normal(dict(row(msg,age=130),replies=16),src),NOW,CFG))
        for msg in ('New client request: need a web designer for my company, budget $900',
                    'I am looking for a sponsor to move our WordPress site for $400.'):
            self.assertIsNone(rank.assess(rank.normal(row(msg),src),NOW,CFG))
        for title in ('Event entrance flyer distribution','Free open-source workflow for invoice automation','AI Trainers for English Safety Evaluation'):
            self.assertIsNone(rank.assess(rank.normal(dict(row(),title=title),dict(src,kind='forum',buyer_board=True)),NOW,CFG))

    def test_social_website_sales_and_wishes_dropped(self):
        src=dict(kind='bluesky',name='Bluesky')
        for msg in ("In 1995 I set up one of the UK's first web agencies. Back then, owners asked me, \u201cDo I need a website?\u201d Now they ask why it isn't bringing in work. I can fix that for $795: example.online?utm_source=bsky",
                    'Need a website that makes it clear what you do and how to get a quote? Our website projects start at $1,250. example.com/pricing/ #WebDesign',
                    'So true we need a website that tracks these people and bans them from ever adopting',
                    'Instead of a website where people post their top five films, we need a website where people admit what they rewatch.',
                    "My parents give terrible advice (like how I NEED a website and email with my name) so they stopped."):
            self.assertIsNone(rank.assess(rank.normal(row(msg),src),NOW,CFG),msg)
        for msg in ('Do you do web design at all? Looking for someone to revamp my very janky Squarespace site for the rock choir.',
                    "New Year news! I'll be looking for a photographer and website designer in January. Recommendations appreciated!"):
            self.assertIsNotNone(rank.assess(rank.normal(row(msg),src),NOW,CFG),msg)

    def test_syndicated_tenders(self):
        src=dict(name='FreeTender',kind='freetender',buyer_board=True)
        meta=dict(buyer='Town Council',country='IE',notice_type='tender',closing_date=sources.iso(NOW+180),value=9000,currency='EUR')
        entry=dict(url='https://freetender.net/tender/site-1',title='New website and booking system',date_published='2026-12-10',_tender=meta)
        copies=[dict(entry,url='https://freetender.net/tender/site-2',date_published='2026-12-13'),entry]
        notices=list(sources.parse(src,json.dumps(dict(items=copies))))
        self.assertEqual(len(notices),1)
        post=rank.normal(notices[0],src)
        item=rank.assess(post,NOW,CFG)
        self.assertEqual((item['countries'],item['amount_mentions'],item['published']),(['Ireland'],['€9,000'],'2026-12-10T00:00:00Z'))
        self.assertIsNone(rank.assess(post,NOW+200,CFG))
        for edit in (dict(country='FR'),dict(notice_type='grant'),dict(closing_date=None),dict(value=20000000)):
            self.assertFalse(list(sources.free_tenders(dict(items=[dict(entry,_tender=dict(meta,**edit))]))))
        for edit in (dict(url='https://example.com/'),dict(title='Office equipment supply')):
            self.assertFalse(list(sources.free_tenders(dict(items=[dict(entry,**edit)]))))
    def test_deliverable_filter(self):
        src=dict(name='Freelancer.com',kind='freelancer',buyer_board=True)
        def listing(title,body):
            return rank.normal(dict(row(body),title=title,client_market='Australia',client_budget='$500 AUD'),src)
        for title,brief in [('Radio spot','Please ask listeners to visit our website.'),
                            ('Lifestyle photography','I need photos of our staff for use on the website.'),
                            ('Photo resizing for website','I need smaller copies of images for my website.'),
                            ('Inside sales for our business','I need someone to call leads from our CRM.'),
                            ('Produce tutorial videos','I need a series of videos about AI tools.'),
                            ('Brand awareness drive','Promote my landing page and increase clicks.'),
                            ('Grow my business','I need a social media manager for my website.'),
                            ('Build automated sorting machine','I need help with automation.'),
                            ('Classify tax expenses','I need accounting support, no automation.')]:
            self.assertIsNone(rank.assess(listing(title,brief),NOW,CFG))
        good=listing('Build a CRM workflow','I need a CRM workflow for our digital marketing specialist.')
        self.assertIsNotNone(rank.assess(good,NOW,CFG))
        for title,brief in [('Wix website build with SEO','I need a Wix developer and SEO specialist to expand my website.'),
                            ('Finish my Wix website','I need help adding all of my services to the website.'),
                            ('Upgrade OpenCart','I need help updating my OpenCart store.'),
                            ('Photography website','I need a website for my photography business.'),
                            ('Inside sales automation','I need automated reports on CRM follow ups.'),
                            ('Local clothing brand','I need a new website for my clothing company.')]:
            self.assertIsNotNone(rank.assess(listing(title,brief),NOW,CFG))
        self.assertIsNotNone(rank.assess(listing('Automated machine learning workflow','I need automated reports from my CRM.'),NOW,CFG))
    def test_unique_feed_names(self):
        names=[name for name,_,_ in sources.jobs(CFG,NOW)]
        self.assertEqual(len(set(names)),len(names))
    def test_same_notice_on_several_tender_services(self):
        base=dict(title='Lowestoft Town Hall Website Design and Development',text='The council needs a new website built and hosted. Budget £20,000.',
                  published=sources.iso(NOW-3600),deadline='2027-01-12T12:00:00Z',client_budget='£20,000',currency='GBP',client_market='United Kingdom')
        cf=dict(name='Contracts Finder',kind='tenders',buyer_board=True)
        fts=dict(name='Find a Tender',kind='findtender',buyer_board=True)
        radar.ingest(self.db,[dict(base,url='https://www.find-tender.service.gov.uk/Notice/118200-2026')],fts,NOW,CFG)
        self.assertEqual([p['source'] for p in radar.ranked(self.db,CFG,NOW)],['Find a Tender'])
        radar.ingest(self.db,[dict(base,title=base['title']+'.',text='Website design, build and hosting for the town hall, with a content system. Budget £20,000.',url='https://www.contractsfinder.service.gov.uk/Notice/abc')],cf,NOW,CFG)
        self.assertEqual([p['source'] for p in radar.ranked(self.db,CFG,NOW)],['Contracts Finder'])
    def test_tender_scope_and_expiry(self):
        src=dict(kind='tenders',name='Contracts Finder',buyer_board=True)
        t=dict(id='1',status='active',title='Customer relationship management platform',
               procurementMethod='open',suitability=dict(sme=True),value=dict(amount=30000,currency='GBP'),
               tenderPeriod=dict(endDate=sources.iso(NOW+100)),
               documents=[dict(documentType='tenderNotice',url='https://www.contractsfinder.service.gov.uk/Notice/123')])
        def parsed(**kw):
            obj=dict(releases=[dict(tender=dict(t,**kw),date=sources.iso(NOW))])
            return [rank.normal(r,src) for r in sources.parse(src,json.dumps(obj))]
        open_post=parsed()[0]
        self.assertEqual(rank.assess(open_post,NOW,CFG)['amount_mentions'],['£30,000'])
        self.assertIsNone(rank.assess(open_post,NOW+101,CFG))
        self.assertFalse(parsed(title='School meals'))
        self.assertFalse(parsed(documents=[]))
        for bad in (dict(status='cancelled'),dict(procurementMethod='limited'),dict(suitability={})):
            self.assertIsNone(rank.assess(parsed(**bad)[0],NOW,CFG))
    def test_external_market_budget(self):
        title='Build a WordPress website for my clinic'
        source=dict(kind='freelancer',name='Freelancer.com',buyer_board=True)
        r=dict(row(title),text='Need a website, mentions $3 for an add-on. '+('We need a page for our new service. '*200),
               client_market='Canada',client_budget='Budget: $250 - $750 CAD',currency='CAD')
        p=rank.assess(rank.normal(r,source),NOW,CFG)
        self.assertEqual(p['countries'],['Canada'])
        self.assertEqual(p['amount_mentions'],['$250 - $750'])
        self.assertEqual(publish.budget_usd(p['amount_mentions'],p['currency']),548)
        self.assertIsNone(publish.budget_usd(['$50/hr'],'USD'))
        self.assertIsNone(rank.assess(rank.normal(dict(r,client_market=''),source),NOW,CFG))
    def test_social_vacancies_vs_builds(self):
        src=dict(kind='mastodon',name='Mastodon')
        for text in ('Open Role! Senior Software Engineer, LLM Evaluation Remote contract. Hiring today. $650.',
                     'Hiring developers for datasets for LLM training, remote contract, $40/hr.',
                     'We need an AI trainer to review chatbot answers, $250. Apply now.'):
            self.assertIsNone(rank.assess(rank.normal(row(text),src),NOW,CFG))
        good='I need a developer to build an LLM evaluation dashboard for our chatbot. Budget $900.'
        self.assertIsNotNone(rank.assess(rank.normal(row(good),src),NOW,CFG))
    def test_forum_waits_for_body_and_checks_region(self):
        src=dict(kind='forum',name='n8n',buyer_board=True)
        request=row('Hiring a remote n8n automation developer')
        for body in ('','Location is remote, India only. We need a workflow built.'):
            self.assertIsNone(rank.assess(rank.normal(dict(request,text=body),src),NOW,CFG))
        request.update(text='We need a new n8n workflow built for our small team in Canada.',detailed=True)
        self.assertEqual(rank.assess(rank.normal(request,src),NOW,CFG)['countries'],['Canada'])
    def test_only_job_board_rss(self):
        xml=b'<rss><channel>'+b''.join(b'<item><title>Help with CRM</title><link>https://example.org/'+folder+b'/post</link></item>' for folder in (b'jobs-board-16',b'questions'))+b'</channel></rss>'
        self.assertEqual(len(list(sources.parse(dict(kind='rss',include_path='/jobs-board-16/'),xml))),1)
    def test_forum_continues_unread_briefs_after_index_caching(self):
        src=dict(name='Board',kind='forum',minutes=15,url='https://example.org/board')
        cfg=dict(CFG,sources=[src])
        radar.ingest(self.db,[dict(row(),text='')],src,NOW,CFG)
        self.db.execute("insert into feeds values('Board',?,?,?,?,?,?,?)",(NOW,NOW-900,NOW-900,0,'old-tag','ok',1))
        with patch('sources.fetch',return_value=(b'{"topic_list":{"topics":[]}}','new-tag')) as fetch:
            radar.collect(self.db,cfg,NOW)
            fetch.assert_called_once_with(src['url'],'')
            radar.ingest(self.db,[dict(row(),detailed=True)],src,NOW,CFG)
            radar.collect(self.db,cfg,NOW+900)
            self.assertEqual(fetch.call_args.args,(src['url'],'new-tag'))
    def test_schedule_jitter_and_backoff(self):
        cfg=dict(CFG,sources=[dict(kind='hn',name='HN',minutes=15)])
        with patch('sources.fetch',return_value=(b'{"hits":[]}', 'a')) as fetch:
            for offset in (0,810,885): radar.collect(self.db,cfg,NOW+offset)
            self.assertEqual(fetch.call_count,2)
            self.db.execute("update feeds set failures=1,due=?",(NOW+1790,))
            radar.collect(self.db,cfg,NOW+1780)
            self.assertEqual(fetch.call_count,2)
    def test_one_timeout_does_not_fail_the_host(self):
        cfg=dict(CFG,sources=[dict(kind='hn',name='HN',minutes=15,queries=['a','b','c','d'])])
        calls=[]
        def read(url,tag):
            calls.append(url)
            if len(calls)==2: raise OSError('timed out')
            return b'{"hits":[]}', 'a'
        with patch('sources.fetch',side_effect=read), patch('time.sleep'), contextlib.redirect_stdout(io.StringIO()):
            radar.collect(self.db,cfg,NOW)
        self.assertEqual(len(calls),4)
        failed=[r[0] for r in self.db.execute("select name from feeds where failures>0")]
        self.assertEqual(failed,['HN / b'])
    def test_two_timeouts_stop_the_host(self):
        cfg=dict(CFG,sources=[dict(kind='hn',name='HN',minutes=15,queries=['a','b','c','d'])])
        with patch('sources.fetch',side_effect=OSError('timed out')) as fetch, patch('time.sleep'), contextlib.redirect_stdout(io.StringIO()):
            radar.collect(self.db,cfg,NOW)
        self.assertEqual(fetch.call_count,2)
    def test_searches_spread_over_runs(self):
        cfg=dict(CFG,sources=[dict(kind='hn',name='HN',minutes=15,per_run=2,queries=['a','b','c','d','e'])])
        with patch('sources.fetch',return_value=(b'{"hits":[]}', 'a')) as fetch, patch('time.sleep'), contextlib.redirect_stdout(io.StringIO()):
            radar.collect(self.db,cfg,NOW)
            self.assertEqual(fetch.call_count,2)
            radar.collect(self.db,cfg,NOW+900)
            radar.collect(self.db,cfg,NOW+1800)
            self.assertEqual(fetch.call_count,6)
            seen={r[0] for r in self.db.execute("select name from feeds")}
            self.assertEqual(len(seen),5)
    def test_repeat_dismiss(self):
        radar.ingest(self.db,[row()]*3,None,NOW,CFG)
        self.assertEqual(len(radar.ranked(self.db,CFG,NOW)),1)
        self.db.execute("update posts set stage='dismissed'")
        radar.ingest(self.db,[row()],None,NOW,CFG)
        self.assertFalse(radar.ranked(self.db,CFG,NOW))
    def test_disabled_source_hidden(self):
        radar.ingest(self.db,[row()],None,NOW,CFG)
        self.assertEqual(len(radar.ranked(self.db,CFG,NOW)),1)
        cfg=dict(CFG,sources=CFG['sources']+[dict(name='X',kind='rss',url='https://example.org/f',enabled=False)])
        self.assertEqual(radar.ranked(self.db,cfg,NOW),[])
    def test_duplicate_text(self):
        a=row(row()['text']+' I have a monthly spreadsheet and four CSV files.')
        radar.ingest(self.db,[a,dict(a,url='https://example.org/2')],None,NOW,CFG)
        self.assertEqual(len(radar.ranked(self.db,CFG,NOW)),1)
    def test_health_and_cooldown(self):
        cfg=dict(CFG,sources=[dict(kind='hn',name='HN',minutes=5),dict(kind='github',name='GH',minutes=10)])
        def read(url,tag):
            if 'github' in url: raise HTTPError(url,429,'retry',{'Retry-After':'7200'},None)
            return b'{"hits":[]}', 'a'
        with patch('sources.fetch',side_effect=read) as fetch:
            radar.collect(self.db,cfg,NOW)
            radar.collect(self.db,cfg,NOW+60)
            self.assertEqual(fetch.call_count,2)
            self.assertEqual(radar.report(self.db,self.root,cfg,NOW),1)
            self.assertEqual(self.db.execute("select due from feeds where name='GH'").fetchone()[0],NOW+7200)
    def test_inbox(self):
        test=self.root/'inbox'/'rows.jsonl'
        test.write_text(json.dumps(row())+'\n{}\n')
        self.assertEqual(radar.inbox(self.db,self.root,CFG,NOW),1)
        self.assertTrue(test.exists())
        test.write_text(json.dumps(row()))
        self.assertEqual(radar.inbox(self.db,self.root,CFG,NOW),0)
        self.assertFalse(test.exists())
        self.assertEqual(len(radar.ranked(self.db,CFG,NOW)),1)
    def test_html_safe(self):
        radar.ingest(self.db,[row(row()['text']+' &lt;/script&gt;&lt;script&gt;alert(1)')],None,NOW,CFG)
        radar.report(self.db,self.root,CFG,NOW)
        out=self.root/'out'
        self.assertEqual((out/'index.html').read_text().count('</script>'),1)
        self.assertEqual(json.loads((out/'queue.jsonl').read_text())['lane'],'priority')

    def test_site(self):
        rows=[row(f'Hiring: [bounty] automate our invoice workflow, issue {i}. $400 on merge.',link=f'https://github.com/spam/repo/issues/{i}') for i in range(6)]
        rows.append(row('Need someone to build an n8n workflow &lt;script&gt;alert(1)&lt;/script&gt; Budget £400',link='https://example.org/n8n'))
        radar.ingest(self.db,rows,None,NOW,CFG)
        site=self.root/'site'
        radar.report(self.db,self.root,CFG,NOW,site=site)
        html=(site/'index.html').read_text()
        # Listing text must never close a script element: only the template's own tags remain.
        self.assertEqual(html.count('</script>'),(radar.ROOT/'site.html').read_text().count('</script>'))
        self.assertIn('Radar by Switchyard',html)
        self.assertNotIn('/*APPLICATION*/',html)
        self.assertNotIn('/*PAYLOAD*/',html)
        for name in ('board.css','horizon.jpg','dm.woff2','italic.woff2','radar.svg','switchyard.png','switchyard-light.png','icon-64.png','icon-180.png','scene.js','three-LICENSE.txt'):
            self.assertTrue((site/'assets'/name).is_file(),name)
        self.assertEqual((site/'assets'/'switchyard.png').read_bytes()[:8],b'\x89PNG\r\n\x1a\n')
        self.assertFalse((site/'assets'/'board.js').exists())  # inlined into the page
        meta=json.loads((site/'feed.json').read_text())['meta']
        feeds={f['name']:f for f in meta['feeds']}
        self.assertEqual(feeds['All leads']['href'],'feed.xml')
        self.assertTrue((site/feeds['UK']['href']).is_file())
        cat=next(f for f in meta['feeds'] if f['kind']=='category')
        self.assertEqual(sum(f['count'] for f in meta['feeds'] if f['kind']=='category'),sum(1 for p in json.loads((site/'feed.json').read_text())['items'] if p['categories']))
        import xml.etree.ElementTree as ET
        root=ET.parse(site/cat['href']).getroot()
        self.assertEqual(len(root.findall('{http://www.w3.org/2005/Atom}entry')),cat['count'])
        self.assertIn('Radar by Switchyard: ',root.find('{http://www.w3.org/2005/Atom}title').text)
        items=json.loads((site/'feed.json').read_text())['items']
        self.assertEqual(sum('github.com' in p['url'] for p in items),CFG['site']['per_repo'])
        self.assertNotIn('stage',items[0])
        lead=next(p for p in items if 'n8n' in p['url'])
        self.assertEqual((lead['tools'],lead['budget_usd'],lead['marketplace'],lead['badges'][0]),(['n8n'],508,False,'Direct request'))
        import xml.etree.ElementTree as ET
        self.assertEqual(len(ET.parse(site/'feed.xml').getroot().findall('{http://www.w3.org/2005/Atom}entry')),len(items))

    def test_site_feed_is_written_when_signals_raises(self):
        radar.ingest(self.db,[row('Need someone to build an n8n workflow. Budget £400')],None,NOW,CFG)
        site=self.root/'site'
        with patch('signals.build', side_effect=RuntimeError('signals down')):
            radar.report(self.db,self.root,CFG,NOW,site=site)
        feed=json.loads((site/'feed.json').read_text())
        self.assertGreaterEqual(feed['meta']['count'],1)
        self.assertNotIn('signals', feed['meta'])

    def test_a_removed_forum_drops_its_stored_posts(self):
        src=dict(kind='forum',name='n8n',buyer_board=True)
        radar.ingest(self.db,[row('Need an n8n workflow built. Budget £550')],src,NOW,CFG)
        self.assertEqual(radar.ranked(self.db,CFG,NOW),[])
        kept=dict(kind='forum',name='Make',buyer_board=True)
        radar.ingest(self.db,[row('Need a Make.com scenario built. Budget £550',link='https://example.org/make')],kept,NOW,CFG)
        sources={p['source'] for p in radar.ranked(self.db,CFG,NOW)}
        self.assertIn('Make',sources)
        self.assertNotIn('n8n',sources)
    def test_high_ticket_and_small_budgets(self):
        p=score('Looking to hire someone to build a booking website for our clinic. Budget $1,500')
        self.assertTrue(p['high_ticket'])
        self.assertIn('high ticket',p['signals'])
        self.assertTrue(score('Need a Shopify store built for our bakery, budget £900')['high_ticket'])  # about $1,140
        self.assertFalse(score('Need a Shopify store built for our bakery, budget $600')['high_ticket'])
        for text in ('Need a Shopify store built for our bakery, budget $150','Need a website for my salon. Budget $30 - $250 USD'):
            p=score(text)
            self.assertFalse(p['high_ticket'],text)  # smaller budgets stay in the feed, just not marked
        self.assertIsNotNone(score('Need a website for my salon. Budget $250 - $750 USD'))
        self.assertEqual(publish.budget_range(['$750 - $1,500 USD']),(750,1500))
        self.assertEqual(publish.budget_range(['$750 - $1,500'],'AUD'),(488,975))
        self.assertIsNone(publish.budget_range(['$60/hr']))
    def test_hide_small_jobs_threshold_data(self):
        """The board hides a fixed budget whose top figure, in approximate US dollars, is under meta.min_budget."""
        self.assertEqual(CFG['site']['min_budget_usd'],250)
        under=lambda amounts,code='':(publish.budget_usd(amounts,code) or 10**9)<250
        # Top of the range decides: "$30 - $250" stays, "$10 - $30" goes.
        self.assertFalse(under(['$30 - $250']))
        self.assertTrue(under(['$10 - $30']))
        # Other currencies use the same rates as high ticket.
        self.assertTrue(under(['£150 - £190']))       # 190 x 1.27 = about $241
        self.assertFalse(under(['£20 - £250'],'GBP'))  # about $318
        self.assertTrue(under(['€200']))               # about $216
        self.assertFalse(under(['€240']))              # about $259
        self.assertTrue(under(['A$300']))              # about $195
        self.assertFalse(under(['A$400']))             # about $260
        self.assertTrue(under(['C$300']))              # about $219
        self.assertFalse(under(['C$400']))             # about $292
        self.assertTrue(under(['NZ$400']))             # about $240
        self.assertFalse(under(['NZ$450']))            # about $270
        self.assertTrue(under(['$10 - $30'],'NZD'))
        self.assertEqual(publish.budget_usd(['A$400']),publish.budget_range(['A$400'])[1])  # one conversion for both
        # Hourly rates and missing budgets are never hidden: they have no project total.
        self.assertIsNone(publish.budget_usd(['$15 - $25/hr']))
        self.assertIsNone(publish.budget_usd([]))
        self.assertFalse(under(['$15 - $25/hr']))
    def test_hide_small_jobs_control(self):
        board=(radar.ROOT/'assets'/'board.js').read_text(encoding='utf8')
        page=(radar.ROOT/'site.html').read_text(encoding='utf8')
        self.assertIn('id="hideSmall"',page)
        self.assertNotIn('name="serious"',page)  # one control, not a copy in the filter dialog
        self.assertIn("'Hide jobs under $'+min.toLocaleString('en-US')+' ('+hiddenSmall+' hidden)'",board)
        self.assertIn("p.budget_usd<data.meta.min_budget",board)  # the threshold comes from feed meta, not a second constant
        opened=board.split('function renderOpened')[1].split('function pipeEntries')[0]
        self.assertIn('list.append(',opened)  # show more adds the next batch
        self.assertIn('rows.slice(drawn,size)',opened)
        self.assertIn('flex:none',(radar.ROOT/'assets'/'board.css').read_text(encoding='utf8'))
        self.assertNotIn('250',re.sub(r"\$\{?250\}?",'',board.split('const small=')[1].split('\n')[0]))
    def test_high_ticket_in_feed(self):
        radar.ingest(self.db,[row('Need someone to build a CRM and client portal for our firm. Budget $5,000',link='https://example.org/big'),
                              row(link='https://example.org/small')],None,NOW,CFG)
        site=self.root/'site'
        with contextlib.redirect_stdout(io.StringIO()):
            radar.report(self.db,self.root,CFG,NOW,site=site)
        feed=json.loads((site/'feed.json').read_text())
        big=next(p for p in feed['items'] if p['url'].endswith('/big'))
        small=next(p for p in feed['items'] if p['url'].endswith('/small'))
        self.assertEqual((big['high_ticket'],big['badges'][0],small['high_ticket']),(True,'High ticket',False))
        self.assertEqual(feed['meta']['high_ticket'],1)
        hf=next(f for f in feed['meta']['feeds'] if f['kind']=='high_ticket')
        self.assertEqual((hf['href'],hf['count']),('feeds/high-ticket.xml',1))
        self.assertTrue((site/'feeds'/'high-ticket.xml').is_file())
    def test_contract_and_repeat_roles_blocked(self):
        for text in ('Senior React developer for a 6-month contract, W2 or C2C only. Need help building our web app, $5,000',
                     'Contract-to-hire Salesforce admin needed to set up our CRM. Budget $3,000',
                     'Need an ongoing WordPress developer, 20 hours per week, to build and maintain our website. $2,000',
                     'Looking for a monthly retainer for website maintenance and new landing pages. Budget $1,500',
                     'Merkle is hiring a Shopify developer to build a store for a client. Budget $2,000',
                     'Mercor talent network: AI engineers wanted to build chatbot agents, $110 per hour',
                     'Hiring a 1099 contractor to build automation workflows in n8n. Budget $1,200',
                     'Long-term developer needed to build apps for our business. Budget $2,500',
                     'Our client is looking for a web developer to build a website. Budget $1,800',
                     'Ongoing n8n developer to build and run our workflows, $40/hr',
                     'Long-term Shopify developer to manage our online store, $25 - $35 per hour'):
            self.assertIsNone(score(text),text)
        src=dict(name='Freelancer.com',kind='freelancer',buyer_board=True)
        hourly=dict(row('Build a booking website for my salon',link='https://www.freelancer.com/projects/x'),client_market='United States',client_budget='Budget: $25 - $50/hr USD')
        self.assertIsNotNone(rank.assess(rank.normal(hourly,src),NOW,CFG))  # a one-off job quoting an hourly rate
        ongoing=dict(hourly,text='Build and then maintain my salon booking website on an ongoing basis.',url='https://www.freelancer.com/projects/z')
        self.assertIsNone(rank.assess(rank.normal(ongoing,src),NOW,CFG))
        fixed=dict(hourly,client_budget='Budget: $750 - $1500 USD',url='https://www.freelancer.com/projects/y')
        self.assertIsNotNone(rank.assess(rank.normal(fixed,src),NOW,CFG))
    def test_freelancer_non_projects_dropped(self):
        src=dict(name='Freelancer.com',kind='freelancer',buyer_board=True)
        def fl(title,body,n):
            r=dict(row(body,link='https://www.freelancer.com/projects/'+n),title=title,client_market='United States',client_budget='Budget: $250 - $750 USD')
            return rank.assess(rank.normal(r,src),NOW,CFG)
        junk=[('Argumentative Essay on AI and Emotional Bonds','I need a 1500 word argumentative essay on AI chatbots and emotional bonds for my course.'),
              ('Insightful Human Beta Reading for "Sun Across The Floorboards" Manuscript','I need a beta reader to read my novel manuscript and send notes on the story and characters.'),
              ('US TikTok Shop Marketing','I need an expert to market my TikTok shop and grow sales for my online store website.'),
              ('Growth Marketer & Promoter Needed for Dating Website','Looking for a marketer to promote and grow users on my dating website.'),
              ('Online Store Management & Marketing','Manage and market my website that acts as an online store, with SEO and social media.'),
              ('Australian Website Review Posting','Post reviews on my website from real customers in Australia, around 20 posts.'),
              ('On-site Wi-Fi router setup on Starlink','I need someone on site to set up a Wi-Fi router on my Starlink dish, about 1 hour.'),
              ('Test Mobile App Across Android/Apple Phones','I need people to install my mobile app on several phones and report any bugs they find.'),
              ('Apple Mail and iCloud Keychain Setup','Set up my email accounts in Apple Mail on my new Mac and tidy my website passwords in the keychain.'),
              ('Build Enterprise Engineering Lead Lists','Build a list of engineering leads for our website sales team.'),
              ('Weekly Salesforce and Shopify Support','I need ongoing weekly support to fix my Shopify store and Salesforce sync issues.')]
        for i,(title,body) in enumerate(junk):
            self.assertIsNone(fl(title,body,'j%d'%i),title)
    def test_freelancer_real_projects_kept(self):
        src=dict(name='Freelancer.com',kind='freelancer',buyer_board=True)
        for i,(title,body) in enumerate([
                ('Build AI Marketing Intelligence Platform','Build a web platform that gathers marketing data and uses AI to report on our website traffic.'),
                ('DevOps CRM Marketing Automation','Automate our CRM follow-up emails and connect it to our website forms and Zapier.'),
                ('Shopify Store Redesign for Increased Sales','Redesign my Shopify store theme and checkout pages for my small online business.'),
                ('Build AI Customer Support Chatbot','Build an AI chatbot for our website that answers customer support questions.'),
                ('Professional Services Website Design','I need a new website for my consulting firm. The site helps visitors understand what I offer and has a contact form.'),
                ('Small custom web app (MVP): user login, one core feature + admin dashboard','Build a small web app MVP with user login and an admin dashboard.')]):
            r=dict(row(body,link='https://www.freelancer.com/projects/k%d'%i),title=title,client_market='United States',client_budget='Budget: $250 - $750 USD')
            self.assertIsNotNone(rank.assess(rank.normal(r,src),NOW,CFG),title)
    def test_freelancer_builds_the_old_filters_missed(self):
        src=dict(name='Freelancer.com',kind='freelancer',buyer_board=True)
        def fl(title,body,n,budget='Budget: $250 - $750 USD'):
            r=dict(row(body,link='https://www.freelancer.com/projects/m'+n),title=title,client_market='United States',client_budget=budget)
            return rank.assess(rank.normal(r,src),NOW,CFG)
        kept=[('Seeking Existing Salesmsg-Clio Manage API Integration','I need someone to connect Salesmsg to Clio Manage so our texts log against each matter. The recurring sync must run on its own every week.','Budget: $25 - $50/hr USD'),
              ('Update my app','My booking app needs its screens updated and two bugs fixed before launch.','Budget: $250 - $750 USD'),
              ('Build Excel Project Task Tracker','Build an Excel tracker for our project tasks, owners and due dates, with a summary tab.','Budget: $250 - $750 USD'),
              ('Complete Rideshare Booking & Stripe Payments','Finish our booking system and Stripe payments: hold the fare at checkout and release unpaid holds when a ride is cancelled.','Budget: $250 - $750 USD'),
              ('Full App Redesign Under NDA','Redesign every screen of our existing mobile app and hand over the new design files.','Budget: $750 - $1500 USD')]
        for i,(title,body,budget) in enumerate(kept):
            self.assertIsNotNone(fl(title,body,'k%d'%i,budget),title)
        self.assertIsNone(fl('Build my website','This is unpaid, but it will be great for your portfolio.','u1'))
        self.assertIsNone(fl('Ongoing Shopify support','Weekly fixes to my Shopify store, ongoing.','u2','Budget: $15 - $25/hr USD'))
        for i,body in enumerate(('Build our CRM automations. Long-term, 20 hrs/week.','Build the n8n workflows, then part-time support after launch.','Integrate Stripe with our ERP; paid monthly as work continues.','Build our Zapier flows, about 10 hours per week.')):
            self.assertIsNone(fl('Build CRM Automation',body,'h%d'%i,'Budget: $25 - $50/hr USD'),body)
    def test_agency_staffing_and_role_posts_blocked(self):
        src=dict(name='Freelancer.com',kind='freelancer',buyer_board=True)
        def fl(title,body,n,budget='Budget: $750 - $1500 USD'):
            r=dict(row(body,link='https://www.freelancer.com/projects/'+n),title=title,client_market='United States',client_budget=budget)
            return rank.assess(rank.normal(r,src),NOW,CFG)
        roles=[('Email & CRM Specialist (Klaviyo + Salesforce)','Digital Agency looking for an experienced email and CRM specialist. Some of our clients run email marketing on Klaviyo and others run CRM and marketing on Salesforce. You will own email marketing and CRM for the accounts you work on.','Budget: $25 - $50/hr USD'),
               ('Pivotal CRM Technical Administrator / Developer',"We're seeking a technically strong CRM Administrator / Developer to support a customer's existing Pivotal CRM environment. Administer, maintain, and troubleshoot the existing Pivotal CRM application.",'Budget: $1500 - $3000 USD'),
               ('AI Developer for Automation Projects','We are looking for an experienced AI Developer to collaborate with our team on upcoming AI development and business automation projects. Workflow automation using n8n, Make or Zapier. This is initially a project-based opportunity with the potential for long-term collaboration.','Budget: $750 - $1500 USD'),
               ('n8n Automation Specialist','Our studio needs an automation specialist to build n8n workflows. Join our team and work on client automations.','Budget: $750 - $1500 USD'),
               ('Web Developer','Digital agency looking for a web developer to build websites for our clients on a white label basis.','Budget: $750 - $1500 USD')]
        for i,(title,body,budget) in enumerate(roles):
            self.assertIsNone(fl(title,body,'r%d'%i,budget),title)
    def test_one_off_builds_not_mistaken_for_roles(self):
        src=dict(name='Freelancer.com',kind='freelancer',buyer_board=True)
        for i,(title,body) in enumerate([
                ('Build an n8n workflow for lead follow-up','One-off job: build an n8n workflow that sends a follow-up email when a lead fills in my website form. Fixed price.'),
                ('Website for my dental clinic','I run a dental clinic and need a new website with online booking. Open to long-term collaboration if it goes well.'),
                ('AI Workflow Automation Specialist','I need an expert to automate my workflow using AI tools. Your task will involve setting up a system that searches a public court system and sends Outlook email alerts. Integrate with Outlook and Excel.'),
                ('Build AI Marketing Intelligence Platform','We are an established digital marketing agency looking for an experienced developer to build a proprietary AI-powered performance intelligence platform. Integrate with the Meta Marketing API and GoHighLevel API. The project will commence in January.'),
                ('Automate invoices with Zapier','Connect my invoicing tool to my accounting software with Zapier so invoices sync automatically. One project, fixed price.')]):
            r=dict(row(body,link='https://www.freelancer.com/projects/g%d'%i),title=title,client_market='United States',client_budget='Budget: $250 - $750 USD')
            self.assertIsNotNone(rank.assess(rank.normal(r,src),NOW,CFG),title)
    def test_safety_words_in_ordinary_builds(self):
        # Login credentials, "no vulnerabilities" or homework in an education app are ordinary build details.
        src=dict(name='Freelancer.com',kind='freelancer',buyer_board=True)
        for i,(title,body) in enumerate([
                ('Real Estate Valuation Platform','Build a web platform that values homes from public sales data. It must be secure, with no known vulnerabilities, and I will share hosting credentials once hired.'),
                ('Secure PDF Library and AI Tutor App','Build an app that stores our course PDFs and has an AI tutor that helps students with homework questions.'),
                ('Booking site for my salon','Build a booking website for my salon. Staff log in with their own credentials to see appointments.')]):
            r=dict(row(body,link='https://www.freelancer.com/projects/s%d'%i),title=title,client_market='United States',client_budget='Budget: $250 - $750 USD')
            self.assertIsNotNone(rank.assess(rank.normal(r,src),NOW,CFG),title)
        for text in ('Need someone to sell login credentials for streaming accounts £550','Write a script to bypass captcha on a ticket site £550','Do my homework for my programming course £550','Need someone to find vulnerabilities in a competitor website £550','Credential stuffing tool needed £550'):
            self.assertIsNone(score(text),text)
    def test_canadabuys_open_tenders(self):
        cols=['title-titre-eng','referenceNumber-numeroReference','publicationDate-datePublication','tenderClosingDate-appelOffresDateCloture',
              'tenderStatus-appelOffresStatut-eng','procurementCategory-categorieApprovisionnement','noticeType-avisType-eng',
              'procurementMethod-methodeApprovisionnement-eng','contractingEntityName-nomEntitContractante-eng',
              'contactInfoName-informationsContactNom','contactInfoEmail-informationsContactCourriel','tenderDescription-descriptionAppelOffres-eng']
        def line(title,ref,kind='Request for Proposal',cat='*SRV',method='Competitive - Open bidding'):
            return [title,ref,'2026-12-11','2026-12-28T14:00:00','Open',cat,kind,method,'Office of the Auditor General (OAG)','Pat Example','pat@example.gc.ca','Build and implement AI agents for business use cases.']
        import csv as _csv
        buf=io.StringIO(); w=_csv.writer(buf); w.writerow(cols)
        for r in [line('AI Agent Development and Implementation','cb-522-44378806'),
                  line('Web-based Platform for Whole Building Life Cycle Analysis','cb-1-2'),
                  line('TBIPS - A.1 Application/Software Architect','cb-1-3','Request for Supply Arrangement'),
                  line('NPP - THS SA - One (1) Computer Website Support','cb-1-4'),
                  line('Artificial Intelligence-enabled regulatory software solution','cb-1-5','Advance Contract Award Notice','*SRV','Advance contract award notice'),
                  line('Request for Information (RFI) - AI-Enabled Narrative Risk Platform','cb-1-6','Request for Information'),
                  line('Airline Fleet Web-based Querying Tool','cb-1-7',cat='*GD')]:
            w.writerow(r)
        rows=list(sources.parse(dict(kind='canadabuys'),buf.getvalue().encode('utf-8-sig')))
        self.assertEqual([r['title'] for r in rows],['AI Agent Development and Implementation','Web-based Platform for Whole Building Life Cycle Analysis'])
        self.assertEqual(rows[0]['url'],'https://canadabuys.canada.ca/en/tender-opportunities/tender-notice/cb-522-44378806')
        self.assertNotIn('example.gc.ca',json.dumps(rows)); self.assertNotIn('Pat Example',json.dumps(rows))
        src=dict(name='CanadaBuys',kind='canadabuys',buyer_board=True)
        r=rank.assess(rank.normal(dict(rows[0],published=sources.iso(NOW-3600)),src),NOW,CFG)
        self.assertIsNotNone(r); self.assertEqual(r['countries'],['Canada']); self.assertFalse(r['local'])
    def test_tender_scope(self):
        def tender(title,text,kind='freetender',market='Ireland'):
            src=dict(name='FreeTender',kind=kind,buyer_board=True)
            r=dict(url='https://freetender.net/tender/'+str(abs(hash(title))),title=title,text=text,published=sources.iso(NOW-3*3600),
                   deadline=sources.iso(NOW+20*86400),client_market=market,client_budget='€100,000',currency='EUR')
            return rank.assess(rank.normal(r,src),NOW,CFG)
        # A new build with maintenance bundled in stays.
        self.assertIsNotNone(tender('Request for Tenders for the provision of Design, Development, Implementation, Maintenance and Support of a Website and Content Management System',
            'The Agri-Food Regulator requires a suitably qualified website development supplier to design and develop a new website for the organisation.'))
        self.assertIsNotNone(tender('Lowestoft Town Hall Website Design and Development','The council needs a new website built and hosted.',market='United Kingdom'))
        # Maintenance only, support only, and framework or panel only are dropped.
        self.assertIsNone(tender('Provision of Website Maintenance and Hosting Services','The council needs a supplier to maintain and host its existing website.'))
        self.assertIsNone(tender('Support Services for the Council Website and CRM','Ongoing technical support and helpdesk cover for the existing website and CRM system.'))
        self.assertIsNone(tender('Framework Agreement for Web Design and Development Services','Establishment of a multi-supplier framework for website design and development.'))
        self.assertIsNone(tender('Digital Services Panel: websites and apps','A panel of approved suppliers for website and app development.'))
        self.assertIsNone(tender('CA18812 - Customer Relationship Management Platform (CRM)','This further competition is being carried out to appoint a supplier to design, implement and support a Customer Relationship Management Platform (CRM).',kind='tenders',market='United Kingdom'))
    def test_tenders_are_not_lifted_by_the_mix(self):
        board=(radar.ROOT/'assets'/'board.js').read_text(encoding='utf8')
        mix=board.split('Keep the timeline moving')[1].split('High-ticket leads')[0]
        self.assertIn('findIndex(p=>!p.deadline&&!seen.has(p.source))',mix)  # rotation skips tenders
        self.assertIn('findIndex(p=>!p.deadline&&p.source!==items[0].source',mix)
        self.assertIn("&&!items[0].deadline){",mix)  # and so does the same-day category swap
    def test_tenders_are_not_small_business(self):
        src=dict(name='FreeTender',kind='freetender',buyer_board=True)
        r=dict(url='https://freetender.net/tender/gym',title='New website for the Leisure Centre gym and cafe',text='The council needs a new website for its leisure centre gym, cafe and salon bookings.',
               published=sources.iso(NOW-3*3600),deadline=sources.iso(NOW+20*86400),client_market='United Kingdom',client_budget='£20,000',currency='GBP')
        lead=rank.assess(rank.normal(r,src),NOW,CFG)
        self.assertIsNotNone(lead)
        self.assertFalse(lead['local'])
        self.assertNotIn('small business',lead['signals'])
        feed=publish.public([lead],CFG)[0]
        self.assertNotIn('Small business',feed['badges'])
        self.assertIn('Public tender',feed['badges'])
    def test_job_ads_on_social_blocked(self):
        src=dict(name='Mastodon',kind='mastodon',buyer_board=False)
        def social(text,n):
            r=dict(url='https://mastodon.social/@a/'+n,title=text,text=text,published=sources.iso(NOW-3600))
            return rank.assess(rank.normal(r,src),NOW,CFG)
        ad='📌 Hiring Now! | Investment Banking Analyst 100 USD/hr. Remote contract with Turing ✅ Evaluating LLMs on M&A, LBO, and accretion/dilution analysis ✅ Building rubrics for DCF, precedent transactions and comps ✅ Bringing 2+ years in investment banking and strong financial modeling How do you keep valuation work consistent across a deal team? Direct apply link in the first reply 👇 # RemoteJobs # InvestmentBanking # FinanceJobs # Hiring'
        self.assertIsNone(social(ad,'1'))
        self.assertIsNone(social('Hiring now! Automation Engineer, remote contract, $90/hr. Build n8n workflows for our clients. Apply here #hiring #remotejobs','2'))
        # A client hiring for one project still passes.
        self.assertIsNotNone(social('Hiring now: need a freelancer to build a Shopify store for my bakery in Leeds. One-off project, budget £1,500. Please reach out with your portfolio.','3'))
        self.assertIsNotNone(social('We are hiring someone to build an AI receptionist for our dental practice. Budget $2,000, fixed price. Recommend anyone?','4'))
    def test_backlink_and_writer_hires_blocked(self):
        src=dict(name='Freelancer.com',kind='freelancer',buyer_board=True)
        def fl(title,body,n):
            r=dict(row(body,link='https://www.freelancer.com/projects/w'+n),title=title,client_market='United States',client_budget='Budget: $250 - $750 USD')
            return rank.assess(rank.normal(r,src),NOW,CFG)
        for i,(title,body) in enumerate([
                ('Build Monthly Niche Backlinks','I need someone to build monthly niche backlinks for my website to improve its rankings.'),
                ('B2B & B2G SaaS / CPaaS Copywriter Needed','We need a copywriter to write website and landing page copy for our SaaS and CPaaS products.'),
                ('B2B SaaS Copywriter Needed to Build Landing Pages','Copywriter needed to build landing page copy for our SaaS website.'),
                ('Link Building for My Online Store','I need link building for my online store to raise its rankings.'),
                ('Content Writer for Website Blog','I need a content writer for my website blog posts.')]):
            self.assertIsNone(fl(title,body,str(i)),title)
    def test_build_jobs_that_mention_seo_or_copy_kept(self):
        src=dict(name='Freelancer.com',kind='freelancer',buyer_board=True)
        for i,(title,body) in enumerate([
                ('Build a Shopify store with SEO-ready pages','Build a Shopify store for my clothing brand with SEO-ready product pages.'),
                ('Website with copy provided','I need a website built for my consultancy. The copy is provided, please design and build the pages.'),
                ('Shopify Workflow and SEO Optimisation','Optimise the workflow of my Shopify store and its SEO settings.'),
                ('Need Help Fixing Payment Gateway Integration Issues + Basic CRO & SEO for E-commerce Website','Fix the payment gateway integration issues on my e-commerce website, plus basic CRO and SEO.')]):
            r=dict(row(body,link='https://www.freelancer.com/projects/s%d'%i),title=title,client_market='United States',client_budget='Budget: $250 - $750 USD')
            self.assertIsNotNone(rank.assess(rank.normal(r,src),NOW,CFG),title)
    def test_one_off_projects_still_pass(self):
        for text in ('Need a new website for my plumbing business in Leeds. Budget £1,200, one-off project',
                     'Looking to hire someone to build a booking website for our clinic. Budget $1,500. Open to long-term collaboration if it goes well',
                     'We need a GoHighLevel expert to set up follow-up automation for our salon. $1,000',
                     'Hiring a freelancer to build an AI receptionist for our dental practice. Budget $2,000'):
            self.assertIsNotNone(score(text),text)
    def test_budget(self):
        self.assertEqual([publish.budget_usd(a) for a in (['$15 - $25'],['₹600 - ₹1500'],['$2k'],['$60/hr'],[])],[25,18,2000,None,None])


    def test_tenders_expire_by_their_deadline(self):
        src=dict(name='FreeTender',kind='freetender',buyer_board=True)
        def tender(published_days,deadline,n):
            r=dict(url='https://freetender.net/tender/expiry-'+n,title='Lowestoft Town Hall Website Design and Development',
                   text='The council needs a new website built and hosted.',published=sources.iso(NOW-published_days*86400),
                   client_market='United Kingdom',client_budget='£20,000',currency='GBP')
            if deadline is not None: r['deadline']=deadline
            return rank.normal(r,src)
        # Past deadline: dropped even though the notice is only 2 days old.
        self.assertIsNone(rank.assess(tender(2,sources.iso(NOW-3600),'past'),NOW,CFG))
        # Future deadline: kept even though the notice is 30 days old.
        self.assertIsNotNone(rank.assess(tender(30,sources.iso(NOW+5*86400),'future'),NOW,CFG))
        # Missing deadline: the 14-day rule stays.
        self.assertIsNotNone(rank.assess(tender(10,None,'missing-new'),NOW,CFG))
        self.assertIsNone(rank.assess(tender(20,None,'missing-old'),NOW,CFG))
        # Unparseable deadline: treated as missing, no crash.
        for bad in ('next Friday','2026-13-45T99:00:00Z','soon',{'x':1}):
            p=tender(10,bad,'bad')
            self.assertIsNone(p['deadline'])
            self.assertIsNotNone(rank.assess(p,NOW,CFG))
            self.assertIsNone(rank.assess(tender(20,bad,'bad-old'),NOW,CFG))
        # Other date formats and zones are read safely.
        self.assertEqual(rank.closing_time('2027-01-04'),sources.epoch('2027-01-04T23:59:59Z'))
        self.assertEqual(rank.closing_time('2027-01-04T12:00:00'),sources.epoch('2027-01-04T12:00:00Z'))
        self.assertEqual(rank.closing_time('2027-01-04T12:00:00+02:00'),sources.epoch('2027-01-04T10:00:00Z'))
        self.assertEqual(rank.closing_time('Mon, 04 Jan 2027 12:00:00 +0000'),sources.epoch('2027-01-04T12:00:00Z'))
        # Stored and ranked through the database: an old open tender is ingested, ranked and not deleted.
        with tempfile.TemporaryDirectory() as tmp:
            db=radar.connect(Path(tmp))
            old=dict(url='https://freetender.net/tender/expiry-db',title='Lowestoft Town Hall Website Design and Development',
                     text='The council needs a new website built and hosted.',published=sources.iso(NOW-30*86400),
                     deadline=sources.iso(NOW+5*86400),client_market='United Kingdom',client_budget='£20,000',currency='GBP')
            closed=dict(old,url='https://freetender.net/tender/expiry-db-closed',deadline=sources.iso(NOW-86400))
            radar.ingest(db,[old,closed],src,NOW,CFG)
            self.assertEqual(db.execute('SELECT count(*) FROM posts').fetchone()[0],1)
            self.assertEqual([x['title'] for x in radar.ranked(db,CFG,NOW)],[old['title']])
            db.close()

class OptionalAPIs(unittest.TestCase):
    def test_social_disabled(self):
        import social,sys
        for name in ('x','reddit'):
            with patch.object(sys,'argv',['social.py',name]),patch('urllib.request.build_opener') as net,contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit): social.main()
                net.assert_not_called()
    def test_x(self):
        import social
        result=list(social.decode('x',dict(data=[dict(id='123',created_at=sources.iso(NOW),text=row()['text'])])))
        self.assertEqual(result[0]['url'],'https://x.com/i/status/123')
    def test_reddit(self):
        import social
        post=dict(permalink='/r/forhire/comments/abc/title/',title=row()['title'],created_utc=NOW)
        data=dict(data=dict(children=[dict(data=post),dict(data=dict(post,locked=True))]))
        self.assertEqual(len(list(social.decode('reddit',data))),1)

if __name__=='__main__': unittest.main()
