"""Quote functions reused from trader-skill-india; IST quote timestamps."""
import json
import datetime
import urllib.request
import urllib.error
from nse_bse_ticker import require_stock
UA = "day-trader-skill-india/1.0"
class AlertError(ValueError):
    pass

def yahoo_url(sym):
    from nse_bse_ticker import listings
    from urllib.parse import quote
    require_stock(sym)
    ex, code = sym.split(':', 1)
    row = listings()[sym]
    provider = code + '.NS' if ex == 'NSE' else row.get('yahoo_symbol')
    if not provider or not provider.endswith('.NS' if ex == 'NSE' else '.BO'):
        raise AlertError('verified Yahoo symbol mapping unavailable for ' + sym)
    return 'https://query1.finance.yahoo.com/v8/finance/chart/%s?range=1d&interval=1d' % quote(provider, safe='')

def parse_yahoo(text, sym):
    try:
        data = json.loads(text)
        res = data['chart']['result']
    except (ValueError, KeyError, TypeError):
        raise AlertError('Yahoo returned something unexpected for %s' % sym)
    if not res:
        err = (data.get('chart') or {}).get('error') or {}
        raise AlertError('Yahoo has no data for %s: %s' % (sym, err.get('description', 'unknown ticker')))
    m = res[0].get('meta', {})
    if m.get('currency') != 'INR':
        raise AlertError('quote is not denominated in INR')
    price = m.get('regularMarketPrice')
    if price is None or not __import__('math').isfinite(float(price)) or float(price) <= 0:
        raise AlertError('Yahoo has no price for %s' % sym)
    t = m.get('regularMarketTime')
    when = datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ') if t else ''
    q = (res[0].get('indicators', {}).get('quote') or [{}])[0]
    opens = [x for x in q.get('open') or [] if x is not None]
    return {'symbol': sym.upper(), 'price': float(price), 'open': opens[-1] if opens else None, 'high': m.get('regularMarketDayHigh'), 'low': m.get('regularMarketDayLow'), 'prev_close': m.get('previousClose') or m.get('chartPreviousClose'), 'time': when, 'currency': m.get('currency'), 'source': 'yahoo'}

def fetch(url, timeout=20):
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': '*/*'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        raise AlertError('%s answered HTTP %d' % (url.split('?')[0], e.code))
    except urllib.error.URLError as e:
        raise AlertError('could not reach %s: %s' % (url.split('/')[2], e.reason))
