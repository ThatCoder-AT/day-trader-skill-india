"""Compare Indian quarterly/annual results without mixing reporting bases."""
import argparse
import datetime as dt
import json
import math
import sys
from pathlib import Path
import xml.etree.ElementTree as XML
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from market import read_json, write_json
from nse_bse_ticker import source_url

METRICS = ('revenue_crore','net_profit_crore','operating_profit_crore','eps','promoter_holding_pct','pledge_pct')


def xbrl_rows(text, mapping, symbol, url, basis):
    """Explicit concept map avoids guessing taxonomy meanings or statement basis."""
    root = XML.fromstring(text)
    contexts, units = {}, {}
    for node in root.iter():
        local = node.tag.split('}')[-1]
        if local=='context':
            values={n.tag.split('}')[-1]:n.text for n in node.iter()}
            if 'startDate' in values and 'endDate' in values:
                contexts[node.attrib['id']] = (values['startDate'],values['endDate'])
        elif local=='unit':
            units[node.attrib['id']] = ' '.join(n.text or '' for n in node.iter() if n.tag.endswith('measure'))
    result={}
    for node in root.iter():
        concept=node.tag.split('}')[-1]
        if concept not in mapping or node.attrib.get('contextRef') not in contexts:
            continue
        spec=mapping[concept]
        if spec['basis'] != basis or node.attrib.get('unitRef') not in units:
            continue
        if spec['unit_contains'] not in units[node.attrib['unitRef']]:
            raise ValueError('unexpected unit for '+concept)
        start,end=contexts[node.attrib['contextRef']]
        days=(dt.date.fromisoformat(end)-dt.date.fromisoformat(start)).days+1
        period='quarterly' if 70<=days<=100 else 'annual' if 350<=days<=380 else None
        if period is None:
            continue
        row=result.setdefault((start,end),{'symbol':symbol,'period_start':start,'period_end':end,'period_type':period,
            'basis':basis,'standard':'Ind-AS','source_url':url})
        value=float(node.text)*float(spec['scale'])
        field=spec['field']
        if field in row and row[field]!=value:
            raise ValueError('ambiguous XBRL dimensions; narrow the concept/context mapping')
        row[field]=value
    return list(result.values())


def analyse(rows, symbol, basis='consolidated', period_type='quarterly'):
    chosen=[]
    for row in rows:
        if row['symbol']!=symbol or row['basis']!=basis or row.get('period_type','quarterly')!=period_type:
            continue
        if row.get('standard')!='Ind-AS':
            raise ValueError('results must explicitly identify Ind-AS')
        source_url(row['source_url'])
        dt.date.fromisoformat(row['period_end'])
        for field in METRICS:
            if row.get(field) is not None and not math.isfinite(float(row[field])):
                raise ValueError('nonfinite filed number')
        chosen.append(dict(row))
    chosen.sort(key=lambda r:r['period_end'])
    if not chosen:
        raise ValueError('no results for requested company/basis/period')
    if len({r['period_end'] for r in chosen})!=len(chosen):
        raise ValueError('duplicate reporting periods; resolve restatements explicitly')
    for row in chosen:
        revenue=row.get('revenue_crore')
        row['net_margin_pct']=100*row['net_profit_crore']/revenue if revenue and row.get('net_profit_crore') is not None else None
        row['operating_margin_pct']=100*row['operating_profit_crore']/revenue if revenue and row.get('operating_profit_crore') is not None else None
    latest=chosen[-1]
    end=dt.date.fromisoformat(latest['period_end'])
    previous=next((r for r in reversed(chosen[:-1]) if 70 <= (end-dt.date.fromisoformat(r['period_end'])).days <= 100),None) if period_type=='quarterly' else None
    year=next((r for r in reversed(chosen[:-1]) if 350 <= (end-dt.date.fromisoformat(r['period_end'])).days <= 380),None)
    changes={}
    for label,other in [('qoq',previous),('yoy',year)]:
        changes[label]={}
        for field in METRICS+('net_margin_pct','operating_margin_pct'):
            a,b=latest.get(field),other.get(field) if other else None
            changes[label][field]={'change':a-b if a is not None and b is not None else None,
                                   'growth_pct':100*(a-b)/abs(b) if a is not None and b not in (None,0) else None}
    return {'symbol':symbol,'basis':basis,'period_type':period_type,'currency':'INR','amount_unit':'crore except EPS and percentages',
            'latest':latest,'periods':chosen,'changes':changes,'note':'Missing promoter/pledge/EPS facts remain unknown; compare like reporting bases. Inspect restatements and one-off items in the linked filing.'}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('symbol')
    parser.add_argument('--input',required=True,help='normalised filed periods JSON or XBRL XML')
    parser.add_argument('--mapping',help='explicit XBRL concept/scale/unit/basis map')
    parser.add_argument('--source-url')
    parser.add_argument('--basis',choices=['consolidated','standalone'],default='consolidated')
    parser.add_argument('--period-type',choices=['quarterly','annual'],default='quarterly')
    parser.add_argument('--metrics',default='trader/metrics.json')
    args=parser.parse_args(argv)
    try:
        rows=xbrl_rows(Path(args.input).read_text(encoding='utf-8'),read_json(args.mapping),args.symbol,source_url(args.source_url),args.basis) if args.mapping else read_json(args.input)['periods']
        result=analyse(rows,args.symbol,args.basis,args.period_type)
        write_json(args.metrics,result)
        print(json.dumps(result,indent=2))
        return 0
    except (ValueError,OSError,KeyError,TypeError,XML.ParseError) as error:
        parser.exit(1,str(error)+'\n')


if __name__=='__main__':
    sys.exit(main())
