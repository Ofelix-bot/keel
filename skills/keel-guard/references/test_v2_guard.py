import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "scripts"))

import v1_summary  # noqa: E402
import v1_tick  # noqa: E402
import v2_guard  # noqa: E402
import v2_tools  # noqa: E402

DAY = "2026-11-19"
T0932 = "2026-11-19T14:32:07Z"
T0945 = "2026-11-19T14:45:07Z"
T1002 = "2026-11-19T15:02:07Z"
T1032 = "2026-11-19T15:32:07Z"
T1432 = "2026-11-19T19:32:07Z"
T1502 = "2026-11-19T20:02:07Z"
T1532 = "2026-11-19T20:32:07Z"
T1547 = "2026-11-19T20:47:07Z"
T1602 = "2026-11-19T21:02:07Z"

SPY_PUT = "US.SPY261119P730000"   # expires on the trade date
SPY_CALL = "US.SPY261120C735000"  # expires the next day


def ms(now):
    return int(datetime.strptime(now, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp() * 1000)


def quote(symbol, bid, ask, now, last=None, cap="2000000000000", age=5, status="NORMAL", suspension=False):
    row = {"symbol": symbol, "bid": str(bid), "ask": str(ask), "last": str(last if last is not None else bid),
           "open": str(bid), "prev_close": str(bid), "update_time": ms(now) - age * 1000,
           "sec_status": status, "suspension": suspension}
    if cap is not None:
        row["market_cap"] = cap
    return row


def position(code, qty, cost, cur=None):
    return {"code": code, "qty": str(qty), "buy_avg_price": str(cost), "cur_price": str(cur if cur is not None else cost)}


def order(order_id, code, side, qty, price, status=2, cum=0, text="V2 TP 1002-1", when="2026-11-19 10:03:00", fill=None):
    return {"order_id": order_id, "code": code, "order_side": side, "qty": str(qty), "price": str(price), "status": status,
            "cum_qty": str(cum), "avg_fill_price": str(fill if fill is not None else (price if cum else 0)),
            "create_time": when, "text": text}


class Desk:
    """A temporary drive with helpers that drive the guard the way the prompt does."""

    def __init__(self, case):
        self.case = case
        tmp = tempfile.TemporaryDirectory()
        case.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "v1"
        self.root.mkdir()
        self.config = Path(tmp.name) / "config.json"
        self.config.write_text(json.dumps({"accounts": {"COMPETITION": "COMP-ACCT"}, "v2": {"option_premium_per_trade_pct": "0.05", "option_premium_total_pct": "0.10", "day_gain_lock_pct": "0.04"}}), encoding="utf-8")  # the limit tests were written for these values; the live DEFAULTS are checked in test_settings
        self.calendar = PROJECT_ROOT / "data" / "calendar.json"

    def call(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = v2_guard.main(argv)
        return code, out.getvalue(), err.getvalue()

    def begin(self, now, source="AGENT", rehearsal=False):
        argv = ["begin", "--now", now, "--source", source, "--root", str(self.root), "--config", str(self.config), "--calendar", str(self.calendar)]
        if rehearsal:
            argv.append("--rehearsal")
        code, out, _ = self.call(argv)
        self.case.assertEqual(code, 0, out)
        run = Path(next(line for line in out.splitlines() if line.startswith("RUN ")).split(" ", 1)[1])
        return run, out

    def captures(self, run, now, positions=(), orders=(), quotes=(), cash="100000", nav="100000", sub="captures", account="COMP-ACCT", power=None,
                 mv=None):
        folder = run / sub
        folder.mkdir(parents=True, exist_ok=True)
        if account is not None:
            (folder / "account.json").write_text(json.dumps({"account_id": account, "trade_env": "SIMULATE"}), encoding="utf-8")
        # mv: by default what makes total_asset = balance + mv (as the broker reports it); a test passes its own to model a slip
        cash_row = {"balance": str(cash), "mv": str(Decimal(str(nav)) - Decimal(str(cash))) if mv is None else str(mv), "total_asset": str(nav)}
        if mv == "omit":
            del cash_row["mv"]
        if power is not None:
            cash_row["max_power_long"] = str(power)
        (folder / "cash.json").write_text(json.dumps(cash_row), encoding="utf-8")
        (folder / "positions.json").write_text(json.dumps({"positions": list(positions)}), encoding="utf-8")
        (folder / "orders.json").write_text(json.dumps({"orders": list(orders)}), encoding="utf-8")
        (folder / "quotes.json").write_text(json.dumps({"quotes": list(quotes)}), encoding="utf-8")

    def check(self, run, now, actions=None, source="AGENT", plan=None):
        if plan is None and actions is not None:
            plan = {"source": source, "view": "test", "journal": ["line one"], "actions": actions}
        if plan is not None:
            (run / "plan.json").write_text(plan if isinstance(plan, str) else json.dumps(plan), encoding="utf-8")
        code, out, err = self.call(["check", "--now", now, "--run", str(run)])
        approved = None
        if (run / "approved.json").exists():
            approved = json.loads((run / "approved.json").read_text(encoding="utf-8"))
        return code, out + err, approved

    def fire(self, now, actions=None, source="AGENT", **captures):
        run, _ = self.begin(now, source)
        self.captures(run, now, **captures)
        code, out, approved = self.check(run, now, actions, source)
        lock = self.root / "state-v2" / "placement.lock"
        if lock.exists():  # the test's other fires stand for later, separate runs
            lock.unlink()
        return run, code, out, approved

    def status(self, run):
        return (run / "status.txt").read_text(encoding="utf-8").strip()


def codes(approved):
    return [item["code"] for item in approved["rejected"]]


def submit(approved, symbol=None):
    rows = [item for item in approved["submit"] if symbol is None or item["symbol"] == symbol]
    return rows


class GuardCase(unittest.TestCase):
    def setUp(self):
        self.desk = Desk(self)


class LimitTests(GuardCase):
    def test_buy_stock_approved_with_exact_tool_arguments(self):
        _, code, out, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.NVDA", "qty": 100, "limit": 154.21, "reason": "momentum"}],
                                                quotes=[quote("US.NVDA", "154.17", "154.21", T1002)])
        self.assertEqual(code, 0, out)
        self.assertEqual(approved["rejected"], [])
        entry = approved["submit"][0]
        self.assertEqual(entry["tool"], "sim_trade_input_order")
        self.assertEqual(entry["params"], {"acc_id": "COMP-ACCT", "market": 100, "symbol": "US.NVDA", "order_type": 1, "order_side": 1,
                                           "qty": "100", "price": "154.21", "order_trade_time_type": 2, "text": "V2 BUY 1002-1"})
        self.assertEqual(approved["job"], "V2-OPEN")
        self.assertFalse(approved["dry_run"])

    def test_wrong_account_stops_with_status(self):
        run, _ = self.desk.begin(T1002)
        self.desk.captures(run, T1002, account="PRACTICE-ACCT")
        code, out, approved = self.desk.check(run, T1002, [])
        self.assertEqual(code, 2)
        self.assertIsNone(approved)
        self.assertIn("job=STOP-input", self.desk.status(run))
        self.assertIn("verify=STOP", self.desk.status(run))

    def test_every_order_carries_the_competition_account(self):
        _, _, _, approved = self.desk.fire(T1002, [{"action": "SELL", "symbol": "US.AMZN", "qty": "ALL", "limit": "MKT"},
                                                   {"action": "CANCEL", "order_id": 9}],
                                           positions=[position("US.AMZN", 10, 100)], orders=[order(9, "US.AMZN", 2, 10, "110")],
                                           quotes=[quote("US.AMZN", "100.00", "100.02", T1002)])
        self.assertEqual({item["params"]["acc_id"] for item in approved["submit"] + approved["cancel"]}, {"COMP-ACCT"})
        self.assertEqual(approved["cancel"][0]["params"], {"acc_id": "COMP-ACCT", "market": 100, "order_id": "9"})

    def test_non_us_symbol_rejected(self):
        for symbol in ("HK.00700", "SH.600519", "US.", "nvda corp"):
            _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": symbol, "qty": 1, "limit": "MKT"}],
                                               quotes=[quote(symbol, "10", "10.01", T1002)])
            self.assertEqual(codes(approved), ["NOT_US_SYMBOL"], symbol)
            self.assertEqual(approved["submit"], [])

    def test_price_floor_and_market_cap(self):
        cases = [
            (quote("US.PENY", "0.90", "0.91", T1002), "PRICE_FLOOR"),
            (quote("US.TINY", "10.00", "10.01", T1002, cap="499999999"), "MARKET_CAP"),
            (quote("US.NCAP", "10.00", "10.01", T1002, cap=None), "NO_MARKET_CAP"),
            (quote("US.HALT", "10.00", "10.01", T1002, status="SUSPENDED"), "NOT_TRADABLE"),
            (quote("US.SUSP", "10.00", "10.01", T1002, suspension=True), "NOT_TRADABLE"),
        ]
        for row, expected in cases:
            _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": row["symbol"], "qty": 10, "limit": "MKT"}], quotes=[row])
            self.assertEqual(codes(approved), [expected], row["symbol"])
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.OKAY", "qty": 10, "limit": "MKT"}],
                                           quotes=[quote("US.OKAY", "1.00", "1.01", T1002, cap="500000000")])
        self.assertEqual(codes(approved), [])

    def test_known_large_cap_ipo_passes_without_market_cap(self):
        # ANT lists today: its first quotes may carry no or a zero total_market_val.
        for cap in (None, "0"):
            _, _, out, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.ANT", "qty": 10, "limit": "MKT"}],
                                                 quotes=[quote("US.ANT", "100.00", "100.05", T1002, cap=cap)])
            self.assertEqual(codes(approved), [], cap)
            self.assertEqual(len(approved["submit"]), 1, cap)
            self.assertIn("known_large_caps", out)
        # A positive market cap is still checked, and other symbols keep the rule.
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.ANT", "qty": 10, "limit": "MKT"}],
                                           quotes=[quote("US.ANT", "100.00", "100.05", T1002, cap="100000000")])
        self.assertEqual(codes(approved), ["MARKET_CAP"])
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.ZERO", "qty": 10, "limit": "MKT"}],
                                           quotes=[quote("US.ZERO", "100.00", "100.05", T1002, cap="0")])
        self.assertEqual(codes(approved), ["MARKET_CAP"])

    def test_no_snapshot_capture_is_rejected(self):
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.NVDA", "qty": 10, "limit": "MKT"}], quotes=[])
        self.assertEqual(codes(approved), ["NO_FRESH_QUOTE"])

    def test_forty_percent_cap_counts_holding_working_and_new_order(self):
        # NAV 100,000: cap 40,000. Held 200 x 100 = 20,000, working BUY 50 x 100 = 5,000: room 15,000 = 150 shares.
        _, _, out, approved = self.desk.fire(
            T1002, [{"action": "BUY", "symbol": "US.AAA", "qty": 400, "limit": 100.00}],
            positions=[position("US.AAA", 200, 100)], orders=[order(5, "US.AAA", 1, 50, "100", text="V2 BUY 0945-1")],
            quotes=[quote("US.AAA", "99.99", "100.00", T1002, last="100.00")], cash="80000")
        self.assertEqual(submit(approved)[0]["params"]["qty"], "150")
        self.assertIn("40% per-stock rule", out)
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.AAA", "pct": 0.40, "limit": 100.00}],
                                           positions=[position("US.AAA", 400, 100)], quotes=[quote("US.AAA", "99.99", "100.00", T1002, last="100.00")], cash="60000")
        self.assertEqual(codes(approved), ["CAP_40"])

    def test_pct_sizing_fills_the_cap_exactly(self):
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.AMZN", "pct": 0.40, "limit": 263.40}],
                                           quotes=[quote("US.AMZN", "263.38", "263.40", T1002)], cash="100600", nav="100600")
        self.assertEqual(submit(approved)[0]["params"]["qty"], "151")  # floor(40,000 / 263.40): 40% of min(NAV, 100,000 initial assets)

    def test_position_count(self):
        held = [position(f"US.H{n}", 10, 100) for n in "ABCD"]
        quotes = [quote(f"US.H{n}", "100", "100.02", T1002) for n in "ABCD"] + [quote("US.NEW", "50", "50.01", T1002)]
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.NEW", "qty": 10, "limit": "MKT"}], positions=held, quotes=quotes)
        self.assertEqual(codes(approved), ["MAX_POSITIONS"])
        # adding to a held name is not a new position
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.HA", "qty": 10, "limit": "MKT"}], positions=held, quotes=quotes)
        self.assertEqual(codes(approved), [])
        # a position sold in full by the same plan frees its slot
        _, _, _, approved = self.desk.fire(T1002, [{"action": "SELL", "symbol": "US.HA", "qty": "ALL", "limit": "MKT"},
                                                   {"action": "BUY", "symbol": "US.NEW", "qty": 10, "limit": "MKT"}], positions=held, quotes=quotes)
        self.assertEqual(codes(approved), [])
        self.assertEqual([item["params"]["order_side"] for item in approved["submit"]], [2, 1])  # the SELL is listed first

    def test_no_margin_buys_fit_free_cash(self):
        # cash 10,000, a working BUY ties 4,000, fee reserve 25: 5,975 left = 59 shares at 100.
        _, _, out, approved = self.desk.fire(
            T1002, [{"action": "BUY", "symbol": "US.AAA", "qty": 100, "limit": 100.00}],
            orders=[order(5, "US.BBB", 1, 40, "100", text="V2 BUY 0945-1")],
            quotes=[quote("US.AAA", "99.99", "100.00", T1002, last="100.00")], cash="10000")
        self.assertEqual(submit(approved)[0]["params"]["qty"], "59")
        self.assertIn("free cash (no margin)", out)
        # two buys in one plan share the cash; sale proceeds of the same plan are not counted
        _, _, _, approved = self.desk.fire(
            T1002, [{"action": "SELL", "symbol": "US.CCC", "qty": "ALL", "limit": "MKT"},
                    {"action": "BUY", "symbol": "US.AAA", "qty": 30, "limit": 100.00},
                    {"action": "BUY", "symbol": "US.BBB", "qty": 30, "limit": 100.00}],
            positions=[position("US.CCC", 100, 100)],
            quotes=[quote("US.AAA", "99.99", "100.00", T1002, last="100.00"), quote("US.BBB", "99.99", "100.00", T1002, last="100.00"), quote("US.CCC", "100", "100.02", T1002)],
            cash="5000")
        self.assertEqual([item["params"]["qty"] for item in approved["submit"] if item["params"]["order_side"] == 1], ["30", "19"])
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.AAA", "qty": 1, "limit": 100.00}],
                                           quotes=[quote("US.AAA", "99.99", "100.00", T1002, last="100.00")], cash="100")
        self.assertEqual(codes(approved), ["NO_CASH"])

    def _margin(self, pct="1.5", **extra):
        block = {"margin_enabled": True, "max_long_exposure_pct": pct, "max_stock_positions": 10}
        block.update(extra)
        self.desk.config.write_text(json.dumps({"v2": block}), encoding="utf-8")

    BIG = "10000000"  # a buying power that never binds

    def _q(self, *symbols, price="100.00"):
        return [quote(s, "99.99", price, T1002, last=price) for s in symbols]

    def test_margin_off_by_default_and_state_says_so(self):
        settings = v2_guard.load_settings(str(self.desk.config))
        self.assertIs(settings["margin_enabled"], False)
        run, _, _, _ = self.desk.fire(T1002, [], quotes=self._q("US.AAA"))
        code, out, _ = self.desk.call(["state", "--run", str(run), "--now", T1002])
        self.assertEqual(code, 0, out)
        self.assertIn("MARGIN OFF", out)

    def test_margin_lets_a_stock_buy_exceed_cash_within_the_exposure_limit(self):
        self._margin("1.5")
        quotes = self._q("US.AAA", "US.BBB")
        # NAV 100,000, cash 5,000, held AAA 60,000: long room 150,000 - 60,000 = 90,000; the 30,000 BUY fits although cash does not
        _, _, out, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.BBB", "qty": 300, "limit": 100.00}],
                                             positions=[position("US.AAA", 600, 100)], quotes=quotes, cash="5000", power=self.BIG)
        self.assertEqual(codes(approved), [], out)
        self.assertEqual(submit(approved, "US.BBB")[0]["params"]["qty"], "300")
        # held AAA 130,000: room 20,000, the 40,000 BUY is cut to 200 by the exposure limit
        _, _, out, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.BBB", "qty": 400, "limit": 100.00}],
                                             positions=[position("US.AAA", 1300, 100)], quotes=quotes, cash="5000", power=self.BIG)
        self.assertEqual(submit(approved, "US.BBB")[0]["params"]["qty"], "200")
        self.assertIn("margin long-exposure limit", out)
        # at the limit: rejected with LONG_EXPOSURE
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.BBB", "qty": 10, "limit": 100.00}],
                                           positions=[position("US.AAA", 1500, 100)], quotes=quotes, cash="5000", power=self.BIG)
        self.assertEqual(codes(approved), ["LONG_EXPOSURE"])

    def test_margin_without_a_captured_buying_power_falls_back_to_free_cash(self):
        self._margin("2")
        for cash_power in (None, "n/a"):
            _, _, out, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.BBB", "qty": 300, "limit": 100.00}],
                                                 quotes=self._q("US.BBB"), cash="5000", power=cash_power)
            self.assertEqual(submit(approved, "US.BBB")[0]["params"]["qty"], "49", cash_power)  # (5,000 - 25) / 100
            self.assertIn("no readable max_power_long", out)

    def test_margin_accumulates_buys_of_one_plan(self):
        self._margin("1.5")
        plan = [{"action": "BUY", "symbol": s, "qty": 400, "limit": 100.00} for s in ("US.AAA", "US.BBB", "US.CCC", "US.DDD", "US.EEE")]
        _, _, _, approved = self.desk.fire(T1002, plan, quotes=self._q("US.AAA", "US.BBB", "US.CCC", "US.DDD", "US.EEE"), cash="0", power=self.BIG)
        self.assertEqual([r["params"]["qty"] for r in approved["submit"]], ["400", "400", "400", "300"])
        self.assertEqual(codes(approved), ["LONG_EXPOSURE"])

    def test_margin_counts_working_buys_and_frees_cancelled_ones(self):
        self._margin("1.5")
        quotes = self._q("US.AAA", "US.BBB")
        working = [order(77, "US.AAA", 1, 1200, "100", text="V2 BUY 0945-1")]
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.BBB", "qty": 400, "limit": 100.00}],
                                           orders=working, quotes=quotes, cash="0", power=self.BIG)
        self.assertEqual(submit(approved, "US.BBB")[0]["params"]["qty"], "300")  # 150,000 - 120,000 working
        _, _, _, approved = self.desk.fire(T1002, [{"action": "CANCEL", "order_id": 77},
                                                   {"action": "BUY", "symbol": "US.BBB", "qty": 400, "limit": 100.00}],
                                           orders=working, quotes=quotes, cash="0", power=self.BIG)
        self.assertEqual(submit(approved, "US.BBB")[0]["params"]["qty"], "400")

    def test_margin_values_held_longs_at_the_last_price(self):
        self._margin("1.5")
        quotes = self._q("US.BBB") + [quote("US.AAA", "129.99", "130.00", T1002, last="130.00")]
        # 1,000 AAA bought at 100 now worth 130,000: room 20,000
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.BBB", "qty": 400, "limit": 100.00}],
                                           positions=[position("US.AAA", 1000, 100, 130)], quotes=quotes, cash="0", power=self.BIG)
        self.assertEqual(submit(approved, "US.BBB")[0]["params"]["qty"], "200")

    def test_margin_ignores_a_working_cover_and_held_options(self):
        self._margin("1.5", short_enabled=True)
        quotes = self._q("US.AAA", "US.BBB", "US.CCC") + [quote(SPY_CALL, "2.00", "2.05", T1002)]
        held = [position("US.AAA", 1300, 100), {"code": "US.CCC", "qty": "-100", "buy_avg_price": "100", "cur_price": "100"},
                position(SPY_CALL, 50, "2.00")]
        cover = [order(78, "US.CCC", 1, 100, "100", text="V2 COVER 0945-1")]
        _, _, out, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.BBB", "qty": 400, "limit": 100.00}],
                                             positions=held, orders=cover, quotes=quotes, cash="0", power=self.BIG)
        self.assertEqual(submit(approved, "US.BBB")[0]["params"]["qty"], "200", out)  # 150,000 - 130,000 long stock only

    def test_margin_respects_the_broker_buying_power(self):
        self._margin("2")
        quotes = self._q("US.BBB", "US.CCC")
        # buying power 50,000 minus a working stock BUY of 10,000 minus the 25 fee reserve: 399 shares
        _, _, out, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.BBB", "qty": 400, "limit": 100.00}],
                                             orders=[order(5, "US.AAA", 1, 100, "100", text="V2 BUY 0945-1")],
                                             quotes=quotes + self._q("US.AAA"), cash="5000", power="50000")
        self.assertEqual(submit(approved, "US.BBB")[0]["params"]["qty"], "399")
        self.assertIn("buying power", out)
        # two BUYs of one plan share it
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.BBB", "qty": 300, "limit": 100.00},
                                                   {"action": "BUY", "symbol": "US.CCC", "qty": 300, "limit": 100.00}],
                                           quotes=quotes, cash="5000", power="40000")
        self.assertEqual([r["params"]["qty"] for r in approved["submit"]], ["300", "99"])
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.BBB", "qty": 10, "limit": 100.00}],
                                           quotes=quotes, cash="5000", power="20")
        self.assertEqual(codes(approved), ["NO_BUYING_POWER"])

    def test_margin_counts_option_premium_twice_against_buying_power(self):
        self._margin("2")
        # a working option BUY of 10 contracts at 2.00 = 2,000 premium, taken twice: 42,000 - 4,000 - 25 = 37,975 -> 379 shares
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.BBB", "qty": 400, "limit": 100.00}],
                                           orders=[order(6, SPY_CALL, 1, 10, "2.00", text="V2 BUY-OPT 0945-1")],
                                           quotes=self._q("US.BBB") + [quote(SPY_CALL, "2.00", "2.05", T1002)], cash="5000", power="42000")
        self.assertEqual(submit(approved, "US.BBB")[0]["params"]["qty"], "379")

    def test_margin_keeps_the_forty_percent_rule_and_cash_for_options(self):
        self._margin("2")
        quotes = self._q("US.BBB") + [quote(SPY_CALL, "2.00", "2.05", T1002)]
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.BBB", "qty": 500, "limit": 100.00}], quotes=quotes, cash="5000", power=self.BIG)
        self.assertEqual(submit(approved, "US.BBB")[0]["params"]["qty"], "400")  # 40% of 100,000
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.BBB", "qty": 10, "limit": 100.00}],
                                           positions=[position("US.BBB", 400, 100)], quotes=quotes, cash="5000", power=self.BIG)
        self.assertEqual(codes(approved), ["CAP_40"])
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": SPY_CALL, "qty": 5, "limit": "MKT"}], quotes=quotes, cash="100", power=self.BIG)
        self.assertEqual(approved["submit"], [])
        self.assertTrue(codes(approved))

    def test_a_size_under_one_share_has_its_own_code(self):
        for margin in (False, True):
            if margin:
                self._margin("1.5")
            _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.BBB", "usd": 50, "limit": 100.00}],
                                               quotes=self._q("US.BBB"), cash="100000", power=self.BIG)
            self.assertEqual(codes(approved), ["SIZE_UNDER_ONE"], margin)

    def test_a_per_stock_stop_override_widens_only_that_stock(self):
        self.desk.config.write_text(json.dumps({"v2": {"stock_stop_pct": "0.08", "stock_stop_overrides": {"US.SOXL": "0.151"}}}), encoding="utf-8")
        settings = v2_guard.load_settings(str(self.desk.config))
        self.assertEqual(v2_guard.stop_ceiling("US.SOXL", settings), Decimal("0.151"))
        self.assertEqual(v2_guard.stop_ceiling("US.NVDA", settings), Decimal("0.08"))
        quotes = self._q("US.SOXL", "US.NVDA")
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.SOXL", "qty": 10, "limit": 100.00, "stop_pct": 0.15}], quotes=quotes)
        self.assertEqual(codes(approved), [])
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.NVDA", "qty": 10, "limit": 100.00, "stop_pct": 0.15}], quotes=quotes)
        self.assertIn("STOP_TOO_WIDE", codes(approved))
        run, _, _, _ = self.desk.fire(T1002, [], quotes=quotes)
        code, out, _ = self.desk.call(["state", "--run", str(run), "--now", T1002])
        self.assertIn("US.SOXL stop at most -15.1% (approved override)", out)
        for bad in ({"US.SOXL": "0.5"}, {"SOXL": "0.1"}, {SPY_CALL: "0.1"}, ["US.SOXL"]):
            self.desk.config.write_text(json.dumps({"v2": {"stock_stop_overrides": bad}}), encoding="utf-8")
            with self.assertRaises(v2_guard.GuardError, msg=str(bad)):
                v2_guard.load_settings(str(self.desk.config))

    def test_margin_state_line_and_config_validation(self):
        self._margin("1.5")
        run, _, _, _ = self.desk.fire(T1002, [], quotes=self._q("US.AAA"), power="199881.18")
        code, out, _ = self.desk.call(["state", "--run", str(run), "--now", T1002])
        self.assertEqual(code, 0, out)
        self.assertIn("MARGIN ON", out)
        self.assertIn("of 150000 USD = 1.5x NAV", out)
        for block in ({"margin_enabled": True, "max_long_exposure_pct": "2.5"}, {"margin_enabled": True, "max_long_exposure_pct": "0"},
                      {"margin_enabled": "yes"}):
            self.desk.config.write_text(json.dumps({"v2": block}), encoding="utf-8")
            with self.assertRaises(v2_guard.GuardError, msg=str(block)):
                v2_guard.load_settings(str(self.desk.config))

    def test_long_only(self):
        quotes = [quote("US.AAA", "100.00", "100.02", T1002)]
        _, _, _, approved = self.desk.fire(T1002, [{"action": "SELL", "symbol": "US.AAA", "qty": 11, "limit": "MKT"}], positions=[position("US.AAA", 10, 100)], quotes=quotes)
        self.assertEqual(codes(approved), ["LONG_ONLY"])
        _, _, _, approved = self.desk.fire(T1002, [{"action": "SELL", "symbol": "US.AAA", "qty": "ALL", "limit": "MKT"}], quotes=quotes)
        self.assertEqual(codes(approved), ["NOT_HELD"])
        # a TP may not exceed what working SELL orders leave free
        _, _, _, approved = self.desk.fire(T1002, [{"action": "TP", "symbol": "US.AAA", "qty": 6, "limit": 103.00}],
                                           positions=[position("US.AAA", 10, 100)], orders=[order(7, "US.AAA", 2, 5, "104")], quotes=quotes)
        self.assertEqual(codes(approved), ["QTY_LOCKED"])
        _, _, _, approved = self.desk.fire(T1002, [{"action": "TP", "symbol": "US.AAA", "qty": "ALL", "limit": 103.00}],
                                           positions=[position("US.AAA", 10, 100)], orders=[order(7, "US.AAA", 2, 5, "104")], quotes=quotes)
        self.assertEqual(submit(approved)[0]["params"]["qty"], "5")
        # moving a TP: the CANCEL in the same plan frees the quantity
        _, _, _, approved = self.desk.fire(T1002, [{"action": "TP", "symbol": "US.AAA", "qty": "ALL", "limit": 103.00}, {"action": "CANCEL", "order_id": 7}],
                                           positions=[position("US.AAA", 10, 100)], orders=[order(7, "US.AAA", 2, 10, "104")], quotes=quotes)
        self.assertEqual(codes(approved), [])
        self.assertEqual([item["order_id"] for item in approved["cancel"]], [7])
        self.assertEqual(submit(approved)[0]["params"]["qty"], "10")
        # two sells of one plan cannot sell more than is held
        _, _, _, approved = self.desk.fire(T1002, [{"action": "SELL", "symbol": "US.AAA", "qty": 8, "limit": "MKT"}, {"action": "SELL", "symbol": "US.AAA", "qty": 8, "limit": "MKT"}],
                                           positions=[position("US.AAA", 10, 100)], quotes=quotes)
        self.assertEqual(len(approved["submit"]), 1)
        self.assertEqual(codes(approved), ["LONG_ONLY"])

    def test_option_limits(self):
        quotes = [quote(SPY_CALL, "2.00", "2.05", T1002, cap="0")]
        # NAV 100,000: 5% = 5,000; limit 2.05 x 100 = 205 per contract -> 24 contracts
        _, _, out, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": SPY_CALL, "qty": 60, "limit": "MKT", "reason": "breakout"}], quotes=quotes)
        entry = submit(approved)[0]
        self.assertEqual(entry["params"], {"acc_id": "COMP-ACCT", "market": 100, "symbol": SPY_CALL, "order_type": 1, "order_side": 1,
                                           "qty": "24", "price": "2.05", "order_trade_time_type": 1, "text": "V2 BUY 1002-1"})
        self.assertIn("premium per trade 5% of NAV", out)
        # pct sizing: 3% of NAV = 3,000 -> 14 contracts
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": SPY_CALL, "pct": 0.03, "limit": 2.05}], quotes=quotes)
        self.assertEqual(submit(approved)[0]["params"]["qty"], "14")
        # total premium 10%: 8,000 already held at cost -> room 2,000 -> 9 contracts
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": SPY_CALL, "qty": 24, "limit": "MKT"}],
                                           positions=[position("US.NVDA261120C155000", 20, "4.00", "4.00")],
                                           quotes=quotes + [quote("US.NVDA261120C155000", "4.00", "4.05", T1002)])
        self.assertEqual(submit(approved)[0]["params"]["qty"], "9")
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": SPY_CALL, "qty": 1, "limit": "MKT"}],
                                           positions=[position("US.NVDA261120C155000", 25, "4.00", "4.00")],
                                           quotes=quotes + [quote("US.NVDA261120C155000", "4.00", "4.05", T1002)])
        self.assertEqual(codes(approved), ["OPTION_PREMIUM"])
        # a put is as good as a call; cheap contracts hit the 1,000-contract cap (NAV 1M: 0.30 x 100 x 1,000 = 30,000 < 5%)
        cheap = [quote(SPY_PUT, "0.25", "0.30", T1002)]
        _, _, _, approved = Desk(self).fire(T1002, [{"action": "BUY", "symbol": SPY_PUT, "qty": 1500, "limit": "MKT"}], quotes=[dict(cheap[0], bid="0.28")],
                                            cash="1000000", nav="1000000")  # a fresh drive: this NAV is the day's start
        self.assertEqual(submit(approved)[0]["params"]["qty"], "1000")

    def test_option_code_expiry_spread_and_underlying(self):
        cases = [
            ("US.SPY261118C735000", "OPTION_EXPIRED"),   # expired yesterday
            ("US.SPY26112C735000", "NOT_US_SYMBOL"),     # malformed date
            ("US.SPY261340C735000", "NOT_US_SYMBOL"),    # impossible date
        ]
        for code, expected in cases:
            _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": code, "qty": 1, "limit": "MKT"}], quotes=[quote(code, "2.00", "2.05", T1002)])
            self.assertEqual(codes(approved), [expected], code)
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": SPY_CALL, "qty": 1, "limit": "MKT"}], quotes=[quote(SPY_CALL, "1.00", "1.50", T1002)])
        self.assertEqual(codes(approved), ["OPTION_SPREAD"])
        self.desk.config.write_text(json.dumps({"v2": {"option_underlyings": ["US.SPY", "US.QQQ"]}}), encoding="utf-8")
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.NVDA261120C155000", "qty": 1, "limit": "MKT"},
                                                   {"action": "BUY", "symbol": SPY_CALL, "qty": 1, "limit": "MKT"}],
                                           quotes=[quote("US.NVDA261120C155000", "4.00", "4.05", T1002), quote(SPY_CALL, "2.00", "2.05", T1002)])
        self.assertEqual(codes(approved), ["OPTION_UNDERLYING"])
        self.assertEqual(len(approved["submit"]), 1)

    def test_price_sanity_bands(self):
        stock = [quote("US.AAA", "100.00", "100.10", T1002, last="100.05")]
        held = [position("US.AAA", 10, 100)]

        def one(action, quotes=stock, positions=()):
            _, _, _, approved = self.desk.fire(T1002, [action], quotes=quotes, positions=positions)
            return approved

        self.assertEqual(codes(one({"action": "BUY", "symbol": "US.AAA", "qty": 1, "limit": 100.61})), ["PRICE_BAND"])  # above ask + 0.5%
        self.assertEqual(codes(one({"action": "BUY", "symbol": "US.AAA", "qty": 1, "limit": 100.60})), [])
        self.assertEqual(codes(one({"action": "BUY", "symbol": "US.AAA", "qty": 1, "limit": 97.90})), ["PRICE_BAND"])   # more than 2% under last
        self.assertEqual(codes(one({"action": "SELL", "symbol": "US.AAA", "qty": 1, "limit": 98.99}, positions=held)), ["PRICE_BAND"])  # under bid - 1%
        self.assertEqual(codes(one({"action": "SELL", "symbol": "US.AAA", "qty": 1, "limit": 99.00}, positions=held)), [])
        self.assertEqual(codes(one({"action": "TP", "symbol": "US.AAA", "qty": 1, "limit": 99.50}, positions=held)), ["TP_NOT_ABOVE_BID"])
        option = [quote(SPY_CALL, "2.00", "2.10", T1002)]
        opt_held = [position(SPY_CALL, 5, "2.00", "2.00")]
        self.assertEqual(codes(one({"action": "BUY", "symbol": SPY_CALL, "qty": 1, "limit": 2.25}, quotes=option)), ["PRICE_BAND"])  # above ask + 5%
        approved = one({"action": "BUY", "symbol": SPY_CALL, "qty": 1, "limit": 2.19}, quotes=option)
        self.assertEqual(submit(approved)[0]["params"]["price"], "2.15")  # rounded down to the 0.05 tick
        self.assertEqual(codes(one({"action": "SELL", "symbol": SPY_CALL, "qty": 1, "limit": 1.65}, quotes=option, positions=opt_held)), ["PRICE_BAND"])  # under bid - 15%
        approved = one({"action": "SELL", "symbol": SPY_CALL, "qty": "ALL", "limit": "MKT"}, quotes=option, positions=opt_held)
        self.assertEqual(submit(approved)[0]["params"]["price"], "1.90")  # bid - 5%
        self.assertEqual(submit(approved)[0]["params"]["order_trade_time_type"], 1)

    def test_market_limit_is_computed_by_the_guard(self):
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.AAA", "qty": 1, "limit": "MKT"},
                                                   {"action": "SELL", "symbol": "US.BBB", "qty": "ALL"}],
                                           positions=[position("US.BBB", 3, 50)],
                                           quotes=[quote("US.AAA", "100.00", "100.10", T1002), quote("US.BBB", "50.00", "50.02", T1002)])
        prices = {item["symbol"]: item["params"]["price"] for item in approved["submit"]}
        self.assertEqual(prices, {"US.AAA": "100.21", "US.BBB": "49.85"})  # ceil(ask x 1.001), floor(bid x 0.997)

    def test_quote_freshness_tolerates_skew_both_ways(self):
        for age, ok in ((119, True), (121, False), (-119, True), (-121, True), (-899, True), (-901, False)):  # a quote stamped after the check clock is fresh up to 15 min
            _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.AAA", "qty": 1, "limit": "MKT"}],
                                               quotes=[quote("US.AAA", "100.00", "100.10", T1002, age=age)])
            self.assertEqual(codes(approved), [] if ok else ["NO_FRESH_QUOTE"], age)

    def test_two_buys_of_one_stock_stay_under_40_pct(self):
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.AAA", "qty": 300, "limit": 100.00},
                                                  {"action": "BUY", "symbol": "US.AAA", "qty": 200, "limit": 99.98}],
                                           quotes=[quote("US.AAA", "99.98", "100.00", T1002, last="100.00")])
        value = sum(int(item["params"]["qty"]) * float(item["params"]["price"]) for item in submit(approved) if item["params"]["order_side"] == 1)
        self.assertLessEqual(value, 40000.0)

    def test_newest_quote_file_wins(self):
        run, _ = self.desk.begin(T1002)
        self.desk.captures(run, T1002, quotes=[quote("US.AAA", "90.00", "90.10", T1002, age=100)])
        (run / "captures" / "quotes_final.json").write_text(json.dumps({"quotes": [quote("US.AAA", "100.00", "100.10", T1002, age=3)]}), encoding="utf-8")
        _, _, approved = self.desk.check(run, T1002, [{"action": "BUY", "symbol": "US.AAA", "qty": 1, "limit": "MKT"}])
        self.assertEqual(submit(approved)[0]["params"]["price"], "100.21")

    def test_orders_per_day(self):
        many = [order(n, "US.ZZZ", 1, 1, "10", status=5, text="old") for n in range(1, 190)]  # 189 today
        quotes = [quote("US.AAA", "100.00", "100.10", T1002), quote("US.BBB", "50.00", "50.02", T1002)]
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.AAA", "qty": 1, "limit": "MKT"},
                                                   {"action": "BUY", "symbol": "US.BBB", "qty": 1, "limit": "MKT"}], orders=many, quotes=quotes)
        self.assertEqual(len(approved["submit"]), 1)
        self.assertEqual(codes(approved), ["ORDER_COUNT"])
        # yesterday's orders do not count
        old = [order(n, "US.ZZZ", 1, 1, "10", status=4, cum=1, text="old", when="2026-11-18 11:00:00") for n in range(1, 200)]
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.AAA", "qty": 1, "limit": "MKT"}], orders=old, quotes=quotes)
        self.assertEqual(codes(approved), [])

    def test_entry_window(self):
        quotes = lambda now: [quote("US.AAA", "100.00", "100.10", now)]  # noqa: E731
        held = [position("US.AAA", 10, 100)]
        for now, mode in ((T0932, "MANAGE_ONLY"), (T1502, "MANAGE_ONLY")):
            _, _, _, approved = self.desk.fire(now, [{"action": "BUY", "symbol": "US.AAA", "qty": 1, "limit": "MKT"},
                                                     {"action": "TP", "symbol": "US.AAA", "qty": "ALL", "limit": 103.00}], positions=held, quotes=quotes(now))
            self.assertEqual(approved["mode"], mode, now)
            self.assertEqual(codes(approved), ["NO_ENTRIES"], now)
            self.assertEqual([item["role"] for item in approved["submit"]], ["TP"], now)  # a resting take-profit is allowed while held
        _, _, _, approved = self.desk.fire(T1432, [{"action": "BUY", "symbol": "US.AAA", "qty": 1, "limit": "MKT"}], quotes=quotes(T1432))
        self.assertEqual(approved["mode"], "OPEN")
        self.assertEqual(codes(approved), [])

    def test_half_day_is_three_hours_earlier(self):
        settings = v2_guard.load_settings(None)
        times = v2_guard.session_minutes(settings, "HALF")
        self.assertEqual([v2_guard._clock(times[key]) for key in ("entry_start", "entry_end", "zero_dte_flatten", "flatten", "flatten_retry", "close")],
                         ["09:45", "12:00", "12:02", "12:32", "12:47", "13:00"])
        now = "2026-11-27T17:32:07Z"  # 12:32 ET on the half day
        _, _, _, approved = self.desk.fire(now, [], positions=[position("US.AAA", 10, 100)], quotes=[quote("US.AAA", "100.00", "100.10", now)])
        self.assertEqual(approved["mode"], "FLATTEN")
        self.assertEqual(submit(approved)[0]["role"], "M-FLAT")
        run, out = self.desk.begin("2026-11-27T18:02:07Z")
        self.assertIn("V2 SKIP CLOSED", out)
        run, out = self.desk.begin("2026-11-26T15:02:07Z")  # Thanksgiving
        self.assertIn("V2 SKIP CLOSED", out)

    def test_gain_lock_stops_new_entries(self):
        run, _ = self.desk.begin(T1002)
        self.desk.captures(run, T1002, nav="100000")
        self.desk.call(["state", "--now", T1002, "--run", str(run)])
        _, _, _, approved = self.desk.fire(T1032, [{"action": "BUY", "symbol": "US.AAA", "qty": 1, "limit": "MKT"}],
                                           quotes=[quote("US.AAA", "100.00", "100.10", T1032)], nav="104000", cash="104000")
        self.assertEqual(approved["mode"], "MANAGE_ONLY")
        self.assertIn("gain lock", approved["mode_reason"])
        self.assertEqual(codes(approved), ["NO_ENTRIES"])

    def test_settings(self):
        settings = v2_guard.load_settings(None)
        self.assertEqual(settings["max_stock_weight_pct"], Decimal("0.40"))
        self.assertEqual((settings["max_stock_positions"], settings["max_orders_per_day"], settings["option_max_contracts"]), (4, 190, 1000))
        self.assertEqual((settings["option_premium_per_trade_pct"], settings["option_premium_total_pct"]), (Decimal("0.10"), Decimal("0.20")))
        self.assertEqual(settings["day_gain_lock_pct"], Decimal("0"))  # no gain lock: a green day keeps trading
        self.assertEqual((settings["day_stop_pct"], settings["stock_stop_pct"], settings["option_stop_pct"]), (Decimal("0.03"), Decimal("0.015"), Decimal("0.40")))
        self.assertEqual((settings["entry_start"], settings["entry_end"], settings["zero_dte_flatten"], settings["flatten"], settings["flatten_retry"]),
                         ("09:45", "15:00", "15:02", "15:32", "15:47"))
        for block in ({"max_stock_weight_pct": "0.50"}, {"max_orders_per_day": 250}, {"account_id": "PRACTICE-ACCT"}, {"no_such_key": 1}, {"flatten": "9am"}):
            self.desk.config.write_text(json.dumps({"v2": block}), encoding="utf-8")
            with self.assertRaises(v2_guard.GuardError, msg=block):
                v2_guard.load_settings(str(self.desk.config))
        self.desk.config.write_text(json.dumps({"v2": {"max_stock_positions": 2, "human": {"lock_wait_sec": 5}}}), encoding="utf-8")
        settings = v2_guard.load_settings(str(self.desk.config))
        self.assertEqual(settings["max_stock_positions"], 2)
        self.assertEqual(settings["human"]["lock_wait_sec"], 5)
        self.assertEqual(settings["human"]["sender"], "<slack-user>")


