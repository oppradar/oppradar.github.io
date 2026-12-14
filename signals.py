"""New businesses: a separate cold-call list built from official open data, kept apart from client requests.

Each entry is a business that has just opened or registered. It is not a request for work, so it never
enters the lead feed, its counts or its Atom feeds. We publish the trading name, the kind of business,
the town and an outward postcode or ZIP only: never a street address, an owner's name or contact details.
Sole traders trading under their own name are left out.
"""
import base64
import datetime as dt
import json
import os
import re
import time
import urllib.parse as up
import urllib.request as http
from pathlib import Path

import sources

UA = 'SwitchyardRadar/1.0 (+https://github.com/oppradar/oppradar.github.io/issues)'
WINDOW_DAYS = 14
FHRS_LIMIT = 1500  # newest UK food businesses awaiting a first inspection

# UK food business types worth a call, with the pitch a freelancer would lead with.
FHRS_TYPES = {
    'Restaurant/Cafe/Canteen': ('Restaurant or café', 'Website with menu and table bookings, Google profile, AI phone answering for bookings'),
    'Takeaway/sandwich shop': ('Takeaway', 'Own online ordering to cut delivery-app fees, website, AI phone ordering'),
    'Pub/bar/nightclub': ('Pub or bar', 'Website with events and bookings, Google profile, table and function enquiries'),
    'Hotel/bed & breakfast/guest house': ('Hotel or B&B', 'Direct booking website and engine, automated guest messages'),
    'Mobile caterer': ('Mobile caterer', 'Website with event enquiry form, booking calendar, Instagram to site'),
    'Retailers - other': ('Food shop', 'Online shop and click and collect, Google profile'),
}

# North American Industry Classification (NAICS) prefixes used by the US and Canadian sources.
NAICS = [
    ('72232', 'Caterer', 'Website with event enquiry form, menus and booking calendar'),
    ('72233', 'Food truck', 'Website with menu and locations, online pre-ordering, Google profile'),
    ('4541', 'Online shop', 'Shopify store, email and abandoned-cart automation'),
    ('5112', 'Tech company', 'CRM, workflow automation and AI integrations'),
    ('5132', 'Tech company', 'CRM, workflow automation and AI integrations'),
    ('7115', 'Artist or performer', 'Website with portfolio and booking enquiries'),
    ('7225', 'Restaurant or café', 'Website with menu and bookings, online ordering, AI phone answering'),
    ('7224', 'Bar', 'Website with events and bookings, Google profile'),
    ('7211', 'Hotel or short stay', 'Direct booking website, automated guest messages'),
    ('8121', 'Salon or spa', 'Online booking, reminders and no-show follow-up, AI receptionist'),
    ('6213', 'Clinic or practice', 'Website, online booking, AI receptionist and intake forms'),
    ('6212', 'Dental practice', 'Website, online booking, AI receptionist and recall reminders'),
    ('6211', 'Medical practice', 'Website, online booking, AI receptionist and intake forms'),
    ('621', 'Health practice', 'Website, online booking, AI receptionist'),
    ('2361', 'Home builder', 'Website with project gallery and quote form, missed-call text back'),
    ('236', 'Builder', 'Website with project gallery and quote form, missed-call text back'),
    ('238', 'Trades contractor', 'Website and quote form, missed-call text back, CRM for jobs'),
    ('5411', 'Law or accounting firm', 'Website, client intake automation, appointment booking'),
    ('5413', 'Architecture or engineering firm', 'Website with portfolio, enquiry handling'),
    ('5416', 'Consultancy', 'Website, CRM and lead follow-up automation'),
    ('541', 'Professional services', 'Website, CRM and booking automation'),
    ('5311', 'Property company', 'Website with listings, tenant and enquiry automation'),
    ('531', 'Real estate business', 'Website with listings, lead capture and CRM follow-up'),
    ('6244', 'Childcare', 'Website, enrolment forms and parent messaging'),
    ('611', 'School or tutoring', 'Website, class booking and payments'),
    ('7139', 'Gym or studio', 'Website, class booking and membership payments'),
    ('713', 'Leisure business', 'Website and online booking'),
    ('8111', 'Auto repair shop', 'Website, online booking, AI phone answering'),
    ('811', 'Repair business', 'Website, online booking, AI phone answering'),
    ('8129', 'Personal services', 'Website and online booking'),
    ('812', 'Personal services', 'Website and online booking'),
    ('44', 'Shop', 'Online store and Google profile'),
    ('45', 'Shop', 'Online store and Google profile'),
    ('5617', 'Cleaning or property services', 'Website and quote form, booking and reminders'),
    ('561', 'Business services', 'Website, CRM and workflow automation'),
]

# Chicago licence descriptions that mark a new trading business.
CHICAGO = [
    (r'retail food', 'Restaurant or food shop', 'Website with menu, online ordering, AI phone answering'),
    (r'consumption on premises|tavern|liquor', 'Bar or venue', 'Website with events and bookings, Google profile'),
    (r'children', 'Childcare', 'Website, enrolment forms and parent messaging'),
    (r'motor vehicle|garage|repair', 'Auto business', 'Website, online booking, AI phone answering'),
    (r'amusement|health club|gym', 'Venue or studio', 'Website and online booking'),
    (r'manufactur', 'Manufacturer', 'Website, CRM and order automation'),
    (r'limited business|regulated business', 'Local business', 'Website, Google profile and enquiry automation'),
]
CHICAGO_SKIP = re.compile(r'peddler|pharmaceutical representative|video gaming|raffle|special event|tobacco|explosive|pop-up|filling station|shared kitchen|outdoor patio|valet|itinerant|street performer', re.I)

