"""Conservative prioritisation for a short, direct-payment sprint."""
import datetime as dt
import email.utils
import hashlib
import re
from sources import clean, canonical, epoch, iso
from publish import budget_range, HIGH_TICKET_USD

# What the client wants built. A post must match at least one to appear.
# Order matters: when a headline names several, the first match becomes the
# lead's one browsing section, so "AI voice agent + website" files under voice.
SKILLS={
    'Chatbots & voice agents':r'chat ?bots?|ai (?:chat|support|receptionist|phone|calling|sales|front desk) ?(?:agent|assistant|bot)?s?|voice (?:agents?|ai|bots?|assistant)|vapi|retell|bland\.ai|whatsapp (?:bot|automation|ai|chatbot)|customer (?:support|service) (?:bot|ai|automation)|conversational ai|chatbase|botpress|voiceflow|manychat|ai assistant|chat (?:assistant|widget|agent)s?|knowledge assistant|answering service|virtual receptionist|(?:call|phone) answering',
    'CRM & sales':r'customer relationship management|crm|odoo|hubspot|salesforce|gohighlevel|go ?high ?level|ghl|pipedrive|zoho|close\.io|follow.up (?:emails?|sequences?|automation)|lead (?:nurtur\w*|routing|follow.up)|booking (?:system|automation|bot)|appointment (?:booking|scheduling) (?:system|automation|bot)|email (?:sequences?|automation)|outreach automation|calendly',
    'Lead gen & scraping':r'scrap\w+|crawl\w+|lead (?:scrap\w*|discovery|enrichment|generation (?:tool|system|automation|bot))|enrich\w*|apollo\.io|clay\.com|phantombuster|linkedin automation|prospect\w* automation',
    'Documents & data':r'(?:pdf|invoice|receipt|document|contract|form)s? (?:extract\w*|pars\w*|processing|automation|reader)|ocr|data extraction|report(?:ing)? automation|automated reports?|dashboard automation|spreadsheet automation|google sheets? automation|excel (?:tracker|dashboard|automation|template|model|macros?|vba)|vba|(?:task|expense|income|project|inventory|job) trackers?',
    'Online stores':r'shopify|woocommerce|bigcommerce|opencart|cubecart|magento|prestashop|e-?commerce|online (?:store|shop)|storefront|print.on.demand|printify|etsy (?:shop|store)',
    'Websites':r'web portals?|web ?sites?|landing pages?|web ?designers?|web design|web developers?|web development|website designers?|wordpress|squarespace|wix|webflow|online booking|booking page|elementor|kajabi|drupal|joomla|umbraco|gravity forms|(?:web )?hosting|domain names?|(?:portfolio|booking|business|company|personal|one.page|1.page|single.page) (?:site|page)',
    'Apps & software':r'web ?apps?|mobile apps?|(?:ios|android|iphone) apps?|app (?:development|developer|builder)|(?:build|develop|create|design|launch|finish\w*|complete) (?:an? |my |our |the )?(?:[\w-]+ ){0,2}apps?|saas|mvp|software development|custom software|full.?stack|php|laravel|django|flask|react(?: native)?|next\.?js|node\.?js|vue\.?js|angular|flutter|supabase|firebase|lovable|bubble\.io|weweb|softr|glide|adalo|flutterflow|database|sql|api development|rest api|plugin development|(?:chrome|browser) extension|client portal|member portal|(?:redesign|update|improve|fix|make) (?:an? |my |our |the )?(?:[\w-]+ ){0,2}apps?(?! (?:reels|videos?|promo\w*))|app redesign|(?:ipad|tablet|kiosk) apps?|web platforms?|(?:management|booking|tracking|scheduling|ordering|delivery|inventory|dispatch|loyalty|membership|admin|quoting|invoicing) (?:apps?|systems?|platforms?|software|portals?|dashboards?)',
    'Workflow automation':r'automat(?:e|es|ed|ing|ion|ions)|airtable|activepieces|n8n|make\.com|integromat|zapier|power automate|rpa|uipath|pipedream|apps script|webhooks?|api integrations?|integrat\w+ (?:with|between|our|my)|sync\w* (?:data|between)',
    'AI agents & integrations':r'ai agents?|agentic|llms?|gpt\S*|openai|chatgpt|claude|anthropic|gemini|langchain|langgraph|llamaindex|crewai|rag|retrieval.augmented|knowledge base|vector (?:database|db|store)s?|embeddings?|fine.tun\w*|mcp|custom gpts?|ai (?:integration|automation|workflow|tool|solution|app|feature|system|model|development)s?|generative ai|gen ?ai|connect ai|ai for (?:internal|our|my|business|operations)'
}
SKILL_RE={k:re.compile(r'\b(?:'+v+r')\b') for k,v in SKILLS.items()}

def categorise(head,words):
    """All matching use cases, with the lead's main section first.

    The headline decides the section (in SKILLS order). Without a headline match,
    the body decides by the number of distinct mentions.
    """
    found=[k for k,r in SKILL_RE.items() if r.search(words)]
    if not found:
        return []
    titled=[k for k in found if SKILL_RE[k].search(head)]
    if titled:
        main=titled[0]
    else:
        hits={k:len(set(m.group() for m in SKILL_RE[k].finditer(words))) for k in found}
        main=max(found,key=lambda k:(hits[k],-found.index(k)))
    return [main]+[k for k in found if k!=main]

