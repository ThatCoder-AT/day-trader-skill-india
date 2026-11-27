"""Refresh dated exchange snapshots used by the scanner and trading clock."""
import argparse
import csv
import datetime as dt
import io
import json
from pathlib import Path

from market import Client, NSE_HOLIDAYS, NSE_LIST, equity_list, now_ist, read_json, write_json
from nse_bse_ticker import listings

CONSTITUENTS = {'nifty50':'nifty50', 'next50':'niftynext50', 'midcap150':'niftymidcap150', 'banknifty':'niftybank'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kind', choices=['listings', 'calendar', *CONSTITUENTS])
    parser.add_argument('--out')
    parser.add_argument('--bse-listings', help='dated exchange listing export in the same schema')
    parser.add_argument('--special-sessions', help='JSON mapping of verified dates to session intervals')
    args = parser.parse_args()
    day = now_ist().date()
    client = Client()
    try:
        if args.kind == 'listings':
            doc = equity_list(client.get(NSE_LIST), day.isoformat())
            if args.bse_listings:
                doc['securities'].extend(row for row in listings(args.bse_listings).values() if row['exchange']=='BSE')
        elif args.kind == 'calendar':
            rows = json.loads(client.get(NSE_HOLIDAYS))['CM']
            holidays = {dt.datetime.strptime(row['tradingDate'], '%d-%b-%Y').date().isoformat():row['description'] for row in rows}
            if not any(date.startswith(str(day.year)) for date in holidays):
                raise ValueError('exchange response does not cover the current year')
            sessions = read_json(args.special_sessions) if args.special_sessions else {}
            for date, intervals in sessions.items():
                dt.date.fromisoformat(date)
                for opening, closing in intervals:
                    if dt.time.fromisoformat(opening) >= dt.time.fromisoformat(closing):
                        raise ValueError('invalid special session on ' + date)
            doc = {'last_updated':day.isoformat(),'source_url':NSE_HOLIDAYS,'valid_from':f'{day.year}-01-01',
                   'valid_to':f'{day.year}-12-31','holidays':holidays,'sessions':sessions}
        else:
            url = 'https://niftyindices.com/IndexConstituent/ind_' + CONSTITUENTS[args.kind] + 'list.csv'
            symbols = [row['Symbol'] for row in csv.DictReader(io.StringIO(client.get(url))) if row['Series']=='EQ']
            if not symbols:
                raise ValueError('empty constituent snapshot')
            doc = {'last_updated':day.isoformat(),'source_url':url,'symbols':symbols}
        destination = args.out or str(Path('trader') / (args.kind + '.json'))
        write_json(destination,doc)
        print(destination)
    except (ValueError,OSError,KeyError,TypeError) as error:
        parser.exit(1,str(error)+'\n')


if __name__ == '__main__':
    main()
