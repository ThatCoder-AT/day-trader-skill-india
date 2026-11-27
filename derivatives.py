"""Defined-risk contract mapping and European option model, standard library only."""
import datetime as dt
import math
import random
import statistics

from market import now_ist, number


def black_scholes(spot, strike, years, rate, iv, kind='CE', dividend_yield=0):
    spot = number(spot, 'spot', positive=True)
    strike = number(strike, 'strike', positive=True)
    years = number(years, 'years')
    iv = number(iv, 'iv')
    if kind not in ('CE', 'PE') or not math.isfinite(rate) or not math.isfinite(dividend_yield):
        raise ValueError('invalid model inputs')
    sign = 1 if kind == 'CE' else -1
    if years == 0:
        return max(sign * (spot - strike), 0)
    forward_spot = spot * math.exp(-dividend_yield * years)
    bond = strike * math.exp(-rate * years)
    if iv == 0:
        return max(sign * (forward_spot - bond), 0)
    root = iv * math.sqrt(years)
    d1 = (math.log(spot / strike) + (rate - dividend_yield + iv * iv / 2) * years) / root
    d2 = d1 - root
    normal = lambda x: (1 + math.erf(x / math.sqrt(2))) / 2
    return sign * (forward_spot * normal(sign * d1) - bond * normal(sign * d2))


def option_delta(spot, strike, years, rate, iv, kind='CE'):
    if years <= 0 or iv <= 0:
        raise ValueError('delta needs positive time and IV')
    d1 = (math.log(spot / strike) + (rate + iv * iv / 2) * years) / (iv * math.sqrt(years))
    call = (1 + math.erf(d1 / math.sqrt(2))) / 2
    return call if kind == 'CE' else call - 1


def expiry_warnings(contract, day, warning_days):
    left = (dt.date.fromisoformat(contract['expiry']) - day).days
    if left < 0:
        raise ValueError('contract has expired')
    warnings = []
    if left == 0:
        warnings.append('Expiry day: accelerated decay and settlement risk.')
    if contract['segment'].startswith('stock_') and left <= warning_days:
        warnings.append('Stock derivatives near expiry: physical settlement/assignment obligations may exceed premium or margin.')
    if contract['kind'] in ('CE', 'PE'):
        warnings.append('Exercise-time STT can change the outcome; verify current charges and close-out policy.')
    return warnings


def map_plan(underlying_plan, contract, premium, stop, target, cfg, day):
    if underlying_plan['symbol'].split(':')[-1] != contract['underlying']:
        raise ValueError('contract underlying differs from the observed entry trigger')
    price = number(premium, 'contract entry', positive=True)
    stop = number(stop, 'contract stop', positive=True)
    target = number(target, 'contract target', positive=True)
    if not stop < price < target:
        raise ValueError('long contract requires stop < entry < target')
    plan = dict(underlying_plan)
    plan.update(underlying=underlying_plan['symbol'], underlying_entry=underlying_plan['entry'],
                underlying_stop=underlying_plan['stop'], underlying_target=underlying_plan['target'],
                symbol=contract['symbol'], contract=contract, segment=contract['segment'],
                entry=price, stop=stop, target=target, product='NRML', side='buy',
                risk_per_share=round(price-stop, 8), reward_risk=(target-price)/(price-stop),
                target_r=(target-price)/(price-stop), warnings=expiry_warnings(contract, day, cfg['expiry_warning_days']))
    return plan


def reprice_path(spots, start, expiry, strike, iv, rate, kind, step_minutes=5):
    start, expiry = now_ist(start), now_ist(expiry)
    return [black_scholes(s, strike, max(0, (expiry - start - dt.timedelta(minutes=i * step_minutes)).total_seconds()) / (365 * 86400), rate, iv, kind)
            for i, s in enumerate(spots)]