# Games, 3D art and trading bots are not agency client work.
GAMES=re.compile(r'\b(?:roblox|unreal engine|ue[45](?:\.\d+)?|unity (?:game|3d|developer)|game (?:dev\w*|design\w*|mod\w*|server|animation|intro)|games?|minecraft|fivem|metahuman|blender|3d (?:model\w*|artist|animat\w*|character\w*|printing)|vtuber|trading (?:bot|algorithm|strategy)|metatrader|mt[45]|expert advisor|pine ?script|tradingview|crypto\w*|memecoin|smart contracts?|blockchain|web3|defi|nfts?|solana|ethereum|hyperliquid)\b')
# Headline phrases seen on support, testing, sales and admin tasks that mention apps or databases.
NOT_BUILD=re.compile(r'\b(?:usability (?:review|test\w*)|beta test\w*|app testers?|testers? (?:needed|wanted)|password recovery|insurance quotes|device setup|christmas cards?|enter [\w ]{0,25}addresses|address entry|growth (?:operator|lead|manager|hacker)|customer growth|marketing (?:lead|manager|specialist)|dialer|manual calling|manual [\w ]{0,30}collection|partnership|anti-?snoring|(?:senior|principal|staff|lead) [\w/ ]{0,25}(?:engineer|architect)s?\b(?! to))\b')
# Headlines for work that is not a client build: essays, manuscripts, review posting,
# home IT setup, app or site testing, lead lists, ongoing admin roles and marketing hires.
NOT_PROJECT=re.compile(r'\b(?:essays?|manuscripts?|beta.reading|ghostwrit\w*|thesis|dissertation|review posting|wi-?fi|starlink|apple mail|icloud|keychain|microsoft 365|office 365|youtube links?|adobe photoshop|photoshop (?:actions?|droplets?)|lead lists?|(?:crm )?administrators?|marketers?|promoters?|(?:weekly|monthly|ongoing|daily) (?:[\w&+-]+ ){0,3}(?:support|management|maintenance))\b|^(?:weekly|monthly|ongoing|daily)\b|^(?:test|testing)\b[^.]{0,40}\b(?:apps?|web ?sites?|sites?)\b')
AGENCY_ROLE=re.compile(r'\bagency looking for an? (?:experienced )?[\w &/+-]{0,30}(?:specialist|manager|strategist|coordinator)\b')
# Staffing and role posts: role-style titles, agencies hiring for their own clients, and team or ongoing wording.
# A one-off or fixed-price signal in the post keeps a title like "Automation Specialist" in.
ROLE_TITLE=re.compile(r'\b(?:specialists?|administrators?|coordinators?)\b')
PROJECTS_TITLE=re.compile(r'\b(?:developers?|engineers?|programmers?) for (?:[\w&+/-]+ ){0,3}projects\b')
# Evidence in the post that a "Specialist" or "Administrator" title is a job, not one client's one-off request.
ROLE_EVIDENCE=re.compile(r"\b(?:our (?:team|clients|agency|company|customers)|we are (?:looking|seeking|hiring)|we.re (?:looking|seeking|hiring)|(?:looking|seeking) for an? (?:experienced|senior|strong)|\d\+? years|(?:key )?responsibilities|you will (?:own|manage|work)|(?:agency|studio|reseller|consultancy) (?:is )?(?:looking|seeking|hiring))\b")
ONE_OFF=re.compile(r'\b(?:one.off|one.time|single project|fixed.price|one project)\b')
STAFFING_WORDS=re.compile(r'\b(?:join our (?:growing )?team|collaborate with our (?:\w+ )?team|upcoming (?:[\w&+-]+ ){0,3}projects|ongoing (?:work|projects|basis|engagement)|on an ongoing basis|(?:some of )?our clients (?:run|use|have|are)|white.?label)\b')
# Public tenders: a new build or design is a lead; maintenance, support, hosting, licences and frameworks or panels are not.
TENDER_FRAMEWORK=re.compile(r'\bframework\b|\bpanel (?:of|agreement|arrangement)|\b(?:supplier|provider|consultant|approved|preferred) panel\b|dynamic purchasing|\bdps\b|further competition|call.?off|approved (?:supplier|provider)s?|preferred suppliers?')
TENDER_SUPPORT=re.compile(r'\b(?:maintenance|maintain\w*|support|hosting|managed service|helpdesk|help desk|service desk|licen[cs]es?|renewal|upkeep|retainer)\b')
TENDER_BUILD=re.compile(r'\b(?:design|develop\w*|build|built|creat\w*|implement\w*|redesign\w*|migrat\w*|new|replacement|launch\w*)\b')
def tender_out_of_scope(head,body):
    """True for framework or panel notices, and notices whose main scope is only maintenance, support or hosting."""
    start=body.casefold()[:600]
    if TENDER_FRAMEWORK.search(head) or TENDER_FRAMEWORK.search(start):
        return True
    if TENDER_BUILD.search(head):
        return False
    return bool(TENDER_SUPPORT.search(head) or (TENDER_SUPPORT.search(start[:400]) and re.search(r'\b(?:existing|current)\b',start[:400])))
# Backlink and link-building work, and copywriter or content-writer hires, are not client builds,
# even when the title says "build" ("Build Monthly Niche Backlinks").
LINK_OR_WRITER=re.compile(r'\b(?:back.?links?|link.?building|link.?builders?|(?:copy|content|blog|article|seo)[ -]?writers?|writers? (?:needed|wanted|required))\b')
# Marketing headlines are junk unless they also name something to build or automate.
MARKETING_HEAD=re.compile(r'\bmarketing\b')
MARKETING_BUILD=re.compile(r'\b(?:automation|platform|intelligence|dashboard|software|tools?|crm|integration|workflow|build|develop\w*)\b')
# Agencies recruiting developers for their own clients: staffing, not a client brief.
# Real estate, travel, insurance and care agencies are client businesses, so they stay.
AGENCY_HIRE=re.compile(r'\b(?:developers?|engineers?|specialists?|experts?|builders?|freelancers?|contractors?|va|partners?)\b[^.!?]{0,60}\b(?:for|join) (?:a|an|our|my) (?!(?:[\w-]+ ){0,3}?(?:real estate|estate|property|letting|insurance|travel|staffing|recruitment|employment|talent|model\w*|care|nursing|home care|tutoring|immigration|marriage|adoption|funeral)\b)(?:[\w-]+ ){0,3}agency\b|\bwhite.?label\b|\bsubcontract\w*\b|\boverflow (?:work|projects)\b')
MANUAL=r'\b(?:data entry|retyp\w*|copy[ -]paste|virtual assistant|cold call\w*|telemarket\w*|appointment setters?|sales reps?|setters?|ugc|voice ?over|voice actors?|video edit\w*|logo|graphic design\w*|ai training|conversation partner|annotat\w+|data labell?ing|promo video|video (?:production|creation)|animation)\b'
HARDWARE=r'\b(?:plc|scada|arduino|microcontroller\w*|cnc|firmware|pcb|embedded (?:systems?|code|hardware|devices?)|electrical engineering|robotics?|3d print\w*|led (?:lights?|strips?|display|matrix|crown)|raspberry pi)\b'
# Small businesses asking for recommendations are leads too, even without a budget.
ASK=r"\b(?:anyone (?:got|know) (?:a|an) (?:good |local )?(?:web developer|web designer|automation specialist|agency|freelancer) (?:they.d |they |you.d |you )?recommend|(?:can|could) (?:anyone|someone|you) recommend|any (?:recommendations?|suggestions?) for|does anyone know (?:a|an|of|any)|who do (?:you|y.all) (?:use|recommend) for|recommend (?:a|an|me|someone|any) (?:good |decent |reliable |local )?(?:web|website|developer|designer|agency|ai|automation|crm|receptionist|answering|chatbot|freelancer)|(?<!do )(?<!should )(?:i|we|i'm|we're|i am|we are|i've been|we've been) (?:really |urgently |currently )?(?:need|want|looking for|am looking for|are looking for|been looking for) (?:a|an|someone to build (?:a|an|my|our)|someone to (?:make|design|set up|setup|build)) (?:new |simple |basic |professional |human |local |freelance |experienced )?(?:website|web designer|web developer|ai receptionist|virtual receptionist|answering service|chatbot|booking system|crm)|how (?:do|can|should) (?:i|we) automate|is there (?:a|an) (?:tool|app|way|service) to automate)\b"
# Clear commissions can be older than 48h and already have replies.
COMMISSION=re.compile(r"\b(?:anyone (?:know|recommend) (?:of )?(?:an? |any )?(?:good |freelance )?(?:web ?site|web|wordpress|shopify|automation) (?:designers?|developers?|experts?|specialists?)|(?:looking for|need) someone to (?:revamp|redesign|build|fix|migrate|rebuild|automate) (?:my|our) (?:[\w-]+ ){0,4}(?:site|website|store|shop|workflow|crm|booking system)|(?:i|we)(?:'ll| will) be looking for [^.!?]{0,50}(?:web ?site|web) (?:designer|developer))\b")
PROMO=r"(?:[\"“](?:we|i) (?:need|want)|\b(?:we help|i help (?:small )?business\w*|book a (?:free )?(?:call|consultation|demo)|free (?:audit|consultation|quote|trial|guide)|dm (?:me|us)|link in (?:bio|comments)|we (?:build|design|create|speciali[sz]e in|offer)|our (?:agency|services)|here's why|here is why|why (?:every|your) business)\b)"
LOCALBIZ=r'\b(?:plumb\w*|electrician\w*|hvac|roof\w*|landscap\w*|lawn care|cleaning (?:business|company|service)|cleaners|salon|barber\w*|dentist\w*|dental|clinic|chiropract\w*|physio\w*|restaurant|caf[eé]|bakery|gym|fitness studio|personal trainer|realtors?|real estate agen\w*|law firm|attorney|solicitors?|accountants?|bookkeep\w*|contractors?|(?<!website )(?<!site )(?<!web )builders?|painters?|handyman|locksmith|mechanic|auto repair|body shop|pest control|daycare|nursery|vets?|veterinar\w*|florist|photographer|tutor\w*|med ?spa|spa|car wash|moving company|removals|pool (?:service|cleaning)|tattoo|yoga studio|church|non-?profit|charity|small business|my (?:business|shop|store|company|practice)|our (?:business|shop|store|company|practice)|family business|local business|trades?(?:man|person|people)?)\b'
# English-speaking markets only: US, UK, Canada, Australia, New Zealand, Ireland.
COUNTRIES={'UK':r'uk|u\.k\.|united kingdom|britain|england|scotland|wales|northern ireland|london|manchester|birmingham|leeds|glasgow|bristol|liverpool|edinburgh',
           'US':r'usa|u\.s\.a?\.|us-based|united states|america|american|new york|nyc|california|texas|florida|chicago|los angeles|seattle|boston|atlanta|denver|phoenix|miami|dallas|houston',
           'Canada':r'canada|canadian|toronto|vancouver|montreal|calgary|ottawa|ontario',
           'Australia':r'australia|aussie|sydney|melbourne|brisbane|perth|adelaide',
           'New Zealand':r'new zealand|auckland|wellington|christchurch|nz',
           'Ireland':r'ireland|irish|dublin|cork'}