# National chains and public bodies buy centrally: a freelancer cannot sell to the local branch.
SKIP = re.compile(r"\b(?:kfc|starbucks|costa|greggs|mcdonald\W?s|subway|domino\W?s|pizza hut|papa john\W?s|wendy\W?s|burger king|gail\W?s|pret|nando\W?s|chopstix|pizza express|wagamama|tesco|sainsbury\W?s|asda|morrisons|aldi|lidl|co-?op|nisa|spar|londis|premier (?:store|inn)|one stop|budgens|iceland|marks (?:&|and) spencer|m&s|waitrose|boots|superdrug|holland (?:&|and) barrett|taco bell|five guys|itsu|wasabi|tim hortons|popeyes|dunkin\W?|krispy kreme|caffe nero|black sheep coffee|wingstop|german doner kebab|frankie (?:&|and) benny\W?s|toby carvery|harvester|wetherspoon|travelodge|holiday inn|hilton|marriott|b&m|home bargains|poundland|tk maxx|primark|card factory|wh ?smith|euro garages|7-?eleven|walgreens|cvs|dollar (?:general|tree)|chipotle|panera|jersey mike\W?s|jimmy john\W?s|sweetgreen|walmart|whole foods|trader joe\W?s|shake shack|raising cane\W?s|chick-fil-a|crumbl|compass group|sodexo|aramark|impact food group|chartwells|baxterstorey|elior)\b"
                  r"|\b(?:school|academy|college|university|nursery school|leisure cent(?:re|er)|hospital|nhs|prison|hmp|council|church|parish|barracks|community cent(?:re|er)|village hall)\b", re.I)

# Holding and property shells rarely buy a website or automation.
SHELL = re.compile(r"^\d|\b(?:holdings?|capital|invest\w*|equit(?:y|ies)|acquisitions?|fund|trust|portfolio|assets?|leasing|spv|borrower|master tenant|property owner)\b", re.I)

# Company registers give no industry, so the name decides the pitch. Anything else is a new company.
KEYWORDS = [
    (r'pizz|grill|kitchen|cafe|café|coffee|restaurant|bistro|taco|taqueria|bakery|bakes|deli\b|bbq|barbecue|sushi|ramen|burger|wings|eatery|diner|food|cuisine|juice|tea\b', 'Restaurant or café', 'Website with menu and bookings, online ordering, AI phone answering'),
    (r'cater', 'Caterer', 'Website with event enquiry form, menus and booking calendar'),
    (r'salon|spa\b|beauty|nails?\b|lash(es)?\b|brows?\b|barber|hair|aesthetic|massage|skin|wax|tattoo', 'Salon or spa', 'Online booking, reminders and no-show follow-up, AI receptionist'),
    (r'dental|dentist|orthodont', 'Dental practice', 'Website, online booking, AI receptionist and recall reminders'),
    (r'clinic|medical|chiropract|physio|physical therapy|therap|counsel|psych|pediatric|wellness|health|nurs(?:e|ing)|pharm|optom|vision|hearing', 'Clinic or practice', 'Website, online booking, AI receptionist and intake forms'),
    (r'plumb|electric|hvac|heating|air condition|roof|construct|builders?\b|remodel|renovat|landscap|lawn|tree|paint|contract|concrete|fenc|floor|handyman|pest|pools?\b|solar|mechanical|drywall|cabinet|glass|window|garage door|masonry|excavat|paving|restoration', 'Trades contractor', 'Website and quote form, missed-call text back, CRM for jobs'),
    (r'clean|maid|janitor|pressure wash|junk|moving|movers', 'Cleaning or home services', 'Website and quote form, booking and reminders, review requests'),
    (r'law\b|legal|attorney|lawyer|cpa\b|account|tax\b|taxes|bookkeep|payroll|insurance|financial|wealth|mortgage|lending', 'Law, finance or insurance firm', 'Website, client intake automation, appointment booking'),
    (r'realty|real estate|realtor|homes\b|property management|properties', 'Real estate business', 'Website with listings, lead capture and CRM follow-up'),
    (r'fitness|gym|yoga|pilates|martial|karate|jiu|boxing|dance|crossfit|training|athletic|\bsports?\b', 'Gym or studio', 'Website, class booking and membership payments'),
    (r'auto\b|automotive|motors?\b|car wash|collision|tires?\b|detailing|towing|mechanic', 'Auto business', 'Website, online booking, AI phone answering'),
    (r'transport|logistic|trucking|freight|courier|delivery|express\b', 'Transport business', 'Website, quote form and dispatch automation'),
    (r'daycare|child ?care|preschool|learning|tutor|education|montessori', 'Childcare or tutoring', 'Website, enrolment forms and parent messaging'),
    (r'\bpets?\b|\bvet|groom|\bdogs?\b|canine|kennel', 'Pet business', 'Website, online booking and reminders'),
    (r'event|wedding|photo|video|film|studio|music|entertainment', 'Events or creative business', 'Website with portfolio and booking enquiries'),
    (r'boutique|apparel|clothing|fashion|jewel|gifts?\b|candle|cosmetic|shop\b|store\b|market\b|supply|goods', 'Shop', 'Online store and Google profile'),
    (r'hotel|inn\b|lodge|motel|suites|rentals?\b|bnb|airbnb|vacation', 'Hotel or short stay', 'Direct booking website, automated guest messages'),
    (r'consult|marketing|media|agency|design|solutions|services|management|tech|software|digital|systems', 'Business services', 'Website, CRM and workflow automation'),
]
GENERIC = ('New company', 'Website, Google profile, CRM and enquiry automation')

def keyword_kind(name):
    for pattern, kind, pitch in KEYWORDS:
        if re.search(pattern, name, re.I):
            return kind, pitch
    return None

COMPANY = re.compile(r'\b(?:llc|l\.l\.c|inc|incorporated|corp|corporation|co|company|ltd|limited|lp|llp|pllc|pc|group|holdings|partners|enterprises?)\b\.?', re.I)
TITLED = re.compile(r'^(?:mr|mrs|ms|miss|dr|mx)\.?\s', re.I)
PERSONAL = re.compile(r'^[A-Za-z][a-z\'-]+(?:\s+[A-Z]\.?)?(?:\s+[A-Za-z][a-z\'-]+){1,2}$')

def get(endpoint, headers=None):
    """HTTPS GET with an honest user agent. Returns the body."""
    head = {'User-Agent': UA, 'Accept': 'application/json'}
    head.update(headers or {})
    with http.build_opener(sources.HTTPSOnly()).open(http.Request(endpoint, headers=head), timeout=25) as r:
        data = r.read(8_000_001)
    if len(data) > 8_000_000:
        raise ValueError('over 8 MB')
    return data

def tidy(name):
    name = re.sub(r'\s+', ' ', (name or '').replace('\\&', '&')).strip(' ,.-')
    if name.isupper() and len(name) > 3:
        name = re.sub(r"(?<=\w)'S\b", "'s", name.title())
        name = re.sub(r'\b(Llc|Inc|Ltd|Llp|Pllc|Dba|Usa|Us|Uk)\b', lambda m: {'Inc': 'Inc', 'Ltd': 'Ltd'}.get(m.group(1), m.group(1).upper()), name)
    return name[:90]

