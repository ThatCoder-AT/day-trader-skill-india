"""Size an Indian day-trade plan in whole shares or contract lots."""
import argparse
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from market import config, read_json, now_ist, utf8_console, write_json
from trading import size_trade, economics


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan', default='trader/plan.json')
    parser.add_argument('--config', default='trader/config.json')
    parser.add_argument('--portfolio', default='trader/portfolio.json')
    parser.add_argument('--controls', default='trader/market-controls.json')
    parser.add_argument('--now')
    parser.add_argument('--margin-api', action='store_true', help='confirm the sized order with the read-only Kite margin calculation')
    parser.add_argument('--write', nargs='?', const='trader/orders.json')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args(argv)
    try:
        cfg, account, controls = config(args.config), read_json(args.portfolio), read_json(args.controls)
        order = size_trade(read_json(args.plan), cfg, account, controls, args.now)
        if args.margin_api and order['margin_source'] in ('user_estimate','broker_api'):
            from broker import fetch_margin
            order['broker_margin'] = fetch_margin(order)
            order.update(economics(order, order['qty'], cfg, controls, now_ist(args.now).date()))
            if order['capital_required_inr'] > min(account['cash_inr'], cfg['budget'] * (1 - cfg['cash_buffer_pct'] / 100)):
                raise ValueError('exact broker margin exceeds available cash')
        doc = {'orders': [order], 'created_by': 'trader-budget', 'as_of': now_ist(args.now).isoformat()}
        if args.write:
            write_json(args.write, doc)
        print(json.dumps(doc, indent=2, ensure_ascii=False))
        return 0
    except (ValueError, OSError, KeyError, TypeError) as error:
        print('Sizing refused: ' + str(error), file=sys.stderr)
        return 1


if __name__ == '__main__':
    utf8_console()
    sys.exit(main())
