"""Dated, deduplicated underlying/premium and exchange-session alerts."""
import argparse
import datetime as dt
import json
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import market
from quotes import parse_yahoo


def rules_from_plan(plan):
    base={'date':plan['date'],'symbol':plan['symbol']}
    rows=[]
    for axis,symbol,stop,target in [('premium' if plan.get('segment','cash').endswith('options') else 'contract',plan['symbol'],plan['stop'],plan['target']),
                                     ('underlying',plan.get('underlying'),plan.get('underlying_stop'),plan.get('underlying_target'))]:
        if not symbol:
            continue
        for kind,price in [('stop',stop),('target',target)]:
            rows.append(dict(base,id=plan['symbol']+'-'+axis+'-'+kind,type=kind,symbol=symbol,axis=axis,price=price,side=plan.get('side','buy')))
    rows.append(dict(base,id=plan['symbol']+'-flat',type='time',at=plan['flat_by']))
    if plan.get('contract'):
        rows += [dict(base,id=plan['symbol']+'-expiry',type='expiry',date=plan['contract']['expiry'],expiry=plan['contract']['expiry']),
                 dict(base,id=plan['symbol']+'-ban',type='ban',underlying=plan['underlying'])]
    return rows


def evaluate(rules, quotes, state, now, controls=None, max_age=120):
    now=market.now_ist(now)
    date=now.date().isoformat()
    rung=dict(state.get('rung',{}))
    hits=[]
    for rule in rules:
        if rule.get('date',date)!=date:
            continue
        kind=rule['type']
        if kind not in ('stop','target','above','below','pct_move','time','opening_bell','expiry','ban'):
            raise ValueError('unknown alert type')
        ident=rule['id']+':'+date
        hit=False
        if kind in ('time','opening_bell'):
            span=market.session(now.date())
            hit=bool(span) and (now.time().replace(tzinfo=None)>=dt.time.fromisoformat(rule['at']) if kind=='time' else span[0]<=now.time().replace(tzinfo=None)<span[1])
        elif kind=='expiry':
            hit=rule['expiry']==date
        elif kind=='ban':
            market.fresh(controls or {},now.date())
            hit=rule['underlying'] in controls['ban_list']
        else:
            quote=quotes.get(rule['symbol'])
            if quote is None:
                continue
            stamp = quote.get('as_of',quote.get('time'))
            if not stamp or not 0 <= (now-market.now_ist(stamp)).total_seconds() <= max_age:
                continue
            price=market.number(quote['price'],'quote',positive=True)
            if kind=='pct_move':
                previous=market.number(quote['prev_close'],'previous close',positive=True)
                change=100*(price/previous-1)
                direction=rule.get('direction')
                hit=abs(change)>=rule['pct'] and (not direction or (direction=='up')==(change>0))
            else:
                level=market.number(rule['price'],'alert price',positive=True)
                above=kind in ('above','target')
                if kind in ('stop','target') and rule.get('side')=='sell':
                    above=not above
                hit=price>=level if above else price<=level
        if hit and ident not in rung:
            hits.append(dict(rule,message=kind+' alert at '+now.isoformat()+'. Information only; nothing was ordered.'))
            rung[ident]=now.isoformat()
        elif not hit and rule.get('rearm'):
            rung.pop(ident,None)
    return hits,{'rung':rung,'last_check':now.isoformat()}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['clock','add','check','quote','list','reset'])
    parser.add_argument('symbols',nargs='*')
    parser.add_argument('--from-plan',nargs='?',const='trader/plan.json')
    parser.add_argument('--rule',help='one explicit alert rule JSON')
    parser.add_argument('--rules',default='trader/alerts.json')
    parser.add_argument('--state',default='trader/state/alerts.json')
    parser.add_argument('--quotes',help='saved broker/quote detail JSON; required for derivative premiums')
    parser.add_argument('--controls',default='trader/market-controls.json')
    parser.add_argument('--now')
    parser.add_argument('--write',nargs='?',const='trader/prices.json')
    parser.add_argument('--id')
    args=parser.parse_args(argv)
    try:
        now=market.now_ist(args.now)
        if args.command=='clock':
            span=market.session(now.date())
            print(json.dumps({'now_ist':now.isoformat(),'timezone':market.ZONE,'session':[t.isoformat() for t in span] if span else None,
                              'open':bool(span and span[0]<=now.time().replace(tzinfo=None)<span[1])}))
            return 0
        rules=market.read_json(args.rules) if Path(args.rules).exists() else {'rules':[]}
        state=market.read_json(args.state) if Path(args.state).exists() else {}
        if args.command=='add':
            additions=rules_from_plan(market.read_json(args.from_plan)) if args.from_plan else [market.read_json(args.rule)]
            by_id={r['id']:r for r in rules['rules']}
            by_id.update({r['id']:r for r in additions})
            rules['rules']=list(by_id.values())
            market.write_json(args.rules,rules)
            print(json.dumps(additions,indent=2))
        elif args.command=='list':
            print(json.dumps(rules,indent=2))
        elif args.command=='reset':
            state['rung']={k:v for k,v in state.get('rung',{}).items() if not k.startswith((args.id or '')+':')}
            market.write_json(args.state,state)
        else:
            quotes=market.read_json(args.quotes)['quotes'] if args.quotes else {}
            symbols=args.symbols if args.command=='quote' else sorted({r['symbol'] for r in rules['rules'] if r['type'] in ('stop','target','above','below','pct_move')})
            errors=[]
            if not args.quotes:
                client=market.Client()
                for symbol in symbols:
                    try:
                        doc=market.chart(symbol,'1m','1d',client)
                        quote=parse_yahoo(json.dumps(doc),symbol)
                        quote['time']=market.now_ist(quote['time']).isoformat()
                        quotes[symbol]=quote
                    except (ValueError,KeyError,TypeError) as error:
                        try:
                            quotes[symbol]=market.quote_fallback(symbol,client)
                        except ValueError:
                            errors.append(symbol+': '+str(error))
            if args.write:
                market.write_json(args.write,{'as_of':now.isoformat(),'quotes':quotes,'prices':{s:q['price'] for s,q in quotes.items()},'errors':errors})
            if args.command=='check':
                controls=market.read_json(args.controls) if Path(args.controls).exists() else None
                if controls is None and any(r['type']=='ban' and r.get('date',now.date().isoformat())==now.date().isoformat() for r in rules['rules']):
                    errors.append('ban alert unavailable without dated controls')
                active = [r for r in rules['rules'] if r['type']!='ban' or controls is not None]
                hits,state=evaluate(active,quotes,state,now,controls)
                market.write_json(args.state,state)
                print(json.dumps({'alerts':hits,'errors':errors},indent=2))
            else:
                print(json.dumps({'quotes':quotes,'errors':errors,'note':'Free, unofficial quotes can lag.'},indent=2))
        return 0
    except (ValueError,OSError,KeyError,TypeError) as error:
        parser.exit(1,str(error)+'\n')


if __name__=='__main__':
    sys.exit(main())