def personal(name, owner=''):
    """True when the trading name is just a person's name."""
    n = tidy(name)
    if not n or TITLED.match(n):
        return True
    if owner and not COMPANY.search(n) and not COMPANY.search(owner):
        words = lambda x: set(re.findall(r'[a-z]+', x.casefold()))
        if words(n) and words(n) <= words(owner) | {'dba'}:
            return True
    return False

def outward(code):
    code = (code or '').strip().upper()
    return code.split()[0] if ' ' in code else code[:-3].strip() if len(code) > 4 else code

def iso_day(value):
    value = (value or '').strip()
    if re.fullmatch(r'\d{8}', value):
        return '%s-%s-%s' % (value[:4], value[4:6], value[6:])
    return value[:10]

def fhrs(fetch=get, sleep=time.sleep, budget=None, clock=None):
    """UK: food businesses registered with their council and awaiting a first inspection.
    The Food Standards Agency gives no opening date, so the newest records by ID come first.
    When the time budget is used, return the pages already fetched."""
    clock = clock or time.monotonic
    started = clock()

    def left():
        if budget is None:
            return None
        return budget - (clock() - started)

    rows, page, pages = [], 1, 1
    while page <= pages and page <= 45:
        if left() is not None and left() <= 0:
            break
        q = up.urlencode(dict(ratingKey='AwaitingInspection', pageSize=1000, pageNumber=page))
        raw = None
        for attempt in range(4):
            try:
                raw = fetch('https://api.ratings.food.gov.uk/Establishments?' + q, {'x-api-version': '2'})
                break
            except OSError as err:
                if getattr(err, 'code', 0) != 429 or attempt == 3:
                    raise
                wait = (getattr(err, 'headers', None) or {}).get('Retry-After') or ''
                # One retry must not spend the whole source budget.
                wait = min(int(wait) if str(wait).isdigit() else 10 * (attempt + 1), 15)
                remaining = left()
                if remaining is not None:
                    if remaining <= 0:
                        raw = None
                        break
                    wait = min(wait, remaining)
                sleep(wait)
        if raw is None:
            break
        data = json.loads(raw)
        pages = int(data.get('meta', {}).get('totalPages') or 1)
        rows += data.get('establishments') or []
        page += 1
        if page <= pages and page <= 45:
            pause = 2  # the API answers 429 to rapid requests
            remaining = left()
            if remaining is not None:
                if remaining <= 0:
                    break
                pause = min(pause, remaining)
            sleep(pause)
    out = []
    for e in sorted(rows, key=lambda e: -int(e.get('FHRSID') or 0)):
        kind = FHRS_TYPES.get(e.get('BusinessType'))
        name = tidy(e.get('BusinessName'))
        if not kind or SKIP.search(name) or personal(name) or PERSONAL.match(name) and not re.search(r"'s\b|&|\b(?:cafe|café|kitchen|bar|grill|pizza|food|shop|store|bakery|deli|coffee)\b", name, re.I):
            continue
        town = tidy(e.get('AddressLine4') or e.get('AddressLine3') or '')
        area = e.get('LocalAuthorityName') or ''
        if town.casefold() in (area.casefold(), ''):
            town = area
        place = ', '.join(x for x in (town, outward(e.get('PostCode'))) if x)
        slug = re.sub(r'[^a-z0-9]+', '-', name.casefold()).strip('-') or 'business'
        out.append(dict(id='fhrs-%s' % e['FHRSID'], name=name, type=kind[0], pitch=kind[1], place=place, area=area,
                        country='UK', source='Food Standards Agency', started=None,
                        url='https://ratings.food.gov.uk/business/%s/%s' % (e['FHRSID'], slug)))
        if len(out) >= FHRS_LIMIT:
            break
    return out

def naics(code):
    for prefix, kind, pitch in NAICS:
        if (code or '').startswith(prefix):
            return kind, pitch
    return None

def socrata(host, dataset, where, order, fetch=get):
    q = up.urlencode({'$limit': '1000', '$where': where, '$order': order})
    return json.loads(fetch('https://%s/resource/%s.json?%s' % (host, dataset, q)))

def window(now):
    start = (dt.datetime.fromtimestamp(now, dt.timezone.utc) - dt.timedelta(days=WINDOW_DAYS)).date().isoformat()
    end = dt.datetime.fromtimestamp(now, dt.timezone.utc).date().isoformat()
    return start, end

def san_francisco(now, fetch=get, budget=None):
    start, end = window(now)
    rows = socrata('data.sf.gov', 'g8m3-pdis', f"dba_start_date>='{start}' AND dba_start_date<='{end}T23:59:59' AND city='San Francisco'", 'dba_start_date DESC', fetch)
    out = []
    for r in rows:
        kind = naics(r.get('self_reported_naics_code'))
        name = tidy(r.get('dba_name'))
        if not kind or SKIP.search(name) or personal(name, r.get('ownership_name')):
            continue
        place = ', '.join(x for x in (r.get('neighborhoods_analysis_boundaries'), 'San Francisco CA', (r.get('business_zip') or '')[:5]) if x)
        out.append(dict(id='sf-' + r['uniqueid'], name=name, type=kind[0], pitch=kind[1], place=place, area='San Francisco',
                        country='US', source='DataSF', started=iso_day(r.get('dba_start_date')),
                        url='https://data.sf.gov/d/g8m3-pdis'))
    return out

def los_angeles(now, fetch=get, budget=None):
    start, end = window(now)
    # Council district 0 marks a business registered from outside the city.
    rows = socrata('data.lacity.org', '6rrh-rzua', f"location_start_date>='{start}' AND location_start_date<='{end}T23:59:59' AND council_district!='0'", 'location_start_date DESC', fetch)
    out = []
    for r in rows:
        kind = naics(r.get('naics'))
        name = tidy(r.get('dba_name') or r.get('business_name'))
        if not kind or SKIP.search(name) or personal(name, r.get('business_name') if not r.get('dba_name') else '') or PERSONAL.match(name) and not r.get('dba_name'):
            continue
        place = ', '.join(x for x in (tidy(r.get('city')), 'CA', (r.get('zip_code') or '')[:5]) if x)
        out.append(dict(id='la-' + r['location_account'], name=name, type=kind[0], pitch=kind[1], place=place, area='Los Angeles',
                        country='US', source='Los Angeles Open Data', started=iso_day(r.get('location_start_date')),
                        url='https://data.lacity.org/d/6rrh-rzua'))
    return out