FOREIGN=r'\b(?:india|indian|pakistan|bangladesh|nigeria|kenya|ghana|philippines|indonesia|malaysia|vietnam|uae|dubai|abu dhabi|saudi|qatar|egypt|turkey|brazil|mexico|argentina|colombia|spain|italy|germany|france|portugal|russia|ukraine|poland|china|japan|korea|singapore|south africa|sri lanka|nepal|morocco)\b'
NONTARGET_MONEY=r'₹|\binr\b|\bpkr\b|\brs\.? ?\d|₦|\bngn\b|₱|\bphp ?\d|৳|\bbdt\b|r\$|\bbrl\b|\bidr\b|\baed\b|\bsar\b|\bmyr\b|\begp\b|\bkes\b'
ENGLISH=re.compile(r"\b(?:the|and|to|for|a|an|of|my|our|need|with|is|in|we|i|you|looking|that|this|have|will|can|it|on|be|at|by|from|or|are|me|us|get|help|build|set|up|any|who|do|please|want|would|like|hiring|someone|website|business)\b")

def english(text):
    words=re.findall(r'[^\W\d_]+',text)
    if not words:
        return False
    latin=sum(ch.isascii() for ch in ''.join(words))/len(''.join(words))
    return latin>0.9 and (len(words)<8 or len(ENGLISH.findall(text))>=len(words)*0.12)

def countries(text):
    return [k for k,v in COUNTRIES.items() if re.search(r'\b(?:'+v+r')\b',text)]

# Marketing, recruiting and investigation jobs mention websites but are not build or automation work.
OFFTOPIC=r'\b(?:seo|ad campaigns?|ads|google ads|facebook ads|meta ads|ppc|social media|content (?:writ\w*|creation)|copy ?writ\w*|copy refresh|blog|backlinks?|rankings?|klaviyo|email marketing|recruit\w*|forensic\w*|investigat\w*|grow our|community growth|enquiries)\b'
TAGS=re.compile(r',?\s*jobs:[^()]*\)\s*$',re.I)  # marketplace skill tags are not the poster's words
SELL=r'\b(?:for hire|seeking work|looking for (?:a |new )?(?:work|clients?|job|gigs?|opportunities)|available for (?:hire|work|freelance|projects)|my services|hire me|i (?:build|offer|speciali[sz]e in)|we (?:offer|build) (?:custom|websites)|taking on (?:new|\d+)|open to work|commissions open)\b'
BUY=r'\b(?:\[?hiring|seeking (?:a |an )?(?:freelancer|developer|contractor|expert)|need(?:ing)? (?:help|a |an |someone|this|to hire)|(?:looking|searching) (?:to (?:hire|pay)|for (?:a |an |someone|help|freelance))|(?:developer|expert|freelancer|editor|automation|help) (?:needed|required|wanted)|can (?:anyone|someone) (?:build|fix|help|recommend|make|create)|who can (?:build|fix|make)|paid (?:gig|task|project|opportunity)|paying (?:someone|for)|looking for recommendations for|(?:happy|willing) to pay|will pay|bounty|task\])'
EXCLUDE=r'\b(?:no budget|unpaid (?:work|role|position|project|internship|gig|task|help|opportunity|collab\w*)|(?:is|are|be|it.s) (?:an? )?unpaid|for free only|exposure only|commission[ -]only|commission, remote|equity[ -]only|no pay\b|rev(?:enue)?[ -]share only|position filled|role filled|found someone|no longer (?:needed|hiring|looking)|closed to applications|full[ -]?time|per annum|annual salary|permanent position|w-?2 only|benefits package|401k|internship|intern|director role|senior role|new remote role|now hiring!)\b'
SALARY=r'(?:partnership:? ?\d+ ?%|\d+ ?% (?:commission|revenue|profit)|/\s?(?:yr|year)\b|\bper (?:year|annum)\b|\bsalary\b|\ba year\b|[$£€]\s?\d{2,3}k\s?(?:-|–|to)|\bk\s?/\s?yr)'
LOCAL=r'\b(?:us only|us residents only|us citizens?|must be (?:based |located )?in (?:the )?(?:us|usa|united states|uk|canada|india|australia|eu)|(?:spanish|french|german|portuguese) required|security clearance)\b'
RISK=r'\b(?:bug bounty|security bounty|(?:find|finding|scan\w*|test\w*|hunt\w*) (?:for )?vulnerabilit\w*|vulnerability (?:scan\w*|assessment|research)|penetration testing|exploit development|bypass\w* (?:captcha|verification|kyc|ban|detection|paywall|licen[cs]\w*)|phishing|malware|(?:sell|buy|share|harvest\w*|stuff\w*) (?:your |my |their )?(?:login )?credential\w*|credential (?:stuffing|harvest\w*)|fake reviews?|money mule|account rental|rent (?:your|my) account|seed phrase|deposit required|registration fee|pay to apply|(?:do|complete|finish) my homework|homework (?:help|answers)|take my exam|bounty proposal|write my (?:essay|dissertation)|onlyfans|nude|explicit photos?|remove .{0,40}from google|revenge)\b'
URGENT=r'\b(?:urgent\w*|asap|today|tonight|tomorrow|immediately|by morning|last.minute|rush job|within (?:one|two|1|2) days?|(?:[1-9]|[1-3]\d|4[0-8])[ -]?(?:h|hrs?|hours?))\b'
FAST=r'\b(?:pay(?:ment|ing)? (?:on (?:delivery|completion)|today|immediately|same day|up[ -]?front|within (?:24|48) hours)|same.day payment|instant payment|deposit (?:paid )?upfront|upfront (?:pay\w*|deposit))\b'
SLOW=r'\b(?:net[ -]?(?:7|14|15|30|45|60|90)|(?:pay\w*|invoice) (?:in |after )?(?:[3-9]|\d\d+) days|monthly pay|paid monthly|after merge|paid weekly|weekly payout|upon merge)\b'
PAID=r'\b(?:budget|paid|paying|happy to pay|will pay|payment|fixed (?:price|fee)|bounty|willing to pay|compensation|reward|cash)\b'
LONG=r'\b(?:ongoing|long[ -]term|part[ -]?time|per month|retainer|\d+[ -]?(?:weeks?|months?)|[3-9]\d[ -]?days?)\b'
MONEY=re.compile(r'(?<!\w)(?:(?:GBP|USD|EUR|CAD|AUD|INR|US\$|[$£€₹])\s?\d[\d,]*(?:\.\d+)?(?:[kK]\b)?|\d[\d,]*(?:\.\d+)?\s?(?:GBP|USD|EUR|CAD|AUD|INR)\b)(?:\s?(?:-|–|to)\s?(?:[$£€₹]|GBP|USD|EUR)?\s?\d[\d,]*(?:\.\d+)?[kK]?)?(?:\s?(?:/|per )\s?(?:hours?|hrs?|h|days?|months?|years?|mo|yr)\b)?',re.I)

