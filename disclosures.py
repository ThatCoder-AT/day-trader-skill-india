"""Exchange announcements and public ownership disclosures with provenance."""
import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
import time
import urllib.parse

from market import Client, NSE_ANNOUNCEMENTS, now_ist, read_json, write_json
from nse_bse_ticker import source_url

TAGS = {'results':('result','earnings','financial'), 'deal':('acquisition','merger','agreement','order win'),
        'regulatory':('regulation','sebi','penalty','litigation'), 'fno_ban':('ban period','f&o ban'),
        'corporate_action':('dividend','split','bonus','buyback','ex-date'),
        'contract_change':('lot size','contract','expiry'), 'pit':('insider','pit disclosure'),
        'sast':('sast','takeover','promoter acquisition'), 'pledge':('pledge','encumbrance'),
        'shareholding':('shareholding','promoter holding'), 'bulk_block':('bulk deal','block deal'),
        'flows':('fii','dii','institutional flow')}
PIT_URL = 'https://www.nseindia.com/api/corporates-pit?index=equities'
BSE_URL = 'https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w'


def timestamp(value):
    for pattern in ('%d-%b-%Y %H:%M:%S','%d-%b-%Y %H:%M','%Y-%m-%d %H:%M:%S'):
        try:
            return now_ist(dt.datetime.strptime(value, pattern).isoformat()).isoformat()
        except (ValueError, TypeError):
            pass
    return now_ist(value).isoformat()


def tag(text):
    return [name for name, words in TAGS.items() if any(word in text.lower() for word in words)]


def parse_announcements(doc, exchange='NSE'):
    rows = doc if isinstance(doc, list) else doc.get('Table', doc.get('items', []))
    items = []
    for row in rows:
        if exchange == 'NSE':
            title = row.get('desc', '')
            text = row.get('attchmntText', '')
            item = {'symbol':row['symbol'],'title':title,'text':text,
                    'published_at':timestamp(row['an_dt']), 'source_url':row.get('attchmntFile') or NSE_ANNOUNCEMENTS,
                    'id':str(row.get('seq_id', row['an_dt']))}
        else:
            attachment = row.get('ATTACHMENTNAME')
            item = {'symbol':'BSE:' + str(row['SCRIP_CD']), 'title':row.get('NEWSSUB', ''),
                    'text':row.get('HEADLINE', ''), 'published_at':timestamp(row['NEWS_DT']),
                    'source_url':'https://www.bseindia.com/xml-data/corpfiling/AttachLive/' + attachment if attachment else BSE_URL,
                    'id':str(row.get('NEWSID', row['NEWS_DT']))}
        source_url(item['source_url'])
        item.update(exchange=exchange, tags=tag(item['title'] + ' ' + item['text']), ex_date=row.get('exDate', row.get('ex_date')))
        items.append(item)
    return items


def parse_pit(doc):
    items = []
    for row in doc['data']:
        items.append({'symbol':row['symbol'], 'title':'PIT: ' + row['acqName'], 'tags':['pit'],
                      'published_at':timestamp(row['date']), 'transaction_from':row['acqfromDt'],
                      'transaction_to':row['acqtoDt'], 'transaction_type':row['tdpTransactionType'],
                      'quantity':float(row['secAcq']), 'value_inr':float(row['secVal']),
                      'holding_before':float(row['befAcqSharesNo']), 'holding_after':float(row['afterAcqSharesNo']),
                      'person_category':row['personCategory'], 'mode':row['acqMode'],
                      'source_url':source_url(row['xbrl']), 'id':row['pid'], 'exchange':'NSE',
                      'note':'Public filing date differs from trade date; disclosure is not a live trade signal.'})
    return items


def parse_normalised(doc):
    items = doc['items']
    for item in items:
        source_url(item['source_url'])
        item['published_at'] = timestamp(item['published_at'])
        if item.get('exchange') not in ('NSE','BSE'):
            raise ValueError('disclosure exchange must be NSE/BSE')
        item.setdefault('tags', tag(item.get('title','') + ' ' + item.get('text','')))
    return items


