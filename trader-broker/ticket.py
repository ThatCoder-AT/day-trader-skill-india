"""Show tickets, record typed approval, then require connector Allow."""
import argparse
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from broker import prepare, execute, startup_note, connector_payload
from market import config, now_ist, read_json, write_json
from trading import fingerprint, flatten_order


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['show', 'approve', 'paper-fill', 'flatten'])
    parser.add_argument('--symbol')
    parser.add_argument('--limit', type=float)
    parser.add_argument('--index', type=int, default=1)
    parser.add_argument('--reply')
    parser.add_argument('--connector-allow', action='store_true')
    parser.add_argument('--config', default='trader/config.json')
    parser.add_argument('--orders', default='trader/orders.json')
    parser.add_argument('--portfolio', default='trader/portfolio.json')
    parser.add_argument('--controls', default='trader/market-controls.json')
    parser.add_argument('--risk', default='trader/state/risk.json')
    parser.add_argument('--state', default='trader/state/broker.json')
    parser.add_argument('--approval', default='trader/state/approval.json')
    parser.add_argument('--now')
    args = parser.parse_args(argv)
    try:
        cfg = config(args.config)
        print(startup_note(cfg, now_ist(args.now).date()), file=sys.stderr)
        if args.command == 'flatten':
            if not args.symbol or args.limit is None:
                raise ValueError('flatten requires --symbol and --limit')
            if Path(args.orders).exists():
                raise ValueError('choose an unused --orders path to preserve the existing ticket file')
            ticket = flatten_order(args.symbol.upper(), args.limit, cfg, read_json(args.portfolio), read_json(args.controls), args.now)
            write_json(args.orders, {'orders':[ticket]})
            print(json.dumps({'ticket':ticket,'next':'Run risk for this exact position-reducing ticket.'}, indent=2))
            return 0
        orders = read_json(args.orders)['orders']
        if args.index < 1 or args.index > len(orders):
            raise ValueError('invalid ticket index')
        order = orders[args.index - 1]
        if args.command == 'show':
            print(json.dumps({'ticket': order, 'fingerprint': fingerprint(order), 'payload': connector_payload(order, cfg), 'next': 'Read the exact ticket, type yes, then approve the connector Allow/Deny card.'}, indent=2))
            return 0
        portfolio, controls, risk = read_json(args.portfolio), read_json(args.controls), read_json(args.risk)
        state = read_json(args.state) if Path(args.state).exists() else {'records': []}
        if args.command == 'approve':
            approved = prepare(order, cfg, portfolio, controls, state, risk, args.reply or '', args.now)
            write_json(args.approval, approved)
            print(json.dumps(approved, indent=2))
        else:
            if not cfg['paper']:
                raise ValueError('paper-fill cannot route a live ticket')
            approved = read_json(args.approval)
            if approved['fingerprint'] != fingerprint(order):
                raise ValueError('selected ticket changed')
            record = execute(approved, cfg, portfolio, controls, state, risk, args.connector_allow, args.now)
            state.setdefault('records', []).append(record)
            write_json(args.state, state)
            print(json.dumps(record, indent=2))
        return 0
    except (ValueError, OSError, KeyError, TypeError) as error:
        print('Ticket refused: ' + str(error), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