def chicago(now, fetch=get, budget=None):
    start, end = window(now)
    rows = socrata('data.cityofchicago.org', 'r5kz-chrr', f"license_start_date>='{start}' AND license_start_date<='{end}T23:59:59' AND application_type='ISSUE'", 'license_start_date DESC', fetch)
    out = []
    for r in rows:
        desc = r.get('license_description') or ''
        kind = next(((k, p) for pat, k, p in CHICAGO if re.search(pat, desc, re.I)), None)
        name = tidy(r.get('doing_business_as_name'))
        if not kind or SKIP.search(name) or CHICAGO_SKIP.search(desc) or personal(name, r.get('legal_name')):
            continue
        place = ', '.join(x for x in (tidy(r.get('neighborhood') or r.get('community_area_name') or ''), 'Chicago IL', (r.get('zip_code') or '')[:5]) if x)
        detail = tidy(r.get('business_activity') or '').split('|')[0].strip()[:80]
        out.append(dict(id='chi-' + r['id'].strip('-'), name=name, type=kind[0], pitch=kind[1], place=place, area='Chicago', detail=detail,
                        country='US', source='Chicago Data Portal', started=iso_day(r.get('license_start_date')),
                        url='https://data.cityofchicago.org/d/r5kz-chrr'))
    return out

def soda(host, dataset, date, select, now, extra='', fetch=get):
    """Records whose `date` falls in the window. Only the named columns are ever requested,
    so street addresses, owners and phone numbers never leave the source."""
    start, end = window(now)
    where = f"{date}>='{start}' AND {date}<='{end}T23:59:59'" + (' AND ' + extra if extra else '')
    q = up.urlencode({'$select': select + ',' + date, '$where': where, '$order': date + ' DESC', '$limit': '25000'})
    return json.loads(fetch('https://%s/resource/%s.json?%s' % (host, dataset, q)))

def entry(prefix, ident, name, kind, place, area, country, source, started, url='', detail=''):
    return dict(id='%s-%s' % (prefix, ident), name=name, type=kind[0], pitch=kind[1], place=place, area=area,
                country=country, source=source, started=iso_day(started), url=url, detail=detail)

def words(text):
    return set(re.findall(r'[a-z]+', (text or '').casefold()))

def usable(name, owner=''):
    """A trading name worth listing. A company named only after a person ("Jane Smith Ltd") is left out."""
    if not name or SKIP.search(name) or SHELL.search(name) or personal(name, owner):
        return False
    bare = COMPANY.sub('', name).strip(' ,.&-')
    return not (PERSONAL.match(bare) and not keyword_kind(bare))

def zip5(value):
    return (value or '')[:5]

def texas_sales(now, fetch=get, budget=None):
    """Texas: new sales tax permits, one per trading outlet, with its industry code."""
    rows = soda('data.texas.gov', 'jrea-zgmq', 'outlet_permit_issue_date',
                'taxpayer_number,outlet_number,outlet_name,taxpayer_name,taxpayer_organization_type,outlet_city,outlet_zip_code,outlet_naics_code',
                now, "outlet_state='TX'", fetch)
    out = []
    for r in rows:
        name = tidy(r.get('outlet_name'))
        owner = r.get('taxpayer_name') or ''
        if r.get('taxpayer_organization_type') in ('IS', 'PI') and (words(name) & words(owner) or PERSONAL.match(name) and not keyword_kind(name)):
            continue  # a sole owner trading under their own name
        if not usable(name, owner):
            continue
        kind = naics(r.get('outlet_naics_code')) or keyword_kind(name) or GENERIC
        place = '%s, TX %s' % (tidy(r.get('outlet_city')), zip5(r.get('outlet_zip_code')))
        out.append(entry('tx', '%s-%s' % (r.get('taxpayer_number'), r.get('outlet_number')), name, kind, place.strip(), 'Texas', 'US',
                         'Texas Comptroller', r.get('outlet_permit_issue_date')))
    return out

def new_york(now, fetch=get, budget=None):
    """New York: companies and corporations formed in the state."""
    rows = soda('data.ny.gov', 'n9v6-gdp6', 'initial_dos_filing_date', 'dos_id,current_entity_name,county,entity_type', now,
                "entity_type like 'DOMESTIC%' AND entity_type not like '%NOT-FOR-PROFIT%'", fetch)
    out = []
    for r in rows:
        name = tidy(r.get('current_entity_name'))
        if not usable(name):
            continue
        county = tidy(r.get('county'))
        out.append(entry('ny', r.get('dos_id'), name, keyword_kind(name) or GENERIC, ('%s County, NY' % county) if county else 'New York',
                         'New York', 'US', 'New York Department of State', r.get('initial_dos_filing_date')))
    return out

NY_LIQUOR = {
    'Restaurant': ('Restaurant or café', 'Website with menu and bookings, online ordering, AI phone answering'),
    'Food & Beverage Business': ('Restaurant or café', 'Website with menu and bookings, online ordering, AI phone answering'),
    'Grocery Store': ('Food shop', 'Online shop and local delivery, Google profile'),
    'Liquor Store': ('Liquor store', 'Online store with local delivery, Google profile'),
    'Hotel': ('Hotel or short stay', 'Direct booking website, automated guest messages'),
    'Club': ('Bar or club', 'Website with events and bookings, Google profile'),
    'Tavern': ('Bar or club', 'Website with events and bookings, Google profile'),
    'Catering Establishment': ('Caterer', 'Website with event enquiry form, menus and booking calendar'),
    'Farm Brewer': ('Brewery or winery', 'Website with taproom events, online shop and club memberships'),
    'Micro-Brewer': ('Brewery or winery', 'Website with taproom events, online shop and club memberships'),
    'Farm winery': ('Brewery or winery', 'Website with taproom events, online shop and club memberships'),
}