def simulate_options(pool, plan, first, last, replays=10000, seed=19, window=2):
    """Draw underlying bars, reprice each high/low/close with explicit time decay."""
    from market import fresh
    contract=plan['contract']
    model=plan['option_model']
    fresh(model, dt.date.fromisoformat(plan['date']), model.get('max_age_days',1))
    iv=number(model['iv'],'iv',positive=True)
    rate=float(model['risk_free_rate'])
    dividend=float(model['dividend_yield'])
    expiry=now_ist(contract['expiry']+'T'+model['expiry_time'])
    start=now_ist(plan['date']+'T'+plan['entry_time_24'])
    if expiry<=start or not 1<=replays<=1000000 or not 0<=window<=10:
        raise ValueError('invalid option replay bounds')
    entry,stop,target=(number(plan[k],k,positive=True) for k in ('entry','stop','target'))
    if plan.get('side','buy')!='buy' or not stop<entry<target:
        raise ValueError('option replay currently models long premium positions')
    rng=random.Random(seed)
    outcomes=[]; closes=[]; paths=[]; returns=[]
    for run in range(replays):
        spot=plan['underlying_entry']
        outcome=None
        path=[entry]
        for index in range(first+1,last+1):
            slot=min(len(pool)-1,max(1,index+rng.randint(-window,window))) if window else index
            opening,high,low,close=rng.choice(pool[slot])
            stamp=start+dt.timedelta(minutes=5*(index-first))
            years=max(0,(expiry-stamp).total_seconds())/(365*86400)
            values=[black_scholes(spot*x,contract['strike'],years,rate,iv,contract['kind'],dividend) for x in (high,low,close)]
            if outcome is None:
                if min(values)<=stop:
                    outcome='stop'
                elif max(values)>=target:
                    outcome='target'
            spot*=close
            path.append(values[-1])
        outcome=outcome or 'close'
        outcomes.append(outcome);closes.append(path[-1])
        returns.append(-1 if outcome=='stop' else (target-entry)/(entry-stop) if outcome=='target' else (path[-1]-entry)/(entry-stop))
        if run<2000:
            paths.append(path)
    percentile=lambda values,q:sorted(values)[min(len(values)-1,int(q*len(values)))]
    bands=[[round(percentile([p[i] for p in paths],q),2) for q in (0.05,0.25,0.5,0.75,0.95)] for i in range(last-first+1)]
    low,high=percentile(closes,0.01),percentile(closes,0.99)
    bins=[0]*24
    for value in closes:
        index=int((value-low)/(high-low)*24) if high>low else 0
        if 0<=index<24:bins[index]+=1
    return {'replays':replays,'seed':seed,'window':window,'bars_left':last-first,
            'p_target':outcomes.count('target')/replays,'p_stop':outcomes.count('stop')/replays,'p_neither':outcomes.count('close')/replays,
            'p_green':sum(o=='target' or (o=='close' and c>entry) for o,c in zip(outcomes,closes))/replays,
            'median_close':round(percentile(closes,0.5),2),'p5_close':round(percentile(closes,0.05),2),'p95_close':round(percentile(closes,0.95),2),
            'avg_R':round(statistics.mean(returns),3),'r_at_target':(target-entry)/(entry-stop),
            'bands':bands,'band_paths':len(paths),'sample_paths':paths[:160],'hist':{'lo':low,'hi':high,'bins':bins},
            'model_note':'Black-Scholes with constant IV and configured rate/dividend yield. IV changes, skew, gaps, spread, fees and exercise charges are not modelled. Bar extremes use end-of-bar time; intrabar order is unknown and stop wins ties.'}


def option_history(sessions, underlying_history, plan, last):
    """Reprice historical underlying triggers at the same moneyness and maturity."""
    trades=[]
    by_day=dict(sessions)
    source_start=now_ist(plan['date']+'T'+plan['entry_time_24'])
    expiry=now_ist(plan['contract']['expiry']+'T'+plan['option_model']['expiry_time'])
    maturity=(expiry-source_start).total_seconds()/(365*86400)
    model=plan['option_model']
    for trigger in underlying_history['trades']:
        bars=by_day[trigger['date']]
        hh,mm=trigger['time'].split(' ')[0].split(':')
        hour=int(hh)%12+(12 if 'PM' in trigger['time'] else 0)
        slot=(hour*60+int(mm)-(9*60+15))//5-1
        strike=trigger['entry']*plan['contract']['strike']/plan['underlying_entry']
        price=lambda spot,years:black_scholes(spot,strike,max(0,years),model['risk_free_rate'],model['iv'],plan['contract']['kind'],model['dividend_yield'])
        entry=price(trigger['entry'],maturity)
        if entry<=0:continue
        stop=entry*plan['stop']/plan['entry'];target=entry*plan['target']/plan['entry']
        outcome=None;end=entry
        for index in range(slot+1,last+1):
            bar=bars[index];years=maturity-(index-slot)*300/(365*86400)
            values=[price(bar[key],years) for key in ('h','l','c')]
            end=values[-1]
            if outcome is None:
                outcome='stop' if min(values)<=stop else 'target' if max(values)>=target else None
        outcome=outcome or 'close'
        risk=entry-stop
        value=-1 if outcome=='stop' else (target-entry)/risk if outcome=='target' else (end-entry)/risk
        trades.append({'date':trigger['date'],'time':trigger['time'],'entry':entry,'stop':stop,'target':target,'outcome':outcome,'R':value})
    return {'sessions':len(sessions),'triggered':len(trades),'trades':trades,'target':sum(t['outcome']=='target' for t in trades),
            'stop':sum(t['outcome']=='stop' for t in trades),'close':sum(t['outcome']=='close' for t in trades),
            'avg_R':statistics.mean(t['R'] for t in trades) if trades else None,'rule':underlying_history['rule'],
            'note':'Real underlying history, modelled option premiums at constant relative moneyness and time to expiry. Not historical option-chain fills.'}