def select(items, state, now, hours=48, symbols=(), show_all=False):
    now = now_ist(now)
    if hours <= 0:
        raise ValueError('hours must be positive')
    seen = dict(state.get('seen', {}))
    found = []
    unique = set()
    for item in items:
        stamp = now_ist(item['published_at'])
        if not 0 <= (now-stamp).total_seconds() <= hours*3600:
            continue
        if symbols and item['symbol'] not in symbols and item['symbol'].split(':')[-1] not in symbols:
            continue
        ident = hashlib.sha256((item['source_url'] + str(item['id'])).encode()).hexdigest()
        if ident in unique:
            continue
        unique.add(ident)
        if ident not in seen or show_all:
            row = dict(item)
            if item.get('ex_date'):
                row['ex_date_warning'] = 'Check price adjustment and derivative contract terms before entry.'
            found.append(row)
        seen[ident] = now.isoformat()
    seen = {k:v for k,v in seen.items() if (now-now_ist(v)).total_seconds() < 30*86400}
    return sorted(found,key=lambda r:r['published_at'],reverse=True), {'seen':seen,'last_checked':now.isoformat()}


def fetch_items(source, client, start=None, end=None, symbol=None):
    if source == 'announcements':
        url = NSE_ANNOUNCEMENTS
        parser = parse_announcements
    elif source == 'pit':
        url = PIT_URL
        parser = parse_pit
    else:
        raise ValueError('source requires a saved exchange export; unverified endpoints are not enabled')
    query = {}
    if start: query['from_date']=start
    if end: query['to_date']=end
    if symbol: query['symbol']=symbol
    if query: url += '&' + urllib.parse.urlencode(query)
    return parser(json.loads(client.get(url)))


def main(mode, argv=None):
    parser = argparse.ArgumentParser(description='Indian exchange news/disclosures; scheduled polling without orders')
    parser.add_argument('--input', help='offline exchange JSON or normalised items')
    parser.add_argument('--source', choices=['announcements','pit','bse','normalised'], default='pit' if mode=='insider' else 'announcements')
    parser.add_argument('--tickers', default='')
    parser.add_argument('--watchlist', default='trader/watchlist.json')
    parser.add_argument('--from-date')
    parser.add_argument('--to-date')
    parser.add_argument('--hours', type=float, default=48)
    parser.add_argument('--now')
    parser.add_argument('--all', action='store_true')
    parser.add_argument('--polls', type=int, default=1)
    parser.add_argument('--every', type=float, default=300)
    parser.add_argument('--state', default='trader/state/' + mode + '.json')
    parser.add_argument('--out', default='trader/' + mode + '.json')
    args = parser.parse_args(argv)
    try:
        if args.polls < 1 or args.every < 30:
            raise ValueError('polls must be positive and interval at least 30 seconds')
        for iteration in range(args.polls):
            state = read_json(args.state) if Path(args.state).exists() else {}
            symbols = tuple(s.strip().upper() for s in args.tickers.split(',') if s.strip())
            if not symbols and mode == 'news' and Path(args.watchlist).exists():
                symbols = tuple(row['symbol'] for row in read_json(args.watchlist)['hits'])
            if args.input:
                doc = read_json(args.input)
                items = parse_pit(doc) if args.source=='pit' and 'data' in doc else parse_normalised(doc) if args.source in ('normalised','pit') else parse_announcements(doc,'BSE' if args.source=='bse' else 'NSE')
            else:
                items = fetch_items(args.source,Client(),args.from_date,args.to_date,symbols[0] if len(symbols)==1 else None)
            found, state = select(items,state,args.now,args.hours,symbols,args.all)
            write_json(args.out,{'items':found,'as_of':now_ist(args.now).isoformat(),'source':args.source})
            write_json(args.state,state)
            print(json.dumps({'items':found,'count':len(found)},indent=2))
            if iteration+1 < args.polls:
                time.sleep(args.every)
        return 0
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1,str(error)+'\n')