# Contract, staffing and repeat roles are not one-off client projects.
ROLE=re.compile(r"\b(?:contract[ -]to[ -]hire|c2h|w-?2|c2c|corp[ -]to[ -]corp|1099|(?:contract|contractor|freelance|temp|temporary|remote|hybrid|part[ -]time) (?:roles?|positions?|opportunit\w+|jobs?|vacanc\w+|openings?)|\d+[ -]?(?:months?|weeks?|mo)[ -](?:contract|engagement|role|position|assignment)|(?:long[ -]term|ongoing|full[ -]time|part[ -]time|permanent) (?:contract|role|position|engagement|assignment|developer|designer|engineer|partner(?:ship)?|basis|retainer|support role|freelancer|va)s?|staff(?:ing)? augmentation|staffing (?:agency|firm|company|partner)|talent (?:network|pool|community)|(?:monthly |ongoing )?retainers?|hourly (?:role|contract|position|pay)|paid hourly|\d+\+? ?(?:hours?|hrs?) (?:a|per|/) ?(?:week|wk|month)|hours? per week|(?:per|a|/) ?month (?:retainer|contract)|on behalf of (?:our|a|one of our) clients?|for (?:one of )?our clients?|our client is (?:looking|seeking|hiring)|join (?:our|the) team|apply (?:now|here|today)|recruit(?:er|ing|ment)\b|headhunt\w*)\b")
HOURLY=re.compile(r'(?:[$£€]|\b(?:usd|gbp|eur|cad|aud|nzd) ?)\d[\d,.]*(?:\s?(?:-|–|to)\s?[$£€]?\d[\d,.]*)?\s?(?:usd|gbp|eur|cad|aud|nzd)?\s?(?:/|per |an |a )\s?(?:hr|hour)s?\b',re.I)
ONGOING=re.compile(r'\b(?:ongoing|long[ -]term|part[ -]time|full[ -]time|recurring|regular (?:work|hours)|every (?:week|month)|weekly|monthly|continuous(?:ly)?|permanent|dedicated|indefinite\w*|as needed basis)\b')
# Agencies, consultancies and large companies that post repeat listings or recruit through them.
REPEAT_POSTER=re.compile(r"\b(?:merkle|mercor|accenture|deloitte|cognizant|infosys|wipro|capgemini|randstad|robert half|teksystems|insight global|toptal|turing\.com|remotasks|data ?annotation(?:\.tech)?|alignerr|crossover|andela|micro1|braintrust|kforce|aerotek|apex systems|hays|adecco|manpower)\b")

TENDER_KINDS=('tenders','freetender','findtender','ted','canadabuys')  # public procurement notices

def closing_time(raw):
    """Epoch seconds of a tender deadline, or None when it is missing or cannot be read.
    A time without a zone is read as UTC; a date without a time lasts until the end of that UTC day."""
    if raw in (None,''):
        return None
    try:
        if isinstance(raw,(int,float)):
            return int(raw)
        text=str(raw).strip()
        if re.fullmatch(r'\d{4}-\d\d-\d\d',text):
            text+='T23:59:59'
        try:
            date=dt.datetime.fromisoformat(text.replace('Z','+00:00'))
        except ValueError:
            date=email.utils.parsedate_to_datetime(text)
        if date.tzinfo is None:
            date=date.replace(tzinfo=dt.timezone.utc)
        return int(date.timestamp())
    except Exception:
        return None

def closing_iso(raw):
    due=closing_time(raw)
    return iso(due) if due is not None else None  # unreadable deadlines count as missing

def still_open(post,now):
    """A tender with a readable deadline stays listed until that deadline, whatever its age."""
    if post.get('kind') not in TENDER_KINDS:
        return False
    due=closing_time(post.get('deadline'))
    return due is not None and due>now

def normal(row,s):
    link=canonical(row['url'])
    body=clean(row.get('text'))
    title=clean(row.get('title'))[:220] or body[:110]
    if not title:
        raise ValueError('missing title and text')
    stamp=epoch(row['published'])
    replies=row.get('replies')
    replies=None if replies in ('',None) else max(0,int(replies))
    return dict(id=hashlib.sha256(link.encode()).hexdigest()[:16],url=link,
                source=clean(s['name'])[:64],title=title,text=body,published=iso(stamp),
                replies=replies,board=s.get('buyer_board',False),secondary=s.get('secondary',False),
                kind=s['kind'],inactive=bool(row.get('inactive')),detailed=bool(row.get('detailed')),
                require=s.get('require'),category=s.get('category'),client_market=row.get('client_market'),
                client_budget=row.get('client_budget'),currency=row.get('currency'),posted=row.get('posted'),deadline=closing_iso(row.get('deadline')))