class BackstopTests(GuardCase):
    def test_day_stop_cancels_everything_and_sells_everything(self):
        run, _ = self.desk.begin(T1002)
        self.desk.captures(run, T1002, nav="100000")
        self.desk.call(["state", "--now", T1002, "--run", str(run)])
        book = dict(positions=[position("US.AAA", 100, 100, 97), position(SPY_CALL, 5, "2.00", "1.50")],
                    orders=[order(7, "US.AAA", 2, 100, "104"), order(8, "US.BBB", 1, 10, "50", text="V2 BUY 1002-2")],
                    quotes=[quote("US.AAA", "97.00", "97.02", T1032), quote(SPY_CALL, "1.50", "1.55", T1032)], nav="97000", cash="80000")
        _, _, out, approved = self.desk.fire(T1032, [{"action": "BUY", "symbol": "US.AAA", "qty": 1, "limit": "MKT"},
                                                     {"action": "TP", "symbol": "US.AAA", "qty": "ALL", "limit": 99.00}], **book)
        self.assertEqual(approved["mode"], "DAY_STOP", out)
        self.assertEqual(sorted(item["order_id"] for item in approved["cancel"]), [7, 8])
        self.assertEqual({item["symbol"]: (item["role"], item["params"]["qty"], item["params"]["price"]) for item in approved["submit"]},
                         {"US.AAA": ("M-DSTOP", "100", "96.70"), SPY_CALL: ("M-DSTOP", "5", "1.40")})
        self.assertTrue(all(item["mandatory"] for item in approved["submit"]))
        self.assertEqual(sorted(codes(approved)), ["NO_ENTRIES", "SUPERSEDED_BY_BACKSTOP"])
        day = json.loads((self.desk.root / "state-v2" / f"day-{DAY}.json").read_text(encoding="utf-8"))
        self.assertTrue(day["day_stop"])
        self.assertEqual(day["nav_day_start"], "100000")
        # sticky: a later fire with the NAV back above the line is still DAY_STOP
        _, _, _, approved = self.desk.fire(T1432, [{"action": "BUY", "symbol": "US.AAA", "qty": 1, "limit": "MKT"}],
                                           quotes=[quote("US.AAA", "100.00", "100.10", T1432)], nav="99000")
        self.assertEqual(approved["mode"], "DAY_STOP")
        self.assertEqual(approved["submit"], [])

    def test_day_stop_line_is_three_percent_of_the_day_start(self):
        for nav, mode in (("97001", "OPEN"), ("97000", "DAY_STOP")):
            desk = Desk(self)
            run, _ = desk.begin(T1002)
            desk.captures(run, T1002, nav="100000")
            desk.call(["state", "--now", T1002, "--run", str(run)])
            _, _, _, approved = desk.fire(T1032, [], nav=nav)
            self.assertEqual(approved["mode"], mode, nav)

    def test_flatten_first_and_second_pass(self):
        book = dict(positions=[position("US.AAA", 100, 100), position(SPY_CALL, 5, "2.00", "2.00")],
                    orders=[order(7, "US.AAA", 2, 100, "104")])
        _, _, _, approved = self.desk.fire(T1532, [{"action": "TP", "symbol": "US.AAA", "limit": 105}],
                                           quotes=[quote("US.AAA", "100.00", "100.02", T1532), quote(SPY_CALL, "2.00", "2.05", T1532)], **book)
        self.assertEqual(approved["mode"], "FLATTEN")
        self.assertEqual({item["symbol"]: item["params"]["price"] for item in approved["submit"]}, {"US.AAA": "99.70", SPY_CALL: "1.90"})
        self.assertEqual([item["order_id"] for item in approved["cancel"]], [7])
        self.assertEqual(codes(approved), ["SUPERSEDED_BY_BACKSTOP"])
        _, _, _, approved = self.desk.fire(T1547, [], quotes=[quote("US.AAA", "100.00", "100.02", T1547), quote(SPY_CALL, "2.00", "2.05", T1547)], **book)
        self.assertEqual({item["symbol"]: item["params"]["price"] for item in approved["submit"]}, {"US.AAA": "99.00", SPY_CALL: "1.70"})

    def test_flatten_sells_without_a_quote(self):
        _, _, out, approved = self.desk.fire(T1532, [], positions=[position("US.AAA", 100, 100, 98)], quotes=[])
        self.assertEqual(submit(approved)[0]["params"]["price"], "97.70")  # from the position's last known price
        self.assertIn("no bid captured", out)

    def test_same_day_expiry_sold_from_1502(self):
        book = dict(positions=[position(SPY_PUT, 4, "1.00", "1.20"), position(SPY_CALL, 4, "1.00", "1.20")],
                    quotes=[quote(SPY_PUT, "1.20", "1.25", T1432), quote(SPY_CALL, "1.20", "1.25", T1432)])
        _, _, _, approved = self.desk.fire(T1432, [], **book)
        self.assertEqual(approved["submit"], [])
        book["quotes"] = [quote(SPY_PUT, "1.20", "1.25", T1502), quote(SPY_CALL, "1.20", "1.25", T1502)]
        _, _, _, approved = self.desk.fire(T1502, [], **book)
        self.assertEqual([(item["symbol"], item["role"], item["params"]["price"]) for item in approved["submit"]], [(SPY_PUT, "M-EXP", "1.10")])
        _, _, _, approved = self.desk.fire(T1502, [{"action": "BUY", "symbol": SPY_PUT, "qty": 1, "limit": "MKT"}], source="HUMAN", account=None, **book)
        self.assertEqual(codes(approved), ["OPTION_EXPIRY_TODAY"])

    def test_hard_stops(self):
        # stock: -1.5% from cost
        for last, stopped in (("98.51", False), ("98.50", True)):
            _, _, _, approved = self.desk.fire(T1032, [], positions=[position("US.AAA", 100, 100)], quotes=[quote("US.AAA", last, "98.60", T1032, last=last)])
            self.assertEqual([item["role"] for item in approved["submit"]], ["M-STOP"] if stopped else [], last)
        # option: -40% of premium
        for last, stopped in (("1.25", False), ("1.20", True)):
            _, _, _, approved = self.desk.fire(T1032, [], positions=[position(SPY_CALL, 5, "2.00")], quotes=[quote(SPY_CALL, last, "1.30", T1032, last=last)])
            self.assertEqual([item["role"] for item in approved["submit"]], ["M-STOP"] if stopped else [], last)
        # the plan cannot keep it: its own actions on the symbol are superseded, the stop is emitted
        _, _, _, approved = self.desk.fire(T1032, [{"action": "TP", "symbol": "US.AAA", "qty": "ALL", "limit": 101.00, "reason": "it will come back"},
                                                   {"action": "HOLD", "symbol": "US.AAA", "reason": "thesis intact"}],
                                           positions=[position("US.AAA", 100, 100)], quotes=[quote("US.AAA", "98.00", "98.02", T1032)])
        self.assertEqual([(item["role"], item["params"]["qty"], item["params"]["price"]) for item in approved["submit"]], [("M-STOP", "100", "97.70")])
        self.assertEqual(codes(approved), ["SUPERSEDED_BY_BACKSTOP"])
        # without a quote the position's own last price decides
        _, _, _, approved = self.desk.fire(T1032, [], positions=[position("US.AAA", 100, 100, 98)], quotes=[])
        self.assertEqual(submit(approved)[0]["role"], "M-STOP")

    def test_stop_that_did_not_fill_is_cancelled_and_sent_wider(self):
        _, _, _, approved = self.desk.fire(T1032, [], positions=[position("US.AAA", 100, 100)],
                                           orders=[order(31, "US.AAA", 2, 100, "97.70", text="V2 M-STOP 1002-1")],
                                           quotes=[quote("US.AAA", "97.00", "97.02", T1032)])
        self.assertEqual([item["order_id"] for item in approved["cancel"]], [31])
        self.assertEqual(submit(approved)[0]["params"]["price"], "96.03")  # bid - 1%

    def test_cancel_before_sell(self):
        book = dict(positions=[position("US.AAA", 100, 100)], orders=[order(7, "US.AAA", 2, 100, "104"), order(8, "US.AAA", 1, 20, "99", text="V2 BUY 1002-2")],
                    quotes=[quote("US.AAA", "101.00", "101.02", T1032)])
        run, _, out, approved = self.desk.fire(T1032, [{"action": "SELL", "symbol": "US.AAA", "qty": "ALL", "limit": "MKT", "reason": "stalled"}], **book)
        self.assertEqual(sorted(item["order_id"] for item in approved["cancel"]), [7, 8])  # the resting TP and the working BUY
        self.assertEqual([(item["role"], item["params"]["qty"]) for item in approved["submit"]], [("SELL", "100")])
        self.assertEqual(list(approved)[:0], [])
        text = out
        self.assertLess(text.index("CANCEL order 7"), text.index("SELL SELL US.AAA"))
        self.assertIn("every cancel[], then every submit[]", text)
        # a partial SELL that fits beside the resting order needs no cancel
        _, _, _, approved = self.desk.fire(T1032, [{"action": "SELL", "symbol": "US.AAA", "qty": 40, "limit": "MKT"}],
                                           positions=[position("US.AAA", 100, 100)], orders=[order(7, "US.AAA", 2, 60, "104")], quotes=book["quotes"])
        self.assertEqual(approved["cancel"], [])
        # a backstop cancels the resting order too
        _, _, _, approved = self.desk.fire(T1032, [], positions=[position("US.AAA", 100, 100)], orders=[order(7, "US.AAA", 2, 100, "104")],
                                           quotes=[quote("US.AAA", "98.00", "98.02", T1032)])
        self.assertEqual([item["order_id"] for item in approved["cancel"]], [7])
        self.assertEqual(submit(approved)[0]["role"], "M-STOP")

    def test_malformed_plans_never_block_the_backstops(self):
        book = dict(positions=[position("US.AAA", 100, 100)], quotes=[quote("US.AAA", "98.00", "98.02", T1032)])
        for plan in ("{not json", json.dumps([1, 2]), json.dumps({"actions": "sell"}), json.dumps({"source": "AGENT"}),
                     json.dumps({"source": "HUMAN", "actions": [{"action": "FLATTEN_ALL"}]})):
            run, _ = self.desk.begin(T1032)
            self.desk.captures(run, T1032, **book)
            code, out, approved = self.desk.check(run, T1032, plan=plan)
            self.desk.call(["placed", "--run", str(run)])
            self.assertEqual(code, 0, out)
            self.assertEqual([item["role"] for item in approved["submit"]], ["M-STOP"], plan)
            self.assertEqual(codes(approved), ["MALFORMED_PLAN"], plan)
        actions = [{"action": "SHORT", "symbol": "US.AAA"}, "sell", {"symbol": "US.AAA"}, {"action": "BUY", "symbol": "US.BBB"},
                   {"action": "BUY", "symbol": "US.BBB", "qty": 1, "pct": 0.1}, {"action": "BUY", "symbol": "US.BBB", "qty": 1.5},
                   {"action": "BUY", "symbol": "US.BBB", "qty": -3}, {"action": "BUY", "symbol": "US.BBB", "pct": 40},
                   {"action": "BUY", "symbol": "US.BBB", "qty": 1, "limit": "cheap"}, {"action": "SELL", "symbol": "US.CCC", "qty": "half"},
                   {"action": "CANCEL", "order_id": "abc"}, {"action": "CANCEL", "order_id": 999}, {"action": "FLATTEN_ALL"}]
        _, code, out, approved = self.desk.fire(T1032, actions, positions=[position("US.CCC", 10, 100)],
                                                quotes=[quote("US.BBB", "50.00", "50.02", T1032), quote("US.CCC", "100.00", "100.02", T1032)])
        self.assertEqual(code, 0, out)
        self.assertEqual(approved["submit"], [])
        self.assertEqual(len(approved["rejected"]), len(actions))
        self.assertEqual(set(codes(approved)), {"MALFORMED", "NOT_WORKING", "HUMAN_ONLY", "SHORT_OFF"})

    def test_no_plan_file_still_runs_the_backstops(self):
        run, _ = self.desk.begin(T1532)
        self.desk.captures(run, T1532, positions=[position("US.AAA", 100, 100)], quotes=[quote("US.AAA", "100.00", "100.02", T1532)])
        code, out, approved = self.desk.check(run, T1532)
        self.assertEqual(code, 0)
        self.assertEqual(submit(approved)[0]["role"], "M-FLAT")


