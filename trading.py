"""Position sizing and pre-trade controls for cash and Indian derivatives."""
import datetime as dt
import hashlib
import json
import math
from decimal import Decimal

from costs import round_trip
from derivatives import expiry_warnings
from instruments import SEGMENTS
from market import flat_time, fresh, now_ist, number, session


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def context_fingerprint(cfg, portfolio, controls, state):
    return fingerprint({'config': cfg, 'portfolio': portfolio, 'controls': controls, 'state': state})


def contract_for(plan, controls):
    symbol = plan['symbol']
    item = controls['instruments'].get(symbol)
    if not item:
        raise ValueError('missing verified market controls for ' + symbol)
    segment = plan.get('segment', 'cash')
    if segment not in SEGMENTS or item.get('segment') != segment:
        raise ValueError('instrument segment disagrees with market controls')
    if item.get('exchange') not in ('NSE', 'BSE'):
        raise ValueError('instrument must trade on NSE or BSE')
    if plan.get('exchange', item['exchange']) != item['exchange'] or (':' in symbol and symbol.split(':', 1)[0] != item['exchange']):
        raise ValueError('ticket exchange disagrees with instrument controls')
    if segment != 'cash':
        contract = plan.get('contract', {})
        for field in ('symbol', 'underlying', 'expiry', 'kind', 'lot_size', 'tick', 'freeze_qty', 'exchange_token', 'segment', 'exchange', 'broker_exchange'):
            if field not in item or contract.get(field) != item[field]:
                raise ValueError('contract differs from current master: ' + field)
        if item['broker_exchange'] != {'NSE':'NFO','BSE':'BFO'}[item['exchange']]:
            raise ValueError('derivative routing exchange is inconsistent')
    return item


def economics(plan, qty, cfg, controls, day):
    segment, product = plan.get('segment', 'cash'), plan.get('product', 'MIS')
    entry = number(plan['entry'], 'entry', positive=True)
    stop = number(plan['stop'], 'stop', positive=True)
    target = number(plan['target'], 'target', positive=True)
    direction = 1 if plan.get('side', 'buy') == 'buy' else -1
    if direction * (entry - stop) <= 0 or direction * (target - entry) <= 0:
        raise ValueError('stop and target are on the wrong side')
    side = plan.get('side', 'buy')
    loss_cost = round_trip(entry, stop, qty, cfg, segment, product, day, side)['total']
    win_cost = round_trip(entry, target, qty, cfg, segment, product, day, side)['total']
    item = contract_for(plan, controls)
    lot = int(number(item['lot_size'], 'lot size', positive=True))
    if segment.endswith('options') and direction == 1:
        capital = entry * qty
        premium_at_risk = capital
        margin_source = 'premium paid; full premium can be lost'
    elif product == 'CNC':
        capital = entry * qty
        premium_at_risk = None
        margin_source = 'fully funded delivery'
    elif plan.get('broker_margin'):
        from broker import margin_request
        margin = fresh(plan['broker_margin'], day)
        if margin['scope'] != margin_request(dict(plan, qty=qty)) or margin['method'] != 'broker_api':
            raise ValueError('broker margin is for a different order')
        capital = number(margin['total_inr'],'exact broker margin',positive=True)
        premium_at_risk = None
        margin_source = 'broker_api'
    else:
        margin = item['margin']
        fresh(margin, day)
        capital = number(margin['per_lot'], 'margin per lot', positive=True) * qty / lot
        premium_at_risk = None
        margin_source = margin['method']
        if margin_source not in ('broker_api', 'user_estimate'):
            raise ValueError('margin method must be broker_api or user_estimate')
    return {'qty': qty, 'lots': qty // lot, 'capital_required_inr': capital,
            'margin_source': margin_source, 'premium_at_risk_inr': premium_at_risk,
            'max_loss_inr': abs(entry - stop) * qty + loss_cost,
            'net_reward_inr': abs(target - entry) * qty - win_cost,
            'round_trip_cost_inr': win_cost, 'notional_inr': entry * qty}


