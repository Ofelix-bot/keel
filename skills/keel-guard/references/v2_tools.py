#!/usr/bin/env python3
"""Desk v2 read-only helpers for the agent. No network, no broker, no state.

    option-codes --underlying US.SPY --side PUT --ref 730.30 --expiry 2026-11-19 [--count 8] [--rule OTM|ATM]

prints candidate contract codes near the money (best first) and the exact
arguments of the one ``quote_market_snapshot`` call that quotes them. The
option chain tool is not used: it has no filter and returns about 240,000
characters for one SPY expiry. Some candidates are not listed contracts: the
snapshot returns no row for those, which is not an error.

    dates --now 2026-11-19T15:02:07Z

prints the New York trade date and the next Fridays (weekly expiries).
"""

import argparse
import json
import sys
from datetime import date, timedelta
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal

import v2_guard

STEPS = (Decimal("0.5"), Decimal(1), Decimal("2.5"), Decimal(5), Decimal(10))
STEP_MIN_PCT = Decimal("0.001")  # a strike interval finer than 0.1% of the price is not listed
BAND_PCT = Decimal("0.05")


def candidate_strikes(reference, side, rule="OTM", per_step=5):
    """Strikes worth one quote each, nearest the money first.

    Listed strikes sit on a few intervals that change with price and expiry,
    so every interval contributes its nearest strikes and the quote decides
    which exist. OTM: at or above the price for a CALL, at or below for a PUT.
    ATM: both sides, by distance.
    """
    found = set()
    for step in STEPS:
        if step < reference * STEP_MIN_PCT:
            continue
        up = (reference / step).to_integral_value(rounding=ROUND_CEILING)
        down = (reference / step).to_integral_value(rounding=ROUND_FLOOR)
        for index in range(per_step):
            for strike in ((up + index) * step, (down - index) * step):
                if strike > 0 and abs(strike - reference) <= reference * BAND_PCT:
                    found.add(strike)
    if rule == "OTM":
        found = {s for s in found if (s >= reference if side == "CALL" else s <= reference)}
    return sorted(found, key=lambda s: (abs(s - reference), s if side == "CALL" else -s))


def option_code(underlying, expiry, side, strike):
    thousandths = strike * 1000
    if thousandths != thousandths.to_integral_value():
        return None
    code = f"{underlying}{date.fromisoformat(expiry):%y%m%d}{'C' if side == 'CALL' else 'P'}{int(thousandths)}"
    return code if v2_guard.parse_option_code(code) else None


def option_codes(underlying, side, reference, expiry, count=8, rule="OTM"):
    codes = []
    for strike in candidate_strikes(reference, side, rule):
        code = option_code(underlying, expiry, side, strike)
        if code and code not in codes:
            codes.append(code)
    return codes[:count]


def main(argv=None):
    parser = argparse.ArgumentParser(description="Desk v2 read-only helpers.")
    sub = parser.add_subparsers(dest="command", required=True)
    codes = sub.add_parser("option-codes")
    codes.add_argument("--underlying", required=True)
    codes.add_argument("--side", required=True, choices=("CALL", "PUT"))
    codes.add_argument("--ref", required=True, help="the underlying's last price")
    codes.add_argument("--expiry", required=True, help="YYYY-MM-DD")
    codes.add_argument("--count", type=int, default=8)
    codes.add_argument("--rule", choices=("OTM", "ATM"), default="OTM")
    dates = sub.add_parser("dates")
    dates.add_argument("--now", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "dates":
            today = v2_guard.et_time(v2_guard.parse_now(args.now)).date()
            fridays = [today + timedelta(days=offset) for offset in range(0, 15) if (today + timedelta(days=offset)).weekday() == 4]
            print(f"TRADE_DATE {today.isoformat()}")
            print("FRIDAYS " + ",".join(day.isoformat() for day in fridays))
            return 0
        underlying = v2_guard.symbol_key(args.underlying)
        if not v2_guard._SYMBOL.fullmatch(underlying) or v2_guard.is_option(underlying):
            raise v2_guard.GuardError(f"{args.underlying} is not a US underlying such as US.SPY")
        reference = v2_guard._dec(args.ref, "ref", positive=True)
        if len(args.expiry) != 10:
            raise v2_guard.GuardError("expiry must be YYYY-MM-DD")
        date.fromisoformat(args.expiry)
        found = option_codes(underlying, args.side, reference, args.expiry, max(1, min(args.count, 16)), args.rule)
        if not found:
            raise v2_guard.GuardError("no candidate strike for that price")
        print("OPTION_CODES " + ",".join(found))
        print("SNAPSHOT_ARGS " + json.dumps({"code_list": found}, separators=(",", ":")))
        return 0
    except (v2_guard.GuardError, ValueError) as exc:
        print(f"v2_tools: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