class TargetAndStopTests(GuardCase):
    """Take-profit in proportion to the name's own daily range; the agent's own stop within the maximum."""

    def kline(self, run, ticker, ranges, today=True):
        bars = [{"time_key": f"2026-11-{4 + n:02d} 00:00:00", "high": str(100 + width), "low": "100", "close": "100"} for n, width in enumerate(ranges)]
        if today:
            bars.append({"time_key": "2026-11-19 00:00:00", "high": "150", "low": "100", "close": "100"})  # the unfinished bar is not counted
        (run / "captures" / f"kline_day_{ticker}.json").write_text(json.dumps({"bars": bars}), encoding="utf-8")

    def test_auto_take_profit_is_half_the_mean_daily_range(self):
        run, _ = self.desk.begin(T1032)
        self.desk.captures(run, T1032, positions=[position("US.AMZN", 151, "263.419")], quotes=[quote("US.AMZN", "264.00", "264.04", T1032)])
        self.kline(run, "AMZN", [9, 9] + [3] * 10)  # the last ten completed bars average 3.00%
        _, out, approved = self.desk.check(run, T1032, [{"action": "TP", "symbol": "US.AMZN"}])
        self.assertEqual(codes(approved), [], out)
        entry = submit(approved)[0]
        self.assertEqual((entry["role"], entry["params"]["qty"], entry["params"]["price"]), ("TP", "151", "267.38"))  # 263.419 x 1.015
        self.assertIn("mean daily range 3.00%", out)

    def test_auto_take_profit_needs_the_capture_and_room_above_the_bid(self):
        _, _, _, approved = self.desk.fire(T1032, [{"action": "TP", "symbol": "US.AMZN", "limit": "AUTO"}],
                                           positions=[position("US.AMZN", 151, "263.419")], quotes=[quote("US.AMZN", "264.00", "264.04", T1032)])
        self.assertEqual(codes(approved), ["NO_DAILY_RANGE"])
        run, _ = self.desk.begin(T1032)
        self.desk.captures(run, T1032, positions=[position("US.AMZN", 151, "263.419")], quotes=[quote("US.AMZN", "264.00", "264.04", T1032)])
        self.kline(run, "AMZN", [3] * 4, today=False)
        _, _, approved = self.desk.check(run, T1032, [{"action": "TP", "symbol": "US.AMZN", "limit": "AUTO"}])
        self.assertEqual(codes(approved), ["NO_DAILY_RANGE"])
        run, _ = self.desk.begin(T1032)
        self.desk.captures(run, T1032, positions=[position("US.AMZN", 151, "263.419")], quotes=[quote("US.AMZN", "268.00", "268.04", T1032)])
        self.kline(run, "AMZN", [3] * 10)
        _, _, approved = self.desk.check(run, T1032, [{"action": "TP", "symbol": "US.AMZN", "limit": "AUTO"}])
        self.assertEqual(codes(approved), ["TP_NOT_ABOVE_BID"])  # already past the target: SELL instead
        _, _, _, approved = self.desk.fire(T1032, [{"action": "TP", "symbol": SPY_CALL, "limit": "AUTO"}],
                                           positions=[position(SPY_CALL, 5, "2.00")], quotes=[quote(SPY_CALL, "2.00", "2.05", T1032)])
        self.assertEqual(codes(approved), ["MALFORMED"])

    def test_agent_stop_within_the_maximum(self):
        book = dict(positions=[position("US.AAA", 100, 100)])
        _, _, _, approved = self.desk.fire(T1002, [{"action": "STOP", "symbol": "US.AAA", "pct": 0.02}], quotes=[quote("US.AAA", "100.00", "100.02", T1002)], **book)
        self.assertEqual(codes(approved), ["STOP_TOO_WIDE"])
        _, _, _, approved = self.desk.fire(T1002, [{"action": "STOP", "symbol": "US.BBB", "pct": 0.01}], quotes=[], **book)
        self.assertEqual(codes(approved), ["NOT_HELD"])
        _, _, _, approved = self.desk.fire(T1002, [{"action": "STOP", "symbol": "US.AAA", "pct": 0.008, "reason": "tight: scalp"}],
                                           quotes=[quote("US.AAA", "100.00", "100.02", T1002)], **book)
        self.assertEqual(codes(approved), [])
        for last, stopped in (("99.21", False), ("99.20", True)):
            _, _, out, approved = self.desk.fire(T1032, [], quotes=[quote("US.AAA", last, "99.30", T1032, last=last)], **book)
            self.assertEqual([item["role"] for item in approved["submit"]], ["M-STOP"] if stopped else [], last)
        self.assertIn("hard stop -0.80%", out)

    def test_stop_on_entry_and_reset_on_a_new_position(self):
        quotes = [quote("US.AAA", "100.00", "100.02", T1002), quote(SPY_CALL, "2.00", "2.05", T1002)]
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.AAA", "qty": 10, "limit": "MKT", "stop_pct": 0.006},
                                                   {"action": "BUY", "symbol": SPY_CALL, "qty": 2, "limit": "MKT", "stop_pct": 0.25}], quotes=quotes)
        self.assertEqual(codes(approved), [])
        stops = json.loads((self.desk.root / "state-v2" / f"stops-{DAY}.json").read_text(encoding="utf-8"))
        self.assertEqual(stops, {"US.AAA": "0.006", SPY_CALL: "0.25"})
        _, _, _, approved = self.desk.fire(T1032, [], positions=[position(SPY_CALL, 2, "2.00")], quotes=[quote(SPY_CALL, "1.50", "1.55", T1032)])
        self.assertEqual([item["role"] for item in approved["submit"]], ["M-STOP"])  # -25% of the premium
        # too wide on entry: the order stands, the stop stays at the maximum and the item is reported
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.BBB", "qty": 10, "limit": "MKT", "stop_pct": 0.05}],
                                           quotes=[quote("US.BBB", "50.00", "50.02", T1002)])
        self.assertEqual((len(approved["submit"]), codes(approved)), (1, ["STOP_TOO_WIDE"]))
        # a later new position in the same name starts from the maximum again
        self.desk.fire(T1432, [{"action": "BUY", "symbol": "US.AAA", "qty": 10, "limit": "MKT"}], quotes=[quote("US.AAA", "100.00", "100.02", T1432)])
        self.assertNotIn("US.AAA", json.loads((self.desk.root / "state-v2" / f"stops-{DAY}.json").read_text(encoding="utf-8")))


    def test_a_rejected_entry_stop_leaves_the_maximum_not_an_earlier_stop_of_the_date(self):
        self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.AAA", "qty": 10, "limit": "MKT", "stop_pct": 0.006}], quotes=[quote("US.AAA", "100.00", "100.02", T1002)])
        stops = self.desk.root / "state-v2" / f"stops-{DAY}.json"
        self.assertEqual(json.loads(stops.read_text(encoding="utf-8")), {"US.AAA": "0.006"})
        # the morning position is closed; a new one later with a stop above the maximum keeps the maximum, not -0.6%
        _, _, out, approved = self.desk.fire(T1432, [{"action": "BUY", "symbol": "US.AAA", "qty": 10, "limit": "MKT", "stop_pct": 0.05}],
                                             quotes=[quote("US.AAA", "100.00", "100.02", T1432)])
        self.assertEqual((len(approved["submit"]), codes(approved)), (1, ["STOP_TOO_WIDE"]), out)
        self.assertNotIn("US.AAA", json.loads(stops.read_text(encoding="utf-8")))
        # an add to a held position with a stop above the maximum keeps the position's own stop
        self.desk.fire(T1502, [{"action": "STOP", "symbol": "US.AAA", "pct": 0.01}], positions=[position("US.AAA", 10, 100)],
                       quotes=[quote("US.AAA", "100.00", "100.02", T1502)])
        self.desk.fire("2026-11-19T19:42:07Z", [{"action": "BUY", "symbol": "US.AAA", "qty": 5, "limit": "MKT", "stop_pct": 0.05}],
                       positions=[position("US.AAA", 10, 100)], quotes=[quote("US.AAA", "100.00", "100.02", "2026-11-19T19:42:07Z")])
        self.assertEqual(json.loads(stops.read_text(encoding="utf-8")), {"US.AAA": "0.01"})


class ReplayTests(GuardCase):
    """2026-11-18: AMZN 151 @ 263.419 and TJX 279 @ 142.972 bought at 11:02 ET, NAV about 100,600 at the peak."""

    BOOK = dict(
        positions=[position("US.AMZN", 151, "263.419", "266.05"), position("US.TJX", 279, "142.972", "144.20")],
        orders=[order(3299101, "US.AMZN", 1, 151, "263.42", status=4, cum=151, text="V1 ENTRY 2026-11-18-US.AMZN-1 stop=259.10", when="2026-11-19 11:02:20"),
                order(3299102, "US.TJX", 1, 279, "142.98", status=4, cum=279, text="V1 ENTRY 2026-11-18-US.TJX-1 stop=140.80", when="2026-11-19 11:02:24")],
        cash="20334.11", nav="100600.00")

    def test_sell_both_on_a_day_gain_is_approved(self):
        now = "2026-11-19T18:02:07Z"  # 13:02 ET
        quotes = [quote("US.AMZN", "266.02", "266.06", now, last="266.05"), quote("US.TJX", "144.18", "144.21", now, last="144.20")]
        plan = [{"action": "SELL", "symbol": "US.AMZN", "qty": "ALL", "limit": "MKT", "reason": "day gain +0.6%"},
                {"action": "SELL", "symbol": "US.TJX", "qty": "ALL", "limit": "MKT", "reason": "day gain +0.6%"}]
        run, code, out, approved = self.desk.fire(now, plan, quotes=quotes, **self.BOOK)
        self.assertEqual(code, 0, out)
        self.assertEqual(approved["mode"], "OPEN")
        self.assertEqual(approved["rejected"], [])
        self.assertEqual(approved["cancel"], [])
        self.assertEqual([item["params"] for item in approved["submit"]], [
            {"acc_id": "COMP-ACCT", "market": 100, "symbol": "US.AMZN", "order_type": 1, "order_side": 2, "qty": "151", "price": "265.22",
             "order_trade_time_type": 2, "text": "V2 SELL 1302-1"},
            {"acc_id": "COMP-ACCT", "market": 100, "symbol": "US.TJX", "order_type": 1, "order_side": 2, "qty": "279", "price": "143.74",
             "order_trade_time_type": 2, "text": "V2 SELL 1302-2"},
        ])
        self.assertEqual([item["reason"] for item in approved["submit"]], ["day gain +0.6%"] * 2)
        self.assertFalse(any(item["mandatory"] for item in approved["submit"]))
        # the same file is the V1-shaped actions.json the daily summary reads
        self.assertEqual(json.loads((run / "actions.json").read_text(encoding="utf-8")), approved)

    def test_state_shows_the_gain_the_rule_engine_sat_on(self):
        now = "2026-11-19T18:02:07Z"
        run, _ = self.desk.begin(now)
        self.desk.captures(run, now, quotes=[quote("US.AMZN", "266.02", "266.06", now, last="266.05"), quote("US.TJX", "144.18", "144.21", now, last="144.20")], **self.BOOK)
        code, out, _ = self.desk.call(["state", "--now", now, "--run", str(run)])
        self.assertEqual(code, 0)
        self.assertIn("MODE OPEN", out)
        self.assertIn("US.AMZN qty 151 cost 263.419 last 266.050", out)
        self.assertIn("gain +1.00% (397 USD)", out)
        self.assertIn("held 119 min", out)
        self.assertIn("minutes to flatten 150", out)
        self.assertIn("stock positions 2 of 4", out)
        self.assertIn("orders today 2 of 190 (left 188)", out)
        self.assertIn("QUOTES_NEEDED none", out)
        self.assertIn("(empty: this is the first fire of the date)", out)

    def test_resting_take_profit_on_both(self):
        now = "2026-11-19T16:32:07Z"  # 11:32 ET
        quotes = [quote("US.AMZN", "264.00", "264.04", now), quote("US.TJX", "143.30", "143.33", now)]
        plan = [{"action": "TP", "symbol": "US.AMZN", "qty": "ALL", "limit": 265.40, "reason": "bank +0.75%"},
                {"action": "TP", "symbol": "US.TJX", "qty": "ALL", "limit": 144.05, "reason": "bank +0.75%"}]
        _, _, _, approved = self.desk.fire(now, plan, quotes=quotes, **self.BOOK)
        self.assertEqual([(item["role"], item["params"]["qty"], item["params"]["price"], item["params"]["order_side"]) for item in approved["submit"]],
                         [("TP", "151", "265.40", 2), ("TP", "279", "144.05", 2)])


class HumanTests(GuardCase):
    def human(self, now, actions, **captures):
        captures.setdefault("account", None)  # a command run takes no account capture
        return self.desk.fire(now, actions, source="HUMAN", **captures)

    def test_command_orders_are_marked_and_flag_the_position(self):
        run, code, out, approved = self.human(T1002, [{"action": "BUY", "symbol": "US.NVDA", "pct": 0.20, "limit": "MKT", "reason": "buy NVDA 20%"}],
                                              quotes=[quote("US.NVDA", "154.17", "154.21", T1002)])
        self.assertEqual(code, 0, out)
        self.assertEqual(approved["job"], "V2H-OPEN")
        self.assertEqual(submit(approved)[0]["params"]["text"], "V2H BUY 1002-1")
        self.assertEqual(submit(approved)[0]["params"]["qty"], "129")  # floor(20,000 / 154.37)
        self.assertIn(str(Path("runs-human") / DAY), str(run))
        flags = json.loads((self.desk.root / "state-v2" / f"flags-{DAY}.json").read_text(encoding="utf-8"))
        self.assertIn("US.NVDA", flags["held"])

    def test_agent_cannot_sell_a_human_held_position_but_the_stop_can(self):
        self.human(T1002, [{"action": "HOLD", "symbol": "US.TJX", "reason": "hold TJX until I say"}], positions=[position("US.TJX", 279, "142.972")])
        book = dict(positions=[position("US.TJX", 279, "142.972")], orders=[order(7, "US.TJX", 2, 279, "150", text="V2H TP 1002-1")])
        _, _, out, approved = self.desk.fire(T1032, [{"action": "SELL", "symbol": "US.TJX", "qty": "ALL", "limit": "MKT"},
                                                     {"action": "TP", "symbol": "US.TJX", "qty": "ALL", "limit": 145},
                                                     {"action": "BUY", "symbol": "US.TJX", "qty": 1, "limit": "MKT"},
                                                     {"action": "CANCEL", "order_id": 7}],
                                             quotes=[quote("US.TJX", "143.50", "143.53", T1032)], **book)
        self.assertEqual(codes(approved), ["HUMAN_HELD"] * 4)
        self.assertEqual(approved["submit"] + approved["cancel"], [])
        run, _ = self.desk.begin(T1032)
        self.desk.captures(run, T1032, quotes=[quote("US.TJX", "143.50", "143.53", T1032)], **book)
        _, text, _ = self.desk.call(["state", "--now", T1032, "--run", str(run)])
        self.assertIn("HUMAN-HELD", text)
        self.assertIn("HUMAN FLAGS held: US.TJX", text)
        # the hard stop, DAY_STOP and the flatten still sell it
        _, _, _, approved = self.desk.fire(T1032, [], quotes=[quote("US.TJX", "140.00", "140.03", T1032)], **book)
        self.assertEqual([item["role"] for item in approved["submit"]], ["M-STOP"])
        _, _, _, approved = self.desk.fire(T1532, [], quotes=[quote("US.TJX", "143.50", "143.53", T1532)], **book)
        self.assertEqual([item["role"] for item in approved["submit"]], ["M-FLAT"])
        # "release TJX" hands it back
        self.human(T1032, [{"action": "RELEASE", "symbol": "US.TJX"}], positions=book["positions"])
        _, _, _, approved = self.desk.fire(T1032, [{"action": "SELL", "symbol": "US.TJX", "qty": "ALL", "limit": "MKT"}],
                                           quotes=[quote("US.TJX", "143.50", "143.53", T1032)], **book)
        self.assertEqual(codes(approved), [])

    def test_sold_by_command_is_not_bought_back_by_the_agent(self):
        quotes = [quote("US.AMZN", "266.02", "266.06", T1002)]
        _, _, _, approved = self.human(T1002, [{"action": "SELL", "symbol": "US.AMZN", "qty": "ALL", "limit": "MKT", "reason": "sell all AMZN"}],
                                       positions=[position("US.AMZN", 151, "263.419")], orders=[order(7, "US.AMZN", 2, 151, "270")], quotes=quotes)
        self.assertEqual([item["order_id"] for item in approved["cancel"]], [7])
        self.assertEqual(submit(approved)[0]["params"]["text"], "V2H SELL 1002-1")
        _, _, _, approved = self.desk.fire(T1032, [{"action": "BUY", "symbol": "US.AMZN", "qty": 10, "limit": "MKT"}], quotes=[quote("US.AMZN", "266.02", "266.06", T1032)])
        self.assertEqual(codes(approved), ["HUMAN_SOLD"])
        self.human(T1032, [{"action": "MANAGE", "symbol": "US.AMZN"}])
        _, _, _, approved = self.desk.fire(T1032, [{"action": "BUY", "symbol": "US.AMZN", "qty": 10, "limit": "MKT"}], quotes=[quote("US.AMZN", "266.02", "266.06", T1032)])
        self.assertEqual(codes(approved), [])

    def test_desk_limits_are_overridden_and_named(self):
        held = [position(f"US.H{n}", 10, 100) for n in "ABCD"]
        quotes = [quote(f"US.H{n}", "100", "100.02", T1502) for n in "ABCD"] + [quote("US.NEW", "50.00", "50.01", T1502), quote(SPY_CALL, "2.00", "2.05", T1502)]
        _, _, out, approved = self.human(T1502, [{"action": "BUY", "symbol": "US.NEW", "qty": 10, "limit": "MKT"},
                                                 {"action": "BUY", "symbol": SPY_CALL, "qty": 60, "limit": "MKT"}], positions=held, quotes=quotes)
        self.assertEqual(approved["rejected"], [])
        self.assertEqual({item["symbol"]: item["params"]["qty"] for item in approved["submit"]}, {"US.NEW": "10", SPY_CALL: "60"})
        text = " | ".join(approved["overrides"])
        for needle in ("entry outside OPEN mode", "position count above 4", "premium per trade 5% of NAV", "total option premium 10% of NAV"):
            self.assertIn(needle, text)
        self.assertIn("OVERRIDE", out)

    def test_competition_rules_stay_hard_for_a_command(self):
        cases = [
            ([{"action": "BUY", "symbol": "US.PENY", "qty": 10, "limit": "MKT"}], [quote("US.PENY", "0.90", "0.91", T1002)], "PRICE_FLOOR"),
            ([{"action": "BUY", "symbol": "US.TINY", "qty": 10, "limit": "MKT"}], [quote("US.TINY", "10.00", "10.01", T1002, cap="100000000")], "MARKET_CAP"),
            ([{"action": "BUY", "symbol": "HK.00700", "qty": 10, "limit": "MKT"}], [], "NOT_US_SYMBOL"),
            ([{"action": "BUY", "symbol": "US.AAA", "qty": 10, "limit": "MKT"}], [quote("US.AAA", "100", "100.02", T1002, age=500)], "NO_FRESH_QUOTE"),
            ([{"action": "BUY", "symbol": "US.AAA", "qty": 10, "limit": 103.00}], [quote("US.AAA", "100", "100.02", T1002)], "PRICE_BAND"),
            ([{"action": "SELL", "symbol": "US.AAA", "qty": 10, "limit": "MKT"}], [quote("US.AAA", "100", "100.02", T1002)], "NOT_HELD"),
        ]
        for actions, quotes, expected in cases:
            _, _, _, approved = self.human(T1002, actions, quotes=quotes)
            self.assertEqual(codes(approved), [expected])
        # 40%: "buy NVDA 60%" is cut to the rule; cash: no margin
        _, _, out, approved = self.human(T1002, [{"action": "BUY", "symbol": "US.NVDA", "pct": 0.60, "limit": "MKT"}], quotes=[quote("US.NVDA", "154.17", "154.21", T1002)])
        self.assertEqual(submit(approved)[0]["params"]["qty"], "259")  # floor(40,000 / 154.37)
        _, _, _, approved = self.human(T1002, [{"action": "BUY", "symbol": SPY_CALL, "qty": 60, "limit": "MKT"}], quotes=[quote(SPY_CALL, "2.00", "2.05", T1002)], cash="1050")
        self.assertEqual(submit(approved)[0]["params"]["qty"], "5")
        # a command gets a wider price band, not an open one
        _, _, _, approved = self.human(T1002, [{"action": "BUY", "symbol": "US.AAA", "qty": 10, "limit": 101.50}], quotes=[quote("US.AAA", "100", "100.02", T1002)])
        self.assertEqual(codes(approved), [])
        many = [order(n, "US.ZZZ", 1, 1, "10", status=5, text="old") for n in range(1, 191)]
        _, _, _, approved = self.human(T1002, [{"action": "BUY", "symbol": "US.AAA", "qty": 10, "limit": "MKT"}], orders=many, quotes=[quote("US.AAA", "100", "100.02", T1002)])
        self.assertEqual(codes(approved), ["ORDER_COUNT"])

    def test_wrong_account_and_closed_market(self):
        run, _ = self.desk.begin(T1002, "HUMAN")
        self.desk.captures(run, T1002, account="PRACTICE-ACCT")
        code, _, _ = self.desk.check(run, T1002, [], "HUMAN")
        self.assertEqual(code, 2)
        _, out = self.desk.begin(T1602, "HUMAN")
        self.assertIn("V2 SKIP CLOSED", out)

    def test_flatten_everything_cancel_all_pause_resume(self):
        book = dict(positions=[position("US.AAA", 100, 100), position(SPY_CALL, 5, "2.00", "2.00")],
                    orders=[order(7, "US.AAA", 2, 100, "104"), order(8, "US.BBB", 1, 10, "50", text="V2 BUY 1002-2")],
                    quotes=[quote("US.AAA", "100.00", "100.02", T1032), quote(SPY_CALL, "2.00", "2.05", T1032)])
        _, _, _, approved = self.human(T1032, [{"action": "CANCEL_ALL"}], **book)
        self.assertEqual(sorted(item["order_id"] for item in approved["cancel"]), [7, 8])
        self.assertEqual(approved["submit"], [])
        _, _, _, approved = self.human(T1032, [{"action": "FLATTEN_ALL"}, {"action": "PAUSE"}], **book)
        self.assertEqual(sorted(item["order_id"] for item in approved["cancel"]), [7, 8])
        self.assertEqual({item["symbol"]: (item["params"]["qty"], item["params"]["price"], item["params"]["text"][:4]) for item in approved["submit"]},
                         {"US.AAA": ("100", "99.70", "V2H "), SPY_CALL: ("5", "1.90", "V2H ")})
        _, _, _, approved = self.desk.fire(T1032, [{"action": "BUY", "symbol": "US.CCC", "qty": 1, "limit": "MKT"}], quotes=[quote("US.CCC", "10", "10.01", T1032)])
        self.assertEqual(approved["mode"], "MANAGE_ONLY")
        self.assertIn("paused", approved["mode_reason"])
        self.human(T1032, [{"action": "RESUME"}])
        _, _, _, approved = self.desk.fire(T1032, [{"action": "BUY", "symbol": "US.CCC", "qty": 1, "limit": "MKT"}], quotes=[quote("US.CCC", "10", "10.01", T1032)])
        self.assertEqual(approved["mode"], "OPEN")
        self.assertEqual(codes(approved), [])
        # the agent cannot re-buy what the command flattened
        _, _, _, approved = self.desk.fire(T1032, [{"action": "BUY", "symbol": "US.AAA", "qty": 1, "limit": "MKT"}], quotes=[quote("US.AAA", "100", "100.02", T1032)])
        self.assertEqual(codes(approved), ["HUMAN_SOLD"])

    def test_an_agent_run_cannot_claim_to_be_human(self):
        run, _ = self.desk.begin(T1502)
        self.desk.captures(run, T1502, quotes=[quote("US.AAA", "100", "100.02", T1502)])
        _, _, approved = self.desk.check(run, T1502, plan={"source": "HUMAN", "actions": [{"action": "BUY", "symbol": "US.AAA", "qty": 1, "limit": "MKT"}]})
        self.assertEqual(codes(approved), ["MALFORMED_PLAN"])
        self.assertEqual(approved["submit"], [])

    def test_command_is_written_to_the_journal(self):
        run, _ = self.desk.begin(T1002, "HUMAN")
        self.desk.captures(run, T1002, account=None, positions=[position("US.AMZN", 151, "263.419")], quotes=[quote("US.AMZN", "266.02", "266.06", T1002)])
        self.desk.check(run, T1002, plan={"source": "HUMAN", "command": "sell all AMZN", "actions": [{"action": "SELL", "symbol": "US.AMZN", "qty": "ALL", "limit": "MKT"}]})
        journal = (self.desk.root / "state-v2" / f"journal-{DAY}.md").read_text(encoding="utf-8")
        self.assertIn("10:02 HUMAN command: sell all AMZN", journal)
        self.assertIn("10:02 GUARD approved SELL US.AMZN 151 @ 265.22", journal)
        fire, _ = self.desk.begin(T1032)
        self.desk.captures(fire, T1032)
        _, out, _ = self.desk.call(["state", "--now", T1032, "--run", str(fire)])
        self.assertIn("HUMAN command: sell all AMZN", out)

    def test_a_command_buy_reopens_a_date_marked_flat(self):
        state = self.desk.root / "state-v2"
        state.mkdir(parents=True)
        (state / f"day-{DAY}.json").write_text(json.dumps({"trade_date": DAY, "nav_day_start": "100000", "nav_last": "100000", "day_stop": False,
                                                            "flat_at": "2026-11-19T20:33:00Z", "flat_reason": "FLATTEN"}), encoding="utf-8")
        _, out = self.desk.begin(T1547)
        self.assertIn("V2 SKIP the date is complete", out)
        now = "2026-11-19T20:40:07Z"
        self.human(now, [{"action": "BUY", "symbol": "US.AAA", "qty": 1, "limit": "MKT"}], quotes=[quote("US.AAA", "100", "100.02", now)])
        _, out = self.desk.begin(T1547)
        self.assertIn("V2 CAPTURES", out)


