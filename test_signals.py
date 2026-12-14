import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from urllib.error import HTTPError

import signals

NOW = 1797206400  # 14 Dec 2026


def fhrs_page(rows, pages=1):
    return json.dumps(dict(meta=dict(totalPages=pages), establishments=rows)).encode()


def est(i, name, kind='Restaurant/Cafe/Canteen', town='HARROGATE', pc='HG2 7LQ'):
    return dict(FHRSID=i, BusinessName=name, BusinessType=kind, AddressLine1='1 HIGH STREET', AddressLine3='', AddressLine4=town,
                PostCode=pc, LocalAuthorityName='North Yorkshire', Phone='01234 567890')


class NewBusinesses(unittest.TestCase):
    def test_uk_food_businesses_keep_no_address_owner_or_phone(self):
        rows = [est(5, "Chillichick's"), est(9, 'Mrs Jane Smith'), est(8, 'KFC'), est(7, 'Ottery Leisure Centre'),
                est(6, 'Jane Smith'), est(4, 'Childminder', kind='Other catering premises'), est(3, 'Pizza Stazione', 'Takeaway/sandwich shop', 'OXFORDSHIRE', 'OX4 6NQ')]
        got = signals.fhrs(fetch=lambda u, h: fhrs_page(rows), sleep=lambda s: None)
        self.assertEqual([b['name'] for b in got], ["Chillichick's", 'Pizza Stazione'])
        self.assertEqual(got[0]['place'], 'Harrogate, HG2')
        self.assertEqual(got[0]['url'], 'https://ratings.food.gov.uk/business/5/chillichick-s')
        text = json.dumps(got)
        for private in ('HIGH STREET', '7LQ', '01234', 'Smith'):
            self.assertNotIn(private, text)

    def test_fsa_stops_at_the_time_budget_and_keeps_the_pages_already_fetched(self):
        fetched = []
        clock = [0]

        def fetch(u, h):
            fetched.append(u)
            return fhrs_page([est(len(fetched), "Kamu Cafe %s" % len(fetched))], pages=8)

        def sleep(seconds):
            clock[0] += seconds

        got = signals.fhrs(fetch=fetch, sleep=sleep, budget=5, clock=lambda: clock[0])
        self.assertGreater(len(fetched), 0)
        self.assertLess(len(fetched), 8)
        self.assertEqual(len(got), len(fetched))
        self.assertLessEqual(clock[0], 5)

    def test_a_long_rate_limit_wait_is_capped(self):
        waits, clock = [], [0]

        def fetch(u, h):
            if not waits:
                raise HTTPError(u, 429, 'Too Many Requests', {'Retry-After': '999'}, None)
            return fhrs_page([est(1, 'Kamu')])

        def sleep(seconds):
            waits.append(seconds)
            clock[0] += seconds

        got = signals.fhrs(fetch=fetch, sleep=sleep, budget=20, clock=lambda: clock[0])
        self.assertEqual(len(got), 1)
        self.assertLessEqual(waits[0], 15)
        self.assertLessEqual(sum(waits), 20)

    def test_uk_rate_limit_waits_and_retries(self):
        calls, waits = [], []
        def fetch(u, h):
            calls.append(u)
            if len(calls) == 1:
                raise HTTPError(u, 429, 'Too Many Requests', {'Retry-After': '3'}, None)
            return fhrs_page([est(1, 'Kamu')])
        got = signals.fhrs(fetch=fetch, sleep=waits.append)
        self.assertEqual(len(got), 1)
        self.assertIn(3, waits)

    def test_us_sole_traders_and_out_of_town_records_are_left_out(self):
        sf = [dict(uniqueid='a', dba_name='Buffalo Mechanical', ownership_name='John Doe', self_reported_naics_code='238220',
                   neighborhoods_analysis_boundaries='Mission', business_zip='94110-1234', dba_start_date='2026-12-11T00:00:00.000', full_business_address='9 Main St'),
              dict(uniqueid='b', dba_name='Thi The Tran', ownership_name='Tran Thi The', self_reported_naics_code='541611', dba_start_date='2026-12-11T00:00:00.000'),
              dict(uniqueid='c', dba_name='Kay Press', ownership_name='Kay Press LLC', self_reported_naics_code='722511', dba_start_date='2026-12-10T00:00:00.000')]
        seen_sf = []
        got = signals.san_francisco(NOW, fetch=lambda u: seen_sf.append(u) or json.dumps(sf).encode())
        self.assertIn('https://data.sf.gov/', seen_sf[0])
        self.assertNotIn('data.sfgov.org', seen_sf[0])
        self.assertEqual(got[0]['url'], 'https://data.sf.gov/d/g8m3-pdis')
        self.assertEqual([b['name'] for b in got], ['Buffalo Mechanical', 'Kay Press'])
        self.assertEqual(got[0]['place'], 'Mission, San Francisco CA, 94110')
        self.assertEqual(got[0]['type'], 'Trades contractor')
        self.assertNotIn('Main St', json.dumps(got))
        self.assertNotIn('John', json.dumps(got))
        seen = []
        signals.los_angeles(NOW, fetch=lambda u: seen.append(u) or b'[]')
        self.assertIn('council_district', seen[0])

    def test_chicago_keeps_trading_licences_only(self):
        rows = [dict(id='1-', doing_business_as_name='OMAKAI SUSHI', legal_name='OMAKAI LLC', license_description='Retail Food Establishment',
                     neighborhood='West Loop', zip_code='60607', license_start_date='2026-12-11T00:00:00.000', address='1 W MADISON'),
                dict(id='2-', doing_business_as_name='JOSE LOPEZ', legal_name='JOSE LOPEZ', license_description='Limited Business License', zip_code='60618'),
                dict(id='3-', doing_business_as_name='CART CO', legal_name='CART CO', license_description='Peddler License', zip_code='60618')]
        got = signals.chicago(NOW, fetch=lambda u: json.dumps(rows).encode())
        self.assertEqual([(b['name'], b['type']) for b in got], [('Omakai Sushi', 'Restaurant or food shop')])
        self.assertNotIn('MADISON', json.dumps(got))

    def test_a_failed_source_keeps_its_last_list_and_stays_out_of_the_lead_feed(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = sqlite3.connect(Path(tmp) / 'r.sqlite')
            good = [('Food Standards Agency', 3600, lambda now, budget=None: [dict(name='Kamu', place='London, W1F', country='UK', source='Food Standards Agency')])]
            old = signals.SOURCES
            try:
                signals.SOURCES = good
                meta = signals.build(db, Path(tmp), NOW)
                self.assertEqual(meta['count'], 1)
                signals.SOURCES = [('Food Standards Agency', 3600, lambda now, budget=None: 1 / 0)]
                meta = signals.build(db, Path(tmp), NOW + 7200)
            finally:
                signals.SOURCES = old
            self.assertEqual(meta['count'], 1)
            self.assertEqual(json.loads((Path(tmp) / 'signals.json').read_text())['items'][0]['name'], 'Kamu')
            self.assertFalse((Path(tmp) / 'feed.json').exists())

    def test_chicago_disclaimer_is_in_the_published_page_when_chicago_is_a_source(self):
        rows = [dict(id='1-', doing_business_as_name='OMAKAI SUSHI', legal_name='OMAKAI LLC', license_description='Retail Food Establishment',
                     neighborhood='West Loop', zip_code='60607', license_start_date='2026-12-11T00:00:00.000')]
        page = (Path(__file__).resolve().parent / 'site.html').read_text(encoding='utf8')
        page = page.replace('/*APPLICATION*/', (Path(__file__).resolve().parent / 'assets' / 'board.js').read_text(encoding='utf8'))
        self.assertIn(signals.CHICAGO_DISCLAIMER, page)
        self.assertIn("b.source!=='Chicago Data Portal'", page)
        with tempfile.TemporaryDirectory() as tmp:
            db = sqlite3.connect(Path(tmp) / 'r.sqlite')
            old = signals.SOURCES
            try:
                signals.SOURCES = [('Chicago Data Portal', 3600, lambda now, budget=None: signals.chicago(now, fetch=lambda u: json.dumps(rows).encode()))]
                meta = signals.build(db, Path(tmp), NOW)
            finally:
                signals.SOURCES = old
            self.assertEqual(meta['chicago_disclaimer'], signals.CHICAGO_DISCLAIMER)
            body = (Path(tmp) / 'signals.json').read_text(encoding='utf8')
            self.assertIn(signals.CHICAGO_DISCLAIMER, body)
            self.assertIn('Omakai Sushi', body)


if __name__ == '__main__':
    unittest.main()