def new_york_liquor(now, fetch=get, budget=None):
    """New York: newly licensed restaurants, bars, shops and hotels."""
    rows = soda('data.ny.gov', '9s3h-dpkz', 'originalissuedate', 'licensepermitid,description,legalname,dba,city,zipcode', now, fetch=fetch)
    out = []
    for r in rows:
        kind = NY_LIQUOR.get(r.get('description'))
        name = tidy(r.get('dba') or r.get('legalname'))
        if not kind or not usable(name, '' if r.get('dba') else r.get('legalname')) or not r.get('dba') and PERSONAL.match(name):
            continue
        out.append(entry('nysla', r.get('licensepermitid'), name, kind, '%s, NY %s' % (tidy(r.get('city')), zip5(r.get('zipcode'))),
                         'New York', 'US', 'New York State Liquor Authority', r.get('originalissuedate')))
    return out

def colorado(now, fetch=get, budget=None):
    """Colorado: companies formed in the state, with their principal town."""
    rows = soda('data.colorado.gov', '4ykn-tg5h', 'entityformdate', 'entityid,entityname,principalcity,principalzipcode,entitytype', now,
                "principalstate='CO' AND entitytype in('DLLC','DPC','DLLP','DLP','DPC-PBC')", fetch)
    out = []
    for r in rows:
        name = tidy(r.get('entityname'))
        if not usable(name):
            continue
        out.append(entry('co', r.get('entityid'), name, keyword_kind(name) or GENERIC,
                         '%s, CO %s' % (tidy(r.get('principalcity')), zip5(r.get('principalzipcode'))), 'Colorado', 'US',
                         'Colorado Secretary of State', r.get('entityformdate'),
                         url='https://www.coloradosos.gov/biz/BusinessEntityDetail.do?quitButtonDestination=BusinessEntityResults&nameTyp=ENT&masterFileId=%s' % r.get('entityid')))
    return out

def oregon(now, fetch=get, budget=None):
    """Oregon: companies registered in the state, at their principal place of business."""
    rows = soda('data.oregon.gov', 'tckn-sxa6', 'registry_date', 'registry_number,business_name,city,zip', now,
                "associated_name_type='PRINCIPAL PLACE OF BUSINESS' AND state='OR' AND entity_type in('DOMESTIC LIMITED LIABILITY COMPANY','DOMESTIC BUSINESS CORPORATION','DOMESTIC PROFESSIONAL CORPORATION')", fetch)
    out = []
    for r in rows:
        name = tidy(r.get('business_name'))
        if not usable(name):
            continue
        out.append(entry('or', r.get('registry_number'), name, keyword_kind(name) or GENERIC, '%s, OR %s' % (tidy(r.get('city')), zip5(r.get('zip'))),
                         'Oregon', 'US', 'Oregon Secretary of State', r.get('registry_date')))
    return out

def connecticut(now, fetch=get, budget=None):
    """Connecticut: businesses registered in the state, with an industry code when given."""
    rows = soda('data.ct.gov', 'n7gp-d28j', 'date_registration', 'id,name,billingcity,billingpostalcode,naics_code', now,
                "billingstate='CT' AND business_type in('LLC','Stock','LLP','Limited Partnership')", fetch)
    out = []
    for r in rows:
        name = tidy(r.get('name'))
        if not usable(name):
            continue
        kind = naics(r.get('naics_code')) or keyword_kind(name) or GENERIC
        out.append(entry('ct', r.get('id'), name, kind, '%s, CT %s' % (tidy(r.get('billingcity')), zip5(r.get('billingpostalcode'))),
                         'Connecticut', 'US', 'Connecticut Secretary of the State', r.get('date_registration')))
    return out

TABC = {'MB': 'bar', 'BG': 'bar', 'N': 'bar', 'NB': 'bar', 'NE': 'bar', 'BE': 'bar', 'BQ': 'shop', 'Q': 'shop', 'P': 'shop', 'BF': 'shop'}

def texas_liquor(now, fetch=get, budget=None):
    """Texas: newly licensed bars, restaurants and drink shops."""
    rows = soda('data.texas.gov', '7hf9-qc9f', 'original_issue_date', 'license_id,license_type,trade_name,owner,city,zip', now, fetch=fetch)
    out = []
    for r in rows:
        kind = TABC.get(r.get('license_type'))
        name = tidy(r.get('trade_name'))
        if not kind or not usable(name, r.get('owner')):
            continue
        kind = ('Bar or restaurant', 'Website with menu, events and bookings, Google profile') if kind == 'bar' else ('Liquor or beer shop', 'Online store with local delivery, Google profile')
        out.append(entry('tabc', r.get('license_id'), name, kind, '%s, TX %s' % (tidy(r.get('city')), zip5(r.get('zip'))), 'Texas', 'US',
                         'Texas Alcoholic Beverage Commission', r.get('original_issue_date')))
    return out

def seattle(now, fetch=get, budget=None):
    rows = soda('cos-data.seattle.gov', 'wnbq-64tb', 'license_start_date', 'city_account_number,trade_name,business_legal_name,naics_code,city,zip', now,
                "ownership_type!='Sole proprietorship'", fetch)
    out = []
    for r in rows:
        name = tidy(r.get('trade_name') or r.get('business_legal_name'))
        kind = naics(r.get('naics_code')) or keyword_kind(name)
        if not kind or not usable(name, r.get('business_legal_name') if r.get('trade_name') else ''):
            continue
        out.append(entry('sea', r.get('city_account_number'), name, kind, '%s, WA %s' % (tidy(r.get('city')), zip5(r.get('zip'))), 'Seattle', 'US',
                         'City of Seattle', r.get('license_start_date')))
    return out

def washington_contractors(now, fetch=get, budget=None):
    rows = soda('data.wa.gov', 'm8qx-ubtq', 'licenseeffectivedate', 'contractorlicensenumber,businessname,specialtycode1desc,city,zip', now,
                "businesstypecodedesc!='Individual' AND state='WA'", fetch)
    out = []
    for r in rows:
        name = tidy(r.get('businessname'))
        if not usable(name) or PERSONAL.match(name) and not keyword_kind(name):
            continue
        out.append(entry('walni', r.get('contractorlicensenumber'), name, ('Trades contractor', 'Website and quote form, missed-call text back, CRM for jobs'),
                         '%s, WA %s' % (tidy(r.get('city')), zip5(r.get('zip'))), 'Washington', 'US', 'Washington Labor & Industries',
                         r.get('licenseeffectivedate'), detail=tidy(r.get('specialtycode1desc')).capitalize()))
    return out