class LockTests(GuardCase):
    BOOK = dict(positions=[position("US.AAA", 100, 100)])

    def start(self, now, source):
        run, _ = self.desk.begin(now, source)
        self.desk.captures(run, now, account=None if source == "HUMAN" else "COMP-ACCT", quotes=[quote("US.AAA", "100.00", "100.02", now)], **self.BOOK)
        return run

    SELL = [{"action": "SELL", "symbol": "US.AAA", "qty": 10, "limit": "MKT"}]

    def test_fire_skips_placing_while_a_command_is_placing(self):
        human, fire = self.start(T1002, "HUMAN"), self.start(T1002, "AGENT")
        code, _, approved = self.desk.check(human, T1002, self.SELL, "HUMAN")
        self.assertEqual((code, len(approved["submit"])), (0, 1))
        code, out, approved = self.desk.check(fire, T1002, self.SELL)
        self.assertEqual(code, 0)
        self.assertEqual(approved["submit"] + approved["cancel"], [])
        self.assertEqual(codes(approved), ["OTHER_RUN_PLACING"])
        self.assertIn("this run places nothing", out)
        self.desk.captures(fire, T1002, sub="after", **self.BOOK)
        self.desk.call(["verify", "--now", T1002, "--run", str(fire)])
        self.assertIn("verify=OK", self.desk.status(fire))
        self.assertIn("places nothing", self.desk.status(fire))

    def test_command_waits_for_a_fire_then_needs_new_captures(self):
        fire, human = self.start(T1002, "AGENT"), self.start(T1002, "HUMAN")
        self.desk.check(fire, T1002, self.SELL)
        waits = []

        def finish(seconds):  # the fire finishes placing while the command waits
            waits.append(seconds)
            if len(waits) == 3:
                self.desk.call(["placed", "--run", str(fire)])

        with mock.patch.object(v2_guard, "_sleep", finish):
            code, out, _ = self.desk.check(human, T1002, self.SELL, "HUMAN")
        self.assertEqual(code, 4)
        self.assertEqual(len(waits), 3)
        self.assertIn("V2 RECAPTURE", out)
        self.assertIn("job=V2-RECAPTURE", self.desk.status(human))
        self.assertNotIn("STOP", self.desk.status(human))
        # checking again on the same captures is refused; with new captures it goes through
        code, out, _ = self.desk.check(human, T1002, self.SELL, "HUMAN")
        self.assertEqual(code, 4)
        self.assertIn("were not captured again", out)
        for name in ("positions.json", "orders.json"):
            path = human / "captures" / name
            os.utime(path, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns + 5_000_000_000))
        code, out, approved = self.desk.check(human, T1002, self.SELL, "HUMAN")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(approved["submit"]), 1)

    def test_command_gives_up_after_the_wait(self):
        fire, human = self.start(T1002, "AGENT"), self.start(T1002, "HUMAN")
        self.desk.check(fire, T1002, self.SELL)
        waits = []
        with mock.patch.object(v2_guard, "_sleep", waits.append):
            code, out, _ = self.desk.check(human, T1002, self.SELL, "HUMAN")
        self.assertEqual(code, 4)
        self.assertEqual(len(waits), 30)
        self.assertIn("is placing orders right now", out)

    def test_stale_lock_is_broken_and_forces_new_captures(self):
        fire, later = self.start(T1002, "AGENT"), self.start(T1002, "AGENT")
        self.desk.check(fire, T1002, self.SELL)  # never calls placed
        with mock.patch.object(v2_guard, "_wall", lambda: __import__("time").time() + 181):
            code, out, _ = self.desk.check(later, T1002, self.SELL)
        self.assertEqual(code, 4)
        self.assertIn("another run placed orders", out)

    def test_placed_releases_the_lock_and_marks_the_sequence(self):
        fire = self.start(T1002, "AGENT")
        self.desk.check(fire, T1002, self.SELL)
        lock = self.desk.root / "state-v2" / "placement.lock"
        self.assertTrue(lock.exists())
        code, out, _ = self.desk.call(["placed", "--run", str(fire)])
        self.assertEqual(code, 0)
        self.assertFalse(lock.exists())
        self.assertEqual(json.loads((self.desk.root / "state-v2" / "placement-seq.json").read_text(encoding="utf-8"))["seq"], 1)
        # a run that began before that placement must take new captures; a run that begins after it is fine
        fresh = self.start(T1002, "AGENT")
        code, _, approved = self.desk.check(fresh, T1002, self.SELL)
        self.assertEqual((code, len(approved["submit"])), (0, 1))

    def test_nothing_to_place_takes_no_lock(self):
        fire = self.start(T1002, "AGENT")
        self.desk.check(fire, T1002, [])
        self.assertFalse((self.desk.root / "state-v2" / "placement.lock").exists())


