"""Daily Indian contract master. Expiries and trading units come from data."""
import argparse
import csv
import datetime as dt
import io
import json
from urllib.parse import urlencode
from pathlib import Path

from market import Client, fresh, now_ist, number, read_json, write_json

MASTER_URL = 'https://api.kite.trade/instruments'
SEGMENTS = ('cash', 'index_futures', 'stock_futures', 'index_options', 'stock_options')


def parse_dump(text, rules, day):
    fresh(rules, day)
    index_names = set(rules['index_underlyings'])
    out = []
    for row in csv.DictReader(io.StringIO(text)):
        kind = row.get('instrument_type')
        exchange = row.get('exchange')
        if exchange not in ('NFO', 'BFO') or kind not in ('FUT', 'CE', 'PE'):
            continue
        underlying = row['name']
        expiry = dt.date.fromisoformat(row['expiry'])
        if expiry < day:
            continue
        lot = number(row['lot_size'], 'lot_size', positive=True)
        tick = number(row['tick_size'], 'tick_size', positive=True)
        if not lot.is_integer():
            raise ValueError('lot size must be integral')
        freeze = rules.get('freeze_qty', {}).get(underlying)
        if freeze is not None:
            freeze = number(freeze, 'freeze_qty', positive=True)
            if not freeze.is_integer():
                raise ValueError('freeze quantity must be integral')
        segment = ('index_' if underlying in index_names else 'stock_') + ('futures' if kind == 'FUT' else 'options')
        out.append({'symbol': row['tradingsymbol'], 'underlying': underlying, 'expiry': expiry.isoformat(),
                    'strike': number(row['strike'], 'strike'), 'kind': kind, 'lot_size': int(lot),
                    'tick': tick, 'freeze_qty': int(freeze) if freeze else None, 'exchange_token': row['exchange_token'],
                    'instrument_token': row['instrument_token'], 'exchange': 'NSE' if exchange == 'NFO' else 'BSE',
                    'broker_exchange': exchange, 'segment': segment})
    if not out:
        raise ValueError('dump has no current Indian derivative contracts')
    return {'last_updated': day.isoformat(), 'source_url': MASTER_URL, 'rules_source': rules['source_url'], 'instruments': out}


def refresh(path='trader/instruments.json', rules_path='trader/contract-rules.json', client=None, day=None):
    day = day or now_ist().date()
    if Path(path).exists():
        doc = read_json(path)
        try:
            fresh(doc, day)
            return doc
        except ValueError:
            pass
    rules = fresh(read_json(rules_path), day)
    doc = parse_dump((client or Client()).get(MASTER_URL), rules, day)
    write_json(path, doc)
    return doc


def resolve_contract(master, underlying, kind, day, expiry=None, strike=None, ordinal=0):
    fresh(master, day)
    rows = [r for r in master['instruments'] if r['underlying'] == underlying and r['kind'] == kind and r['expiry'] >= day.isoformat()]
    expiries = sorted({r['expiry'] for r in rows})
    if expiry is None:
        if ordinal < 0 or ordinal >= len(expiries):
            raise ValueError('requested expiry is absent from the current master')
        expiry = expiries[ordinal]
    rows = [r for r in rows if r['expiry'] == expiry and (strike is None or r['strike'] == strike)]
    if len(rows) != 1:
        raise ValueError('contract is missing or ambiguous; specify expiry and strike')
    return dict(rows[0])


def oi_buildup(price_change, oi_change):
    if not price_change or not oi_change:
        return 'unchanged'
    return { (True, True): 'long buildup', (False, True): 'short buildup',
             (False, False): 'long unwinding', (True, False): 'short covering'}[(price_change > 0, oi_change > 0)]