# Separate the requested deliverable from contextual mentions and prohibitions.
MARKET_CODES={'United States':'US','United Kingdom':'UK','Australia':'Australia','Canada':'Canada','Ireland':'Ireland','New Zealand':'New Zealand'}
REVIEW_FARM=re.compile(r'\b(?:fake|bogus|fraudulent|paid|fabricated|bulk|one.star|five.star|[15].star|negative|bad|positive)\s+(?:google\s+|trustpilot\s+)?reviews?\b')
REVIEW_ACTION=re.compile(r'\b(?:write|add|submit|give|buy|purchase|post|publish|provide|leave|generate|pay for|need|want)\s+(?:me\s+)?(?:\d+\s+)?(?:new\s+)?(?:fake|bad|good|negative|positive|one.star|five.star|[15].star|paid|bulk|google|trustpilot|yelp)(?:\s+\w+){0,2}\s+reviews?\b')
UNRELATED=re.compile(r'\b(?:photoshop|photo (?:editing|retouch\w*)|translat(?:or|ion)s?|interpreters?|proofread\w*|english.to.\w+|sales closer|sales representative|appointment setter|virtual assistant (?:for|needed)|(?:tiktok|youtube) videos?|lead list|ai quality analyst|new job opening|manual (?:data|image)|brand ambassador|email deliverability|cold email campaign|growth & sales|marketing setup|ads manager|influencers?|nft marketplace|resell\w*|crypto trading)\b')
# Words that make an hourly post a continuing engagement rather than a one-off build (the owner's rule).
ENGAGEMENT=re.compile(r'\b(?:ongoing|long[ -]term|part[ -]?time|full[ -]?time|monthly|\d+\+?\s?(?:hrs?|hours?)\s?(?:/|per|a|each)\s?(?:week|wk)|hours? (?:per|a|each) week)\b')
BUILD_HEAD=re.compile(r'\b(?:build\w*|integrat\w*|automat\w*|set ?up|setup|creat\w*|redesign\w*|migrat\w*|implement\w*|connect\w*|develop(?:ment|ing)?)\b(?! (?:team|partner))')
TECH_TASK=re.compile(r'\b(?:website (?:design|build|redesign|development)|(?:build|develop|redesign) (?:a |my |our )?website|api|plugins?|web ?app|integration|workflow|chatbot|voice agent|automation|automate|n8n|zapier|software|dashboard)\b')
NON_CLIENT=re.compile(r'\b(?:join our team|we are recruiting|open to (?:freelance|new projects)|apply for this (?:position|role)|resell(?:ing|ers?)? (?:our|an?|the)|job opening|job alert|join (?:us|the team) as|seeking employment|candidate must reside|american citizens only|open to work|revenue.shar(?:e|ing)|i offer (?:web|app)|dm for (?:pricing|rates)|agency partners?:)\b')
PHYSICAL=re.compile(r'\b(?:licensed (?:professional )?engineer|crawlspace|mechanical design|wash,? rinse|machine assembly|fabricate (?:a|an|the)|industrial machinery|circuit boards?|motorised|motorized|hydraulics?|conveyor|wiring diagram|factory equipment|electromechanical)\b')
NEGATED=re.compile(r"\b(?:do not|don.t|no|without|avoid|never|must not|cannot)\s+(?:(?:want|use|allow|using|any|need|include)\s+){0,3}(?:ai(?: tools?)?|chatgpt|automated|automation|generative ai|bots?)(?:\s+(?:or|and)\s+(?:ai|automation|automated|chatgpt))?\b")
# Social posts selling websites: prices, pricing links, "I can fix that for $795", agency founders' pitches.
SOCIAL_SALES=re.compile(r"^(?:need|want|looking for) (?:a|an|more) [^?.!]{0,100}\?|\bi can (?:fix|build|do|make|sort) (?:that|this|it|yours)\b|\b(?:projects?|web ?sites?|sites?|packages?|prices?|plans?) (?:start(?:s|ing)?|from) (?:at |from )?[$£€]\d|\bstart(?:s|ing)? (?:at|from) [$£€]\d|/pricing\b|utm_source=|\byour go.to [\w ]{0,20}(?:guy|gal|person|agency|team|expert)\b|\b(?:i|we) (?:set up|started|founded|run|own) (?:one of )?[\w' ]{0,40}\b(?:web|digital|design|marketing|seo) (?:agency|agencies|studio|company|business)\b|\b(?:owners?|clients?|customers?) (?:ask|asked) (?:me|us)\b")
# Wishes and second-hand advice, not someone hiring: "we need a website where people...", "like how I need a website".
SOCIAL_WISH=re.compile(r"\b(?:we|someone|somebody|they) (?:really |just )?(?:needs?|should (?:make|build|create)) (?:a|an) (?:new )?web ?site (?:that|where|which|to (?:track|search|tell|show|rank|list))\b|\b(?:like how|telling me|told me|tells me|says?|said|advice) [^.!?]{0,30}\b(?:i|we) (?:need|should (?:get|have)) (?:a|an) web ?site\b")
SOCIAL_OFFER=re.compile(r'\b(?:you need|need a website\?|why (?:do |does )?(?:you|every)|available now|i can (?:help|build)|i offer|accepting (?:new )?clients|check out my|limited (?:slots|offer)|we provide|our team can|our solution|seeking clients|now booking)\b')
PROJECT=re.compile(r'\b(?:hire|build|implement|looking for|set ?up|fix|launch|redesign|one.off|scope|consultant|contractor|project|freelanc\w*|recommend|workflow|process automation|need (?:a|an|to|some|help)|my (?:business|company)|our (?:company|business)|fixed.price)\b')

# A client may need content for an existing site, or use AI to make that content.
# In those cases require evidence of an actual software deliverable.
BUILD_SCOPE=re.compile(r'\b(?:'+SKILLS['Websites']+'|'+SKILLS['Online stores']+r'|web ?pages?|e-?commerce|storefront|portals?|hosting|site|integration|api|automations?|automate|workflow|software development|plugin|crm|chatbot|dashboard|platform|saas|app|system)\b')
BUILD_ACTION=re.compile(r'\b(?:build|design|develop|create|improve|migrate|fix|upgrade|redesign|implement|launch|maintain|set up|need|want)\w*\b[^.!?]{0,45}\b(?:website|web app|online store|shopify store|landing page|e-?commerce site|web portal|automated workflow|crm system)\b')
MEDIA_TASK=re.compile(r'\b(?:photography|photoshoot|photo shoot|stock photos|videos?|videography|podcasts?|illustration|animation|editing|copywriting|content creation|voiceover|(?:generate|provide|deliver) (?:\w+ ){0,4}leads)\b')

