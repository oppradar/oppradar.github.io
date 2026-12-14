"""New businesses: a separate cold-call list built from official open data, kept apart from client requests.

Each entry is a business that has just opened or registered. It is not a request for work, so it never
enters the lead feed, its counts or its Atom feeds. We publish the trading name, the kind of business,
the town and an outward postcode or ZIP only: never a street address, an owner's name or contact details.
Sole traders trading under their own name are left out.
"""
import datetime as dt
import json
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

# North American Industry Classification (NAICS) prefixes used by San Francisco and LA.
NAICS = [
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

COMPANY = re.compile(r'\b(?:llc|l\.l\.c|inc|incorporated|corp|corporation|co|company|ltd|limited|lp|llp|pllc|pc|group|holdings|partners|enterprises?)\b\.?', re.I)
TITLED = re.compile(r'^(?:mr|mrs|ms|miss|dr|mx)\.?\s', re.I)
PERSONAL = re.compile(r'^[A-Za-z][a-z\'-]+(?:\s+[A-Z]\.?)?(?:\s+[A-Za-z][a-z\'-]+){1,2}$')

def get(endpoint, headers=None):
    """HTTPS GET with an honest user agent. Returns the body."""
    head = {'User-Agent': UA, 'Accept': 'application/json'}
    head.update(headers or {})
    with http.build_opener(sources.HTTPSOnly()).open(http.Request(endpoint, headers=head), timeout=15) as r:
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
    return (value or '')[:10]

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
    rows = socrata('data.sfgov.org', 'g8m3-pdis', f"dba_start_date>='{start}' AND dba_start_date<='{end}T23:59:59' AND city='San Francisco'", 'dba_start_date DESC', fetch)
    out = []
    for r in rows:
        kind = naics(r.get('self_reported_naics_code'))
        name = tidy(r.get('dba_name'))
        if not kind or SKIP.search(name) or personal(name, r.get('ownership_name')):
            continue
        place = ', '.join(x for x in (r.get('neighborhoods_analysis_boundaries'), 'San Francisco CA', (r.get('business_zip') or '')[:5]) if x)
        out.append(dict(id='sf-' + r['uniqueid'], name=name, type=kind[0], pitch=kind[1], place=place, area='San Francisco',
                        country='US', source='DataSF', started=iso_day(r.get('dba_start_date')),
                        url='https://data.sfgov.org/d/g8m3-pdis'))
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

# name, how often to refresh, collector
SOURCES = [
    ('Food Standards Agency', 12 * 3600, lambda now, budget=None: fhrs(budget=budget)),
    ('DataSF', 3 * 3600, san_francisco),
    ('Los Angeles Open Data', 3 * 3600, los_angeles),
    ('Chicago Data Portal', 3 * 3600, chicago),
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

CREDITS = {
    'Food Standards Agency': ('Food Standards Agency, Open Government Licence v3.0', 'https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/'),
    'DataSF': ('DataSF, City and County of San Francisco', 'https://datasf.org/opendata/terms-of-use/'),
    'Los Angeles Open Data': ('City of Los Angeles Open Data', 'https://data.lacity.org/'),
    'Chicago Data Portal': ('City of Chicago Data Portal', 'https://www.chicago.gov/city/en/narr/foia/data_disclaimer.html'),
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
            break
        try:
            items = run(now, budget=remaining)
            db.execute('INSERT INTO signals VALUES(?,?,?,?,?) ON CONFLICT(source) DO UPDATE SET checked=excluded.checked,success=excluded.success,data=excluded.data,message=NULL',
                       (name, now, now, json.dumps(items, ensure_ascii=False), None))
        except Exception as err:
            # Try again in about an hour rather than every run.
            db.execute('INSERT INTO signals(source,checked,message) VALUES(?,?,?) ON CONFLICT(source) DO UPDATE SET checked=excluded.checked,message=excluded.message',
                       (name, now - every + 3600, str(err)[:200]))
        db.commit()

def stored(db):
    """Last good copy of each source. A failed refresh does not erase it."""
    db.execute('CREATE TABLE IF NOT EXISTS signals (source TEXT PRIMARY KEY, checked INTEGER, success INTEGER, data TEXT, message TEXT)')
    items, feeds = [], []
    for name, every, _ in SOURCES:
        row = db.execute('SELECT success,data,message FROM signals WHERE source=?', (name,)).fetchone()
        if not row or not row[1]:
            continue
        got = json.loads(row[1])
        items += got
        feeds.append(dict(name=name, count=len(got), updated=sources.iso(row[0]), credit=CREDITS[name][0], licence=CREDITS[name][1]))
    seen, unique = set(), []
    for p in items:
        key = (p['name'].casefold(), p['place'].casefold())
        if key not in seen:
            seen.add(key)
            unique.append(p)
    return unique, feeds


def write_signals(out, now, unique, feeds):
    meta = dict(generated=sources.iso(now), count=len(unique), window_days=WINDOW_DAYS, sources=feeds)
    if any(f['name'] == 'Chicago Data Portal' and f['count'] for f in feeds):
        meta['chicago_disclaimer'] = CHICAGO_DISCLAIMER
    out.mkdir(parents=True, exist_ok=True)
    tmp = out / 'signals.json.tmp'
    tmp.write_text(json.dumps(dict(meta=meta, items=unique), ensure_ascii=False, separators=(',', ':')), encoding='utf8')
    tmp.replace(out / 'signals.json')
    print('New businesses:', len(unique), {f['name']: f['count'] for f in feeds}, flush=True)
    return meta


def publish_cached(db, out, now):
    """Write the last good list before any network call, so a timeout still leaves a file."""
    unique, feeds = stored(db)
    if not unique and not feeds:
        return None
    return write_signals(out, now, unique, feeds)


def build(db, out, now):
    collect(db, now)
    unique, feeds = stored(db)
    return write_signals(out, now, unique, feeds)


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