EDMONTON = [
    (r'construction', ('Trades contractor', 'Website and quote form, missed-call text back, CRM for jobs')),
    (r'restaurant|food', ('Restaurant or café', 'Website with menu and bookings, online ordering, AI phone answering')),
    (r'retail', ('Shop', 'Online store and Google profile')),
    (r'vehicle', ('Auto business', 'Website, online booking, AI phone answering')),
    (r'personal service', ('Salon or personal services', 'Online booking, reminders and no-show follow-up')),
    (r'recreation|fitness', ('Gym or studio', 'Website, class booking and membership payments')),
    (r'administration|professional', ('Professional services', 'Website, CRM and booking automation')),
    (r'general business', ('Local business', 'Website, Google profile and enquiry automation')),
]

def edmonton(now, fetch=get, budget=None):
    rows = soda('data.edmonton.ca', 'qhi4-bdpu', 'originalissuedate', 'externalid,business_name,business_licence_category,neighbourhood', now, fetch=fetch)
    out = []
    for r in rows:
        cat = r.get('business_licence_category') or ''
        kind = next((k for pat, k in EDMONTON if re.search(pat, cat, re.I)), None)
        name = tidy(r.get('business_name'))
        if not kind or re.search(r'short-term|body rub|practitioner', cat, re.I) or not usable(name) or PERSONAL.match(name):
            continue
        hood = tidy(r.get('neighbourhood'))
        out.append(entry('yeg', r.get('externalid'), name, kind, ', '.join(x for x in (hood, 'Edmonton AB') if x), 'Edmonton', 'Canada',
                         'City of Edmonton', r.get('originalissuedate')))
    return out

def small_city(prefix, host, dataset, date, select, name_of, code_of, place, area, source, extra=''):
    def run(now, fetch=get, budget=None):
        out = []
        for i, r in enumerate(soda(host, dataset, date, select, now, extra, fetch)):
            name = tidy(name_of(r))
            kind = naics(code_of(r)) or keyword_kind(name)
            if kind and usable(name) and not PERSONAL.match(name):
                out.append(entry(prefix, '%s-%s' % (iso_day(r.get(date)), re.sub(r'\W+', '', name.casefold())[:30]), name, kind, place, area, 'US', source, r.get(date)))
        return out
    return run

norfolk = small_city('nfk', 'data.norfolk.gov', 'dpi6-sct5', 'business_opened_date', 'trading_as_name,naics',
                     lambda r: r.get('trading_as_name'), lambda r: r.get('naics'), 'Norfolk, VA', 'Norfolk', 'City of Norfolk')
everett = small_city('evt', 'data.everettwa.gov', 'qvfa-2v26', 'firstactivitydate', 'primarydba,legalentityname,naics',
                     lambda r: r.get('primarydba') or r.get('legalentityname'), lambda r: r.get('naics'), 'Everett, WA', 'Everett', 'City of Everett')

# UK Standard Industrial Classification (SIC 2007) codes Companies House records, by prefix.
UK_SIC = [
    ('56103', 'Takeaway', 'Own online ordering to cut delivery-app fees, website, AI phone ordering'),
    ('5621', 'Caterer', 'Website with event enquiry form, menus and booking calendar'),
    ('5630', 'Pub or bar', 'Website with events and bookings, Google profile, table and function enquiries'),
    ('561', 'Restaurant or café', 'Website with menu and table bookings, Google profile, AI phone answering'),
    ('55', 'Hotel or B&B', 'Direct booking website and engine, automated guest messages'),
    ('9602', 'Salon or spa', 'Online booking, reminders and no-show follow-up, AI receptionist'),
    ('9604', 'Salon or spa', 'Online booking, reminders and no-show follow-up, AI receptionist'),
    ('8623', 'Dental practice', 'Website, online booking, AI receptionist and recall reminders'),
    ('86', 'Clinic or practice', 'Website, online booking, AI receptionist and intake forms'),
    ('41', 'Builder', 'Website with project gallery and quote form, missed-call text back'),
    ('43', 'Trades contractor', 'Website and quote form, missed-call text back, CRM for jobs'),
    ('6910', 'Law firm', 'Website, client intake automation, appointment booking'),
    ('6920', 'Accountant or bookkeeper', 'Website, client onboarding and document automation'),
    ('6831', 'Estate agent', 'Website with listings, lead capture and CRM follow-up'),
    ('6832', 'Property manager', 'Website, tenant enquiries and maintenance request automation'),
    ('4791', 'Online shop', 'Shopify store, email and abandoned-cart automation'),
    ('47', 'Shop', 'Online store and Google profile'),
    ('9313', 'Gym or studio', 'Website, class booking and membership payments'),
    ('931', 'Sports club or venue', 'Website and online booking'),
    ('855', 'Tutoring or classes', 'Website, class booking and payments'),
    ('452', 'Garage', 'Website, online booking, AI phone answering'),
    ('451', 'Car dealer', 'Website with stock listings and enquiry follow-up'),
    ('812', 'Cleaning company', 'Website and quote form, booking and reminders, review requests'),
    ('813', 'Landscaper', 'Website and quote form, missed-call text back'),
    ('8891', 'Childcare', 'Website, enrolment forms and parent messaging'),
    ('750', 'Vet', 'Website, online booking and reminders'),
    ('7420', 'Photographer', 'Website with portfolio and booking enquiries'),
    ('4941', 'Haulage company', 'Website, quote form and dispatch automation'),
    ('5320', 'Courier', 'Website, quote form and dispatch automation'),
    ('7911', 'Travel agent', 'Website with enquiry and booking automation'),
    ('9609', 'Personal services', 'Website and online booking'),
    ('7022', 'Consultancy', 'Website, CRM and lead follow-up automation'),
]
# Dormant, holding, property-investment and non-trading codes, plus agencies and IT firms (competitors).
UK_SIC_SKIP = re.compile(r'^(?:99999|74990|6420\d|6430\d|6499\d|68100|68209|7311\d|620\d\d)$')

def uk_sic(codes):
    for code in codes or []:
        if UK_SIC_SKIP.match(code):
            return None
    for code in codes or []:
        for prefix, kind, pitch in UK_SIC:
            if code.startswith(prefix):
                return kind, pitch
    return False  # no useful code: the name decides