class ProcedureTests(GuardCase):
    def test_begin_writes_a_preliminary_status_and_skips_when_closed(self):
        run, out = self.desk.begin(T1002)
        self.assertIn("V2 CAPTURES mode-by-clock OPEN", out)
        self.assertEqual(run, self.desk.root / "runs" / DAY / "1002")
        self.assertIn("job=STOP-unfinished", self.desk.status(run))
        self.assertTrue((run / "captures").is_dir() and (run / "after").is_dir())
        run, out = self.desk.begin(T1602)
        self.assertIn("V2 SKIP CLOSED", out)
        self.assertEqual(self.desk.status(run), "job=V2-SKIP run=2026-11-19/1602 cancels=0 submits=0 order_ids=none verify=NA notes=CLOSED: outside the regular session")
        self.assertEqual(json.loads((run / "actions.json").read_text(encoding="utf-8"))["submit"], [])
        again, _ = self.desk.begin(T1602)
        self.assertEqual(again.name, "1602-2")

    def test_two_checks_at_most_and_none_after_placing(self):
        run, _ = self.desk.begin(T1002)
        self.desk.captures(run, T1002, quotes=[quote("US.AAA", "100", "100.02", T1002)])
        plan = [{"action": "BUY", "symbol": "US.AAA", "qty": 1, "limit": "MKT"}]
        self.assertEqual(self.desk.check(run, T1002, plan)[0], 0)
        self.assertEqual(self.desk.check(run, T1002, plan)[0], 0)
        code, out, _ = self.desk.check(run, T1002, plan)
        self.assertEqual(code, 2)
        self.assertIn("already run 2 times", out)
        other, _ = self.desk.begin(T1032)
        self.desk.captures(other, T1032, quotes=[quote("US.AAA", "100", "100.02", T1032)])
        self.desk.check(other, T1032, plan)
        self.desk.call(["placed", "--run", str(other)])
        code, out, _ = self.desk.check(other, T1032, plan)
        self.assertEqual(code, 2)
        self.assertIn("already placed", out)

    def test_verify_ok_and_status_line(self):
        now = "2026-11-19T18:02:07Z"
        run, _, _, approved = self.desk.fire(now, [{"action": "SELL", "symbol": "US.AMZN", "qty": "ALL", "limit": "MKT", "reason": "day gain +0.6%"}],
                                             positions=[position("US.AMZN", 151, "263.419")], quotes=[quote("US.AMZN", "266.02", "266.06", now)])
        entry = approved["submit"][0]
        (run / "executed.json").write_text(json.dumps({"at": now, "results": [{"role": "SELL", "symbol": "US.AMZN", "intent_id": entry["intent_id"],
                                                                               "order_id": 3300001, "ret_code": 0, "message": ""}]}), encoding="utf-8")
        self.desk.call(["placed", "--run", str(run)])
        self.desk.captures(run, now, sub="after", nav="100610", cash="100610", account=None,
                           orders=[order(3300001, "US.AMZN", 2, 151, "265.22", status=4, cum=151, fill="266.01", text=entry["params"]["text"], when="2026-11-19 13:03:10")])
        code, out, _ = self.desk.call(["verify", "--now", "2026-11-19T18:04:00Z", "--run", str(run)])
        self.assertEqual(code, 0, out)
        self.assertIn("SELL SELL US.AMZN qty 151 limit 265.22 -> FILLED filled 151 @ 266.01 order_id 3300001", out)
        self.assertEqual(self.desk.status(run), "job=V2-OPEN run=2026-11-19/1302 cancels=0 submits=1 order_ids=3300001 verify=OK notes=none")
        self.assertEqual(json.loads((run / "verify.json").read_text(encoding="utf-8"))["status"], "OK")
        day = json.loads((self.desk.root / "state-v2" / f"day-{DAY}.json").read_text(encoding="utf-8"))
        self.assertEqual(day["nav_last"], "100610")

    def test_verify_reports_a_rejected_sell_and_the_next_fire_retries(self):
        book = dict(positions=[position("US.AAA", 100, 100)], orders=[order(7, "US.AAA", 2, 100, "104")])
        run, _, _, approved = self.desk.fire(T1032, [], quotes=[quote("US.AAA", "98.00", "98.02", T1032)], **book)
        entry = approved["submit"][0]
        self.assertEqual(entry["role"], "M-STOP")
        (run / "executed.json").write_text(json.dumps({"at": T1032, "results": [
            {"role": "CANCEL", "symbol": "US.AAA", "order_id": 7, "ret_code": 0, "message": ""},
            {"role": "M-STOP", "symbol": "US.AAA", "intent_id": entry["intent_id"], "order_id": None, "ret_code": -5, "message": "backend business error"}]}), encoding="utf-8")
        self.desk.call(["placed", "--run", str(run)])
        self.desk.captures(run, T1032, sub="after", positions=book["positions"], orders=[order(7, "US.AAA", 2, 100, "104", status=5)])
        code, out, _ = self.desk.call(["verify", "--now", T1032, "--run", str(run)])
        self.assertEqual(code, 0)
        self.assertIn("SELL_REJECTED M-STOP SELL US.AAA 100 @ 97.70: ret_code -5 backend business error", out)
        self.assertIn("verify=MISMATCH", self.desk.status(run))
        self.assertIn("SELL_REJECTED", self.desk.status(run))
        journal = (self.desk.root / "state-v2" / f"journal-{DAY}.md").read_text(encoding="utf-8")
        self.assertIn("SELL_REJECTED", journal)
        # the next fire sees the position still there and emits the stop again (no working order left to cancel)
        _, _, _, approved = self.desk.fire("2026-11-19T16:02:07Z", [], positions=book["positions"], orders=[order(7, "US.AAA", 2, 100, "104", status=5)],
                                           quotes=[quote("US.AAA", "98.00", "98.02", "2026-11-19T16:02:07Z")])
        self.assertEqual([item["role"] for item in approved["submit"]], ["M-STOP"])
        self.assertEqual(approved["cancel"], [])

    def test_verify_partial_unapproved_and_left_working(self):
        run, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.AAA", "qty": 1, "limit": "MKT"}, {"action": "CANCEL", "order_id": 7}],
                                             orders=[order(7, "US.BBB", 1, 5, "10", text="V2 BUY 0945-1")], quotes=[quote("US.AAA", "100", "100.02", T1002)])
        intent = approved["submit"][0]["intent_id"]
        (run / "executed.json").write_text(json.dumps({"results": [{"role": "BUY", "symbol": "US.AAA", "intent_id": intent, "order_id": None, "ret_code": -1, "message": "refused"}]}), encoding="utf-8")
        self.desk.captures(run, T1002, sub="after", orders=[order(7, "US.BBB", 1, 5, "10", status=5, text="V2 BUY 0945-1")])
        self.desk.call(["verify", "--now", T1002, "--run", str(run)])
        self.assertIn("verify=PARTIAL", self.desk.status(run))
        self.assertIn("BUY_REJECTED", self.desk.status(run))
        # an order the guard did not approve, and a cancel that did not take
        run, _, _, approved = self.desk.fire(T1032, [{"action": "CANCEL", "order_id": 7}], orders=[order(7, "US.BBB", 1, 5, "10", text="V2 BUY 0945-1")])
        (run / "executed.json").write_text(json.dumps({"results": [{"role": "BUY", "symbol": "US.XXX", "intent_id": "made-up", "order_id": 55, "ret_code": 0}]}), encoding="utf-8")
        self.desk.captures(run, T1032, sub="after", orders=[order(7, "US.BBB", 1, 5, "10", text="V2 BUY 0945-1")])
        _, out, _ = self.desk.call(["verify", "--now", T1032, "--run", str(run)])
        self.assertIn("verify=MISMATCH", self.desk.status(run))
        self.assertIn("UNAPPROVED order", out)
        self.assertIn("cancel 7 US.BBB left working", out)

    def test_verify_with_nothing_approved_needs_no_second_capture(self):
        run, _, _, _ = self.desk.fire(T1002, [])
        code, _, _ = self.desk.call(["verify", "--now", T1002, "--run", str(run)])
        self.assertEqual(code, 0)
        self.assertEqual(self.desk.status(run), "job=V2-OPEN run=2026-11-19/1002 cancels=0 submits=0 order_ids=none verify=OK notes=none")

    def test_flat_after_the_flatten_completes_the_date(self):
        run, _, _, approved = self.desk.fire(T1532, [], positions=[position("US.AAA", 100, 100)], quotes=[quote("US.AAA", "100.00", "100.02", T1532)])
        entry = approved["submit"][0]
        (run / "executed.json").write_text(json.dumps({"results": [{"role": "M-FLAT", "symbol": "US.AAA", "intent_id": entry["intent_id"], "order_id": 9, "ret_code": 0}]}), encoding="utf-8")
        self.desk.captures(run, T1532, sub="after", orders=[order(9, "US.AAA", 2, 100, "99.70", status=4, cum=100, text=entry["params"]["text"], when="2026-11-19 15:33:00")])
        self.desk.call(["verify", "--now", T1532, "--run", str(run)])
        self.assertIn("verify=OK", self.desk.status(run))
        _, out = self.desk.begin(T1547)
        self.assertIn("V2 SKIP the date is complete", out)
        # still held after the second flatten fire: an alert for the Risk Manager
        desk = Desk(self)
        run, _, _, approved = desk.fire(T1547, [], positions=[position("US.AAA", 100, 100)], quotes=[quote("US.AAA", "100.00", "100.02", T1547)])
        entry = approved["submit"][0]
        (run / "executed.json").write_text(json.dumps({"results": [{"role": "M-FLAT", "symbol": "US.AAA", "intent_id": entry["intent_id"], "order_id": 9, "ret_code": 0}]}), encoding="utf-8")
        desk.captures(run, T1547, sub="after", positions=[position("US.AAA", 100, 100)], orders=[order(9, "US.AAA", 2, 100, "99.00", text=entry["params"]["text"], when="2026-11-19 15:48:00")])
        desk.call(["verify", "--now", T1547, "--run", str(run)])
        self.assertIn("verify=MISMATCH", desk.status(run))
        self.assertIn("close by hand", desk.status(run))

    def test_an_entry_on_a_released_date_opens_it_for_the_flatten_fires(self):
        # a date that DAY_STOP (a wrong protect peak) made flat, released by hand with "day_stop": false only
        self.desk.config.write_text(json.dumps({"v2": LIVE_V2}), encoding="utf-8")
        released = {"trade_date": DAY, "nav_day_start": "100000", "nav_last": "100000", "day_stop": False, "day_stop_reason": "PROTECT_FLOOR",
                    "flat_at": T0932, "flat_reason": "DAY_STOP"}
        for action, source in (("BUY", "AGENT"), ("SHORT", "AGENT"), ("SHORT", "HUMAN")):
            for name in ("state-v2", "state-comp"):
                folder = self.desk.root / name
                folder.mkdir(exist_ok=True)
                (folder / f"day-{DAY}.json").write_text(json.dumps(released), encoding="utf-8")
            _, out = self.desk.begin(T1532)
            self.assertIn("V2 SKIP the date is complete", out)
            _, code, out, approved = self.desk.fire(T1032, [{"action": action, "symbol": "US.AAA", "qty": 10, "limit": "MKT"}], source=source,
                                                    account=None if source == "HUMAN" else "COMP-ACCT", quotes=[quote("US.AAA", "100.00", "100.02", T1032)])
            self.assertEqual((code, [item["role"] for item in approved["submit"]]), (0, [action]), out)
            for name in ("state-v2", "state-comp"):
                day = json.loads((self.desk.root / name / f"day-{DAY}.json").read_text(encoding="utf-8"))
                self.assertEqual((day["flat_at"], day["flat_reason"]), (None, None), (action, source, name))
            _, out = self.desk.begin(T1532)
            self.assertIn("V2 CAPTURES mode-by-clock FLATTEN", out, (action, source))

    def test_a_slow_half_day_fire_is_not_the_last_fire(self):
        # 11-27: the flatten retry is at 12:47 and the fires run at 12:32, 12:42 and 12:52; a 12:42 fire that verifies after 12:47
        held = [position("US.SPY", 72, "600.00")]
        for begin_at, verify_at, last in (("2026-11-27T17:42:04Z", "2026-11-27T17:47:30Z", False), ("2026-11-27T17:52:04Z", "2026-11-27T17:54:30Z", True)):
            desk = Desk(self)
            run, _ = desk.begin(begin_at)
            desk.captures(run, begin_at, positions=held, quotes=[quote("US.SPY", "600.00", "600.05", begin_at)])
            code, out, approved = desk.check(run, begin_at, [])
            entry = submit(approved)[0]
            self.assertEqual((code, approved["mode"], entry["role"]), (0, "FLATTEN", "M-FLAT"), out)
            (run / "executed.json").write_text(json.dumps({"results": [{"role": "M-FLAT", "symbol": "US.SPY", "intent_id": entry["intent_id"], "order_id": 9, "ret_code": 0}]}), encoding="utf-8")
            desk.call(["placed", "--run", str(run)])
            desk.captures(run, verify_at, sub="after", positions=held, orders=[order(9, "US.SPY", 2, 72, entry["params"]["price"], text=entry["params"]["text"], when="2026-11-27 12:43:00")])
            desk.call(["verify", "--now", verify_at, "--run", str(run)])
            if last:
                self.assertIn("verify=MISMATCH", desk.status(run))
                self.assertIn("positions still held after the second flatten fire: US.SPY - Risk Manager: close by hand", desk.status(run))
            else:
                self.assertIn("verify=OK", desk.status(run))
                self.assertNotIn("close by hand", desk.status(run))

    def test_a_traceback_never_leaves_a_run_without_status(self):
        run, _ = self.desk.begin(T1002)
        self.desk.captures(run, T1002)
        for command in ("state", "check", "verify"):
            (run / "status.txt").unlink()
            with mock.patch.object(v2_guard, "Book", side_effect=RuntimeError("boom")), mock.patch.object(v2_guard, "_read_optional", wraps=v2_guard._read_optional):
                if command == "verify":
                    (run / "approved.json").write_text(json.dumps({"job": "V2-OPEN", "cancel": [], "submit": [], "notes": []}), encoding="utf-8")
                code, _, err = self.desk.call([command, "--now", T1002, "--run", str(run)])
            self.assertEqual(code, 2, command)
            self.assertIn("RuntimeError: boom", err)
            self.assertIn("job=STOP-guard-error", self.desk.status(run))
            self.assertIn("verify=STOP", self.desk.status(run))
        # unreadable capture: named, exit 2, status written
        (run / "captures" / "positions.json").write_text("{", encoding="utf-8")
        code, _, err = self.desk.call(["check", "--now", T1002, "--run", str(run)])
        self.assertEqual(code, 2)
        self.assertIn("positions.json", err)
        self.assertIn("job=STOP-input", self.desk.status(run))
        # verify without a finished check
        other, _ = self.desk.begin(T1032)
        code, _, _ = self.desk.call(["verify", "--now", T1032, "--run", str(other)])
        self.assertEqual(code, 2)
        self.assertIn("job=STOP-nocheck", self.desk.status(other))

    def test_rehearsal_is_a_dry_run_on_its_own_state(self):
        run, out = self.desk.begin(T1002, rehearsal=True)
        self.assertIn("REHEARSAL", out)
        self.assertEqual(run, self.desk.root / "rehearsal" / "runs" / DAY / "1002")
        self.desk.captures(run, T1002, quotes=[quote("US.AAA", "100", "100.02", T1002)])
        code, out, approved = self.desk.check(run, T1002, [{"action": "BUY", "symbol": "US.AAA", "qty": 1, "limit": "MKT"}])
        self.assertTrue(approved["dry_run"])
        self.assertIn("DRY RUN - PLACE NOTHING", out)
        self.assertEqual(len(approved["submit"]), 1)
        code, _, _ = self.desk.call(["verify", "--now", T1002, "--run", str(run)])
        self.assertEqual(code, 0)
        self.assertIn("verify=NA", self.desk.status(run))
        self.assertIn("dry run: nothing placed", self.desk.status(run))
        self.assertFalse((self.desk.root / "state-v2").exists())
        self.assertFalse((self.desk.root / "state-comp").exists())
        self.assertFalse((self.desk.root / "logs").exists())
        self.assertTrue((self.desk.root / "rehearsal" / "state-v2" / f"day-{DAY}.json").exists())
        self.assertFalse((self.desk.root / "rehearsal" / "state-v2" / "placement.lock").exists())
        log = (self.desk.root / "rehearsal" / "logs" / "decisions.jsonl").read_text(encoding="utf-8")
        self.assertIn("dry-run:", log)

    def test_journal_and_peaks_carry_between_fires(self):
        run, _ = self.desk.begin(T1002)
        self.desk.captures(run, T1002, positions=[position("US.AAA", 100, 100)], quotes=[quote("US.AAA", "101.00", "101.02", T1002)])
        self.desk.call(["state", "--now", T1002, "--run", str(run)])
        self.desk.check(run, T1002, plan={"source": "AGENT", "view": "tape is firm", "journal": ["AAA: momentum long, wait for 102", "no options today"],
                                         "actions": [{"action": "HOLD", "symbol": "US.AAA", "reason": "thesis intact"}]})
        run, _ = self.desk.begin(T1032)
        self.desk.captures(run, T1032, positions=[position("US.AAA", 100, 100)], quotes=[quote("US.AAA", "100.20", "100.22", T1032)])
        _, out, _ = self.desk.call(["state", "--now", T1032, "--run", str(run)])
        self.assertIn("10:02 AGENT view: tape is firm", out)
        self.assertIn("10:02 AGENT AAA: momentum long, wait for 102", out)
        self.assertIn("10:02 GUARD keep US.AAA: thesis intact", out)
        self.assertIn("gain +0.20% (20 USD) peak today +1.00% give-back 0.80%", out)
        self.assertIn("stop -1.50% held", out)
        self.assertIn("MARKET no US.SPY", out)
        self.assertEqual((run / "state.txt").read_text(encoding="utf-8").strip(), out.strip())

    def test_decision_log_lines(self):
        _, _, _, _ = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.AAA", "qty": 1, "limit": "MKT"}, {"action": "BUY", "symbol": "US.BBB", "qty": 1, "limit": "MKT"}],
                                    quotes=[quote("US.AAA", "100", "100.02", T1002)])
        rows = [json.loads(line) for line in (self.desk.root / "logs" / "decisions.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual({row["actor"] for row in rows}, {"v2_guard.py"})
        self.assertEqual({row["run_id"] for row in rows}, {"2026-11-19/1002"})
        got = {(row["decision"], row["reason_code"], row["symbol"]) for row in rows}
        self.assertIn(("STATE_CHANGE", "DAY_START_RECORDED", None), got)
        self.assertIn(("APPROVE", "BUY", "US.AAA"), got)
        self.assertIn(("REJECT", "NO_FRESH_QUOTE", "US.BBB"), got)

    def test_python38_syntax(self):
        import ast
        for name in ("v2_guard.py", "v2_tools.py"):
            source = (PROJECT_ROOT / "scripts" / name).read_text(encoding="utf-8")
            ast.parse(source, feature_version=(3, 8))
            self.assertNotIn("\r", source)


class WriteJsonTests(unittest.TestCase):
    def test_every_write_has_its_own_temp_file_and_a_failed_replace_leaves_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "state.json")
            temps, real = [], os.replace

            def spy(source, target):
                temps.append(source)
                real(source, target)

            with mock.patch.object(v2_guard.os, "replace", spy):
                v2_guard._write_json(path, {"n": 1})
                v2_guard._write_json(path, {"n": 2})
            self.assertEqual(len(set(temps)), 2)
            self.assertTrue(all(name.startswith(path + ".") and name.endswith(".tmp") for name in temps))
            with mock.patch.object(v2_guard.os, "replace", side_effect=OSError("busy")):
                with self.assertRaises(OSError):
                    v2_guard._write_json(path, {"n": 3})
            self.assertEqual(os.listdir(tmp), ["state.json"])
            with open(path, encoding="utf-8") as handle:
                self.assertEqual(json.load(handle), {"n": 2})


class V1CompatibilityTests(GuardCase):
    def test_day_file_is_mirrored_in_the_form_v1_reads(self):
        run, _ = self.desk.begin(T1002)
        self.desk.captures(run, T1002, nav="100600")
        self.desk.call(["state", "--now", T1002, "--run", str(run)])
        day = v1_tick._read_day(str(self.desk.root / "state-comp"), DAY)
        self.assertEqual(day["nav_day_start"], Decimal("100600"))
        self.assertFalse(day["day_stop"])

    def test_nav_day_start_is_adopted_from_a_v1_day_file(self):
        folder = self.desk.root / "state-comp"
        folder.mkdir(parents=True)
        (folder / f"day-{DAY}.json").write_text(json.dumps({"trade_date": DAY, "nav_day_start": "100000", "nav_last": "100100", "day_stop": False,
                                                             "day_stop_reason": None, "day_stop_since": None, "flat_at": None, "flat_reason": None}), encoding="utf-8")
        run, _ = self.desk.begin(T1032)
        self.desk.captures(run, T1032, nav="99000")
        _, out, _ = self.desk.call(["state", "--now", T1032, "--run", str(run)])
        self.assertIn("day start 100000.00", out)
        self.assertIn("adopted from the V1 day file", out)

    def test_halt_file_of_v1_is_honoured(self):
        folder = self.desk.root / "state-comp"
        folder.mkdir(parents=True)
        (folder / "HALT").write_text("{}", encoding="utf-8")
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.AAA", "qty": 1, "limit": "MKT"}], quotes=[quote("US.AAA", "100", "100.02", T1002)])
        self.assertEqual(approved["mode"], "DAY_STOP")
        self.assertIn("HALT", approved["mode_reason"])

    def test_daily_summary_reads_a_v2_date(self):
        now = "2026-11-19T18:02:07Z"
        run, _, _, approved = self.desk.fire(now, [{"action": "SELL", "symbol": "US.AMZN", "qty": "ALL", "limit": "MKT", "reason": "day gain +0.6%"}],
                                             positions=[position("US.AMZN", 151, "263.419")], quotes=[quote("US.AMZN", "266.02", "266.06", now)], nav="100600")
        entry = approved["submit"][0]
        (run / "executed.json").write_text(json.dumps({"at": now, "results": [{"role": "SELL", "symbol": "US.AMZN", "intent_id": entry["intent_id"], "order_id": 3300001, "ret_code": 0, "message": ""}]}), encoding="utf-8")
        self.desk.captures(run, now, sub="after", nav="100610", cash="100610",
                           orders=[order(3299101, "US.AMZN", 1, 151, "263.42", status=4, cum=151, text="V2 BUY 1102-1", when="2026-11-19 11:02:20"),
                                   order(3300001, "US.AMZN", 2, 151, "265.22", status=4, cum=151, fill="266.01", text=entry["params"]["text"], when="2026-11-19 13:03:10")])
        self.desk.call(["verify", "--now", now, "--run", str(run)])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = v1_summary.main(["--date", DAY, "--root", str(self.desk.root)])
        report = out.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("- Account: `COMP-ACCT`", report)
        self.assertIn("NAV at the first tick: 100,600.00", report)
        self.assertIn("Day P&L: +10.00", report)
        self.assertIn("| 1302 | V2-OPEN | 0 | 1 | OK |", report)
        self.assertIn("| 1302 | SELL | US.AMZN | 151 | 265.22 | day gain +0.6% | 3300001 | 0 |", report)
        self.assertIn("| US.AMZN | 151 | 263.42 | 151 | 266.01 |", report)
        self.assertNotIn("no status.txt", report)
        self.assertNotIn("no readable day file", report)


# the v2 block of the live config on 2026-11-21, and the one planned for the relay of 2026-11-22
LIVE_V2 = {"day_stop_pct": "0.06", "day_gain_lock_pct": "0", "option_premium_per_trade_pct": "0.05", "option_premium_total_pct": "0.10",
           "max_stock_positions": 10, "stock_stop_pct": "0.08", "entry_start": "09:35", "short_enabled": True, "short_open_side": 2,
           "short_cover_side": 1, "stock_stop_overrides": {"US.SOXL": "0.151"}}
INDEX_ETFS = ("US.SPY", "US.QQQ", "US.IWM", "US.DIA")
# the planned block follows the judges' brief (11-21: strategy design and risk management, not only the return):
# stock ceiling 5%, all four index ETFs 2.5%, option premium 10% in all, the floor at +5% with a USD 1,500 giveback
PLANNED_V2 = dict(LIVE_V2, day_stop_pct="0.03", stock_stop_pct="0.05", max_short_exposure_pct="1.00",
                  stock_stop_overrides={symbol: "0.025" for symbol in INDEX_ETFS},
                  etf_weight_overrides={symbol: "0.80" for symbol in INDEX_ETFS},
                  protect_trigger_pct="0.06", protect_floor_pct="0.05", protect_giveback_pct="0.015")


class EtfCapTests(GuardCase):
    """v2.etf_weight_overrides: an approved cap for index ETFs in place of the 40% per-stock rule."""

    def use(self, block):
        self.desk.config.write_text(json.dumps({"v2": block}), encoding="utf-8")

    def spy(self, now=T1002):
        return [quote("US.SPY", "599.95", "600.00", now, last="600.00")]

    def test_live_config_loads_with_both_features_off_and_the_planned_one_loads(self):
        self.use(LIVE_V2)
        settings = v2_guard.load_settings(str(self.desk.config))
        self.assertEqual(settings["etf_weight_overrides"], {})
        self.assertEqual((settings["protect_trigger_pct"], settings["protect_floor_pct"], settings["protect_giveback_pct"]), (Decimal("0"),) * 3)
        self.assertIsNone(v2_guard.protect_floor(settings, Decimal("110000")))
        self.assertEqual(v2_guard.weight_cap("US.SPY", settings), (Decimal("0.40"), "40%", "the 40% per-stock rule", "CAP_40"))
        self.use(PLANNED_V2)
        settings = v2_guard.load_settings(str(self.desk.config))
        self.assertEqual(v2_guard.weight_cap("US.QQQ", settings), (Decimal("0.80"), "80% ETF", "the 80% ETF rule", "CAP_ETF"))
        self.assertEqual(v2_guard.weight_cap("US.NVDA", settings)[0], Decimal("0.40"))
        self.assertEqual(v2_guard.weight_cap("US.SOXL", settings)[0], Decimal("0.40"))
        # the stop overrides tighten the index ETFs under the 8% stock ceiling
        self.assertEqual([v2_guard.stop_ceiling(s, settings) for s in ("US.SPY", "US.IWM", "US.NVDA", "US.SOXL")],
                         [Decimal("0.025"), Decimal("0.025"), Decimal("0.05"), Decimal("0.05")])
        self.assertEqual((settings["max_short_exposure_pct"], settings["option_premium_total_pct"], settings["day_stop_pct"]),
                         (Decimal("1.00"), Decimal("0.10"), Decimal("0.03")))
        self.assertEqual((settings["protect_floor_pct"], settings["protect_giveback_pct"]), (Decimal("0.05"), Decimal("0.015")))

    def test_an_etf_buy_uses_its_approved_cap(self):
        self.use(PLANNED_V2)
        # 70% of NAV: 116 x 600 = 69,600 fits the 80,000 ETF cap; nothing is cut
        _, code, out, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.SPY", "pct": 0.70, "limit": 600.00}], quotes=self.spy())
        self.assertEqual(code, 0, out)
        self.assertEqual(codes(approved), [], out)
        self.assertEqual(submit(approved, "US.SPY")[0]["params"]["qty"], "116")
        self.assertNotIn("cut to", out)
        # 90%: cut to floor(80,000 / 600) = 133 by the ETF rule
        _, _, out, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.SPY", "pct": 0.90, "limit": 600.00}], quotes=self.spy())
        self.assertEqual(submit(approved, "US.SPY")[0]["params"]["qty"], "133")
        self.assertIn("US.SPY: quantity 150 cut to 133 by the 80% ETF rule", out)
        # held at the cap: nothing fits, with the ETF code and room
        _, _, out, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.SPY", "qty": 10, "limit": 600.00}],
                                             positions=[position("US.SPY", 133, 600)], quotes=self.spy(), cash="20200")
        self.assertEqual(codes(approved), ["CAP_ETF"])
        self.assertIn("80% ETF room 200 USD", out)
        # free cash still binds: (50,000 - 25) / 600 = 83
        _, _, out, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.SPY", "pct": 0.70, "limit": 600.00}], quotes=self.spy(), cash="50000")
        self.assertEqual(submit(approved, "US.SPY")[0]["params"]["qty"], "83")
        self.assertIn("free cash (no margin)", out)
        # a stock keeps the 40% per-stock rule under the same config
        _, _, out, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.NVDA", "pct": 0.70, "limit": 100.00}],
                                             quotes=[quote("US.NVDA", "99.99", "100.00", T1002, last="100.00")])
        self.assertEqual(submit(approved, "US.NVDA")[0]["params"]["qty"], "400")
        self.assertIn("cut to 400 by the 40% per-stock rule", out)
        # the ETF cap still counts the 40% base: min(NAV, initial assets)
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.SPY", "pct": 0.90, "limit": 600.00}], quotes=self.spy(),
                                           cash="150000", nav="150000")
        self.assertEqual(submit(approved, "US.SPY")[0]["params"]["qty"], "133")

    def test_without_the_override_an_etf_is_cut_to_40_pct(self):
        self.use(LIVE_V2)
        _, _, out, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.SPY", "pct": 0.70, "limit": 600.00}], quotes=self.spy())
        self.assertEqual(submit(approved, "US.SPY")[0]["params"]["qty"], "66")  # floor(40,000 / 600)
        self.assertIn("cut to 66 by the 40% per-stock rule", out)
        _, _, out, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.SPY", "qty": 10, "limit": 600.00}],
                                             positions=[position("US.SPY", 66, 600)], quotes=self.spy(), cash="60400")
        self.assertEqual(codes(approved), ["CAP_40"])
        self.assertIn("(40% room 400 USD", out)

    def test_an_etf_short_uses_its_approved_cap(self):
        self.use(PLANNED_V2)
        qqq = quote("US.QQQ", "500.00", "500.05", T1002)  # MKT short limit floor(500.00 x 0.999) = 499.50
        aaa = quote("US.AAA", "50.00", "50.02", T1002)  # 49.95
        _, code, out, approved = self.desk.fire(T1002, [{"action": "SHORT", "symbol": "US.QQQ", "qty": 1000, "limit": "MKT"}], quotes=[qqq])
        self.assertEqual(code, 0, out)
        self.assertEqual(submit(approved, "US.QQQ")[0]["params"]["qty"], "160")  # floor(80,000 / 499.50)
        self.assertIn("cut to 160 by the 80% ETF rule", out)
        # a stock short keeps 40%
        _, _, out, approved = self.desk.fire(T1002, [{"action": "SHORT", "symbol": "US.AAA", "qty": 2000, "limit": "MKT"}], quotes=[aaa])
        self.assertEqual(submit(approved, "US.AAA")[0]["params"]["qty"], "800")
        self.assertIn("cut to 800 by the 40% per-stock rule", out)
        # total short exposure still binds: 100% of NAV less a 40,000 short held = 60,000 -> 120
        _, _, out, approved = self.desk.fire(T1002, [{"action": "SHORT", "symbol": "US.QQQ", "qty": 1000, "limit": "MKT"}], quotes=[qqq, aaa],
                                             positions=[position("US.AAA", -800, 50)], cash="60000")
        self.assertEqual(submit(approved, "US.QQQ")[0]["params"]["qty"], "120")
        self.assertIn("total short exposure 100% of NAV", out)
        # the cash buffer still binds: (30,000 - 25) / (499.50 x 0.60) = 100
        _, _, out, approved = self.desk.fire(T1002, [{"action": "SHORT", "symbol": "US.QQQ", "qty": 1000, "limit": "MKT"}], quotes=[qqq], cash="30000")
        self.assertEqual(submit(approved, "US.QQQ")[0]["params"]["qty"], "100")
        self.assertIn("free cash 60% of the short", out)
        # held short at the cap: nothing fits
        _, _, out, approved = self.desk.fire(T1002, [{"action": "SHORT", "symbol": "US.QQQ", "qty": 10, "limit": "MKT"}], quotes=[qqq],
                                             positions=[position("US.QQQ", -160, 500)], cash="180000")
        self.assertEqual(codes(approved), ["CAP_ETF"])
        self.assertIn("80% ETF room 0 USD", out)

    def test_the_tightened_etf_stop_fires(self):
        self.use(PLANNED_V2)
        for last, stopped in (("585.01", False), ("585.00", True)):  # -2.5% from 600
            _, _, _, approved = self.desk.fire(T1032, [], positions=[position("US.SPY", 100, 600)], quotes=[quote("US.SPY", last, "585.10", T1032, last=last)])
            self.assertEqual([item["role"] for item in approved["submit"]], ["M-STOP"] if stopped else [], last)
        _, _, _, approved = self.desk.fire(T1002, [{"action": "BUY", "symbol": "US.SPY", "qty": 10, "limit": 600.00, "stop_pct": 0.03}], quotes=self.spy())
        self.assertEqual(codes(approved), ["STOP_TOO_WIDE"])

    def test_state_lists_the_etf_caps_only_when_set(self):
        self.use(PLANNED_V2)
        run, _, _, _ = self.desk.fire(T1002, [], quotes=self.spy())
        code, out, _ = self.desk.call(["state", "--run", str(run), "--now", T1002])
        self.assertEqual(code, 0, out)
        self.assertIn("per stock max 40000 USD  ETF caps US.DIA 80% (80000 USD), US.IWM 80% (80000 USD), US.QQQ 80% (80000 USD), US.SPY 80% (80000 USD)  free cash", out)
        self.assertIn("US.SPY stop at most -2.5% (approved override)", out)
        self.use(LIVE_V2)
        run, _, _, _ = self.desk.fire(T1032, [], quotes=self.spy(T1032))
        _, out, _ = self.desk.call(["state", "--run", str(run), "--now", T1032])
        self.assertNotIn("ETF caps", out)

    def test_config_validation(self):
        for bad in ({"US.SPY": "1.01"}, {"US.SPY": "0"}, {"US.SPY": "-0.5"}, {"US.SPY": "lots"}, {"US.SPY": None}, {"SPY": "0.8"},
                    {SPY_CALL: "0.8"}, ["US.SPY"], "US.SPY"):
            self.use({"etf_weight_overrides": bad})
            with self.assertRaises(v2_guard.GuardError, msg=str(bad)):
                v2_guard.load_settings(str(self.desk.config))
        self.use({"etf_weight_overrides": {"US.SPY": "1.00"}, "max_stock_weight_pct": "0.40"})
        self.assertEqual(v2_guard.load_settings(str(self.desk.config))["etf_weight_overrides"], {"US.SPY": Decimal("1.00")})
        self.use({"etf_weight_overrides": {"US.SPY": "0.80"}, "max_stock_weight_pct": "0.80"})  # the 40% stock rule itself stays hard
        with self.assertRaises(v2_guard.GuardError):
            v2_guard.load_settings(str(self.desk.config))


