import copy
import datetime as dt
import importlib.util
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import market
import instruments
import derivatives
import costs
import trading
import broker

FIX = ROOT / 'tests/fixtures'
NOW = '2026-11-27T10:00:00+05:30'
DAY = dt.date(2026, 11, 27)


def module(skill, name):
    spec = importlib.util.spec_from_file_location(name, ROOT / ('trader-' + skill) / (name + '.py'))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


def inputs():
    cfg = market.read_json(ROOT / 'config.example.json')
    cfg['broker_square_off'] = '15:25'
    cfg['cost_model'].update(last_updated=DAY.isoformat(), source_url='https://www.nseindia.com/')
    for profile in cfg['cost_model']['profiles'].values():
        profile.update({key: 0 for key in profile})
        profile.update(brokerage_rate=0.0001, brokerage_cap_per_order=10, gst_rate=0.18)
    portfolio = {'last_updated':DAY.isoformat(),'source_url':'https://api.kite.trade/portfolio/positions',
                 'cash_inr':100000,'equity_inr':100000,'margin_used_inr':0,'positions':{},'realised_today_inr':0}
    item = {'symbol':'RELIANCE','exchange':'NSE','series':'EQ','segment':'cash','lot_size':1,'tick':0.05,'freeze_qty':10000,
            'lower_band':900,'upper_band':1200,'circuit_locked':False,'surveillance':'clear','average_turnover_inr':100000000,
            'quote':{'price':1000,'as_of':NOW}, 'margin':{'per_lot':1000,'last_updated':DAY.isoformat(), 'source_url':'https://api.kite.trade/margins/orders','method':'user_estimate'}}
    controls = {'last_updated':DAY.isoformat(),'source_url':'https://www.nseindia.com/', 'ban_list':[], 'instruments':{'RELIANCE':item}}
    plan = {'symbol':'RELIANCE','segment':'cash','product':'MIS','side':'buy','entry':1000,'stop':990,'target':1020,'flat_by':'15:15'}
    return cfg, portfolio, controls, plan


class Base(unittest.TestCase):
    def setUp(self):
        data = tempfile.TemporaryDirectory()
        self.addCleanup(data.cleanup)
        self.calendar = Path(data.name) / 'calendar.json'
        self.calendar.write_text(json.dumps({'last_updated':'2026-11-27','source_url':'https://www.nseindia.com/',
            'valid_from':'2026-01-01','valid_to':'2026-12-31','holidays':{'2026-01-26':'Republic Day'},'sessions':{}}),encoding='utf-8')
        real_now = market.now_ist
        clock = patch.object(market, 'now_ist', side_effect=lambda value=None:real_now(NOW if value is None else value))
        clock.start()
        self.addCleanup(clock.stop)
        self.env = patch.dict(os.environ, {'INDIA_CALENDAR':str(self.calendar), 'INDIA_LISTINGS':str(FIX / 'listings.json')})
        self.env.start()
        self.addCleanup(self.env.stop)


class CalendarTests(Base):
    def test_timezone_and_holiday(self):
        self.assertEqual(market.to_ist(dt.datetime(2026, 11, 27, 3, 45)), dt.datetime(2026, 11, 27, 9, 15))
        self.assertEqual(market.ist_to_utc(dt.datetime(2026, 11, 27, 9, 15)), dt.datetime(2026, 11, 27, 3, 45))
        self.assertIsNone(market.session(dt.date(2026, 11, 28)))
        doc = market.read_json(self.calendar)
        holiday = dt.date.fromisoformat(next(iter(doc['holidays'])))
        doc['last_updated'] = '2026-01-01'
        self.assertIsNone(market.session(holiday, doc))

    def test_special_session_overrides_weekend(self):
        doc = {'last_updated':'2026-11-27','source_url':'https://www.nseindia.com/','sessions':{'2026-11-28':[['18:00','19:00']]}}
        self.assertEqual(market.session(dt.date(2026, 11, 28), doc), (dt.time(18), dt.time(19)))
        with self.assertRaises(ValueError):
            market.session(dt.date(2026, 11, 30), doc)

    def test_flat_before_broker(self):
        cfg = inputs()[0]
        cfg['broker_square_off'] = '15:10'
        with self.assertRaises(ValueError):
            market.flat_time(DAY, cfg)