def companies_house(now, fetch=get, sleep=time.sleep, budget=None):
    """UK: companies incorporated in the window, one day per search (each search returns at most 5,000).
    Needs COMPANIES_HOUSE_API_KEY, which only the update workflow has."""
    key = os.getenv('COMPANIES_HOUSE_API_KEY', '').strip()
    if not key:
        return None
    auth = {'Authorization': 'Basic ' + base64.b64encode((key + ':').encode()).decode()}
    today = dt.datetime.fromtimestamp(now, dt.timezone.utc).date()
    out = []
    for back in range(WINDOW_DAYS + 1):
        day = (today - dt.timedelta(days=back)).isoformat()
        q = up.urlencode(dict(incorporated_from=day, incorporated_to=day, company_status='active', size=5000))
        data = json.loads(fetch('https://api.company-information.service.gov.uk/advanced-search/companies?' + q, auth) or b'{}')
        for c in data.get('items') or []:
            name = tidy(c.get('company_name'))
            kind = uk_sic(c.get('sic_codes'))
            if kind is None or not usable(name):
                continue
            kind = kind or keyword_kind(name) or GENERIC
            office = c.get('registered_office_address') or {}
            place = ', '.join(x for x in (tidy(office.get('locality') or ''), outward(office.get('postal_code'))) if x)
            number = c.get('company_number')
            out.append(entry('ch', number, name, kind, place, 'UK', 'UK', 'Companies House', c.get('date_of_creation'),
                             url='https://find-and-update.company-information.service.gov.uk/company/%s' % number))
        sleep(0.5)
    return out

# name, how often to refresh, collector. The UK register is slow to read, so it goes last.
SOURCES = [
    ('DataSF', 3 * 3600, san_francisco),
    ('Los Angeles Open Data', 3 * 3600, los_angeles),
    ('Chicago Data Portal', 3 * 3600, chicago),
    ('Texas Comptroller', 6 * 3600, texas_sales),
    ('Texas Alcoholic Beverage Commission', 6 * 3600, texas_liquor),
    ('New York Department of State', 6 * 3600, new_york),
    ('New York State Liquor Authority', 6 * 3600, new_york_liquor),
    ('Colorado Secretary of State', 6 * 3600, colorado),
    ('Oregon Secretary of State', 6 * 3600, oregon),
    ('Connecticut Secretary of the State', 6 * 3600, connecticut),
    ('City of Seattle', 6 * 3600, seattle),
    ('Washington Labor & Industries', 6 * 3600, washington_contractors),
    ('City of Edmonton', 6 * 3600, edmonton),
    ('City of Norfolk', 12 * 3600, norfolk),
    ('City of Everett', 12 * 3600, everett),
    ('Companies House', 6 * 3600, companies_house),
    ('Food Standards Agency', 12 * 3600, lambda now, budget=None: fhrs(budget=budget)),
]
# Required, word for word, where a Chicago Data Portal application is shown.
# https://www.chicago.gov/city/en/narr/foia/data_disclaimer.html
CHICAGO_DISCLAIMER = (
    "This site provides applications using data that has been modified for use from its original source, "
    "www.cityofchicago.org, the official website of the City of Chicago. The City of Chicago makes no claims "
    "as to the content, accuracy, timeliness, or completeness of any of the data provided at this site. "
    "The data provided at this site is subject to change at any time. It is understood that the data provided "
    "at this site is being used at one\u2019s own risk."
)

# Credit line, licence or terms page, and the dataset page a record without its own link points to.
CREDITS = {
    'Companies House': ('Companies House, Open Government Licence v3.0', 'https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/', 'https://find-and-update.company-information.service.gov.uk/'),
    'Food Standards Agency': ('Food Standards Agency, Open Government Licence v3.0', 'https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/', 'https://ratings.food.gov.uk/'),
    'DataSF': ('DataSF, City and County of San Francisco', 'https://datasf.org/opendata/terms-of-use/', 'https://data.sf.gov/d/g8m3-pdis'),
    'Los Angeles Open Data': ('City of Los Angeles Open Data', 'https://data.lacity.org/', 'https://data.lacity.org/d/6rrh-rzua'),
    'Chicago Data Portal': ('City of Chicago Data Portal', 'https://www.chicago.gov/city/en/narr/foia/data_disclaimer.html', 'https://data.cityofchicago.org/d/r5kz-chrr'),
    'Texas Comptroller': ('Texas Comptroller of Public Accounts, data.texas.gov', 'https://data.texas.gov/', 'https://data.texas.gov/d/jrea-zgmq'),
    'Texas Alcoholic Beverage Commission': ('Texas Alcoholic Beverage Commission, data.texas.gov', 'https://data.texas.gov/', 'https://data.texas.gov/d/7hf9-qc9f'),
    'New York Department of State': ('New York Department of State, data.ny.gov', 'https://data.ny.gov/', 'https://data.ny.gov/d/n9v6-gdp6'),
    'New York State Liquor Authority': ('New York State Liquor Authority, data.ny.gov', 'https://data.ny.gov/', 'https://data.ny.gov/d/9s3h-dpkz'),
    'Colorado Secretary of State': ('Colorado Secretary of State, Colorado Information Marketplace', 'https://data.colorado.gov/', 'https://data.colorado.gov/d/4ykn-tg5h'),
    'Oregon Secretary of State': ('Oregon Secretary of State, data.oregon.gov', 'https://data.oregon.gov/', 'https://data.oregon.gov/d/tckn-sxa6'),
    'Connecticut Secretary of the State': ('Connecticut Secretary of the State, data.ct.gov', 'https://data.ct.gov/', 'https://data.ct.gov/d/n7gp-d28j'),
    'City of Seattle': ('City of Seattle Open Data', 'https://data.seattle.gov/', 'https://data.seattle.gov/d/wnbq-64tb'),
    'Washington Labor & Industries': ('Washington State Department of Labor & Industries, data.wa.gov', 'https://data.wa.gov/', 'https://data.wa.gov/d/m8qx-ubtq'),
    'City of Edmonton': ('City of Edmonton, Open Government Licence – City of Edmonton', 'https://data.edmonton.ca/stories/s/City-of-Edmonton-Open-Data-Terms-of-Use/msh8-if28/', 'https://data.edmonton.ca/d/qhi4-bdpu'),
    'City of Norfolk': ('City of Norfolk Open Data', 'https://data.norfolk.gov/', 'https://data.norfolk.gov/d/dpi6-sct5'),
    'City of Everett': ('City of Everett Open Data', 'https://data.everettwa.gov/', 'https://data.everettwa.gov/d/qvfa-2v26'),
}