def chain_summary(rows, spot, kind='CE', target_delta=0.5, moneyness='ATM', max_spread_pct=2, min_volume=1, expiry=None):
    if kind not in ('CE', 'PE') or moneyness not in ('ATM', 'ITM', 'OTM'):
        raise ValueError('invalid option selection')
    if expiry is not None:
        rows = [r for r in rows if r['expiry'] == expiry]
    elif len({r['expiry'] for r in rows}) != 1:
        raise ValueError('select one expiry before computing PCR')
    calls = sum(number(r['oi'], 'oi') for r in rows if r['kind'] == 'CE')
    puts = sum(number(r['oi'], 'oi') for r in rows if r['kind'] == 'PE')
    nearest = min((abs(r['strike'] - spot) for r in rows), default=None)
    eligible = []
    for row in rows:
        bid, ask = number(row['bid'], 'bid'), number(row['ask'], 'ask')
        if not bid or ask < bid or not ask or row['kind'] != kind or row['volume'] < min_volume:
            continue
        spread = 100 * (ask - bid) / ((ask + bid) / 2)
        intrinsic = spot - row['strike'] if kind == 'CE' else row['strike'] - spot
        match = abs(row['strike'] - spot) == nearest if moneyness == 'ATM' else intrinsic > 0 if moneyness == 'ITM' else intrinsic < 0
        if spread <= max_spread_pct and match and row.get('delta') is not None and math_is_delta(row['delta']):
            eligible.append(dict(row, spread_pct=spread))
    eligible.sort(key=lambda r: abs(abs(r['delta']) - abs(target_delta)))
    return {'pcr': puts / calls if calls else None, 'selected': eligible[0] if eligible else None,
            'candidates': eligible, 'note': 'PCR is open-interest based for the selected expiry; no delta is guessed.'}


def math_is_delta(value):
    try:
        return -1 <= float(value) <= 1
    except (TypeError, ValueError):
        return False


CHAIN_URL = 'https://www.nseindia.com/api/option-chain-v3'


def parse_chain(doc, rate=None, expiry_time=None):
    from derivatives import option_delta
    record = doc['records']
    stamp = now_ist(dt.datetime.strptime(record['timestamp'], '%d-%b-%Y %H:%M:%S').isoformat())
    spot = number(record['underlyingValue'], 'underlying price', positive=True)
    out = []
    for row in record['data']:
        expiry = dt.datetime.strptime(row['expiryDates'], '%d-%b-%Y').date().isoformat()
        for kind in ('CE', 'PE'):
            if kind not in row:
                continue
            leg = row[kind]
            strike = number(leg['strikePrice'], 'strike', positive=True)
            iv = number(leg['impliedVolatility'], 'IV') / 100
            delta = None
            if rate is not None and expiry_time is not None and iv > 0:
                remaining = (now_ist(expiry + 'T' + expiry_time) - stamp).total_seconds() / (365 * 86400)
                if remaining > 0:
                    delta = option_delta(spot, strike, remaining, float(rate), iv, kind)
            out.append({'kind':kind,'strike':strike,'expiry':expiry,'bid':leg['buyPrice1'],'ask':leg['sellPrice1'],
                        'oi':leg['openInterest'],'oi_change':leg['changeinOpenInterest'], 'volume':leg['totalTradedVolume'],
                        'delta':delta,'iv':iv,'underlying':leg['underlying']})
    if not out:
        raise ValueError('no contracts in this NSE chain snapshot')
    return {'rows':out,'spot':spot,'last_updated':stamp.isoformat(),'source_url':CHAIN_URL}


def fetch_chain(underlying, expiry, index, client=None):
    query = urlencode({'type':'Indices' if index else 'Equity','symbol':underlying,
                       'expiry':dt.date.fromisoformat(expiry).strftime('%d-%b-%Y')})
    return json.loads((client or Client()).get(CHAIN_URL + '?' + query))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', default='trader/instruments.json')
    parser.add_argument('--rules', default='trader/contract-rules.json')
    args = parser.parse_args()
    try:
        result = refresh(args.out, args.rules)
        print('Current contracts:', len(result['instruments']))
    except (ValueError, OSError, KeyError) as error:
        parser.exit(1, str(error) + '\n')
