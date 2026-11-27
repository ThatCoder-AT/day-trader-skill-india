"""Broker-agnostic approved tickets and a Kite connector adapter."""
import datetime as dt
import json
import os
import urllib.request

from market import fresh, now_ist, number
from trading import check_order, context_fingerprint, fingerprint


def startup_note(cfg, day):
    rules = cfg['retail_api_rules']
    fresh(rules, day, rules['max_age_days'])
    return ('SEBI retail API/algo framework: ' + rules['note'] + ' Reviewed ' + rules['last_updated'] + '. Source: ' + rules['source_url'])


def kite_payload(order):
    if order.get('type') != 'limit':
        raise ValueError('adapter requires an explicit limit price')
    contract = order.get('contract', {})
    symbol = order['symbol'].split(':')[-1]
    exchange = contract.get('broker_exchange', order.get('exchange', 'NSE'))
    if exchange not in ('NSE', 'BSE', 'NFO', 'BFO'):
        raise ValueError('unsupported broker exchange')
    qty = number(order['qty'], 'quantity', positive=True)
    if not qty.is_integer():
        raise ValueError('adapter requires whole units')
    return {'variety': 'regular', 'exchange': exchange, 'tradingsymbol': symbol,
            'transaction_type': order['side'].upper(), 'quantity': int(qty),
            'product': order['product'], 'order_type': 'LIMIT', 'price': order['entry'],
            'validity': 'DAY', 'tag': fingerprint(order)[:20]}


def connector_payload(order, cfg):
    adapter = cfg['broker']['adapter']
    if adapter == 'kite':
        return kite_payload(order)
    if adapter == 'generic':
        return dict(order)
    raise ValueError('unconfigured adapter')


def margin_request(order):
    payload = kite_payload(order)
    payload.pop('tag')
    payload.pop('validity')
    payload['trigger_price'] = 0
    return [payload]


def fetch_margin(order):
    """Read-only margin calculation; token remains in the environment."""
    token = os.environ.get('KITE_ACCESS_TOKEN')
    key = os.environ.get('KITE_API_KEY')
    if not token or not key:
        raise ValueError('set broker credentials in environment for the margin API')
    req = urllib.request.Request('https://api.kite.trade/margins/orders',
          data=json.dumps(margin_request(order)).encode(), method='POST',
          headers={'Authorization': 'token ' + key + ':' + token, 'X-Kite-Version': '3', 'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=20) as response:
        doc = json.load(response)
    if doc.get('status') != 'success' or len(doc['data']) != 1:
        raise ValueError('broker did not return one margin calculation')
    return {'total_inr': number(doc['data'][0]['total'], 'margin', positive=True), 'method': 'broker_api',
            'last_updated': now_ist().isoformat(), 'source_url': 'https://api.kite.trade/margins/orders',
            'scope': margin_request(order)}


def prepare(order, cfg, portfolio, controls, state, risk, typed_reply, now):
    now = now_ist(now)
    startup_note(cfg, now.date())
    if typed_reply.strip().lower() != 'yes':
        raise ValueError('type exactly yes for this displayed ticket')
    if risk.get('context') != context_fingerprint(cfg, portfolio, controls, state):
        raise ValueError('risk context changed; rerun risk')
    approved = next((r for r in risk.get('results', []) if r['fingerprint'] == fingerprint(order) and r['status'] == 'PASS'), None)
    if not approved:
        raise ValueError('this exact ticket has not passed risk')
    elapsed = (now - now_ist(approved['checked_at'])).total_seconds()
    if not 0 <= elapsed <= cfg['approval_ttl_seconds']:
        raise ValueError('risk approval expired')
    current = check_order(order, cfg, portfolio, controls, state, now)
    if current['status'] != 'PASS':
        raise ValueError('; '.join(current['reasons']))
    if any(r.get('fingerprint') == fingerprint(order) for r in state.get('records', [])):
        raise ValueError('ticket already recorded; reconcile broker status before retrying')
    adapter = cfg['broker']['adapter']
    return {'fingerprint': fingerprint(order), 'order': order, 'typed_reply': typed_reply,
            'approved_at': now.isoformat(), 'context': risk['context'], 'paper': cfg['paper'],
            'adapter': adapter, 'payload': connector_payload(order, cfg),
            'status': 'awaiting_connector_allow', 'max_loss_inr': current['economics']['max_loss_inr'],
            'warning': 'Entry-only ticket. Stops/targets are plans, not exchange bracket orders. Configure and approve protective exits separately.'}


def execute(prepared, cfg, portfolio, controls, state, risk, connector_allow, now, connector=None):
    if connector_allow is not True:
        raise ValueError('connector Allow is required; Deny submits nothing')
    now = now_ist(now)
    if not 0 <= (now - now_ist(prepared['approved_at'])).total_seconds() <= cfg['approval_ttl_seconds']:
        raise ValueError('typed approval expired')
    current = prepare(prepared['order'], cfg, portfolio, controls, state, risk, prepared['typed_reply'], now)
    if any(current[field] != prepared[field] for field in ('payload', 'fingerprint', 'paper', 'adapter', 'context')):
        raise ValueError('ticket changed after approval')
    if current['paper']:
        response = {'status': 'paper_filled', 'order_id': 'paper-' + prepared['fingerprint'][:20],
                    'fill_price': prepared['order']['entry'], 'note': 'Simulated limit fill; no live order sent.'}
    else:
        if connector is None:
            raise ValueError('live connector is not connected; no order sent')
        if cfg['broker'].get('requires_approval') is not True:
            raise ValueError('live connector must be configured to require approval')
        response = connector(current['payload'])
        if not response.get('order_id'):
            raise ValueError('unknown submission outcome; reconcile with broker before any retry')
        response = dict(response, status='submitted')
    return {**current, **response, 'date': now.date().isoformat(), 'connector_allow': True}