def collect(db, now, budget=120):
    """Refresh any source that is due, keeping the last good copy when one fails."""
    db.execute('CREATE TABLE IF NOT EXISTS signals (source TEXT PRIMARY KEY, checked INTEGER, success INTEGER, data TEXT, message TEXT)')
    began = time.monotonic()
    for name, every, run in SOURCES:
        row = db.execute('SELECT checked FROM signals WHERE source=?', (name,)).fetchone()
        if row and row[0] and now - row[0] < every:
            continue
        remaining = budget - (time.monotonic() - began)
        if remaining <= 0:
            break  # the rest wait for the next run
        try:
            items = run(now, budget=remaining)
            if items is None:
                continue  # not configured here (no key)
            start = window(now)[0]
            items = [p for p in items if not p.get('started') or p['started'] >= start]
            db.execute('INSERT INTO signals VALUES(?,?,?,?,?) ON CONFLICT(source) DO UPDATE SET checked=excluded.checked,success=excluded.success,data=excluded.data,message=NULL',
                       (name, now, now, json.dumps(items, ensure_ascii=False), None))
        except Exception as err:
            # Try again in about an hour rather than every run.
            db.execute('INSERT INTO signals(source,checked,message) VALUES(?,?,?) ON CONFLICT(source) DO UPDATE SET checked=excluded.checked,message=excluded.message',
                       (name, now - every + 3600, str(err)[:200]))
            print('New businesses: %s failed: %s' % (name, str(err)[:120]), flush=True)
        db.commit()

def stored(db):
    """Last good copy of each source, as compact rows. A failed refresh does not erase it."""
    db.execute('CREATE TABLE IF NOT EXISTS signals (source TEXT PRIMARY KEY, checked INTEGER, success INTEGER, data TEXT, message TEXT)')
    lists, feeds = [], []
    for name, _, _ in SOURCES:
        row = db.execute('SELECT success,data FROM signals WHERE source=?', (name,)).fetchone()
        if not row or not row[1]:
            continue
        got = json.loads(row[1])
        # Businesses with a known trade first, newest first within each.
        got.sort(key=lambda p: (p.get('type') == GENERIC[0], -int((p.get('started') or '0').replace('-', '') or 0)))
        lists.append(got)
        credit, licence, page = CREDITS.get(name, (name, '', ''))
        feeds.append(dict(name=name, count=len(got), updated=sources.iso(row[0] or 0), credit=credit, licence=licence, url=page))
    # Alternate sources so every market shows near the top, then drop repeats.
    seen, items, types = set(), [], {}
    order = {f['name']: i for i, f in enumerate(feeds)}
    for i in range(max((len(g) for g in lists), default=0)):
        for g in lists:
            if i >= len(g):
                continue
            p = g[i]
            key = (p['name'].casefold(), p['place'].casefold())
            if key in seen or p.get('source') not in order:
                continue
            seen.add(key)
            types.setdefault(p.get('type', ''), p.get('pitch', ''))
            row = dict(n=p['name'], t=p.get('type', ''), p=p['place'], c=p['country'], s=order[p['source']])
            if p.get('started'):
                row['d'] = p['started']
            if p.get('url') and p['url'] != feeds[order[p['source']]]['url']:
                row['u'] = p['url']
            if p.get('detail'):
                row['x'] = p['detail']
            items.append(row)
    return items, feeds, types


def write_signals(out, now, items, feeds, types):
    meta = dict(generated=sources.iso(now), count=len(items), window_days=WINDOW_DAYS, sources=feeds, types=types)
    if any(f['name'] == 'Chicago Data Portal' and f['count'] for f in feeds):
        meta['chicago_disclaimer'] = CHICAGO_DISCLAIMER
    out.mkdir(parents=True, exist_ok=True)
    tmp = out / 'signals.json.tmp'
    tmp.write_text(json.dumps(dict(meta=meta, items=items), ensure_ascii=False, separators=(',', ':')), encoding='utf8')
    tmp.replace(out / 'signals.json')
    print('New businesses:', len(items), {f['name']: f['count'] for f in feeds}, flush=True)
    return meta


def publish_cached(db, out, now):
    """Write the last good list before any network call, so a timeout still leaves a file."""
    items, feeds, types = stored(db)
    if not items and not feeds:
        return None
    return write_signals(out, now, items, feeds, types)


def build(db, out, now):
    collect(db, now)
    return write_signals(out, now, *stored(db))


def attach_meta(out, meta):
    """Put the new-business count on the lead feed. The tab stays hidden without it."""
    if not meta:
        return
    out = Path(out) if not isinstance(out, Path) else out
    path = out / 'feed.json'
    if not path.is_file():
        return
    feed = json.loads(path.read_text(encoding='utf8'))
    block = dict(count=meta.get('count') or 0, sources=meta.get('sources') or [])
    if meta.get('chicago_disclaimer'):
        block['chicago_disclaimer'] = meta['chicago_disclaimer']
    feed.setdefault('meta', {})['signals'] = block
    tmp = path.with_name('feed.json.tmp')
    tmp.write_text(json.dumps(feed, ensure_ascii=False, indent=1), encoding='utf8')
    tmp.replace(path)
    page = out / 'index.html'
    if not page.is_file():
        return
    try:
        import summaries
        page.write_text(summaries.patch_page(page.read_text(encoding='utf8'), feed), encoding='utf8')
    except Exception as err:
        print('New businesses: feed count updated, page left as published:', err, flush=True)


def run(data, out):
    import sqlite3
    data, out = Path(data), Path(out)
    db = sqlite3.connect(data / 'radar.sqlite', timeout=10)
    now = int(time.time())
    try:
        restored = publish_cached(db, out, now)
        if restored:
            attach_meta(out, restored)
        meta = build(db, out, now)
        attach_meta(out, meta)
    except Exception as err:
        print('New businesses skipped:', err, flush=True)
        return 1
    finally:
        db.close()
    return 0


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data', type=Path, default=Path('data'))
    parser.add_argument('--out', type=Path, default=Path('public'))
    args = parser.parse_args(argv)
    try:
        return run(args.data, args.out)
    except Exception as err:
        print('New businesses skipped:', err, flush=True)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
