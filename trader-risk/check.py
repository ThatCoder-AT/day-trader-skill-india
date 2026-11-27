"""PASS/BLOCK gate, including current exchange controls and transaction costs."""
import argparse
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from market import config, read_json, write_json
from trading import check_batch


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--orders', default='trader/orders.json')
    parser.add_argument('--config', default='trader/config.json')
    parser.add_argument('--portfolio', default='trader/portfolio.json')
    parser.add_argument('--controls', default='trader/market-controls.json')
    parser.add_argument('--state', default='trader/state/broker.json')
    parser.add_argument('--out', default='trader/state/risk.json')
    parser.add_argument('--no-write', action='store_true')
    parser.add_argument('--json', action='store_true')
    parser.add_argument('--now')
    args = parser.parse_args(argv)
    try:
        state = read_json(args.state) if Path(args.state).exists() else {'records': []}
        orders = read_json(args.orders)['orders']
        if not orders:
            raise ValueError('empty order batch')
        result = check_batch(orders, config(args.config), read_json(args.portfolio), read_json(args.controls), state, args.now)
        if not args.no_write:
            write_json(args.out, result)
        print(json.dumps(result, indent=2))
        return int(any(r['status'] != 'PASS' for r in result['results']))
    except (ValueError, OSError, KeyError, TypeError) as error:
        print('BLOCK: ' + str(error), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