class ProtectFloorTests(GuardCase):
    """v2.protect_*: lock a total-return floor once the peak NAV reaches the trigger."""

    PROTECT = {"protect_trigger_pct": "0.06", "protect_floor_pct": "0.045", "protect_giveback_pct": "0.02"}

    def setUp(self):
        super().setUp()
        self.use(self.PROTECT)

    def use(self, block):
        self.desk.config.write_text(json.dumps({"v2": block}), encoding="utf-8")

    def state(self, now, nav, **captures):
        run, _ = self.desk.begin(now)
        captures.setdefault("cash", nav)
        self.desk.captures(run, now, nav=nav, **captures)
        code, out, _ = self.desk.call(["state", "--now", now, "--run", str(run)])
        self.assertEqual(code, 0, out)
        return out

    def fire(self, now, nav, actions=None, **captures):
        captures.setdefault("cash", nav)
        return self.desk.fire(now, actions if actions is not None else [], nav=nav, **captures)

    def reached(self, nav, first=T0945, second=T1002):
        """Captures of runs at the NAV until the peak is that NAV: the second confirms it (with
        v2.protect_peak_step_pct, each run after the first raises it one step at most)."""
        self.state(first, nav)
        for _ in range(20):
            out = self.state(second, nav)
            if Decimal(self.peak()["peak_nav"]) >= Decimal(nav):
                return out
        self.fail(f"the peak did not reach {nav}")

    def peak(self, name="total-peak.json"):
        return json.loads((self.desk.root / "state-v2" / name).read_text(encoding="utf-8"))

    def day(self, trade_date=DAY):
        return json.loads((self.desk.root / "state-v2" / f"day-{trade_date}.json").read_text(encoding="utf-8"))

    def rows(self):
        return [(row["decision"], row["reason_code"]) for row in
                (json.loads(line) for line in (self.desk.root / "logs" / "decisions.jsonl").read_text(encoding="utf-8").splitlines())]

    def test_not_armed_below_the_trigger(self):
        out = self.state(T1002, "105999.99")
        self.assertIn("MODE OPEN", out)
        self.assertIn("protect not armed (trigger +6.0%, peak 100,000.00) (a new high counts once a capture of the next run confirms it)", out)
        self.assertNotIn("unreadable", out)
        # the peak starts at the USD 100,000 start; 105,999.99 is a candidate until another run's capture confirms it
        self.assertEqual((self.peak()["peak_nav"], self.peak()["pending_nav"], self.peak()["pending_run"]), ("100000", "105999.99", "2026-11-19/1002"))
        self.assertEqual(self.peak()["written_by"], "v2_guard.py")
        self.assertEqual(self.peak(), self.peak("total-peak.bak.json"))
        self.assertIn(("STATE_CHANGE", "PEAK_STARTED"), self.rows())
        # under the floor level, but the floor is not armed: trading goes on; the peak rises to what both captures showed
        _, _, out, approved = self.fire(T1032, "104000", [{"action": "BUY", "symbol": "US.AAA", "qty": 1, "limit": "MKT"}],
                                        quotes=[quote("US.AAA", "100.00", "100.02", T1032)])
        self.assertEqual(approved["mode"], "OPEN", out)
        self.assertEqual(codes(approved), [])
        self.assertEqual((self.peak()["peak_nav"], self.peak()["pending_nav"], self.peak()["confirmed_by"]), ("104000", None, "2026-11-19/1032"))
        self.assertIn("the NAV 105999.99 of run 2026-11-19/1002 was not confirmed by this capture (104000): the total-return peak is 104000", out)
        # a raise of more than USD 2,000 in one run is reported
        self.assertIn("PEAK_JUMP the NAV 105999.99 of run 2026-11-19/1002, confirmed by 104000.00, raised the total-return peak by 4000.00 in one "
                      "step (100000.00 -> 104000.00) - report this line to the Risk Manager", out)
        self.assertIn(("ALERT", "PEAK_JUMP"), self.rows())
        # with the step limit on, the raise stops one step up and the rest stays a candidate for the next run
        self.desk = Desk(self)
        self.use(dict(self.PROTECT, protect_peak_step_pct="0.02"))
        self.state(T1002, "105999.99")
        out = self.state(T1032, "104000")
        self.assertEqual((self.peak()["peak_nav"], self.peak()["pending_nav"]), ("102000.00", "104000"))
        self.assertIn("PEAK_JUMP the NAV 105999.99 of run 2026-11-19/1002, confirmed by 104000.00, is 4000.00 over the total-return peak 100000.00 in one "
                      "step: the peak rises only to 102000.00 (at most 2000 USD a run) - report this line to the Risk Manager", out)
        out = self.state(T1432, "104000")
        self.assertIn("protect not armed (trigger +6.0%, peak 104,000.00)", out)
        self.assertNotIn("PEAK_JUMP", out)

    def test_arms_at_the_trigger_and_trips_at_the_floor(self):
        out = self.state(T0945, "106000")
        self.assertIn("protect not armed (trigger +6.0%, peak 100,000.00)", out)
        out = self.state(T1002, "106000")
        self.assertIn("MODE OPEN", out)
        self.assertIn("protect floor +4.5% (104,500.00) armed, peak 106,000.00", out)
        self.assertIn("NOTE PROTECT_ARMED the total-return peak 106000.00 reached the trigger 106000.00: the protect floor 104500.00 is armed - "
                      "report this line to the Risk Manager", out)
        self.assertNotIn("a new high counts", out)
        self.assertEqual([code for _, code in self.rows() if code in ("PEAK_RAISED", "PROTECT_ARMED")], ["PEAK_RAISED", "PROTECT_ARMED"])
        self.assertEqual([(decision, code) for decision, code in self.rows() if code in ("PEAK_JUMP", "PROTECT_ARMED")],
                         [("ALERT", "PEAK_JUMP"), ("ALERT", "PROTECT_ARMED")])
        self.assertEqual((self.peak()["peak_nav"], self.peak()["confirmed_by"], self.peak()["pending_nav"]), ("106000", "2026-11-19/1002", None))
        _, _, out, approved = self.fire(T1032, "104500.01")
        self.assertEqual(approved["mode"], "OPEN", out)
        book = dict(positions=[position("US.AAA", 100, 100, "99.50")], orders=[order(7, "US.AAA", 2, 100, "104"), order(8, "US.BBB", 1, 10, "50", text="V2 BUY 1002-2")],
                    quotes=[quote("US.AAA", "99.50", "99.52", T1432), quote("US.BBB", "50.00", "50.02", T1432)])
        _, code, out, approved = self.fire(T1432, "104500.00", [{"action": "BUY", "symbol": "US.BBB", "qty": 1, "limit": "MKT"}], cash="90000", **book)
        self.assertEqual(code, 0, out)
        self.assertEqual(approved["mode"], "DAY_STOP", out)
        self.assertIn("NAV reached the total-return protect floor 104500.00 (peak 106000.00)", approved["mode_reason"])
        self.assertEqual(sorted(item["order_id"] for item in approved["cancel"]), [7, 8])
        self.assertEqual([(item["symbol"], item["role"], item["mandatory"]) for item in approved["submit"]], [("US.AAA", "M-DSTOP", True)])
        self.assertEqual(codes(approved), ["NO_ENTRIES"])
        day = self.day()
        self.assertEqual((day["day_stop"], day["day_stop_reason"], day["day_stop_since"]), (True, "PROTECT_FLOOR", T1432))
        mirror = json.loads((self.desk.root / "state-comp" / f"day-{DAY}.json").read_text(encoding="utf-8"))
        self.assertEqual(mirror["day_stop_reason"], "PROTECT_FLOOR")
        self.assertEqual([decision for decision, code in self.rows() if code == "PROTECT_FLOOR"], ["STATE_CHANGE"])
        self.assertEqual([code for _, code in self.rows()].count("PROTECT_ARMED"), 1)
        # sticky for the day, as DAY_STOP is: a NAV back above the floor opens nothing
        _, _, _, approved = self.fire(T1502, "106000", [{"action": "BUY", "symbol": "US.BBB", "qty": 1, "limit": "MKT"}], quotes=[quote("US.BBB", "50.00", "50.02", T1502)])
        self.assertEqual(approved["mode"], "DAY_STOP")
        self.assertEqual(approved["submit"], [])

    def test_one_wrong_total_asset_neither_arms_nor_trips_the_floor(self):
        # a digit slip, and max_power_long typed as total_asset (11-19: 151,013 against a NAV of 98,815)
        for wrong in ("110878.44", "151013.27"):
            self.desk = Desk(self)
            self.use(PLANNED_V2)
            self.state(T0932, "100878.44")
            out = self.state(T1002, wrong)
            self.assertIn("MODE OPEN", out)
            self.assertIn("protect not armed (trigger +6.0%, peak 100,878.44)", out)
            _, code, out, approved = self.fire(T1032, "100878.44", [{"action": "BUY", "symbol": "US.AAA", "qty": 1, "limit": "MKT"}],
                                               quotes=[quote("US.AAA", "100.00", "100.02", T1032)])
            self.assertEqual((code, approved["mode"], codes(approved)), (0, "OPEN", []), out)
            self.assertIn(f"the NAV {wrong} of run 2026-11-19/1002 was not confirmed by this capture (100878.44): the total-return peak is 100878.44", out)
            self.assertEqual((self.peak()["peak_nav"], self.peak()["pending_nav"]), ("100878.44", None))
            self.assertIn(("ALERT", "PEAK_UNCONFIRMED"), self.rows())
            self.assertFalse({"PROTECT_ARMED", "PROTECT_FLOOR"} & {code for _, code in self.rows()}, wrong)
            # the next session opens as usual
            _, _, out, approved = self.fire("2026-11-23T15:02:07Z", "100878.44", [{"action": "BUY", "symbol": "US.AAA", "qty": 1, "limit": "MKT"}],
                                            quotes=[quote("US.AAA", "100.00", "100.02", "2026-11-23T15:02:07Z")])
            self.assertEqual((approved["mode"], codes(approved)), ("OPEN", []), out)
        # the wrong value as the first capture the peak sees (no total-peak file yet): the next capture sets the peak
        self.desk = Desk(self)
        self.use(PLANNED_V2)
        self.state(T0932, "100878.44")  # the day's opening NAV (a wrong first capture of a day is the day stop's matter)
        for name in ("total-peak.json", "total-peak.bak.json"):
            (self.desk.root / "state-v2" / name).unlink()
        self.state(T1002, "151013.27")
        _, _, out, approved = self.fire(T1032, "100878.44")
        self.assertEqual(approved["mode"], "OPEN", out)
        self.assertEqual(self.peak()["peak_nav"], "100878.44")

    def test_state_and_check_of_one_run_never_confirm_each_other(self):
        run, _ = self.desk.begin(T1002)
        self.desk.captures(run, T1002, nav="106500", cash="106500")
        self.desk.call(["state", "--now", T1002, "--run", str(run)])
        code, out, approved = self.desk.check(run, T1002, [])
        self.assertEqual((code, approved["mode"]), (0, "OPEN"), out)
        self.assertEqual((self.peak()["peak_nav"], self.peak()["pending_nav"]), ("100000", "106500"))
        # captures taken again in the same run (exit 4) do not confirm either; the newest one is the candidate
        self.desk.captures(run, T1002, nav="106600", cash="106600")
        self.assertEqual(self.desk.check(run, T1002, [])[0], 0)
        self.assertEqual((self.peak()["peak_nav"], self.peak()["pending_nav"]), ("100000", "106600"))
        # a second run of the same minute is another run (its own folder): it confirms min(106,600, 106,400)
        out = self.state(T1002, "106400")
        self.assertIn("protect floor +4.5% (104,500.00) armed, peak 106,400.00", out)
        self.assertIn("PEAK_JUMP the NAV 106600.00 of run 2026-11-19/1002, confirmed by 106400.00", out)

    def test_trailing_giveback_raises_the_floor(self):
        settings = v2_guard.load_settings(str(self.desk.config))
        self.assertEqual(v2_guard.protect_floor(settings, Decimal("109000"))["floor_nav"], Decimal("107000"))
        self.assertEqual(v2_guard.protect_floor(settings, Decimal("106200"))["floor_nav"], Decimal("104500"))  # the fixed floor binds
        out = self.reached("109000")
        self.assertIn("protect floor +7.0% (107,000.00) armed, peak 109,000.00", out)
        _, _, out, approved = self.fire(T1032, "107000.01")
        self.assertEqual(approved["mode"], "OPEN", out)
        _, _, out, approved = self.fire(T1432, "107000")
        self.assertEqual(approved["mode"], "DAY_STOP", out)
        self.assertEqual(self.day()["day_stop_reason"], "PROTECT_FLOOR")

    def test_giveback_zero_keeps_the_fixed_floor_only(self):
        self.use(dict(self.PROTECT, protect_giveback_pct="0"))
        settings = v2_guard.load_settings(str(self.desk.config))
        self.assertEqual(v2_guard.protect_floor(settings, Decimal("109000"))["floor_nav"], Decimal("104500"))
        self.reached("109000")
        _, _, out, approved = self.fire(T1032, "106000")
        self.assertEqual(approved["mode"], "OPEN", out)

    def test_off_when_the_trigger_is_zero(self):
        self.use({})
        settings = v2_guard.load_settings(str(self.desk.config))
        self.assertIsNone(v2_guard.protect_floor(settings, Decimal("110000")))
        out = self.state(T1002, "110000")
        self.assertIn("(106700.00)  protect off  gain lock", out)
        _, _, out, approved = self.fire(T1432, "107000")  # -2.7% of the day, far under any floor
        self.assertEqual(approved["mode"], "OPEN", out)
        # the peak counts only while the floor is on: nothing is read, written or reported
        self.assertFalse((self.desk.root / "state-v2" / "total-peak.json").exists())
        self.assertFalse([code for _, code in self.rows() if code.startswith("PEAK_")])
        self.assertNotIn("was not confirmed", out)
        # a suspect capture is about the day stop too: its note shows with the floor off
        out = self.state(T1502, "150000", power="150000", cash="107000", mv="0")
        self.assertIn("NOTE PEAK_SUSPECT cash.json total_asset 150000.00 is not balance + mv (107000.00)", out)
        self.assertFalse((self.desk.root / "state-v2" / "total-peak.json").exists())
    def test_peak_persists_across_runs_and_days(self):
        self.reached("107000")
        self.fire(T1432, "106000")
        self.assertEqual((self.peak()["peak_nav"], self.peak()["at"]), ("107000", T1002))
        # the next day starts a new day file, the peak stays: floor max(104,500, 107,000 - 2,000)
        friday = "2026-11-20T15:02:07Z"
        out = self.state(friday, "106500")
        self.assertIn("MODE OPEN", out)
        self.assertIn("day start 106500.00", out)
        self.assertIn("protect floor +5.0% (105,000.00) armed, peak 107,000.00", out)
        _, _, out, approved = self.fire("2026-11-20T19:32:07Z", "105000")
        self.assertEqual(approved["mode"], "DAY_STOP", out)
        self.assertEqual(self.day("2026-11-20")["day_stop_reason"], "PROTECT_FLOOR")
        # flat overnight at the floor: the next date trips on its first capture (the lock)
        monday = "2026-11-23T15:02:07Z"
        _, _, out, approved = self.fire(monday, "104990", [{"action": "BUY", "symbol": "US.AAA", "qty": 1, "limit": "MKT"}],
                                        quotes=[quote("US.AAA", "100.00", "100.02", monday)])
        self.assertEqual(approved["mode"], "DAY_STOP", out)
        self.assertEqual(codes(approved), ["NO_ENTRIES"])
        day = self.day("2026-11-23")
        self.assertEqual((day["nav_day_start"], day["day_stop_reason"]), ("104990", "PROTECT_FLOOR"))

    def test_a_corrupt_or_missing_peak_file_falls_back_to_the_backup(self):
        self.reached("107000")  # armed: floor 105,000
        path = self.desk.root / "state-v2" / "total-peak.json"
        for content in ("{", "[]", json.dumps({"peak_nav": "abc"}), json.dumps({"peak_nav": "-5"}), json.dumps({"at": T1002})):
            path.write_text(content, encoding="utf-8")
            _, code, out, approved = self.fire(T1032, "105500")
            self.assertEqual((code, approved["mode"]), (0, "OPEN"), out)
            self.assertIn("total-peak.json is unreadable (kept as total-peak.json.unreadable): the total-return peak 107000 is taken from total-peak.bak.json", out)
            self.assertEqual(path.with_name("total-peak.json.unreadable").read_text(encoding="utf-8"), content)
            self.assertEqual(self.peak()["peak_nav"], "107000", content)
        path.unlink()
        _, _, out, approved = self.fire(T1032, "105500")
        self.assertIn("total-peak.json is missing: the total-return peak 107000 is taken from total-peak.bak.json", out)
        self.assertEqual(self.peak()["peak_nav"], "107000")
        self.assertEqual(self.rows().count(("ALERT", "PEAK_UNREADABLE")), 5)
        self.assertIn(("ALERT", "PEAK_MISSING"), self.rows())
        self.assertEqual([name for name in os.listdir(path.parent) if name.endswith(".tmp")], [])
        # the floor is still armed: a slide to 104,900 trips it (a restart from 105,500 would have disarmed it)
        _, _, out, approved = self.fire(T1432, "104900")
        self.assertEqual(approved["mode"], "DAY_STOP", out)
        self.assertEqual(self.day()["day_stop_reason"], "PROTECT_FLOOR")

    def test_both_files_unreadable_restart_with_an_alert_and_a_written_peak_is_read(self):
        self.reached("107000")
        for name in ("total-peak.json", "total-peak.bak.json"):
            (self.desk.root / "state-v2" / name).write_text("{", encoding="utf-8")
        _, code, out, approved = self.fire(T1032, "105500")
        self.assertEqual((code, approved["mode"]), (0, "OPEN"), out)
        self.assertIn("total-peak.json is unreadable (kept as total-peak.json.unreadable) and total-peak.bak.json is not readable: the total-return "
                      "peak restarts at the USD 100000 start - Risk Manager: write the right peak into total-peak.json", out)
        self.assertEqual((self.peak()["peak_nav"], self.peak()["pending_nav"]), ("100000", "105500"))
        self.assertIn(("ALERT", "PEAK_UNREADABLE"), self.rows())
        # the documented reset: the Risk Manager writes the peak by hand; the guard reads it (protection stays on)
        (self.desk.root / "state-v2" / "total-peak.json").write_text(json.dumps({"peak_nav": "107000"}), encoding="utf-8")
        out = self.state(T1432, "105500")
        self.assertIn("protect floor +5.0% (105,000.00) armed, peak 107,000.00", out)
        self.assertNotIn("unreadable", out)

    def test_a_trip_at_the_last_fire_prices_wider_and_alerts(self):
        self.use(PLANNED_V2)
        self.reached("106200")  # armed: floor max(104,500, 104,200) = 104,500
        held = [position("US.QQQ", -133, "600.00", "603.00")]
        for now, price in ((T1532, "604.81"), (T1547, "609.03")):  # ask x 1.003; at the last fire ask x 1.01, as the flatten
            run, code, out, approved = self.fire(now, "104300", positions=held, cash="24101.00",
                                                 quotes=[quote("US.QQQ", "602.90", "603.00", now, last="603.00")])
            self.assertEqual((code, approved["mode"]), (0, "DAY_STOP"), out)
            entry = submit(approved)[0]
            self.assertEqual((entry["role"], entry["params"]["order_side"], entry["params"]["qty"], entry["params"]["price"]), ("M-DSTOP", 1, "133", price))
        # the cover rests unfilled after the last fire: verify alerts the Risk Manager, as after the second flatten fire
        (run / "executed.json").write_text(json.dumps({"results": [{"role": "M-DSTOP", "symbol": "US.QQQ", "intent_id": entry["intent_id"], "order_id": 9, "ret_code": 0}]}), encoding="utf-8")
        self.desk.captures(run, T1547, sub="after", positions=held, nav="104300", cash="24101.00",
                           orders=[order(9, "US.QQQ", 1, 133, "609.03", text=entry["params"]["text"], when="2026-11-19 15:48:00")])
        self.desk.call(["verify", "--now", T1547, "--run", str(run)])
        self.assertIn("verify=MISMATCH", self.desk.status(run))
        self.assertIn("positions still held after the second flatten fire: US.QQQ - Risk Manager: close by hand", self.desk.status(run))
        # a long in DAY_STOP (the day's red line) at the last fire: bid -1%
        self.desk = Desk(self)
        self.use(PLANNED_V2)
        self.state(T1002, "100000")
        _, _, out, approved = self.fire(T1547, "96000", positions=[position("US.AAA", 100, 100)], quotes=[quote("US.AAA", "100.00", "100.02", T1547)])
        self.assertEqual(approved["mode"], "DAY_STOP", out)
        self.assertEqual([(item["role"], item["params"]["price"]) for item in submit(approved)], [("M-DSTOP", "99.00")])

    def test_a_command_works_as_it_does_in_day_stop(self):
        self.reached("106000")
        _, _, _, approved = self.fire(T1032, "104400")
        self.assertEqual(approved["mode"], "DAY_STOP")
        now = "2026-11-19T16:02:07Z"
        _, code, out, approved = self.desk.fire(now, [{"action": "BUY", "symbol": "US.AAA", "qty": 10, "limit": "MKT"}], source="HUMAN", account=None,
                                                quotes=[quote("US.AAA", "100.00", "100.02", now)], nav="104400", cash="104400")
        self.assertEqual(code, 0, out)
        self.assertEqual(approved["job"], "V2H-DAY_STOP")
        self.assertEqual([(item["role"], item["params"]["qty"]) for item in approved["submit"]], [("BUY", "10")])
        self.assertIn("entry outside OPEN mode (DAY_STOP: NAV reached the total-return protect floor", " | ".join(approved["overrides"]))
        self.assertIn("US.AAA: bought in DAY_STOP; the next scheduled fire sells it", approved["notes"])

    def test_two_wrong_total_assets_in_a_row_never_move_the_peak(self):
        # a digit slip twice, two different wrong values, and 11-19's max_power_long (151,013.27) typed as total_asset:
        # balance + mv still shows the real NAV, so the captures are suspect and confirm nothing
        for start, first, second in (("100878.44", "110878.44", "110878.44"), ("100878.44", "199881.19", "151013.27"),
                                     ("104200", "140200", "140200"), ("104200", "106500", "106500")):
            self.desk = Desk(self)
            self.use(dict(PLANNED_V2, orders_recapture=True))
            self.state(T0932, start)
            self.state(T0945, start)
            for now, wrong in (("2026-11-19T14:55:07Z", first), (T1002, second)):
                out = self.state(now, wrong, cash=start, mv="0", power=second)
                self.assertIn(f"NOTE PEAK_SUSPECT cash.json total_asset {Decimal(wrong):.2f} is not balance + mv ({Decimal(start):.2f})", out)
                self.assertIn("trips no backstop", out)
            self.assertEqual(self.peak()["peak_nav"], start, first)
            self.assertIn("protect not armed", out)
            # the next correct capture trips nothing; the next session opens as usual
            held = [position("US.QQQ", 50, "600.00")]
            _, code, out, approved = self.fire(T1032, start, positions=held, quotes=[quote("US.QQQ", "600.00", "600.05", T1032)])
            self.assertEqual((code, approved["mode"], approved["submit"]), (0, "OPEN", []), out)
            monday = "2026-11-23T14:42:07Z"
            _, _, out, approved = self.fire(monday, start, [{"action": "BUY", "symbol": "US.AAA", "qty": 1, "limit": "MKT"}],
                                            quotes=[quote("US.AAA", "100.00", "100.02", monday)])
            self.assertEqual((approved["mode"], codes(approved)), ("OPEN", []), out)
            self.assertFalse({"PROTECT_ARMED", "PROTECT_FLOOR"} & {code for _, code in self.rows()}, first)

    def test_with_a_short_held_a_capture_cannot_move_the_peak(self):
        # with a short held, balance + mv is not this broker's total_asset: the sum is not tested, so the capture may not
        # raise the peak (a repeated slip would otherwise lock the account); the peak counts again once flat
        self.use(PLANNED_V2)
        short = [position("US.QQQ", -60, "649.415", "647.525")]
        cash = dict(cash="36806.63", mv="-38847")  # 11-19: QQQ -60, NAV 98,815.82
        for now, nav in ((T0932, "100878.44"), (T0945, "110878.44"), (T1002, "110878.44"), (T1032, "107000")):
            out = self.state(now, nav, positions=short, **cash)
            self.assertNotIn("PEAK_SUSPECT", out)
        self.assertIn("protect not armed (trigger +6.0%, peak 100,000.00) (a new high counts only from captures that add up: no short "
                      "held, mv copied)", out)
        self.assertFalse({"PEAK_RAISED", "PROTECT_ARMED"} & {code for _, code in self.rows()})
        # flat again: the next two captures confirm the real high
        self.state(T1432, "106500", mv="0")
        self.assertIn("protect floor +5.0% (105,000.00) armed, peak 106,500.00", self.state(T1502, "106500", mv="0"))

    def test_with_a_short_held_a_slip_never_trips_a_backstop(self):
        self.use(PLANNED_V2)
        short = [position("US.QQQ", -60, "649.415", "647.525")]
        quotes = [quote("US.QQQ", "647.50", "647.55", T0945)]
        self.fire(T0932, "98815.82", positions=short, cash="36806.63", mv="-38847", quotes=quotes)  # the day start
        # the cash balance typed as total_asset: suspect, nothing to check it against, no trip, no entry
        _, code, out, approved = self.fire(T0945, "36806.63", [{"action": "SHORT", "symbol": "US.QQQ", "qty": 10, "limit": "MKT"}],
                                           positions=short, cash="36806.63", mv="-38847", quotes=quotes)
        self.assertEqual((code, approved["mode"], codes(approved)), (0, "OPEN", ["SUSPECT_CAPTURE"]), out)
        self.assertIn("equals its cash balance while positions are held", out)
        self.assertIn("trips no backstop", out)
        self.assertFalse(self.day()["day_stop"])
        # the 11-19 slip with a short: suspect too
        out = self.state(T1002, "151013.27", positions=short, cash="36806.63", mv="-38847", power="151013.27")
        self.assertIn("equals its max_power_long and not its cash balance", out)
        # a real loss shows at the next honest capture
        _, _, out, approved = self.fire(T1032, "95700", positions=short, cash="36806.63", mv="-41100", quotes=quotes)
        self.assertEqual(approved["mode"], "DAY_STOP", out)

    def test_hold_and_a_missing_mv(self):
        self.use(PLANNED_V2)
        held = [position("US.SPY", 100, "600.00")]
        buy = [order(9, "US.QQQ", 1, 12, "500.00", text="V2 BUY 0932-1")]  # 6,000 of working BUYs
        # cash held for a working BUY: without hold the capture does not add up; with hold, balance + hold + mv does
        out = self.state(T0932, "100878.44", positions=held, orders=buy, cash="35000", mv="60000")
        self.assertIn("PEAK_SUSPECT", out)
        for hold, ok in (("5878.44", True), ("-5878.44", False), ("9000", False)):  # hold above the working BUYs: not accepted
            self.desk = Desk(self)
            self.use(PLANNED_V2)
            run, _ = self.desk.begin(T0945)
            self.desk.captures(run, T0945, positions=held, orders=[] if hold == "9000" else buy, nav="100878.44", cash="35000", mv="60000")
            cash_file = run / "captures" / "cash.json"
            row = json.loads(cash_file.read_text(encoding="utf-8"))
            row["hold"] = hold
            cash_file.write_text(json.dumps(row), encoding="utf-8")
            code, out, _ = self.desk.call(["state", "--now", T0945, "--run", str(run)])
            self.assertEqual(code, 0, out)
            self.assertEqual("PEAK_SUSPECT" in out, not ok, (hold, out))
        # no mv: a NOTE, the sum is not tested and the capture cannot raise the peak
        out = self.state(T1002, "100878.44", positions=held, cash="40000", mv="omit")
        self.assertIn("NOTE CASH_NO_MV cash.json has no readable mv: the balance + mv test is off for this capture", out)
        self.assertNotIn("PEAK_SUSPECT", out)
    def test_a_real_trip_locks_every_later_session_however_far_under(self):
        self.use(PLANNED_V2)
        self.reached("106000")  # armed: floor 104,500
        held = [position("US.QQQ", 100, "600.00", "590.00")]
        _, _, out, approved = self.fire(T1032, "104300", positions=held, quotes=[quote("US.QQQ", "589.95", "590.00", T1032)])
        self.assertEqual(approved["mode"], "DAY_STOP", out)
        self.assertEqual([item["role"] for item in approved["submit"]], ["M-DSTOP"])
        self.assertEqual(self.day()["day_stop_reason"], "PROTECT_FLOOR")
        # the exit landed deep (flat at 102,400, 2,100 under the floor): the next date still trips at once (the lock)
        monday = "2026-11-23T14:42:07Z"
        _, _, out, approved = self.fire(monday, "102400", [{"action": "BUY", "symbol": "US.AAA", "qty": 1, "limit": "MKT"}],
                                        quotes=[quote("US.AAA", "100.00", "100.02", monday)])
        self.assertEqual((approved["mode"], codes(approved)), ("DAY_STOP", ["NO_ENTRIES"]), out)
        # a real drop through the floor within one fire trips, however far it goes (the next date: its own day start)
        friday = "2026-11-20T15:32:07Z"
        for nav in ("104500", "102400", "99000"):
            self.desk = Desk(self)
            self.use(PLANNED_V2)
            self.reached("106000")
            _, _, out, approved = self.fire(friday, nav)
            self.assertEqual(approved["mode"], "DAY_STOP", (nav, out))
            self.assertEqual(self.day("2026-11-20")["day_stop_reason"], "PROTECT_FLOOR", nav)
        # a trailing floor above 106,500 still trips under 104,500
        self.desk = Desk(self)
        self.use(PLANNED_V2)
        self.reached("110000")  # floor 108,000
        _, _, out, approved = self.fire(friday, "104400")
        self.assertEqual(approved["mode"], "DAY_STOP", out)
    def test_a_real_rise_is_followed_run_by_run_and_arms(self):
        self.use(PLANNED_V2)
        for nav, peak in (("100878.44", "100,000.00"), ("102500", "100,878.44"), ("104200", "102,500.00"), ("105900", "104,200.00")):
            out = self.state(T1002, nav)
            self.assertIn(f"protect not armed (trigger +6.0%, peak {peak})", out)
            self.assertNotIn("PEAK_JUMP", out)
        out = self.state(T1032, "106500")
        self.assertIn("protect not armed (trigger +6.0%, peak 105,900.00)", out)
        out = self.state(T1432, "106500")
        self.assertIn("protect floor +5.0% (105,000.00) armed, peak 106,500.00", out)
        self.assertIn("NOTE PROTECT_ARMED", out)
        # a real jump of +2.5% in one fire counts in full, with a PEAK_JUMP alert
        self.desk = Desk(self)
        self.use(PLANNED_V2)
        for nav, peak in (("100878.44", "100,000.00"), ("103400", "100,878.44"), ("103400", "103,400.00")):
            out = self.state(T1002, nav)
            self.assertIn(f"protect not armed (trigger +6.0%, peak {peak})", out)
        self.assertEqual(self.rows().count(("ALERT", "PEAK_JUMP")), 1)
        # with the step limit on (v2.protect_peak_step_pct, off by default) the peak gets there one run later
        self.desk = Desk(self)
        self.use(dict(PLANNED_V2, protect_peak_step_pct="0.02"))
        for nav, peak in (("100878.44", "100,000.00"), ("103400", "100,878.44"), ("103400", "102,878.44"), ("103400", "103,400.00")):
            out = self.state(T1002, nav)
            self.assertIn(f"protect not armed (trigger +6.0%, peak {peak})", out)
        self.assertEqual(self.rows().count(("ALERT", "PEAK_JUMP")), 1)

    def test_a_capture_that_does_not_add_up_is_not_used(self):
        self.use(PLANNED_V2)
        self.state(T0932, "100878.44")
        # 11-19: max_power_long typed as total_asset in a flat account (balance + mv = 100,878.44)
        out = self.state(T0945, "151013.27", power="151013.27", cash="100878.44", mv="0")
        self.assertIn("NOTE PEAK_SUSPECT cash.json total_asset 151013.27 is not balance + mv (100878.44): this capture moves nothing "
                      "(day start, the day's last NAV, the total-return peak), trips no backstop and opens no position and no add; each "
                      "position's own stop still works - take cash.json again, every number from one response", out)
        self.assertNotIn("a new high counts", out)
        self.assertIn(("ALERT", "PEAK_SUSPECT"), self.rows())
        self.assertEqual((self.peak()["peak_nav"], self.peak()["pending_nav"], self.peak()["pending_run"]), ("100000", "100878.44", "2026-11-19/0932"))
        self.assertEqual(self.day()["nav_last"], "100878.44")
        out = self.state(T1002, "100878.44", power="151013.27")
        self.assertIn("protect not armed (trigger +6.0%, peak 100,878.44)", out)
        self.assertNotIn("PEAK_SUSPECT", out)
        # all four agreeing (a flat cash account: balance = total_asset = max_power_long) is not a slip
        self.assertNotIn("PEAK_SUSPECT", self.state(T1032, "100878.44", power="100878.44"))
        # max_power_long typed with total_asset's value (the opposite slip): the sum adds up, so the capture is used
        self.assertNotIn("PEAK_SUSPECT", self.state(T1432, "100878.44", power="100878.44", cash="20000"))
        # without mv the sum is not tested; the equality with max_power_long still is
        out = self.state(T1502, "151013.27", power="151013.27", cash="100878.44", mv="omit")
        self.assertIn("NOTE PEAK_SUSPECT cash.json total_asset 151013.27 equals its max_power_long and not its cash balance", out)
        # a few dollars of rounding are no slip
        self.assertNotIn("PEAK_SUSPECT", self.state("2026-11-19T20:12:07Z", "100878.44", cash="20000", mv="80876.00"))
        # the kill switch: v2.nav_sum_check false leaves only the max_power_long test
        self.use(dict(PLANNED_V2, nav_sum_check=False))
        self.assertNotIn("PEAK_SUSPECT", self.state("2026-11-19T20:22:07Z", "100878.44", cash="20000", mv="0"))
        for bad in ("yes", 1, None):
            self.use(dict(PLANNED_V2, nav_sum_check=bad))
            with self.assertRaises(v2_guard.GuardError):
                v2_guard.load_settings(str(self.desk.config))

    def test_a_suspect_capture_opens_nothing_and_trips_nothing_but_exits_work(self):
        self.use(PLANNED_V2)
        held = [position("US.QQQ", 133, "600.00", "600.00")]
        quotes = [quote("US.QQQ", "600.00", "600.05", T1002), quote("US.AAA", "100.00", "100.02", T1002)]
        self.fire(T0945, "100878.44", positions=held, quotes=[quote("US.QQQ", "600.00", "600.05", T0945)])  # the day start
        # the 11-19 slip while invested: entries are rejected, a SELL is not touched
        _, code, out, approved = self.fire(T1002, "151013.27", [{"action": "BUY", "symbol": "US.AAA", "qty": 10, "limit": "MKT"},
                                                                 {"action": "SHORT", "symbol": "US.BBB", "qty": 10, "limit": "MKT"},
                                                                 {"action": "SELL", "symbol": "US.QQQ", "qty": 33, "limit": "MKT"}],
                                           positions=held, cash="21078.44", mv="79800", power="151013.27",
                                           quotes=quotes + [quote("US.BBB", "50.00", "50.02", T1002)])
        self.assertEqual(code, 0, out)
        self.assertEqual(codes(approved), ["SUSPECT_CAPTURE", "SUSPECT_CAPTURE"])
        self.assertEqual([(item["role"], item["symbol"]) for item in approved["submit"]], [("SELL", "US.QQQ")])
        # balance typed as total_asset while 80% invested: one low number never trips the red line
        _, _, out, approved = self.fire(T1032, "21078.44", positions=held, cash="21078.44", mv="79800", quotes=[quote("US.QQQ", "600.00", "600.05", T1032)])
        self.assertEqual((approved["mode"], approved["submit"]), ("OPEN", []), out)
        self.assertFalse(self.day()["day_stop"])
        self.assertEqual(self.day()["nav_last"], "100878.44")  # a suspect capture never writes the day's last NAV
        # a position's own stop still works on a suspect capture
        _, _, out, approved = self.fire(T1432, "97800", positions=held, cash="21078.44", mv="0",
                                        quotes=[quote("US.QQQ", "584.90", "585.00", T1432, last="584.90")])
        self.assertEqual([item["role"] for item in approved["submit"]], ["M-STOP"], out)
        # the next honest capture trips the day stop
        _, _, out, approved = self.fire(T1502, "97800", positions=held, cash="21078.44", mv="76721.56",
                                        quotes=[quote("US.QQQ", "576.80", "576.85", T1502, last="576.80")])
        self.assertEqual(approved["mode"], "DAY_STOP", out)
    def test_verify_keeps_a_suspect_after_capture_out_of_the_day_file(self):
        self.use(PLANNED_V2)
        held = [position("US.SPY", 100, "600.00")]
        run, _, out, approved = self.fire(T1532, "100878.44", positions=held, quotes=[quote("US.SPY", "600.00", "600.05", T1532)])
        entry = submit(approved)[0]
        (run / "executed.json").write_text(json.dumps({"results": [{"role": entry["role"], "symbol": "US.SPY", "intent_id": entry["intent_id"],
                                                                    "order_id": 9, "ret_code": 0}]}), encoding="utf-8")
        self.desk.call(["placed", "--run", str(run)])
        self.desk.captures(run, T1532, sub="after", nav="151013.27", cash="100878.44", mv="0", power="151013.27",
                           orders=[order(9, "US.SPY", 2, 100, entry["params"]["price"], status=4, cum=100, text=entry["params"]["text"])])
        _, out, _ = self.desk.call(["verify", "--now", T1532, "--run", str(run)])
        self.assertEqual(self.day()["nav_last"], "100878.44")
        mirror = json.loads((self.desk.root / "state-comp" / f"day-{DAY}.json").read_text(encoding="utf-8"))
        self.assertEqual(mirror["nav_last"], "100878.44")
        self.assertIn(("ALERT", "PEAK_SUSPECT"), self.rows())
    def test_a_suspect_first_capture_of_a_date_does_not_set_its_day_start(self):
        # 09:32 slip: max_power_long typed as total_asset at the date's first capture; the day start comes from 09:45
        self.use(PLANNED_V2)
        out = self.state(T0932, "151013.27", power="151013.27", cash="100878.44", mv="0")
        self.assertIn("NOTE PEAK_SUSPECT", out)
        self.assertIn("day start not recorded (suspect capture)", out)
        self.assertFalse((self.desk.root / "state-v2" / f"day-{DAY}.json").exists())
        self.assertNotIn(("STATE_CHANGE", "DAY_START_RECORDED"), self.rows())
        held = [position("US.QQQ", 50, "600.00")]
        _, code, out, approved = self.fire(T0945, "100878.44", positions=held, quotes=[quote("US.QQQ", "600.00", "600.05", T0945)])
        self.assertEqual((code, approved["mode"], approved["submit"]), (0, "OPEN", []), out)
        self.assertEqual((self.day()["nav_day_start"], self.day()["day_stop"]), ("100878.44", False))
    def test_a_hand_reset_is_mirrored_into_the_backup(self):
        self.use(PLANNED_V2)
        state = self.desk.root / "state-v2"
        state.mkdir(parents=True)
        for name in ("total-peak.json", "total-peak.bak.json"):  # a wrong peak that two runs confirmed
            (state / name).write_text(json.dumps({"peak_nav": "151013.27"}), encoding="utf-8")
        (state / "total-peak.json").write_text(json.dumps({"peak_nav": "100878.44"}), encoding="utf-8")  # the reset, in total-peak.json only
        out = self.state(T1032, "100800")
        self.assertIn("MODE OPEN", out)
        self.assertIn("protect not armed (trigger +6.0%, peak 100,878.44)", out)
        self.assertNotIn("unreadable", out)
        self.assertEqual(self.peak("total-peak.bak.json")["peak_nav"], "100878.44")
        self.assertEqual(self.peak(), self.peak("total-peak.bak.json"))
        # a later bad edit (full-width quotes) or a lost total-peak.json falls back to the mirrored reset, not to the wrong peak
        held = dict(positions=[position("US.QQQ", 100, "600.00")])
        for now, damage in (("2026-11-19T19:42:07Z", lambda path: path.write_text('{"peak_nav": \u201c100878.44\u201d}', encoding="utf-8")),
                            ("2026-11-19T19:52:07Z", lambda path: path.unlink())):
            damage(state / "total-peak.json")
            _, code, out, approved = self.fire(now, "100800", quotes=[quote("US.QQQ", "600.00", "600.05", now)], **held)
            self.assertEqual((code, approved["mode"], approved["submit"]), (0, "OPEN", []), out)
            self.assertIn("the total-return peak 100878.44 is taken from total-peak.bak.json", out)
        # a damaged backup is written again at the next run, with an ALERT; a byte-order mark is read
        (state / "total-peak.bak.json").write_text("{", encoding="utf-8")
        out = self.state("2026-11-19T20:12:07Z", "100800")
        self.assertIn("NOTE total-peak.bak.json is missing or unreadable: it is written again from total-peak.json", out)
        self.assertEqual(self.peak("total-peak.bak.json")["peak_nav"], "100878.44")
        self.assertIn(("ALERT", "PEAK_BACKUP_REPAIRED"), self.rows())
        (state / "total-peak.json").write_text("\ufeff" + json.dumps({"peak_nav": "100878.44"}), encoding="utf-8")
        out = self.state("2026-11-19T20:22:07Z", "100800")
        self.assertNotIn("unreadable", out)
        self.assertIn("peak 100,878.44", out)

    def test_a_trip_far_under_the_floor_asks_the_risk_manager_to_check_the_peak(self):
        state = self.desk.root / "state-v2"
        state.mkdir(parents=True)
        for name in ("total-peak.json", "total-peak.bak.json"):
            (state / name).write_text(json.dumps({"peak_nav": "151013.27"}), encoding="utf-8")
        # every trip is taken (a missed real lock cannot be undone; a wrong one is released by hand); a wide red line here
        # so that the floor, not the day stop, is what trips
        self.use(dict(PLANNED_V2, day_stop_pct="0.5"))
        self.state(T0932, "152000")  # the date's start, above the (wrong) floor
        out = self.state(T1002, "100900")
        self.assertIn("MODE DAY_STOP - NAV reached the total-return protect floor 149513.27 (peak 151013.27)", out)
        self.assertIn("NOTE PROTECT_FLOOR_GAP the NAV 100900.00 is 48613.27 under the protect floor 149513.27 (peak 151013.27) at the trip", out)
        self.assertIn("check the peak and this capture's cash.json", out)
        self.assertIn("release the date (day_stop false, flat_at and flat_reason null in state-v2 and state-comp day-<date>.json)", out)
        self.assertIn(("ALERT", "PROTECT_FLOOR_GAP"), self.rows())
        # at the first capture of a date after a PROTECT_FLOOR trip, a NAV under the floor is that lock holding: no release advice
        out = self.state("2026-11-20T14:32:07Z", "100900")
        self.assertIn("MODE DAY_STOP", out)
        self.assertIn("NOTE PROTECT_FLOOR the NAV 100900.00 is 48613.27 under the protect floor 149513.27 (peak 151013.27) at the date's "
                      "first capture: the lock of the earlier trip holds (only the Risk Manager releases it)", out)
        self.assertNotIn("release the date", out)
        # a wrong peak written by hand with no earlier trip: the date's first capture still gets the alert and the advice
        self.desk = Desk(self)
        state = self.desk.root / "state-v2"
        state.mkdir(parents=True)
        for name in ("total-peak.json", "total-peak.bak.json"):
            (state / name).write_text(json.dumps({"peak_nav": "1008784.4"}), encoding="utf-8")
        self.use(PLANNED_V2)
        out = self.state(T0932, "100878.44")
        self.assertIn("NOTE PROTECT_FLOOR_GAP the NAV 100878.44 is", out)
        self.assertIn("release the date", out)
        self.assertIn(("ALERT", "PROTECT_FLOOR_GAP"), self.rows())
        # a trip at the floor itself is no gap
        self.desk = Desk(self)
        self.use(self.PROTECT)
        self.reached("106000")
        self.fire(T1032, "104400")
        self.assertEqual(self.day()["day_stop_reason"], "PROTECT_FLOOR")
        self.assertNotIn("PROTECT_FLOOR_GAP", {code for _, code in self.rows()})

    def test_a_suspect_capture_is_taken_again_once_and_an_honest_one_trips(self):
        # v2.cash_recapture: the floor is armed; the date's first capture has mv typed as 0 (total_asset right)
        self.use(dict(PLANNED_V2, cash_recapture=True))
        self.reached("106000")  # floor 105,000
        held = [position("US.SPY", 133, "600.00")]
        monday = "2026-11-23T15:02:07Z"
        quotes = [quote("US.SPY", "600.00", "600.05", monday)]
        for honest in (True, False):
            run, _ = self.desk.begin(monday)
            self.desk.captures(run, monday, positions=held, nav="104000", cash="24200", mv="0", quotes=quotes)
            code, out, _ = self.desk.call(["state", "--now", monday, "--run", str(run)])
            self.assertIn("NOTE PEAK_SUSPECT", out)
            self.assertIn("MODE OPEN", out)  # a suspect capture trips nothing
            code, out, approved = self.desk.check(run, monday, [{"action": "BUY", "symbol": "US.SPY", "qty": 1, "limit": "MKT"}])
            self.assertEqual(code, 4, out)
            self.assertIn("take cash.json (every number from one response), positions, orders and quotes again", out)
            self.assertIn(("STATE_CHANGE", "CASH_RECAPTURE"), self.rows())
            # the check after the new capture goes on with what it shows
            self.desk.captures(run, monday, positions=held, nav="104000", cash="24200", mv="79800" if honest else "0", quotes=quotes)
            code, out, approved = self.desk.check(run, monday, [{"action": "BUY", "symbol": "US.SPY", "qty": 1, "limit": "MKT"}])
            self.assertEqual(code, 0, out)
            if honest:
                self.assertEqual(approved["mode"], "DAY_STOP", out)
                self.assertIn("cash.json was taken again after:", out)
                self.assertEqual(self.day("2026-11-23")["day_stop_reason"], "PROTECT_FLOOR")
                self.desk = Desk(self)
                self.use(dict(PLANNED_V2, cash_recapture=True))
                self.reached("106000")
            else:
                self.assertEqual((approved["mode"], codes(approved)), ("OPEN", ["SUSPECT_CAPTURE"]), out)
                self.assertIn("NOTE NAV_UNVERIFIED cash.json was taken again after:", out)
                self.assertIn(("ALERT", "NAV_UNVERIFIED"), self.rows())

    def test_a_capture_that_cannot_be_checked_is_taken_again_before_a_backstop_trips(self):
        # v2.cash_recapture with a short held: one digit slip low does not trip at once; check asks for cash.json again
        self.use(dict(PLANNED_V2, cash_recapture=True))
        short = [position("US.QQQ", -60, "649.415", "647.525")]
        quotes = [quote("US.QQQ", "647.50", "647.55", T0945)]
        self.fire(T0932, "98815.82", positions=short, cash="36806.63", mv="-38847", quotes=quotes)  # the day start
        for again, tripped in (("98815.82", False), ("88815.82", True)):
            run, _ = self.desk.begin(T0945)
            self.desk.captures(run, T0945, positions=short, nav="88815.82", cash="36806.63", mv="-38847", quotes=quotes)
            code, out, _ = self.desk.call(["state", "--now", T0945, "--run", str(run)])
            self.assertIn("NOTE BREACH_UNVERIFIED the NAV 88815.82 is at or under a backstop", out)
            self.assertFalse(self.day()["day_stop"])
            code, out, _ = self.desk.check(run, T0945, [])
            self.assertEqual(code, 4, out)
            self.assertIn("cash.json cannot be checked (a short held or no mv) and its total_asset 88815.82 is under the day's red line", out)
            self.desk.captures(run, T0945, positions=short, nav=again, cash="36806.63", mv="-38847", quotes=quotes)
            code, out, approved = self.desk.check(run, T0945, [])
            self.assertEqual((code, approved["mode"]), (0, "DAY_STOP" if tripped else "OPEN"), out)
        # without v2.cash_recapture, the capture trips at once (as before)
        self.desk = Desk(self)
        self.use(PLANNED_V2)
        self.fire(T0932, "98815.82", positions=short, cash="36806.63", mv="-38847", quotes=quotes)
        _, _, out, approved = self.fire(T0945, "88815.82", positions=short, cash="36806.63", mv="-38847", quotes=quotes)
        self.assertEqual(approved["mode"], "DAY_STOP", out)

    def test_a_cash_recapture_needs_only_a_new_cash_json(self):
        # the desk re-takes cash.json only (positions and orders byte for byte the same): the next check goes on
        self.use(dict(PLANNED_V2, cash_recapture=True))
        held = [position("US.SPY", 133, "600.00")]
        quotes = [quote("US.SPY", "600.00", "600.05", T1002), quote("US.AAA", "100.00", "100.02", T1002)]
        self.fire(T0945, "100878.44", positions=held, cash="21078.44", quotes=[quote("US.SPY", "600.00", "600.05", T0945)])
        run, _ = self.desk.begin(T1002)
        self.desk.captures(run, T1002, positions=held, nav="151013.27", cash="21078.44", mv="79800", power="151013.27", quotes=quotes)
        code, out, _ = self.desk.check(run, T1002, [])
        self.assertEqual(code, 4, out)
        row = {"balance": "21078.44", "mv": "79800", "total_asset": "100878.44", "max_power_long": "151013.27"}
        (run / "captures" / "cash.json").write_text(json.dumps(row), encoding="utf-8")
        code, out, approved = self.desk.check(run, T1002, [{"action": "BUY", "symbol": "US.AAA", "qty": 1, "limit": "MKT"}])
        self.assertEqual((code, approved["mode"], codes(approved)), (0, "OPEN", []), out)
        self.assertIn("cash.json was taken again after:", out)

    def test_a_day_stop_that_left_the_account_under_the_floor_is_a_lock_the_next_day(self):
        self.use(PLANNED_V2)
        self.reached("110000")  # floor 108,500
        self.fire(T1032, "106000")  # a crash within one fire: the day stop trips first (-3.6%)
        self.assertEqual(self.day()["day_stop_reason"], "DAILY_LOSS_LIMIT")
        out = self.state("2026-11-20T14:32:07Z", "106000")
        self.assertIn("MODE DAY_STOP", out)
        self.assertIn("the lock of the earlier trip holds", out)
        self.assertNotIn("release the date", out)

    def test_an_unreadable_config_refuses_entries_and_a_bom_is_read(self):
        self.desk.config.write_text("\ufeff" + json.dumps({"v2": PLANNED_V2}), encoding="utf-8")
        out = self.state(T1002, "100878.44")
        self.assertNotIn("CONFIG_UNREADABLE", out)
        self.assertIn("ETF caps US.DIA 80%", out)
        self.desk.config.write_text('{"v2": {"day_stop_pct": "0.03",}}', encoding="utf-8")
        _, code, out, approved = self.fire(T1032, "100878.44", [{"action": "BUY", "symbol": "US.AAA", "qty": 1, "limit": "MKT"},
                                                                 {"action": "SHORT", "symbol": "US.BBB", "qty": 1, "limit": "MKT"}],
                                           quotes=[quote("US.AAA", "100.00", "100.02", T1032), quote("US.BBB", "50.00", "50.02", T1032)])
        self.assertEqual(code, 0, out)
        self.assertIn("NOTE CONFIG_UNREADABLE", out)
        self.assertIn("refuses every new position until it is fixed", out)
        self.assertEqual(codes(approved)[0], "CONFIG_UNREADABLE")
        # a v2 entry that is not an object is broken too; a config without any v2 entry is a V1 config (DEFAULTS, no alert)
        self.desk.config.write_text('{"v2": null}', encoding="utf-8")
        self.assertIn("NOTE CONFIG_UNREADABLE", self.state(T1432, "100878.44"))
        self.desk.config.write_text('{"v1": {}}', encoding="utf-8")
        self.assertNotIn("NOTE CONFIG_UNREADABLE", self.state(T1502, "100878.44"))
    def test_an_unreadable_config_says_so(self):
        self.desk.config.write_text("\ufeff{\"v2\": ", encoding="utf-8")
        out = self.state(T1002, "100878.44")
        self.assertIn("NOTE CONFIG_UNREADABLE", out)
        self.assertIn("the guard runs on its DEFAULTS", out)
        self.assertIn(("ALERT", "CONFIG_UNREADABLE"), self.rows())
    def test_settings_validation(self):
        for block in ({"protect_trigger_pct": "0.06", "protect_floor_pct": "0.06"}, {"protect_trigger_pct": "0.06", "protect_floor_pct": "0.07"},
                      {"protect_trigger_pct": "0.06", "protect_giveback_pct": "-0.01"}, {"protect_floor_pct": "-0.01"}, {"protect_trigger_pct": "x"},
                      {"protect_peak_step_pct": "-0.01"}, {"protect_trip_gap_pct": "0.02"}):
            self.use(block)
            with self.assertRaises(v2_guard.GuardError, msg=str(block)):
                v2_guard.load_settings(str(self.desk.config))
        self.use({"protect_floor_pct": "0.05"})  # a floor without a trigger: off
        self.assertIsNone(v2_guard.protect_floor(v2_guard.load_settings(str(self.desk.config)), Decimal("200000")))