# Employment ads, not client projects. Any strong sign, or two weak ones.
JOB_AD_STRONG=re.compile(r'#\s?(?:remote ?jobs?|[a-z]*jobs?|hiring|nowhiring|jobsearch|careers?)\b|\bdirect apply\b|\bremote contract with\b|\bhiring now!?\s*\|')
JOB_AD_WEAK=re.compile(r'\bapply (?:now|here|below|via|through)\b|\b\d\+? years (?:of )?(?:experience )?(?:in|with)\b|\bbringing \d\+? years\b|\bper hour\b|\b\d+ ?(?:usd|gbp|eur)/hr\b')
def job_ad(words):
    return bool(JOB_AD_STRONG.search(words)) or len(set(m.group() for m in JOB_AD_WEAK.finditer(words)))>=2

def relevant(head,words,kind):
    if re.search(r'\b(?:flyer distribution|hand out flyers|(?:industrial|rod|mill|mechanical) feeder|(?:automated|automatic) (?:[\w-]+ ){0,3}machine(?! learning)|ai trainers?|youtube editing|faceless youtube|business partner wanted|(?:cto|coo|chief technology officer) (?:for|wanted|needed)|(?:engineer|developer) (?:for|to join) (?:our |a )?growing team|free (?:open.source )?(?:workflow|template|tutorial)|tor browser|ai mentor for)\b',head):
        return False
    if re.search(r'\b(?:buy|purchase|rent) (?:a |an )?(?:team )?(?:seat|account) for\b',words):
        return False
    # A website can be the advertising destination, not the requested work.
    if kind in ('freelancer','pph'):
        if not TECH_TASK.search(head) and re.search(r'\b(?:inside sales|sales ?person|sales closer|sales team|follow.up calls|outbound (?:business )?calls|consulting packages|photo resiz\w*|image resiz\w*)\b',head):
            return False
        if not BUILD_SCOPE.search(head) and re.search(r'\b(?:making|make|place|placing) outbound (?:business )?calls\b',words[:300]):
            return False
        if MEDIA_TASK.search(head) and not BUILD_SCOPE.search(head):
            return False
        if re.search(r'\b(?:live coaching|website artwork|sales boost|radio (?:ad|spot|commercial)|psa radio|tax expenses|teach me|trading (?:bot|strategy)|ninjatrader|training traffic|social media management|influencer campaign)\b',head):
            return False
        if not TECH_TASK.search(head) and re.search(r'\b(?:digital marketing (?:and growth|specialist|expert)|performance marketing|seo specialist|social media manager|amazon fba|increase (?:my|our|the) website traffic|traffic to my landing page)\b',words[:350]):
            return False
    if kind in ('bluesky','mastodon') and re.search(r'\b(?:new client request|looking for a sponsor|clients asked for|i saw your post|looking for job leads|we.re hiring for|our open roles)\b',words):
        return False
    if re.search(r'\b(?:\d+\s+(?:fake |bad |positive |negative |one.star |five.star |[15].star )?(?:google |trustpilot |yelp )?reviews? (?:needed|wanted|required)|review bomb\w*|fake (?:google |trustpilot )?reviews? (?:needed|wanted|required))\b',head):
        return False
    if REVIEW_ACTION.search(words) and (REVIEW_FARM.search(words) or re.search(r'\b\d+\s+(?:google|trustpilot|yelp)\s+reviews?',words)):
        return False
    if re.search(r'\b(?:build a profitable dropshipping|clothing brand launch|affiliate partners?|wanted sales rep|cold caller|virtual assistant for|mass (?:ratings?|reviews?))\b',head):
        return False
    if PHYSICAL.search(words) or NON_CLIENT.search(head) or re.search(r'\b(?:portuguese required|based in portugal|based in poland|poland, part.time)\b',words):
        return False
    if UNRELATED.search(head) and not TECH_TASK.search(head):
        return False
    if re.search(r'\b(?:translator|manual photoshop|resell(?:er|ing)|photoshop edit|manual retouching)\b',words[:200]) and not TECH_TASK.search(head):
        return False
    if kind in ('bluesky','mastodon','reddit','rss','forum','hn'):
        if job_ad(words):
            return False
        if re.search(r'\b(?:new job opening|open roles?|open positions?|apply now|apply here|apply today|careers? at|job vacancy|we.re recruiting|join our team|job opportunity|job alert|full.time remote|available for (?:a |your )?project|open to freelance|promoting my|my hourly rate|job application|seeking work)\b',words[:300]):
            return False
        if re.search(r'\b(?:pay discussed during screening|datasets? for (?:ai|llm) training|hiring (?:ai |llm )?(?:raters?|evaluators?|trainers?)|ai trainer|llm (?:evaluation|training) (?:role|job|remote)|data annotation job)\b',words):
            return False
        if kind in ('bluesky','mastodon','reddit') and (len(words)<38 or SOCIAL_OFFER.search(words)):
            return False
        if not COMMISSION.search(words) and not PROJECT.search(words) and not re.search(ASK,words) and not re.search(r'\b(?:paid|budget|wanted|needed|hiring)\b',words):
            return False
    return True

def short_brief(title,body):
    text=re.split(r'(?i)\s*Budget:\s*[$£€₹]|\s*Client location:',body)[0].strip()
    if text.startswith(title) and len(text)-len(title)>50: text=text[len(title):].lstrip(' .:|-')
    text=re.sub(r'(?i)^(?:needs to hire \d+ freelancers?\s+)?(?:summary|project overview|project description)\s*[:\-]?\s*','',text)
    text=re.sub(r'(?:https?://|www\.)\S+|\S+@\S+\.\S+','',text,flags=re.I)
    text=' '.join(text.replace('**','').split())
    if len(text)>265: text=text[:262].rsplit(' ',1)[0]+'…'
    return text

