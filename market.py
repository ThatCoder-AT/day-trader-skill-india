"""Indian sessions, source snapshots and bounded public data access."""
import csv
import datetime as dt
import gzip
import http.cookiejar
import io
import json
import math
import os
from pathlib import Path
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from nse_bse_ticker import IST, resolve, source_url
from market_http import write_json

ZONE = 'Asia/Kolkata'
ROOT = Path(__file__).resolve().parent
INDEX_SYMBOLS = {'NIFTY': '^NSEI', 'BANKNIFTY': '^NSEBANK', 'SENSEX': '^BSESN'}
NSE_LIST = 'https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv'
NSE_ANNOUNCEMENTS = 'https://www.nseindia.com/api/corporate-announcements?index=equities'
NSE_HOLIDAYS = 'https://www.nseindia.com/api/holiday-master?type=trading'


def read_json(path):
    with open(path, encoding='utf-8-sig') as stream:
        return json.load(stream)


def config(path='trader/config.json'):
    doc = read_json(path if Path(path).exists() else ROOT / 'config.example.json')
    if doc.get('currency') != 'INR' or doc.get('timezone') != ZONE:
        raise ValueError('config must use INR and Asia/Kolkata')
    return doc


def number(value, name, minimum=0, positive=False):
    if isinstance(value, bool):
        raise ValueError(name + ' must be numeric')
    try:
        value = float(value)
    except (TypeError, ValueError):
        raise ValueError(name + ' is missing or nonnumeric') from None
    if not math.isfinite(value) or value < minimum or (positive and value == 0):
        raise ValueError(name + ' is outside its permitted range')
    return value


def utc_now():
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)


def to_ist(utc):
    return utc.replace(tzinfo=dt.timezone.utc).astimezone(IST).replace(tzinfo=None) if utc.tzinfo is None else utc.astimezone(IST).replace(tzinfo=None)


def ist_to_utc(local):
    return local.replace(tzinfo=IST).astimezone(dt.timezone.utc).replace(tzinfo=None) if local.tzinfo is None else local.astimezone(dt.timezone.utc).replace(tzinfo=None)


def now_ist(value=None):
    if value is None:
        return dt.datetime.now(IST)
    stamp = dt.datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    return stamp.replace(tzinfo=IST) if stamp.tzinfo is None else stamp.astimezone(IST)


def fresh(doc, day, max_days=0):
    stamp = str(doc.get('last_updated', doc.get('as_of', '')))[:10]
    try:
        age = (day - dt.date.fromisoformat(stamp)).days
    except ValueError:
        raise ValueError('snapshot needs last_updated') from None
    if not 0 <= age <= max_days:
        raise ValueError('snapshot is stale or future dated: ' + stamp)
    if not doc.get('source_url'):
        raise ValueError('snapshot needs source_url')
    source_url(doc['source_url'])
    return doc


def calendar():
    return read_json(os.environ.get('INDIA_CALENDAR', 'trader/calendar.json'))


def session(day, doc=None):
    doc = calendar() if doc is None else doc
    fresh(doc, now_ist().date(), doc.get('max_age_days', 370))
    key = day.isoformat()
    if key in doc.get('sessions', {}):
        spans = doc['sessions'][key]
        if not spans:
            return None
        if len(spans) != 1:
            raise ValueError('multiple trading intervals require separate scans')
        opening, closing = (dt.time.fromisoformat(x) for x in spans[0])
    else:
        if not doc.get('valid_from', '') <= key <= doc.get('valid_to', ''):
            raise ValueError('exchange calendar does not cover ' + key)
        if key in doc.get('holidays', {}) or day.weekday() >= 5:
            return None
        opening, closing = dt.time(9, 15), dt.time(15, 30)
    if opening >= closing:
        raise ValueError('invalid exchange session')
    return opening, closing


def trading_day(day):
    return (True, '') if session(day) else (False, 'exchange holiday or weekend')


def next_open(day):
    for offset in range(1, 16):
        candidate = day + dt.timedelta(days=offset)
        span = session(candidate)
        if span:
            return candidate.isoformat() + ' ' + span[0].strftime('%H:%M')
    return None


def flat_time(day, cfg):
    span = session(day)
    if not span:
        raise ValueError('market closed')
    overrides = cfg.get('session_controls', {}).get(day.isoformat(), {})
    flat = dt.time.fromisoformat(overrides.get('flat_by', cfg['flat_by']))
    value = overrides.get('broker_square_off', cfg['broker_square_off'])
    if not value:
        raise ValueError('configure the broker MIS square-off time before planning trades')
    square = dt.time.fromisoformat(value)
    if not span[0] < flat < square <= span[1]:
        raise ValueError('flat_by must precede broker square-off within this session; configure special sessions explicitly')
    return flat


