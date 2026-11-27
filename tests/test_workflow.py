import datetime as dt
import gzip
import hashlib
import re
import unittest
from unittest.mock import patch

from test_india import Base, FIX, ROOT, module
import disclosures
import instruments
import market


@unittest.skipUnless((FIX / 'RELIANCE-60d5m.json.gz').exists(), 'local licensed-provider captures are not included in the public fork')
class FixtureWorkflow(Base):
    def test_observed_entry_and_seeded_replay(self):
        entry = module('entry', 'entry')
        replay = module('timemachine', 'timemachine')
        plan = market.read_json(FIX / 'plan-reliance.json')
        expected = market.read_json(FIX / 'replay-expected.json')
        capture = FIX / 'RELIANCE-60d5m.json.gz'
        when = replay.parse_now(plan['date'] + ' ' + plan['entry_time'])
        with patch('nse_bse_ticker.today', return_value=dt.date(2026,11,27)):
            chart = entry.get_chart('RELIANCE', '5m', offline=str(capture))
            current = entry.evaluate(chart, when)
            self.assertEqual(current['trigger']['price'], plan['entry'])
            self.assertEqual(current['opening_range']['high'], 1373.8)
            doc = replay.time_machine(gzip.decompress(capture.read_bytes()).decode(), replay.normalize_plan(plan), when)
        for field in ('seed', 'pool_sessions', 'p_stop', 'p_target', 'p_neither'):
            self.assertEqual(doc['mc'][field], expected['mc'][field])
        for field in ('sessions','triggered','target','stop','close'):
            self.assertEqual(doc['history'][field], expected['history'][field])

    def test_chain_pit_and_results(self):
        doc = instruments.parse_chain(market.read_json(FIX / 'option-chain.json'), 0.06, '15:30')
        summary = instruments.chain_summary(doc['rows'], doc['spot'], expiry='2026-12-01')
        self.assertGreater(summary['pcr'], 0)
        self.assertTrue(doc['rows'])
        pit = disclosures.parse_normalised(market.read_json(FIX / 'pit.json'))
        self.assertEqual(pit[0]['symbol'], 'RELIANCE')
        self.assertTrue(pit[0]['published_at'].endswith('+05:30'))
        results = module('analyst', 'facts')
        report = results.analyse(market.read_json(FIX / 'results-reliance.json')['periods'], 'RELIANCE')
        self.assertEqual(report['latest']['revenue_crore'], 362268)
        self.assertEqual(report['changes']['qoq']['revenue_crore']['change'], 22011)

    def test_captured_charts_match_hashes(self):
        for item in market.read_json(FIX / 'provenance.json')['captures']:
            if 'raw_sha256' in item:
                self.assertEqual(hashlib.sha256(gzip.decompress((FIX/item['file']).read_bytes())).hexdigest(), item['raw_sha256'])

    def test_0930_range_is_ready_before_first_possible_trigger(self):
        scanner = module('scanner', 'scan')
        stamp = scanner.parse_now('2026-11-27 09:30')
        day, cutoff = scanner.orb_window(stamp,None,15,None)
        self.assertEqual(cutoff.time(), dt.time(9,30))
        self.assertEqual(market.read_json(FIX / 'orb-0930.json')['hits'], [])


def legacy_references():
    # Encode the spellings so the checker can scan its own source.
    words = '534543 4544474152 382d4b 31302d4b 31302d51 313346 75732d67616170 4e6173646171 4e595345 46494e5241 504454 7061747465726e20646179 776173682073616c65 416c70616361 50656c6f7369 53544f434b20416374 486f75736520436c65726b 436f6e6772657373 54534c41 4554 555344'.split()
    terms = [bytes.fromhex(word).decode() for word in words]
    standalone = re.compile(r'(?<![A-Za-z0-9])(?:' + '|'.join(map(re.escape, terms)) + r')(?![A-Za-z0-9])', re.I)
    host = re.compile(r'(?i)\b(?:' + terms[0] + ')(?:_user_agent|\.gov)\b')
    return re.compile(standalone.pattern + '|' + host.pattern.removeprefix('(?i)') + '|' + re.escape(chr(36)), re.I)


class ReferenceCheck(unittest.TestCase):
    def test_no_legacy_market_references(self):
        matcher = legacy_references()
        hits = []
        for file in ROOT.rglob('*'):
            if not file.is_file() or any(x in file.parts for x in ('.git','__pycache__','trader')):
                continue
            raw = file.read_bytes()
            if file.suffix == '.gz':
                raw = gzip.decompress(raw)
            contents = raw.decode('utf-8-sig')
            for line, value in enumerate(contents.splitlines(), 1):
                if matcher.search(value):
                    hits.append((str(file.relative_to(ROOT)), line, matcher.search(value).group()))
        self.assertEqual(hits, [])