def size_trade(plan, cfg, portfolio, controls, now):
    now = now_ist(now)
    fresh(controls, now.date())
    fresh(portfolio, now.date())
    if plan.get('date', now.date().isoformat()) != now.date().isoformat():
        raise ValueError('the trade plan is for a different IST session')
    item = contract_for(plan, controls)
    lot = int(number(item['lot_size'], 'lot_size', positive=True))
    max_lots = int(number(cfg['max_lots'], 'max_lots', positive=True)) if plan.get('segment', 'cash') != 'cash' else int(number(cfg['max_cash_qty'], 'max_cash_qty', positive=True))
    budget = min(number(cfg['budget'], 'budget', positive=True), number(portfolio['equity_inr'], 'account equity', positive=True))
    available = min(number(portfolio['cash_inr'], 'cash'), budget * (1 - cfg['cash_buffer_pct'] / 100))
    best = None
    for count in range(1, max_lots + 1):
        sizing = economics(plan, lot * count, cfg, controls, now.date())
        if sizing['max_loss_inr'] > cfg['max_loss_per_trade_inr'] or sizing['capital_required_inr'] > available or sizing['notional_inr'] > cfg['max_order_inr'] or sizing['notional_inr'] > budget * cfg['max_position_pct'] / 100:
            break
        if sizing['net_reward_inr'] <= 0 or sizing['net_reward_inr'] / sizing['max_loss_inr'] < cfg['min_reward_risk']:
            continue
        best = sizing
    if best is None:
        raise ValueError('no whole lot/share fits budget, risk and transaction costs')
    return dict(plan, **best, currency='INR', exchange=item['exchange'], paper=cfg.get('paper', True), type='limit',
                limit_price=plan['entry'], created_at=now.isoformat(), date=now.date().isoformat())


def on_tick(price, tick):
    p, step = Decimal(str(price)), Decimal(str(tick))
    return step > 0 and p % step == 0


def check_reducing_order(order, item, portfolio, state, now):
    side = order['side']
    price = number(order['entry'], 'exit limit', positive=True)
    qty = number(order['qty'], 'exit quantity', positive=True)
    lot = number(item['lot_size'], 'lot size', positive=True)
    position = portfolio['positions'][order['symbol']]
    held = float(position['qty'])
    if side not in ('buy','sell') or (side == 'buy') != (held < 0) or qty > abs(held):
        raise ValueError('exit must reduce the verified signed position without reversing it')
    if (order['product'], order['exchange']) != (position['product'], position['exchange']):
        raise ValueError('exit product and exchange must match the position')
    if order['type'] != 'limit' or price != order.get('limit_price') or not qty.is_integer() or qty % lot:
        raise ValueError('exit needs exact limit and whole trading units')
    if qty > number(item['freeze_qty'], 'freeze quantity', positive=True) or not on_tick(price, item['tick']):
        raise ValueError('exit exceeds freeze quantity or is off tick')
    if not number(item['lower_band'], 'lower band') <= price <= number(item['upper_band'], 'upper band'):
        raise ValueError('exit limit is outside exchange price bands')
    span = session(now.date())
    if not span or not span[0] <= now.time().replace(tzinfo=None) < span[1]:
        raise ValueError('outside verified exchange session')
    existing = [r for r in state.get('records', []) if r.get('date') == now.date().isoformat() and r.get('status') in ('submitted','filled','paper_filled')]
    for record in existing:
        prior = record['order']
        if prior.get('intent') == 'exit' and prior['symbol'] == order['symbol'] and prior['side'] == side:
            raise ValueError('reconcile prior exit with broker before requesting another exit')
    return {'max_loss_inr':0,'capital_required_inr':0}


def flatten_order(symbol, limit, cfg, portfolio, controls, now):
    now = now_ist(now)
    position = portfolio['positions'][symbol]
    item = controls['instruments'][symbol]
    held = float(position['qty'])
    if not held.is_integer() or not held:
        raise ValueError('no verified whole-unit position to flatten')
    price = number(limit, 'exit limit', positive=True)
    order = {'symbol':symbol,'side':'sell' if held>0 else 'buy','qty':int(abs(held)),'intent':'exit',
             'product':position['product'],'exchange':position['exchange'],'type':'limit','entry':price,'limit_price':price,
             'segment':item['segment'],'currency':'INR','paper':cfg['paper'],'date':now.date().isoformat()}
    if item['segment'] != 'cash':
        order['contract'] = {key:item[key] for key in ('symbol', 'underlying', 'expiry', 'kind', 'lot_size', 'tick', 'freeze_qty', 'exchange_token', 'segment', 'exchange', 'broker_exchange')}
    return order