def yahoo_symbol(symbol):
    value = str(symbol).upper()
    if value in INDEX_SYMBOLS:
        return INDEX_SYMBOLS[value]
    if value in INDEX_SYMBOLS.values():
        return value
    from nse_bse_ticker import listings
    reg = listings()
    canonical = resolve(value, reg)
    exchange, code = canonical.split(':', 1)
    mapped = code + '.NS' if exchange == 'NSE' else reg[canonical].get('yahoo_symbol')
    if not mapped or not mapped.endswith('.NS' if exchange == 'NSE' else '.BO'):
        raise ValueError('verified provider mapping missing for ' + canonical)
    return urllib.parse.quote(mapped, safe='')


class Client:
    def __init__(self, user_agent=None, pause=0.5):
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.user_agent = user_agent or config().get('http_user_agent', 'day-trader-skill-india/1.0')
        self.pause = max(0.3, pause)
        self.last = 0

    def get(self, url, attempts=3):
        source_url(url)
        error = None
        for attempt in range(attempts):
            time.sleep(max(0, self.pause - (time.monotonic() - self.last)))
            self.last = time.monotonic()
            try:
                req = urllib.request.Request(url, headers={'User-Agent': self.user_agent, 'Accept': '*/*', 'Accept-Language': 'en-IN,en;q=0.9', 'Referer': 'https://www.nseindia.com/'})
                with self.opener.open(req, timeout=20) as response:
                    raw = response.read()
                if raw[:2] == b'\x1f\x8b':
                    raw = gzip.decompress(raw)
                text = raw.decode('utf-8-sig')
                if '<html' in text[:500].lower() or '<!doctype' in text[:500].lower():
                    raise ValueError('data source returned an access page')
                return text
            except (OSError, ValueError) as exc:
                error = exc
                if isinstance(exc, urllib.error.HTTPError) and exc.code in (401, 403) and 'nseindia.com/api/' in url and attempt == 0:
                    try:
                        req = urllib.request.Request('https://www.nseindia.com/', headers={'User-Agent': self.user_agent})
                        with self.opener.open(req, timeout=20) as response:
                            response.read()
                    except OSError:
                        pass
                if attempt + 1 < attempts:
                    time.sleep(2 ** attempt)
        raise ValueError('source unavailable; use a dated saved exchange/broker export: ' + str(error))


def chart(symbol, interval='5m', period='60d', client=None):
    if interval not in ('1m', '5m', '1d'):
        raise ValueError('unsupported bar interval')
    client = client or Client()
    errors = []
    for host in ('query1', 'query2'):
        url = 'https://' + host + '.finance.yahoo.com/v8/finance/chart/' + yahoo_symbol(symbol) + '?range=' + period + '&interval=' + interval
        try:
            doc = json.loads(client.get(url))
            result = doc['chart']['result'][0]
            if result['meta']['currency'] != 'INR':
                raise ValueError('chart currency must be INR')
            return doc
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            errors.append(str(exc))
    raise ValueError('; '.join(errors) + '; NSE quote fallback provides a quote only, never fabricated OHLC bars')


def quote_fallback(symbol, client=None):
    canonical = resolve(symbol)
    exchange, code = canonical.split(':', 1)
    if exchange != 'NSE':
        raise ValueError('NSE fallback only supports NSE equities')
    client = client or Client()
    url = 'https://www.nseindia.com/api/quote-equity?symbol=' + urllib.parse.quote(code)
    doc = json.loads(client.get(url))
    p = doc['priceInfo']
    return {'symbol': canonical, 'price': number(p['lastPrice'], 'quote', positive=True), 'currency': 'INR',
            'time': now_ist(dt.datetime.strptime(doc['metadata']['lastUpdateTime'], '%d-%b-%Y %H:%M:%S').isoformat()).isoformat(),
            'source': url, 'prev_close': p['previousClose']}


def equity_list(text, as_of):
    rows = []
    for raw in csv.DictReader(io.StringIO(text)):
        row = {k.strip(): v.strip() for k, v in raw.items() if k}
        if row.get('SERIES') != 'EQ':
            continue
        rows.append({'symbol': row['SYMBOL'], 'name': row['NAME OF COMPANY'], 'exchange': 'NSE', 'series': 'EQ',
                     'instrument_type': 'stock', 'status': 'active', 'isin': row['ISIN NUMBER'], 'source_url': NSE_LIST})
    if not rows:
        raise ValueError('equity list contains no EQ rows')
    return {'as_of': as_of, 'source_url': NSE_LIST, 'securities': rows}


def money(value):
    value = float(value)
    if abs(value) >= 10000000:
        return '₹%.2f crore' % (value / 10000000)
    if abs(value) >= 100000:
        return '₹%.2f lakh' % (value / 100000)
    return '₹{:,.2f}'.format(value)


def utf8_console():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8')