class ContractTests(Base):
    def master(self):
        rules = {'last_updated':DAY.isoformat(),'source_url':'https://www.nseindia.com/','index_underlyings':['NIFTY'],'freeze_qty':{}}
        csv = ('instrument_token,exchange_token,tradingsymbol,name,expiry,strike,tick_size,lot_size,instrument_type,exchange\n'
               '111,11,NIFTYTEST1,NIFTY,2026-12-03,0,0.1,40,FUT,NFO\n'
               '222,22,NIFTYTEST2,NIFTY,2026-12-30,0,0.1,40,FUT,NFO\n')
        return instruments.parse_dump(csv, rules, DAY)

    def test_expiry_comes_from_master(self):
        master = self.master()
        actual = instruments.resolve_contract(master, 'NIFTY', 'FUT', DAY)
        self.assertEqual(actual['expiry'], min(r['expiry'] for r in master['instruments'] if r['underlying']=='NIFTY' and r['kind']=='FUT'))
        self.assertIsNone(actual['freeze_qty'])
        with self.assertRaises(ValueError):
            instruments.resolve_contract(master, 'NIFTY', 'FUT', DAY, expiry='2026-11-29')

    def test_stale_master(self):
        master = self.master()
        with self.assertRaises(ValueError):
            instruments.resolve_contract(master, 'NIFTY', 'FUT', DAY + dt.timedelta(days=1))

    def test_oi_and_chain(self):
        self.assertEqual(instruments.oi_buildup(1, 1), 'long buildup')
        self.assertEqual(instruments.oi_buildup(-1, 1), 'short buildup')
        self.assertEqual(instruments.oi_buildup(-1, -1), 'long unwinding')
        self.assertEqual(instruments.oi_buildup(1, -1), 'short covering')
        rows = [{'kind':k,'expiry':'2026-12-01','strike':100,'bid':10,'ask':10.1,'oi':100,'volume':20,'delta':d} for k,d in [('CE',0.5),('PE',-0.5)]]
        result = instruments.chain_summary(rows, 100)
        self.assertEqual(result['pcr'], 1)
        self.assertEqual(result['selected']['kind'], 'CE')


class ModelTests(Base):
    def test_parity_and_decay(self):
        call = derivatives.black_scholes(100,100,1,0.05,0.2)
        put = derivatives.black_scholes(100,100,1,0.05,0.2,'PE')
        self.assertAlmostEqual(call, 10.45058357, places=6)
        self.assertAlmostEqual(call-put, 100-100*math.exp(-0.05), places=8)
        prices = derivatives.reprice_path([100]*3, '2026-11-27T15:20', '2026-11-27T15:30',100,0.2,0.05,'CE')
        self.assertGreater(prices[0], prices[1])
        self.assertEqual(prices[-1], 0)

    def test_invalid_models(self):
        for spot in (float('nan'), -1, float('inf')):
            with self.assertRaises(ValueError):
                derivatives.black_scholes(spot,100,1,0.05,0.2)