def check_order(order, cfg, portfolio, controls, state, now):
    now = now_ist(now)
    errors, warnings = [], []
    calc = None
    try:
        order_id = fingerprint(order)
    except (ValueError, TypeError):
        return {'status':'BLOCK','fingerprint':None,'reasons':['order must be finite JSON'],
                'warnings':[],'economics':None,'checked_at':now.isoformat()}
    try:
        day = now.date()
        fresh(controls, day)
        fresh(portfolio, day)
        if order.get('currency') != 'INR' or order.get('date') != day.isoformat():
            raise ValueError('order currency/date must match INR and today in IST')
        if type(order.get('paper')) is not bool or order['paper'] != cfg.get('paper', True):
            raise ValueError('order and config paper mode must agree')
        segment = order.get('segment', 'cash')
        if segment not in cfg['segments']:
            raise ValueError('segment is disabled')
        if cfg['segments'][segment].get('paper_only', True) and not order['paper']:
            errors.append('segment is paper-only')
        item = contract_for(order, controls)
        if order.get('exchange') != item['exchange']:
            errors.append('ticket must name the verified exchange explicitly')
        if order.get('intent') == 'exit':
            calc = check_reducing_order(order, item, portfolio, state, now)
            warnings.append('Position-reducing exit. Price bands can prevent a fill. Verify broker position after execution.')
            return {'status':'BLOCK' if errors else 'PASS','fingerprint':order_id,'reasons':errors,
                    'warnings':warnings,'economics':calc,'checked_at':now.isoformat()}
        qty = number(order['qty'], 'qty', positive=True)
        lot = number(item['lot_size'], 'lot size', positive=True)
        freeze = number(item['freeze_qty'], 'freeze quantity', positive=True)
        if not qty.is_integer() or not lot.is_integer() or qty % lot:
            errors.append('quantity must be whole lots/shares')
        if qty > freeze:
            errors.append('quantity exceeds freeze quantity; create separately approved tickets')
        if segment != 'cash' and qty / lot > cfg['max_lots']:
            errors.append('max lots exceeded')
        side = order.get('side', 'buy')
        if side not in ('buy', 'sell') or order.get('type') != 'limit':
            raise ValueError('only explicit buy/sell limit tickets are supported')
        if order.get('limit_price') != order['entry']:
            errors.append('limit price differs from approved risk entry')
        product = order.get('product', 'MIS')
        if product not in ('MIS', 'CNC', 'NRML') or (segment == 'cash' and product == 'NRML') or (segment != 'cash' and product == 'CNC'):
            errors.append('invalid segment/product combination')
        if side == 'sell':
            if segment.endswith('options') and not cfg.get('allow_naked_option_selling', False):
                errors.append('naked option selling is disabled')
            elif not cfg.get('allow_short', False):
                errors.append('short selling is disabled')
        span = session(day)
        if not span or not span[0] <= now.time().replace(tzinfo=None) < span[1]:
            errors.append('outside verified exchange session')
        flat = flat_time(day, cfg)
        if order.get('flat_by') != flat.strftime('%H:%M'):
            errors.append('order flat-by differs from configured session time')
        if not cfg['no_entries_before'] <= now.strftime('%H:%M') < min(cfg['no_entries_after'], flat.strftime('%H:%M')):
            errors.append('outside entry window')
        quote = item['quote']
        stamp = now_ist(quote['as_of'])
        if not 0 <= (now - stamp).total_seconds() <= cfg['max_quote_age_seconds']:
            errors.append('quote is stale or future dated')
        last = number(quote['price'], 'quote price', positive=True)
        lower = number(item['lower_band'], 'lower price band')
        upper = number(item['upper_band'], 'upper price band', positive=True)
        if lower >= upper or last <= lower or last >= upper or item.get('circuit_locked') is not False:
            errors.append('locked circuit or unverified circuit status; stop may not fill')
        for field in ('entry', 'stop', 'target'):
            price = number(order[field], field, positive=True)
            if not lower < price < upper:
                errors.append(field + ' is outside executable price bands')
            if not on_tick(price, number(item['tick'], 'tick', positive=True)):
                errors.append(field + ' is off the current price tick')
        if item.get('surveillance') != 'clear':
            errors.append('surveillance status is restricted or unknown')
        if segment == 'cash' and item.get('series') != 'EQ':
            errors.append('intraday universe requires EQ series')
        if number(item['average_turnover_inr'], 'average turnover') < cfg['min_average_turnover_inr']:
            errors.append('average turnover below liquidity floor')
        underlying = item.get('underlying', order['symbol'])
        if segment.startswith('stock_') and underlying in controls['ban_list']:
            errors.append('underlying is in the F&O ban list')
        if order['symbol'] in cfg.get('blocked', []):
            errors.append('instrument is blocked in config')
        if segment != 'cash':
            warnings += expiry_warnings(item, day, cfg['expiry_warning_days'])
            if item['expiry'] == day.isoformat() and not cfg['allow_expiry_day']:
                errors.append('expiry-day entries disabled')
        calc = economics(order, qty, cfg, controls, day)
        if calc['max_loss_inr'] > cfg['max_loss_per_trade_inr']:
            errors.append('max loss per trade exceeded')
        if calc['net_reward_inr'] <= 0 or calc['net_reward_inr'] / calc['max_loss_inr'] < cfg['min_reward_risk']:
            errors.append('reward after transaction costs is insufficient')
        budget = min(number(cfg['budget'], 'budget', positive=True), number(portfolio['equity_inr'], 'equity', positive=True))
        if not cfg['min_order_inr'] <= calc['notional_inr'] <= cfg['max_order_inr']:
            errors.append('order notional outside configured limits')
        held = portfolio.get('positions', {}).get(order['symbol'], {})
        if calc['notional_inr'] + held.get('notional_inr', 0) > budget * cfg['max_position_pct'] / 100:
            errors.append('position concentration limit exceeded')
        if calc['capital_required_inr'] > min(portfolio['cash_inr'], budget * (1 - cfg['cash_buffer_pct'] / 100)):
            errors.append('insufficient cash after buffer')
        if (calc['capital_required_inr'] + number(portfolio['margin_used_inr'], 'margin used')) / budget > cfg['max_margin_utilisation']:
            errors.append('margin utilisation cap exceeded')
        exposure = abs(number(item.get('underlying_price', last), 'underlying price', positive=True) * qty * float(item.get('delta', 1)))
        if not math.isfinite(exposure) or exposure + abs(portfolio.get('delta_exposure_inr', 0)) > cfg['max_delta_exposure_inr']:
            errors.append('delta exposure cap exceeded')
        records = [r for r in state.get('records', []) if r.get('date') == day.isoformat() and r.get('status') in ('submitted', 'filled', 'paper_filled')]
        if len(records) >= cfg['max_trades_per_day'] or len(records) >= cfg['max_orders_per_day']:
            errors.append('daily trade/order count reached')
        if any(r['order']['symbol'] == order['symbol'] and r['order']['side'] == side for r in records):
            errors.append('duplicate symbol/side already submitted today')
        reserved = sum(number(r.get('max_loss_inr', 0), 'reserved risk') for r in records)
        realised_loss = max(0, -float(portfolio.get('realised_today_inr', 0)))
        if reserved + realised_loss + calc['max_loss_inr'] > cfg['max_daily_loss_inr']:
            errors.append('daily loss budget exhausted')
        if 'user_estimate' in calc['margin_source']:
            warnings.append('Margin is a user estimate; obtain current broker margin before live use.')
            if not order['paper']:
                errors.append('live derivatives/intraday require a broker margin response')
    except (ValueError, KeyError, TypeError, OSError, OverflowError) as exc:
        errors.append('missing or invalid required data: ' + str(exc))
    return {'status': 'BLOCK' if errors else 'PASS', 'fingerprint': order_id, 'reasons': errors,
            'warnings': warnings, 'economics': calc, 'checked_at': now.isoformat()}


def check_batch(orders, cfg, portfolio, controls, state, now):
    account = json.loads(json.dumps(portfolio))
    ledger = json.loads(json.dumps(state))
    results = []
    for order in orders:
        result = check_order(order, cfg, account, controls, ledger, now)
        results.append(result)
        if result['status'] == 'PASS':
            calc = result['economics']
            account['cash_inr'] -= calc['capital_required_inr']
            account['margin_used_inr'] += calc['capital_required_inr']
            ledger.setdefault('records', []).append({'date': now_ist(now).date().isoformat(), 'status': 'submitted', 'order': order, 'max_loss_inr': calc['max_loss_inr']})
    return {'checked_at': now_ist(now).isoformat(), 'context': context_fingerprint(cfg, portfolio, controls, state), 'results': results}