def assess(post,now,cfg):
    age=(now-epoch(post['published']))/3600
    if post.get("inactive") or age< -0.1:
        return None
    due=closing_time(post.get('deadline'))
    if post['kind'] in TENDER_KINDS and due is not None:
        if due<=now: return None  # a tender leaves when its deadline passes, however new it is
    else:
        # No readable deadline: the usual age limit applies.
        if age>cfg['watch_hours']: return None
        if post.get('deadline') and epoch(post['deadline'])<=now: return None
    if post['kind']=='switchyard':
        return posted(post,age)
    title,body=post['title'],post['text']
    # A forum title alone often hides geography, employment terms or a seller pitch.
    if post['kind']=='forum' and not body.strip(): return None
    if '//www.freelancer.com/' in post['url'] and post['kind']!='freelancer':
        return None  # older feed copies without a verified client country
    content=body if body.startswith(title) else title+' '+body
    t=content.casefold().replace('’',"'")
    head=title.casefold()
    words=NEGATED.sub(' ',TAGS.sub(')',t))
    if not relevant(head,words,post['kind']):
        return None
    pitch=t[:250]
    if post['kind'] in ('freelancer','pph'):
        # Buyers often describe a Services page they want built.
        pitch=re.sub(r'\b(?:adding|displaying|listing|showcasing|describing|presents?|presenting|highlighting|showcase|list|display) (?:all )?(?:of )?my services\b|\bunderstand what i offer\b','',pitch)
    if any(re.search(pattern,t) for pattern in [EXCLUDE,RISK,SALARY]) or re.search(SELL,pitch):
        return None
    if post.get('require') and not re.search(post['require'],t):
        return None
    # One-off projects only: no contract, staffing, hourly or retainer roles, and no repeat agency posters.
    # Public tenders are fixed procurements, so their contract wording is expected.
    if post['kind'] not in TENDER_KINDS:
        if ROLE.search(t) or REPEAT_POSTER.search(t):
            return None
        # An hourly rate is fine for a one-off job, but not for ongoing or long-term hourly work.
        if (HOURLY.search(t) or '/hr' in (post.get('client_budget') or '')) and ONGOING.search(t):
            if not (post['kind'] in ('freelancer','pph') and BUILD_HEAD.search(head) and not ENGAGEMENT.search(t)):
                return None
    if not english(words) or re.search(NONTARGET_MONEY,t):
        return None  # English-speaking markets only
    where=countries(words)
    if post['kind'] in ('freelancer','pph'):
        market=post.get('client_market') or body.rsplit('Client location: ',1)[-1].rsplit(', ',1)[-1].rstrip('.')
        if market in MARKET_CODES:
            where=[MARKET_CODES[market]]
        else:
            return None  # a truncated legacy row cannot establish the buyer's market
    if post['kind']=='tenders':
        where=['UK']
    if post['kind'] in ('freetender','findtender','ted','canadabuys'):
        where=[MARKET_CODES[post['client_market']]]
    if not where and re.search(FOREIGN,words):
        return None
    asking=bool(re.search(ASK,words) or COMMISSION.search(words))
    if post['kind'] in ('bluesky','mastodon','reddit') and (re.search(PROMO,words) or len(re.findall(r'#\w',words))>=3 or SOCIAL_SALES.search(words) or SOCIAL_WISH.search(words)):
        return None  # marketing posts by sellers, and wishes rather than requests
    gh=post['kind']=='github'
    if not (post['board'] or gh or asking or re.search(BUY,t) or re.search(r'\[(task|hiring)\]',t)):
        return None
    skills=categorise(head,words)
    if GAMES.search(head) and not re.search(r'\b(?:web ?site|landing page|shopify|wordpress|crm|chatbot|automat\w*)\b',head):
        return None  # games, 3D art and trading tools
    if AGENCY_HIRE.search(head) or AGENCY_HIRE.search(words[:300]):
        return None  # agencies staffing their own client work
    if NOT_BUILD.search(head):
        return None
    if post['kind'] in TENDER_KINDS and tender_out_of_scope(head,body):
        return None  # maintenance, support, hosting, framework and panel notices
    if post['kind'] not in TENDER_KINDS and not ONE_OFF.search(words) and (PROJECTS_TITLE.search(head) or (ROLE_TITLE.search(head) and ROLE_EVIDENCE.search(words[:700])) or STAFFING_WORDS.search(words[:600])):
        return None  # staffing, agency-for-client and role posts, not one-off builds
    if post['kind'] in ('freelancer','pph') and (NOT_PROJECT.search(head) or (MARKETING_HEAD.search(head) and not MARKETING_BUILD.search(head)) or AGENCY_ROLE.search(words[:300])):
        return None  # essays, home IT, testing and marketing hires, not client builds
    if skills[:1]==['Apps & software'] and not (SKILL_RE['Apps & software'].search(head) or re.search(r'\b(?:apps?|application|platform|portal|api|software|system|saas|mvp|tracker|dashboard|ipad|iphone|android|ios)\b',head)):
        return None  # "app" or "database" only in the body is too weak for software work
    if post['kind'] in ('freelancer','pph') and skills in (['Websites'],['Online stores']) and not BUILD_SCOPE.search(head):
        if not BUILD_ACTION.search(words) and not re.search(r'\b(?:migration|full.stack|php|laravel|front.end|back.end|web hosting|domain name|web developer|site migration)\b',words):
            return None
    if post['source']=='Bubble' and re.search(r'\b(?:my app|finishing app|build an app|help with (?:an |the )?app)\b',words) and not skills:
        skills=['Apps & software']
    if LINK_OR_WRITER.search(head):
        return None  # backlinks, link building and writer hires
    if re.search(OFFTOPIC,head) and not re.search(r'\b(?:build|creat\w* [^.]{0,40}web ?site|develop\w*|redesign|automat\w*|chatbot|crm|integrat\w*|app|platform|portal|workflow)\b',head):
        return None  # marketing or other non-build work
    if re.search(HARDWARE,t):
        return None  # industrial and hardware automation, not agency work
    if re.search(MANUAL,words) and not (TECH_TASK.search(head) or re.search(r'\bautomat',words) or (('Websites' in skills or 'Online stores' in skills) and re.search(r'\b(?:web ?site|web design|wordpress|shopify)\b',head) and not re.search(MANUAL,head))):
        return None  # manual services, not automation work
    amounts=list(dict.fromkeys(m.group().rstrip(',.') for m in MONEY.finditer(content)))[:4]
    currency=post.get('currency') or ''
    if post['kind'] in ('freelancer','pph'):
        market_budget=post.get('client_budget') or ''
        if not market_budget and 'Budget: ' in body:
            market_budget=body.rsplit('Budget: ',1)[-1].split('Client location:')[0]
        amounts=[m.group().strip() for m in MONEY.finditer(market_budget)][:1]
        code=re.search(r'\b(USD|GBP|CAD|AUD|NZD|EUR)\b',market_budget)
        if code: currency=code[1]
    if post['kind'] in TENDER_KINDS: amounts=[post['client_budget']] if post.get('client_budget') else []
    # Budget size: mark high-ticket ones. The midpoint of a range is used,
    # so "$250 - $750" counts as $500 and "$750 - $1,500" as $1,125.
    span=budget_range(amounts,currency)
    middle=(span[0]+span[1])/2 if span else None
    high_ticket=middle is not None and middle>=HIGH_TICKET_USD
    paid=bool(amounts or re.search(PAID,t))
    urgent=bool(re.search(URGENT,t))
    if not (skills or gh):
        return None
    if not (post['board'] or gh or paid or urgent or asking or re.search(r'\b(?:hir(?:e|ing)|freelancer|contractor)\b',t)):
        return None
    flags=[]
    score=15
    why=[]
    def add(n,reason):
        nonlocal score
        score+=n
        why.append(reason)
    local=bool(re.search(LOCALBIZ,words)) and post['kind'] not in TENDER_KINDS  # a public body is not a small business
    if asking: add(8,'asking for recommendations' if re.search('recommend|suggestion|who do',words) else 'client request')
    if local: add(6,'small business')
    if where: add(4,'English-speaking market named')
    if age<=6: add(19,'under 6h')
    elif age<=24: add(14,'under 24h')
    elif age<=cfg['fresh_hours']: add(8,'recent')
    else: flags.append('older post')
    if skills: add(14,'skill match')
    if amounts: add(18,'amount mentioned')
    elif paid: add(10,'payment language')
    else: flags.append('no pay evidence')
    if urgent: add(13,'urgent language')
    if high_ticket: add(15,'high ticket')
    if re.search(r'\b(?:one[ -]off|fixed[ -]price|single task|quick fix|one[ -]time)\b',t):
        add(7,'bounded scope')
    if post['replies'] is not None:
        if post['replies']<=2: add(4,'few replies')
        if post['replies']>=10: score-=10; flags.append('busy thread')
    host=post['url'].split('/')[2].split(':')[0]
    marketplace=any(host==x or host.endswith('.'+x) for x in ['upwork.com','freelancer.com','fiverr.com','peopleperhour.com','contra.com'])
    bounty=gh or bool(re.search(r'\bbount(?:y|ies)\b',t))
    if bounty: flags.append('check bounty funding and acceptance')
    if marketplace: flags.append('platform payout rules')
    slow=bool(re.search(SLOW,t))
    long=bool(re.search(LONG,t) or re.search(r'(?:per year|/yr|/year|[$£€]\s?\d{2,3}k\b)',t))
    if slow: flags.append('slow payment terms')
    if long: flags.append('longer engagement')
    if post['kind']=='forum' and not post.get('detailed'): flags.append('preview only')
    if post['secondary']: flags.append('check eligibility and onboarding')
    if re.search(LOCAL,t): flags.append('location or language restricted')
    rate=any(re.search(r'/|\bper\b',x,re.I) for x in amounts)
    if rate: flags.append('rate may not be total')
    single=amounts[0] if len(amounts)==1 else ''
    value=re.sub(r'[^\d.]','',single.split('.')[0]) if single and not re.search(r'[-–]|\bto\b|\dk\b',single,re.I) else ''
    small=bool(value and not rate and int(value)<50)
    if small: flags.append('small amount')
    if re.search(r'\b(?:crypto|usdt|usdc|bitcoin|crypto wallet|token payments?)\b',t):
        flags.append('check payment method')
    if amounts and not any(re.search(r'[1-9]',x) for x in amounts):
        return None  # "$0" placeholders
    if gh and (not amounts or small or 'check payment method' in flags):
        return None  # Unfunded, token-paid and tiny repository bounties dominate otherwise
    fast=bool(re.search(FAST,t))
    timing='delayed or conditional' if slow or bounty or marketplace else ('fast terms mentioned' if fast else 'unknown')
    if timing=='fast terms mentioned': add(10,'fast payment language')
    secondary=(small or age>cfg['fresh_hours'] or slow or long or bounty or marketplace or post['secondary'] or 'check payment method' in flags or 'preview only' in flags and not paid)
    lane='watch' if secondary else ('priority' if paid and score>=60 else 'review')
    # A high reply count affects ordering, but should not erase a clear buyer request.
    direct_ask=asking and post['kind'] in ('bluesky','mastodon','reddit') and re.search(
        r"\b(?:recommend|reach out|please contact|any leads|referrals?|portfolio|send (?:me|us)|to hire)\b",words)
    if post['kind'] in ('bluesky','mastodon','reddit') and COMMISSION.search(words):
        direct_ask=True
    if score<cfg['min_score'] and not (post['board'] or gh or direct_ask):
        return None
    if post['kind'] in ('bluesky','mastodon') and body.startswith(title):
        # These platforms publish the text itself as a title. Avoid tearing a word in half.
        request=re.search(r"(?i)(?:^|(?<=[.!?…])\s+)((?:anyone|can anyone|could anyone|we need|i need|i.m looking|we.re looking)\b[^?!]+[?!]?)",body)
        summary=request[1] if request else body
        title=summary if len(summary)<=120 else summary[:117].rsplit(' ',1)[0]+'…'
    if skills and re.fullmatch(r'https?://\S+',title):
        # Some clients only put a reference link in the title.
        title=re.split(r'https?://|[.!?]\s',body,1)[0].strip()[:100]
        title=re.sub(r'\s+(?:similar (?:in style and structure )?to|like)$','',title,flags=re.I) or skills[0]
    match=MONEY.search(content) or re.search(PAID,content,re.I)
    excerpt=content[max(0,match.start()-80):match.end()+110] if match else content[:190]
    return dict(id=post['id'],source=post['source'],url=post['url'],title=title,countries=where,local=local,currency=currency,brief=short_brief(title,body),deadline=post.get('deadline'),
                published=post['published'],age_hours=round(max(age,0),1),replies=post['replies'],
                lane=lane,score=min(100,score),high_ticket=high_ticket,skills=skills,category=post.get('category'),amount_mentions=amounts,
                timing=timing,signals=why,checks=flags,evidence=excerpt,text=body[:1800])

