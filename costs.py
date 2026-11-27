"""Editable round-trip charges. Rates are fractions, never percentages."""
from market import fresh, number


def round_trip(entry, exit_price, qty, cfg, segment, product, day, side='buy'):
    model = fresh(cfg['cost_model'], day, cfg['cost_model']['max_age_days'])
    profile = model['profiles'][segment + ':' + product]
    buy = number(entry, 'entry', positive=True) * number(qty, 'quantity', positive=True)
    sell = number(exit_price, 'exit', positive=True) * qty
    if side == 'sell':
        buy, sell = sell, buy
    turnover = buy + sell
    get = lambda key: number(profile[key], 'cost ' + key)
    cap = get('brokerage_cap_per_order')
    brokerage = sum(min(value * get('brokerage_rate'), cap) + get('brokerage_flat_per_order') for value in (buy, sell))
    transaction = turnover * get('exchange_rate')
    regulator = turnover * get('sebi_rate')
    tax = buy * get('stt_buy') + sell * get('stt_sell')
    ctt = buy * get('ctt_buy') + sell * get('ctt_sell')
    stamp = buy * get('stamp_buy') + sell * get('stamp_sell')
    dp = get('dp_per_sell')
    gst = (brokerage + transaction + regulator + dp) * get('gst_rate')
    parts = {'brokerage': brokerage, 'exchange': transaction, 'sebi': regulator, 'stt': tax,
             'ctt': ctt, 'stamp': stamp, 'dp': dp, 'gst': gst}
    return dict(parts, total=round(sum(parts.values()), 2), estimate=True, last_updated=model['last_updated'])