class HeldTimeTests(GuardCase):
    """Book.held_since: minutes since the fill that opened the direction held now (11-20: a cover is not a long entry)."""

    DATE = "2026-11-20"
    NOW = "2026-11-20T19:22:07Z"  # 14:22 ET

    # 11-20 ANT as the broker reported it: short 200 at 12:02, covered 100 + 100, long 300 at 13:52, a resting TP
    ANT = [order(3305683, "US.ANT", 2, 200, "84.98", status=4, cum=200, text="V2 SHORT 1202-1", when="2026-11-20 12:02:05"),
           order(3305866, "US.ANT", 1, 100, "83.00", status=5, text="V2 TP-COVER 1232-1", when="2026-11-20 12:32:05"),
           order(3305993, "US.ANT", 1, 100, "84.05", status=4, cum=100, text="V2 COVER 1252-1", when="2026-11-20 12:52:05"),
           order(3305994, "US.ANT", 1, 100, "82.00", status=5, text="V2 TP-COVER 1252-2", when="2026-11-20 12:52:06"),
           order(3306104, "US.ANT", 1, 100, "84.97", status=4, cum=100, text="V2 COVER 1312-1", when="2026-11-20 13:12:05"),
           order(3306258, "US.ANT", 1, 300, "87.35", status=4, cum=300, text="V2 BUY 1352-1", when="2026-11-20 13:52:05"),
           order(3306308, "US.ANT", 2, 150, "89.00", status=2, text="V2 TP 1402-1", when="2026-11-20 14:02:05")]

    def setUp(self):
        super().setUp()
        self.use()

    def use(self, **v2):
        self.desk.config.write_text(json.dumps({"v2": dict(PLANNED_V2, **v2)}), encoding="utf-8")

    def book(self, positions, orders, now=NOW):
        run = self.desk.root / f"held-{len(list(self.desk.root.glob('held-*')))}"
        self.desk.captures(run, now, positions=positions, orders=orders)
        now_utc = datetime.strptime(now, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        return v2_guard.Book(str(run / "captures"), self.DATE, now_utc, v2_guard.load_settings(str(self.desk.config))), v2_guard.et_time(now_utc)

    def held(self, symbol, positions, orders, now=NOW):
        book, now_et = self.book(positions, orders, now)
        return book.held_since(symbol, now_et)

    def state(self, positions, orders, now=NOW):
        run, _ = self.desk.begin(now)
        self.desk.captures(run, now, positions=positions, orders=orders)
        code, out, _ = self.desk.call(["state", "--now", now, "--run", str(run)])
        self.assertEqual(code, 0, out)
        return out

    def test_ant_on_11_20_counts_from_the_long_entry_not_the_first_cover(self):
        held = [position("US.ANT", 300, "87.35", "87.40")]
        self.assertEqual(self.held("US.ANT", held, self.ANT), 30)  # 13:52 -> 14:22; the old count was 90 (from the 12:52 cover)
        line = next(line for line in self.state(held, self.ANT).splitlines() if line.startswith("  US.ANT qty 300"))
        self.assertIn("held 30 min", line)
        # between the covers the short still runs from 12:02
        self.assertEqual(self.held("US.ANT", [position("US.ANT", -100, "85.05")], self.ANT[:4], now="2026-11-20T18:02:07Z"), 60)

    def test_a_plain_long_and_a_partial_exit(self):
        buy = order(1, "US.NVDA", 1, 100, "150", status=4, cum=100, when="2026-11-20 10:03:00")
        self.assertEqual(self.held("US.NVDA", [position("US.NVDA", 100, 150)], [buy]), 259)
        sell = order(2, "US.NVDA", 2, 50, "152", status=4, cum=50, when="2026-11-20 11:00:00")
        add = order(3, "US.NVDA", 1, 20, "151", status=4, cum=20, when="2026-11-20 12:00:00")
        self.assertEqual(self.held("US.NVDA", [position("US.NVDA", 70, 150)], [buy, sell, add]), 259)  # trims and adds keep the clock
        # sold out and bought again: the clock restarts
        out = order(4, "US.NVDA", 2, 70, "152", status=4, cum=70, when="2026-11-20 13:00:00")
        again = order(5, "US.NVDA", 1, 10, "151", status=4, cum=10, when="2026-11-20 14:00:00")
        self.assertEqual(self.held("US.NVDA", [position("US.NVDA", 10, 151)], [buy, sell, add, out, again]), 22)
        self.assertIsNone(self.held("US.AMZN", [position("US.NVDA", 10, 151)], [buy]))  # not held

    def test_a_plain_short_shows_its_minutes_in_state(self):
        short = order(1, "US.F", 2, 100, "12.00", status=4, cum=100, text="V2 SHORT 1202-1", when="2026-11-20 12:02:00")
        held = [position("US.F", -100, "12.00", "11.90")]
        self.assertEqual(self.held("US.F", held, [short]), 140)
        out = self.state(held, [short])
        line = next(line for line in out.splitlines() if line.startswith("  SHORT US.F qty -100"))
        self.assertIn("from cost) held 140 min", line)
        # a short carried in without an order today
        out = self.state(held, [])
        self.assertIn("from cost) held n/a (not opened today)", out)

    def test_a_partial_cover_leaves_the_short_clock_alone(self):
        orders = [order(1, "US.F", 2, 200, "12.00", status=4, cum=200, when="2026-11-20 12:02:00"),
                  order(2, "US.F", 1, 100, "11.80", status=4, cum=100, when="2026-11-20 12:52:00"),
                  order(3, "US.F", 1, 100, "11.50", status=2, cum=40, when="2026-11-20 13:30:00")]  # a resting cover, partly filled
        self.assertEqual(self.held("US.F", [position("US.F", -60, "12.00")], orders), 140)

    def test_a_flip_long_to_short_and_back(self):
        buy = order(1, "US.TSLA", 1, 100, "400", status=4, cum=100, when="2026-11-20 09:40:00")
        flip = order(2, "US.TSLA", 2, 300, "395", status=4, cum=300, when="2026-11-20 13:00:00")  # one sell through flat
        self.assertEqual(self.held("US.TSLA", [position("US.TSLA", -200, "395")], [buy, flip]), 82)
        back = order(3, "US.TSLA", 1, 250, "390", status=4, cum=250, when="2026-11-20 14:00:00")
        self.assertEqual(self.held("US.TSLA", [position("US.TSLA", 50, "390")], [buy, flip, back]), 22)
        # through flat with separate orders: sell out, then open the short
        orders = [buy, order(4, "US.TSLA", 2, 100, "402", status=4, cum=100, when="2026-11-20 10:30:00"),
                  order(5, "US.TSLA", 2, 100, "401", status=4, cum=100, when="2026-11-20 11:00:00")]
        self.assertEqual(self.held("US.TSLA", [position("US.TSLA", -100, "401")], orders), 202)

    def test_partial_fills_count_their_filled_quantity(self):
        orders = [order(1, "US.AAPL", 1, 300, "230", status=2, cum=100, when="2026-11-20 13:52:00"),  # working, 100 of 300 filled
                  order(2, "US.AAPL", 1, 300, "229", status=5, cum=50, when="2026-11-20 14:00:00"),  # cancelled after 50
                  order(3, "US.AAPL", 1, 100, "228", status=5, when="2026-11-20 13:00:00")]  # cancelled unfilled: no entry
        self.assertEqual(self.held("US.AAPL", [position("US.AAPL", 150, "229.70")], orders), 30)
        # a partly filled exit leaves the clock
        orders.append(order(4, "US.AAPL", 2, 150, "231", status=2, cum=40, when="2026-11-20 14:10:00"))
        self.assertEqual(self.held("US.AAPL", [position("US.AAPL", 110, "229.70")], orders), 30)

    def test_a_missing_create_time_is_skipped_and_a_mismatch_falls_back(self):
        buy = order(1, "US.MSFT", 1, 100, "500", status=4, cum=100, when="2026-11-20 09:40:00")
        blank = order(2, "US.MSFT", 1, 100, "499", status=5, when=None)  # unfilled, no create_time: no effect
        self.assertEqual(self.held("US.MSFT", [position("US.MSFT", 100, 500)], [buy, blank]), 282)
        # a filled add without create_time: the walk ends at +100, the broker shows +150 -> the first BUY after flat, with a note
        add = order(3, "US.MSFT", 1, 50, "501", status=4, cum=50, when=None)
        book, now_et = self.book([position("US.MSFT", 150, 500)], [buy, add])
        self.assertEqual(book.held_since("US.MSFT", now_et), 282)
        self.assertEqual(book.held_since("US.MSFT", now_et), 282)
        self.assertEqual(book.notes, ["US.MSFT: today's fills net +100 but the broker shows +150; minutes held are counted from the first BUY fill after the last flat point"])
        out = self.state([position("US.MSFT", 150, 500)], [buy, add])
        self.assertIn("NOTE US.MSFT: today's fills net +100", out)
        # the short side: the open lost its create_time, the cover is the only fill -> no short fill to count from
        orders = [order(4, "US.F", 2, 200, "12.00", status=4, cum=200, when=None),
                  order(5, "US.F", 1, 100, "11.80", status=4, cum=100, when="2026-11-20 12:52:00")]
        book, now_et = self.book([position("US.F", -100, "12.00")], orders)
        self.assertIsNone(book.held_since("US.F", now_et))
        self.assertEqual(book.notes, [])

    def test_a_carried_position_is_not_opened_today(self):
        self.assertIsNone(self.held("US.NVDA", [position("US.NVDA", 100, 150)], []))
        trim = order(1, "US.NVDA", 2, 50, "152", status=4, cum=50, when="2026-11-20 11:00:00")
        book, now_et = self.book([position("US.NVDA", 50, 150)], [trim])  # carried 100, sold 50 today
        self.assertIsNone(book.held_since("US.NVDA", now_et))
        self.assertEqual(book.notes, [])
        # carried in, sold out and bought again today: the clock starts at the re-entry (HEAD said 202, the walk from 0 said None)
        flat = order(2, "US.NVDA", 2, 100, "152", status=4, cum=100, when="2026-11-20 10:00:00")
        again = order(3, "US.NVDA", 1, 100, "151", status=4, cum=100, when="2026-11-20 11:00:00")
        book, now_et = self.book([position("US.NVDA", 100, 151)], [flat, again])
        self.assertEqual(book.held_since("US.NVDA", now_et), 202)
        self.assertEqual(book.notes, [])
        # the same for a short carried in: covered, then shorted again
        cover = order(4, "US.F", 1, 100, "11.80", status=4, cum=100, when="2026-11-20 10:00:00")
        short = order(5, "US.F", 2, 100, "12.00", status=4, cum=100, when="2026-11-20 11:00:00")
        self.assertEqual(self.held("US.F", [position("US.F", -100, "12.00")], [cover, short]), 202)
        self.assertIsNone(self.held("US.F", [position("US.F", -50, "12.00")], [order(6, "US.F", 1, 50, "11.80", status=4, cum=50, when="2026-11-20 10:00:00")]))  # carried -100, half covered

    def test_an_option_walks_the_same_way(self):
        call = "US.SPY261127C735000"
        orders = [order(1, call, 1, 4, "2.10", status=4, cum=4, when="2026-11-20 10:05:00"),
                  order(2, call, 2, 2, "2.60", status=4, cum=2, when="2026-11-20 11:00:00")]
        book, now_et = self.book([position(call, 2, "2.10")], orders)
        self.assertIsNotNone(book.positions[call]["option"])
        self.assertEqual(book.held_since(call, now_et), 257)

    def test_sides_3_and_4_open_and_cover_a_short(self):
        self.use(short_open_side=3, short_cover_side=4)
        orders = [order(1, "US.F", 3, 200, "12.00", status=4, cum=200, when="2026-11-20 12:02:00"),
                  order(2, "US.F", 4, 100, "11.80", status=4, cum=100, when="2026-11-20 12:52:00")]
        self.assertEqual(self.held("US.F", [position("US.F", -100, "12.00")], orders), 140)
        orders.append(order(3, "US.F", 4, 100, "11.70", status=4, cum=100, when="2026-11-20 13:00:00"))
        orders.append(order(4, "US.F", 1, 50, "11.75", status=4, cum=50, when="2026-11-20 13:52:00"))
        self.assertEqual(self.held("US.F", [position("US.F", 50, "11.75")], orders), 30)


T1422 = "2026-11-19T19:22:07Z"


class OrdersCaptureTests(GuardCase):
    """v2.orders_recapture: an orders.json that misses rows of the date is taken again, once per run (11-19 fire 1432)."""

    ON = dict(PLANNED_V2, orders_recapture=True)
    DONE = [order(n, "US.ZZZ", 1, 1, "10", status=5, text="old") for n in range(1, 44)]  # 43 cancelled orders of the date
    AMD_TP = order(3302255, "US.AMD", 1, 25, "472", text="V2 TP 1252-1", when="2026-11-19 12:52:30")  # the resting cover
    AMD = [position("US.AMD", -25, "485.68")]

    def setUp(self):
        super().setUp()
        self.use(self.ON)

    def use(self, block):
        self.desk.config.write_text(json.dumps({"v2": block}), encoding="utf-8")

    def seen(self, trade_date=DAY):
        return json.loads((self.desk.root / "state-v2" / f"orders-seen-{trade_date}.json").read_text(encoding="utf-8"))

    def amd(self, now, ask):
        return [quote("US.AMD", Decimal(ask) - Decimal("0.05"), ask, now)]

    def at_1422(self):
        _, code, out, approved = self.desk.fire(T1422, [{"action": "STOP", "symbol": "US.AMD", "pct": 0.008}], positions=self.AMD,
                                                orders=self.DONE + [self.AMD_TP], quotes=self.amd(T1422, "486.05"))
        self.assertEqual((code, codes(approved), approved["submit"]), (0, [], []), out)
        self.assertEqual(self.seen()["count"], 44)
        self.assertEqual(self.seen()["working"], {"3302255": "BUY US.AMD 25 @ 472.00"})

    def recapture(self, run, now, **captures):  # the desk writes the files again: new modification times
        self.desk.captures(run, now, **captures)
        for name in ("positions.json", "orders.json"):
            path = run / "captures" / name
            os.utime(path, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns + 5_000_000_000))

    def test_off_by_default_and_validated(self):
        self.use(LIVE_V2)
        self.assertFalse(v2_guard.load_settings(str(self.desk.config))["orders_recapture"])
        self.desk.fire(T1422, [], positions=self.AMD, orders=self.DONE + [self.AMD_TP], quotes=self.amd(T1422, "486.05"))
        _, code, out, approved = self.desk.fire(T1432, [], positions=self.AMD, orders=self.DONE[:1], quotes=self.amd(T1432, "486.05"))
        self.assertEqual(code, 0, out)
        self.assertNotIn("incomplete", out)
        self.assertFalse((self.desk.root / "state-v2" / f"orders-seen-{DAY}.json").exists())
        self.use(self.ON)
        self.assertTrue(v2_guard.load_settings(str(self.desk.config))["orders_recapture"])
        self.use(dict(LIVE_V2, orders_recapture="yes"))
        with self.assertRaises(v2_guard.GuardError):
            v2_guard.load_settings(str(self.desk.config))

    def test_the_1432_short_is_recaptured_once_and_its_resting_cover_cancelled_first(self):
        self.at_1422()
        # 1432: one row of the date, no row for the resting TP-BUY; AMD +0.91% over cost is through its 0.8% stop
        run, _ = self.desk.begin(T1432)
        self.desk.captures(run, T1432, positions=self.AMD, orders=[self.DONE[0]], quotes=self.amd(T1432, "490.10"))
        code, out, approved = self.desk.check(run, T1432, [])
        self.assertEqual(code, 4, out)
        self.assertIn("V2 RECAPTURE orders.json looks incomplete (orders.json has 1 of the date's orders where an earlier check (2026-11-19/1422) saw 44; "
                      "no row for order(s) working at an earlier check: 3302255 BUY US.AMD 25 @ 472.00)", out)
        self.assertIn("into the same captures folder", out)
        self.assertIsNone(approved)
        self.assertTrue(self.desk.status(run).startswith("job=V2-RECAPTURE run=2026-11-19/1432 cancels=0 submits=0 order_ids=none verify=NA"))
        meta = json.loads((run / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(meta["checks"], 0)  # the recapture does not use one of the two checks
        self.assertIn("1 of the date's orders", meta["orders_recapture"])
        # the capture taken again is complete: the cover is cancelled before the mandatory stop
        self.recapture(run, T1432, positions=self.AMD, orders=self.DONE + [self.AMD_TP], quotes=self.amd(T1432, "490.10"))
        code, out, approved = self.desk.check(run, T1432, [])
        self.assertEqual(code, 0, out)
        self.assertEqual([item["order_id"] for item in approved["cancel"]], [3302255])
        entry = submit(approved)[0]
        self.assertEqual((entry["role"], entry["params"]["order_side"], entry["params"]["qty"], entry["mandatory"]), ("M-STOP", 1, "25", True))
        self.assertTrue(any("orders.json was captured again after" in note and "the new capture is complete" in note for note in approved["notes"]))
        rows = [json.loads(line) for line in (self.desk.root / "logs" / "decisions.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertIn(("STATE_CHANGE", "ORDERS_RECAPTURE"), {(row["decision"], row["reason_code"]) for row in rows})
        self.assertEqual(self.seen()["count"], 44)

    def test_a_second_short_capture_is_checked_as_captured_with_a_note(self):
        self.at_1422()
        run, _ = self.desk.begin(T1432)
        self.desk.captures(run, T1432, positions=self.AMD, orders=[self.DONE[0]], quotes=self.amd(T1432, "490.10"))
        self.assertEqual(self.desk.check(run, T1432, [])[0], 4)
        self.recapture(run, T1432, positions=self.AMD, orders=[self.DONE[0]], quotes=self.amd(T1432, "490.10"))
        code, out, approved = self.desk.check(run, T1432, [])
        self.assertEqual(code, 0, out)
        self.assertEqual(approved["cancel"], [])  # the guard cannot cancel what it does not see
        self.assertEqual(submit(approved)[0]["role"], "M-STOP")
        self.assertIn("the new capture still misses rows (orders.json has 1 of the date's orders where an earlier check (2026-11-19/1422) saw 44", out)
        self.assertIn("can make the broker refuse a cover or sell", out)
        # a revised plan in the same run is checked again without a second recapture
        code, out, _ = self.desk.check(run, T1432, [{"action": "STOP", "symbol": "US.AMD", "pct": 0.008}])
        self.assertEqual(code, 0, out)
        self.assertEqual(json.loads((run / "run.json").read_text(encoding="utf-8"))["checks"], 2)
        rows = [json.loads(line) for line in (self.desk.root / "logs" / "decisions.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertIn(("ALERT", "ORDERS_INCOMPLETE"), {(row["decision"], row["reason_code"]) for row in rows})
        # the date's count is kept; the order that has no row is no longer looked for
        self.assertEqual((self.seen()["count"], self.seen()["count_run"], self.seen()["working"]), (44, "2026-11-19/1422", {}))
        # the next fire is asked again while its capture is short, and goes through once the rows are back
        run, _ = self.desk.begin(T1502)
        self.desk.captures(run, T1502, positions=self.AMD, orders=self.DONE[:10], quotes=self.amd(T1502, "486.05"))
        self.assertEqual(self.desk.check(run, T1502, [])[0], 4)
        self.recapture(run, T1502, positions=self.AMD, orders=self.DONE + [dict(self.AMD_TP, status=5)], quotes=self.amd(T1502, "486.05"))
        code, out, _ = self.desk.check(run, T1502, [])
        self.assertEqual(code, 0, out)
        self.assertIn("the new capture is complete", out)

    def test_an_order_the_run_placed_itself_is_recorded_by_verify(self):
        held = dict(positions=self.AMD)
        run, code, out, approved = self.desk.fire(T1002, [{"action": "TP", "symbol": "US.AMD", "qty": "ALL", "limit": 472}], orders=self.DONE[:4],
                                                  quotes=self.amd(T1002, "486.05"), **held)
        entry = submit(approved)[0]
        self.assertEqual((code, entry["role"], entry["params"]["qty"]), (0, "TP-COVER", "25"), out)
        self.assertEqual((self.seen()["count"], self.seen()["working"]), (4, {}))
        (run / "executed.json").write_text(json.dumps({"results": [{"role": "TP-COVER", "symbol": "US.AMD", "intent_id": entry["intent_id"],
                                                                    "order_id": 3302255, "ret_code": 0}]}), encoding="utf-8")
        self.desk.call(["placed", "--run", str(run)])
        tp = order(3302255, "US.AMD", 1, 25, "472", text=entry["params"]["text"], when="2026-11-19 10:02:40")
        self.desk.captures(run, T1002, sub="after", orders=self.DONE[:4] + [tp], **held)
        code, out, _ = self.desk.call(["verify", "--now", T1002, "--run", str(run)])
        self.assertIn("verify=OK", self.desk.status(run), out)
        self.assertEqual((self.seen()["count"], self.seen()["working"]), (5, {"3302255": "BUY US.AMD 25 @ 472.00"}))
        # the next capture misses exactly that row: the check asks for new captures
        run, _ = self.desk.begin(T1032)
        self.desk.captures(run, T1032, orders=self.DONE[:4], quotes=self.amd(T1032, "486.05"), **held)
        code, out, _ = self.desk.check(run, T1032, [])
        self.assertEqual(code, 4, out)
        self.assertIn("orders.json has 4 of the date's orders where an earlier check (2026-11-19/1002) saw 5", out)
        self.assertIn("no row for order(s) working at an earlier check: 3302255 BUY US.AMD 25 @ 472.00", out)
        # an after/ capture that misses rows never removes a recorded order or lowers the count
        run, _, _, approved = self.desk.fire(T1432, [{"action": "STOP", "symbol": "US.AMD", "pct": 0.01}], orders=self.DONE[:4] + [tp],
                                             quotes=self.amd(T1432, "486.05"), **held)
        self.desk.captures(run, T1432, sub="after", orders=[], **held)
        self.desk.call(["verify", "--now", T1432, "--run", str(run)])
        self.assertEqual((self.seen()["count"], self.seen()["working"]), (5, {"3302255": "BUY US.AMD 25 @ 472.00"}))

    def test_growth_fills_cancels_and_duplicates_never_ask(self):
        first = [order(1, "US.AAA", 1, 10, "100", status=4, cum=10), order(2, "US.AAA", 2, 10, "104", text="V2 TP 1002-1"),
                 order(9, "US.ZZZ", 1, 1, "10", status=4, cum=1, when="2026-11-18 11:00:00")]  # yesterday's order does not count
        held = [position("US.AAA", 10, 100)]
        for now, rows in ((T1002, first),
                          (T1032, first + [first[0]] + [order(3, "US.BBB", 1, 5, "50")]),  # a duplicated row counts once
                          (T1432, [first[0], dict(first[1], status=5), order(3, "US.BBB", 1, 5, "50", status=4, cum=5)])):  # cancelled, filled
            aaa = [quote("US.AAA", "100.00", "100.02", now), quote("US.BBB", "50.00", "50.02", now)]
            _, code, out, approved = self.desk.fire(now, [], positions=held, orders=rows, quotes=aaa)
            self.assertEqual(code, 0, out)
            self.assertNotIn("incomplete", out)
            self.assertNotIn("captured again", out)
        self.assertEqual((self.seen()["count"], self.seen()["count_run"], self.seen()["working"]), (3, "2026-11-19/1032", {}))
        run, _ = self.desk.begin(T1502)
        self.desk.captures(run, T1502, positions=held, orders=[first[0], order(3, "US.BBB", 1, 5, "50", status=4, cum=5)], quotes=aaa)
        _, text, _ = self.desk.call(["state", "--now", T1502, "--run", str(run)])
        self.assertIn("NOTE ORDERS INCOMPLETE orders.json has 2 of the date's orders where an earlier check (2026-11-19/1032) saw 3: take orders.json again before planning", text)

    def test_a_new_trade_date_starts_a_new_record(self):
        self.at_1422()
        friday = "2026-11-20T15:02:07Z"  # 10:02 ET on 11-20: the 24-hour window still holds the 11-19 orders, which do not count
        _, code, out, approved = self.desk.fire(friday, [], positions=self.AMD, orders=[self.DONE[0]], quotes=self.amd(friday, "486.05"))
        self.assertEqual(code, 0, out)
        self.assertNotIn("incomplete", out)
        self.assertEqual((self.seen("2026-11-20")["count"], self.seen("2026-11-20")["working"]), (0, {}))
        self.assertEqual(self.seen()["count"], 44)  # the 11-19 record is left as it was

    def test_a_rehearsal_is_never_asked(self):
        for now, rows in ((T1422, self.DONE + [self.AMD_TP]), (T1432, [self.DONE[0]])):
            run, _ = self.desk.begin(now, rehearsal=True)
            self.desk.captures(run, now, positions=self.AMD, orders=rows, quotes=self.amd(now, "486.05"))
            code, out, approved = self.desk.check(run, now, [])
            self.assertEqual(code, 0, out)
        self.assertIn("a rehearsal is checked as captured", out)
        self.assertTrue(approved["dry_run"])
        self.assertFalse((self.desk.root / "state-v2").exists())


class ToolsTests(unittest.TestCase):
    def run_tool(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = v2_tools.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_option_codes_near_the_money(self):
        code, out, _ = self.run_tool(["option-codes", "--underlying", "US.SPY", "--side", "PUT", "--ref", "730.34", "--expiry", "2026-11-19"])
        self.assertEqual(code, 0)
        found = out.splitlines()[0].split(" ", 1)[1].split(",")
        self.assertEqual(found[:3], ["US.SPY261119P730000", "US.SPY261119P729000", "US.SPY261119P728000"])
        self.assertTrue(all(v2_guard.parse_option_code(item)[2] == "P" and v2_guard.parse_option_code(item)[3] <= Decimal("730.34") for item in found))
        self.assertEqual(json.loads(out.splitlines()[1].split(" ", 1)[1]), {"code_list": found})
        code, out, _ = self.run_tool(["option-codes", "--underlying", "NVDA", "--side", "CALL", "--ref", "154.2", "--expiry", "2026-11-20", "--count", "4"])
        self.assertEqual(out.splitlines()[0], "OPTION_CODES US.NVDA261120C154500,US.NVDA261120C155000,US.NVDA261120C155500,US.NVDA261120C156000")
        code, out, _ = self.run_tool(["option-codes", "--underlying", "NVDA", "--side", "CALL", "--ref", "154.2", "--expiry", "2026-11-20", "--rule", "ATM", "--count", "2"])
        self.assertEqual(out.splitlines()[0], "OPTION_CODES US.NVDA261120C154000,US.NVDA261120C154500")

    def test_bad_arguments(self):
        for argv in (["option-codes", "--underlying", SPY_CALL, "--side", "CALL", "--ref", "1", "--expiry", "2026-11-20"],
                     ["option-codes", "--underlying", "US.SPY", "--side", "CALL", "--ref", "abc", "--expiry", "2026-11-20"],
                     ["option-codes", "--underlying", "US.SPY", "--side", "CALL", "--ref", "730", "--expiry", "20261120"]):
            code, _, err = self.run_tool(argv)
            self.assertEqual(code, 2, argv)
            self.assertIn("v2_tools:", err)

    def test_dates(self):
        code, out, _ = self.run_tool(["dates", "--now", "2026-11-20T02:30:00Z"])  # still 2026-11-19 in New York
        self.assertEqual(out.splitlines(), ["TRADE_DATE 2026-11-19", "FRIDAYS 2026-11-20,2026-11-27"])


if __name__ == "__main__":
    unittest.main()