class TradingTests(Base):
    def test_position_reducing_exit_after_entry_cutoff(self):
        cfg, account, controls, _ = inputs()
        account['positions']['RELIANCE'] = {'qty':10,'exchange':'NSE','product':'MIS'}
        when = '2026-11-27 15:16'
        ticket = trading.flatten_order('RELIANCE', 1000, cfg, account, controls, when)
        result = trading.check_order(ticket, cfg, account, controls, {}, when)
        self.assertEqual(result['status'], 'PASS', result['reasons'])
        ticket['qty'] = 11
        self.assertEqual(trading.check_order(ticket, cfg, account, controls, {}, when)['status'], 'BLOCK')

    def test_cash_sizing_costs_and_risk(self):
        cfg, account, controls, plan = inputs()
        order = trading.size_trade(plan,cfg,account,controls,NOW)
        self.assertEqual(order['qty'],30)
        cost = costs.round_trip(1000,1020,30,cfg,'cash','MIS',DAY)
        self.assertAlmostEqual(cost['total'],7.15)
        result = trading.check_order(order,cfg,account,controls,{},NOW)
        self.assertEqual(result['status'],'PASS',result['reasons'])

    def test_lot_size_and_ban(self):
        cfg, account, controls, plan = inputs()
        contract = {'symbol':'RELIANCEFUT','underlying':'RELIANCE','segment':'stock_futures','exchange':'NSE','broker_exchange':'NFO','expiry':'2026-12-29','kind':'FUT','lot_size':7,'tick':0.05,'freeze_qty':70,'exchange_token':'fixture'}
        controls['instruments']['RELIANCEFUT'] = dict(controls['instruments']['RELIANCE'], **contract)
        plan.update(symbol='RELIANCEFUT',contract=contract,segment='stock_futures',product='NRML')
        order = trading.size_trade(plan,cfg,account,controls,NOW)
        self.assertEqual(order['qty']%7,0)
        controls['ban_list']=['RELIANCE']
        result = trading.check_order(order,cfg,account,controls,{},NOW)
        self.assertIn('underlying is in the F&O ban list',result['reasons'])

    def test_circuit_tick_stale_missing_and_cost_blocks(self):
        cfg, account, controls, plan = inputs()
        order = trading.size_trade(plan,cfg,account,controls,NOW)
        for edit in (lambda c: c['instruments']['RELIANCE'].update(circuit_locked=True),
                     lambda c: c['instruments']['RELIANCE'].update(tick=3),
                     lambda c: c.update(last_updated='2026-11-26'),
                     lambda c: c['instruments']['RELIANCE'].pop('freeze_qty')):
            changed = copy.deepcopy(controls);edit(changed)
            self.assertEqual(trading.check_order(order,cfg,account,changed,{},NOW)['status'],'BLOCK')
        cfg['cost_model']['profiles']['cash:MIS']['brokerage_flat_per_order']=10000
        self.assertEqual(trading.check_order(order,cfg,account,controls,{},NOW)['status'],'BLOCK')

    def test_batch_reserves_risk_and_cash(self):
        cfg, account, controls, plan = inputs()
        order = trading.size_trade(plan,cfg,account,controls,NOW)
        result = trading.check_batch([order,order],cfg,account,controls,{},NOW)
        self.assertEqual([r['status'] for r in result['results']],['PASS','BLOCK'])

    def test_broker_two_gates_and_changed_ticket(self):
        cfg, account, controls, plan = inputs()
        order = trading.size_trade(plan,cfg,account,controls,NOW)
        risk = trading.check_batch([order],cfg,account,controls,{},NOW)
        with self.assertRaises(ValueError):
            broker.prepare(order,cfg,account,controls,{},risk,'maybe',NOW)
        approved = broker.prepare(order,cfg,account,controls,{},risk,'yes',NOW)
        with self.assertRaises(ValueError):
            broker.execute(approved,cfg,account,controls,{},risk,False,NOW)
        result = broker.execute(approved,cfg,account,controls,{},risk,True,NOW)
        self.assertEqual(result['status'],'paper_filled')
        changed_mode = dict(approved,paper=False)
        with self.assertRaises(ValueError):
            broker.execute(changed_mode,cfg,account,controls,{},risk,True,NOW)
        approved['payload']['quantity'] += 1
        with self.assertRaises(ValueError):
            broker.execute(approved,cfg,account,controls,{},risk,True,NOW)


if __name__ == '__main__':
    unittest.main()