def posted(post,age):
    """A business asked Switchyard directly and a person approved it, so it is a buyer by definition.
    Only safety and market checks apply."""
    info=post.get('posted') or {}
    t=(post['title']+' '+post['text']).casefold()
    if re.search(RISK,t) or REVIEW_FARM.search(t):
        return None
    market=MARKET_CODES.get(post.get('client_market'))
    if not market or not info.get('ref'):
        return None
    skills=list(dict.fromkeys(info.get('skills') or [])) or categorise(post['title'].casefold(),t)
    amounts=[post['client_budget']] if post.get('client_budget') else []
    brief=post['text'] if len(post['text'])<=600 else post['text'][:597].rsplit(' ',1)[0]+'…'
    return dict(id=post['id'],source=post['source'],url=post['url'],title=post['title'],countries=[market],local=True,
                currency=post.get('currency') or '',brief=brief,deadline=None,published=post['published'],
                age_hours=round(max(age,0),1),replies=post['replies'],lane='priority',score=100,skills=skills,category=None,
                amount_mentions=amounts,timing='unknown',signals=['client request','small business']+(['amount mentioned'] if amounts else []),
                checks=[],evidence=brief,text=post['text'][:1800],
                posted={k:info.get(k) for k in ('ref','business','town','timescale','cap')})

def fingerprint(post):
    # Do not collapse unrelated short titles or different comments with similar headings.
    text=' '.join((post['text'] or post['title']).casefold().split())
    if post.get('kind') in ('freetender','findtender','ted','canadabuys'):
        # Match identical notices even if two feeds give different links.
        return ('tender',post['title'].casefold(),text,post['deadline'][:10])
    if post.get('kind') in ('freelancer','pph'):
        # Reposts can change price or bid count without changing the brief.
        brief=text.split('budget:')[0].strip()
        if len(brief)>=160:
            text=brief+' '+text.rpartition('client location:')[-1]
    if len(text)<85:
        return post['id']
    return hashlib.sha256(text.encode()).hexdigest()
