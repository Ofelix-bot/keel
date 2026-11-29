"""Entry bookkeeping, post-entry verification, stop checks and flatten orders
(PRD Sections 6.8 and 6.9: STR-15 to STR-22).

Stop mode is ``SYNTHETIC``: the paper account accepts limit and market orders
only, so a stop is a price recorded in ``state/positions.json`` and checked in
every run. ``NATIVE`` is refused.

Modes::

    --pre-entry     record the approved entry intents and their stop prices in
                    state before any order is submitted (PRD PER-02)
    --post-entry    verify each broker order against its approved order, list
                    unfilled remainders for cancellation, record positions
    --verify-stops  confirm every position has a recorded stop price; a
                    position without one is closed (STOP_PLACEMENT_FAILED)
    --check-stops   exit every position whose last price is at or below its
                    stop (STOP_HIT)
    --flatten       cancel all open orders and close all positions; a second
                    call in the same run only verifies that the account is flat

Standard library only; no network and no clock reads (PRD NFR-01, NFR-06).
The current time is supplied through ``--now`` (PRD INV-14). Every order
parameter is computed here from captured data and ``data/`` files; exits are
blocked only by the account check G01 (PRD RSK-09).

Command line::

    python scripts/exits.py --run-dir D --now T --check-stops \
        [--data-dir data] [--state-dir state] [--log logs/decisions.jsonl]

Reads ``account_snapshot.json`` and, if present, ``market_snapshot.json``,
``verdicts.json`` and ``run.json`` in the run directory, and the state files.
Writes ``exit_orders.json`` and ``verification.json`` to the run directory and
updates ``positions.json``, ``open_orders.json`` and ``orders_today.json`` in
the state directory. Exits non-zero on unreadable or invalid input.
"""

import argparse
import os
import sys
from decimal import Decimal

import decision_log
import sizing
import strategy_orb as orb

ACTOR = "exits.py"
ZERO = Decimal(0)
ONE = Decimal(1)
MODES = ("pre-entry", "post-entry", "verify-stops", "check-stops", "flatten")
ACTIONS = {"post-entry": "POST_ENTRY", "verify-stops": "CHECK_STOPS",
           "check-stops": "CHECK_STOPS", "flatten": "FLATTEN"}
EXIT_TYPES = ("MARKET", "LIMIT")
MODE_REASONS = {"DAY_STOP": "DAY_STOP_EXIT", "HALT": "HALT_EXIT"}


class ExitsError(orb.StrategyError):
    """An input is missing or invalid, so nothing was written."""


def _number(value, name, **kind):
    try:
        return orb.number(value, name, **kind)
    except orb.StrategyError as exc:
        raise ExitsError(str(exc)) from exc


def _whole(value, name):
    number = _number(value, name, non_negative=True)
    if number != number.to_integral_value():
        raise ExitsError(f"{name} must be a whole number")
    return int(number)


class Book:
    """The state files this script reads and updates."""

    def __init__(self, *, positions, open_orders, orders_today, trade_date):
        self.positions = list(orb.field(positions, "positions", "positions"))
        self.orders = list(orb.field(open_orders, "orders", "open_orders"))
        if orb.field(orders_today, "trade_date", "orders_today") != trade_date:
            raise ExitsError("state/orders_today.json is for another trade date")
        self.today = dict(orders_today)
        for key in ("symbols_traded_today", "intent_ids"):
            self.today[key] = list(orb.field(orders_today, key, "orders_today"))
        self.today["order_ids"] = [str(item) for item in orders_today.get("order_ids") or []]
        self.trade_date = trade_date

    def position(self, symbol):
        return next((row for row in self.positions if row.get("symbol") == symbol), None)

    def entry_row(self, intent_id):
        return next((row for row in self.orders if row.get("intent_id") == intent_id
                     and row.get("role") == "ENTRY"), None)

    def drop(self, row):
        self.orders = [item for item in self.orders if item is not row]

    def count_order(self, intent_id):
        self.today["intent_ids"].append(intent_id)
        self.today["counted_orders"] = _whole(
            self.today.get("counted_orders", 0), "counted_orders") + 1

    def attribute(self, order_id):
        if str(order_id) not in self.today["order_ids"]:
            self.today["order_ids"].append(str(order_id))

    def next_sell(self, symbol):
        prefix = f"{self.trade_date}-{symbol}-SELL-"
        attempt = sum(1 for item in self.today["intent_ids"]
                      if str(item).startswith(prefix)) + 1
        return f"{prefix}{attempt}", attempt

    def documents(self):
        return ({"positions": self.positions}, {"orders": self.orders}, self.today)


def _reference_price(symbol, market, account_row, quote_mode, symbols):
    values = orb.usable_quote(market, symbol, quote_mode, symbols) if market else None
    if values is not None:
        return values["bid"], values["last"]
    last = _number(account_row.get("last"), "position.last", positive=True)
    return last, last


def exit_order(*, book, config, operator, account_id, symbol, qty, reason, bid, job,
               now_text):
    """Build one exit order (STR-22) and record its intent."""
    order_type = orb.field(operator, "exit_order_type", "operator")
    if order_type not in EXIT_TYPES:
        raise ExitsError("operator.exit_order_type must be one of: " + ", ".join(EXIT_TYPES))
    intent_id, attempt = book.next_sell(symbol)
    price = None
    if order_type == "LIMIT":
        key = "exit_limit_retry_offset_pct" if (
            attempt > 1 or job == "FLATTEN-2") else "exit_limit_offset_pct"
        offset = _number(orb.field(config, key, "config"), f"config.{key}",
                         non_negative=True)
        price = sizing.floor_cent(bid * (ONE - offset))
        if price <= ZERO:
            raise ExitsError(f"exit price for {symbol} rounds below one cent")
    book.count_order(intent_id)
    book.orders.append({
        "order_id": None, "intent_id": intent_id, "symbol": symbol, "role": "EXIT",
        "qty": qty, "limit": price, "reason_code": reason, "created": now_text,
    })
    return {
        "account_id": account_id, "intent_id": intent_id, "symbol": symbol,
        "side": "SELL", "type": order_type, "qty": qty, "price": price,
        "stop_price": None, "role": "EXIT", "reason_code": reason,
    }


def _find_order(account, symbol, side, known):
    rows = [row for row in orb.field(account, "orders_today", "account")
            if row.get("symbol") == symbol and row.get("side") == side
            and str(row.get("order_id")) not in known]
    return rows[-1] if rows else None


def _working(account, symbol=None, side=None):
    return [row for row in orb.field(account, "open_orders", "account")
            if (symbol is None or row.get("symbol") == symbol)
            and (side is None or row.get("side") == side)]


def _flat(account):
    return not orb.field(account, "positions", "account") and not orb.field(
        account, "open_orders", "account")


class _Round:
    def __init__(self, *, mode, now_text, config, operator, universe, account, market,
                 book, run, risk_state, verdicts, previous):
        self.mode = mode
        self.now = now_text
        self.config = config
        self.operator = operator
        self.account = account
        self.market = market
        self.book = book
        self.job = (run or {}).get("job")
        self.risk_mode = (risk_state or {}).get("mode")
        self.verdicts = verdicts
        self.previous = previous or {}
        self.quote_mode = orb.quote_mode_of(operator)
        listed = orb.enabled_symbols(universe)
        self.symbols = [symbol for symbol, _ in listed]
        self.group_of = dict(listed)
        accounts = orb.field(config, "accounts", "config")
        self.account_id = str(orb.field(
            accounts, orb.field(operator, "account_profile", "operator"),
            "config.accounts"))
        self.cancel = []
        self.submit = []
        self.issues = []
        self.entries = []
        self.orders_match = self.previous.get("orders_match", True) is not False
        if run is not None:
            self.identity = (orb.field(run, "run_id", "run"), orb.field(run, "job", "run"))
        else:
            local = orb.market_time(orb.parse_now(now_text), config)
            self.identity = (
                f"{local.date().isoformat()}/{local.hour:02d}{local.minute:02d}",
                mode.upper(),
            )

    def log(self, decision, reason, symbol=None, candidate_id=None, detail=""):
        limit = decision_log.MAX_DETAIL
        self.entries.append({
            "now": self.now, "run_id": self.identity[0], "job": self.identity[1],
            "stage": "exits", "actor": ACTOR, "decision": decision, "reason_code": reason,
            "symbol": symbol, "candidate_id": candidate_id,
            "detail": detail if len(detail) <= limit else detail[: limit - 3] + "...",
        })

    def close(self, row, reason, candidate_id=None):
        symbol = orb.field(row, "symbol", "account.positions[]")
        qty = _whole(row.get("qty"), "position.qty")
        if qty < 1:
            return
        for order in _working(self.account, symbol):
            self.cancel.append({"order_id": str(order.get("order_id")), "reason": reason})
        bid, _ = _reference_price(symbol, self.market, row, self.quote_mode, self.symbols)
        order = exit_order(
            book=self.book, config=self.config, operator=self.operator,
            account_id=self.account_id, symbol=symbol, qty=qty, reason=reason, bid=bid,
            job=self.job, now_text=self.now,
        )
        self.submit.append(order)
        self.log("EXIT", reason, symbol, candidate_id,
                 f"exit order {order['type']} qty {qty} price {order['price']}")

    def stops_live(self):
        return all(
            (self.book.position(row.get("symbol")) or {}).get("stop_price") is not None
            for row in orb.field(self.account, "positions", "account")
        )


def _pre_entry(state):
    book = state.book
    for verdict in orb.field(state.verdicts, "verdicts", "verdicts"):
        order = verdict.get("approved_order")
        if verdict.get("result") != "PASS" or not isinstance(order, dict):
            continue
        intent_id = orb.field(order, "intent_id", "approved_order")
        if intent_id in book.today["intent_ids"]:
            continue
        symbol = orb.field(order, "symbol", "approved_order")
        book.count_order(intent_id)
        book.orders.append({
            "order_id": None, "intent_id": intent_id, "symbol": symbol, "role": "ENTRY",
            "stop_price": orb.field(order, "stop_price", "approved_order"),
            "r_per_share": orb.field(order, "r_per_share", "approved_order"),
            "qty": orb.field(order, "qty", "approved_order"),
            "limit": orb.field(order, "limit", "approved_order"),
            "candidate_id": orb.field(verdict, "candidate_id", "verdict"),
            "size": "OBSERVE" if order.get("binding_constraint") == "OBSERVE" else "FULL",
            "group": state.group_of.get(symbol),
            "created": state.now,
        })


def _mismatch(order, approved, account, working):
    problems = []
    if str(account.get("account_id")) != str(approved.get("account_id")):
        problems.append("account")
    if order.get("side") != "BUY":
        problems.append("side")
    if order.get("type") != approved.get("type"):
        problems.append("type")
    if _whole(order.get("qty"), "order.qty") != _whole(approved.get("qty"), "approved.qty"):
        problems.append("quantity")
    limit = _number(approved.get("limit"), "approved.limit", positive=True)
    if working is not None and working.get("price") is not None:
        if _number(working.get("price"), "order.price", positive=True) != limit:
            problems.append("price")
    elif order.get("avg_fill_price") is not None and _whole(
        order.get("filled_qty") or 0, "order.filled_qty"
    ) > 0:
        if _number(order.get("avg_fill_price"), "order.avg_fill_price") > limit:
            problems.append("price")
    return problems


def _post_entry(state):
    book = state.book
    account = state.account
    for verdict in orb.field(state.verdicts, "verdicts", "verdicts"):
        approved = verdict.get("approved_order")
        if verdict.get("result") != "PASS" or not isinstance(approved, dict):
            continue
        symbol = orb.field(approved, "symbol", "approved_order")
        intent_id = orb.field(approved, "intent_id", "approved_order")
        candidate_id = verdict.get("candidate_id")
        row = book.entry_row(intent_id)
        known = set(book.today["order_ids"])
        order = None
        if row is not None and row.get("order_id") is not None:
            order = next((item for item in orb.field(account, "orders_today", "account")
                          if str(item.get("order_id")) == str(row["order_id"])), None)
        if order is None:
            order = _find_order(account, symbol, "BUY", known)
        if row is not None:
            book.drop(row)
        if order is None:
            state.issues.append({"symbol": symbol, "issue": "ENTRY_NOT_FOUND"})
            state.log("ENTRY_CANCELLED", "ENTRY_UNFILLED", symbol, candidate_id,
                      "no broker order found for the approved order")
            continue
        order_id = str(order.get("order_id"))
        book.attribute(order_id)
        working = next((item for item in _working(account, symbol, "BUY")
                        if str(item.get("order_id")) == order_id), None)
        filled = _whole(order.get("filled_qty") or 0, "order.filled_qty")
        problems = _mismatch(order, approved, account, working)
        if problems:
            state.orders_match = False
            state.issues.append({"symbol": symbol,
                                 "issue": "ORDER_MISMATCH: " + ", ".join(problems)})
            state.log("ALERT", "ORDER_MISMATCH", symbol, candidate_id,
                      "broker order differs in " + ", ".join(problems))
            if working is not None:
                state.cancel.append({"order_id": order_id, "reason": "ORDER_MISMATCH"})
            held = next((item for item in orb.field(account, "positions", "account")
                         if item.get("symbol") == symbol), None)
            if held is not None:
                state.close(held, "ORDER_MISMATCH", candidate_id)
            continue

        qty = _whole(approved.get("qty"), "approved.qty")
        if working is not None:
            state.cancel.append({"order_id": order_id, "reason": "ENTRY_UNFILLED"})
        if filled == 0:
            state.log("ENTRY_CANCELLED", "ENTRY_UNFILLED", symbol, candidate_id,
                      f"unfilled at limit {approved.get('limit')}")
            continue
        size = "OBSERVE" if approved.get("binding_constraint") == "OBSERVE" else "FULL"
        if book.position(symbol) is None:
            book.positions.append({
                "symbol": symbol, "group": state.group_of.get(symbol), "qty": filled,
                "entry_price": order.get("avg_fill_price"), "entry_ts": state.now,
                "stop_price": approved.get("stop_price"),
                "r_per_share": approved.get("r_per_share"), "stop_order_id": None,
                "candidate_id": candidate_id, "size": size,
                "entry_limit": approved.get("limit"), "entry_order_id": order_id,
                "intent_id": intent_id,
            })
            book.today["entries_today"] = _whole(
                book.today.get("entries_today", 0), "entries_today") + 1
            if symbol not in book.today["symbols_traded_today"]:
                book.today["symbols_traded_today"].append(symbol)
        detail = (f"filled {filled} of {qty} at {order.get('avg_fill_price')} "
                  f"stop {approved.get('stop_price')}")
        state.log("ENTER" if filled == qty else "PARTIAL_FILL",
                  "ENTER" if filled == qty else "PARTIAL_FILL", symbol, candidate_id,
                  detail)
        state.log("STOP_PLACED", "SYNTHETIC", symbol, candidate_id,
                  f"stop price {approved.get('stop_price')} recorded")


def _verify_stops(state):
    for row in orb.field(state.account, "positions", "account"):
        symbol = orb.field(row, "symbol", "account.positions[]")
        recorded = state.book.position(symbol)
        if recorded is not None and recorded.get("stop_price") is not None:
            continue
        state.issues.append({"symbol": symbol, "issue": "STOP_PLACEMENT_FAILED"})
        if not _working(state.account, symbol, "SELL"):
            state.close(row, "STOP_PLACEMENT_FAILED",
                        (recorded or {}).get("candidate_id"))


def _check_stops(state):
    for row in orb.field(state.account, "positions", "account"):
        symbol = orb.field(row, "symbol", "account.positions[]")
        recorded = state.book.position(symbol)
        candidate_id = (recorded or {}).get("candidate_id")
        if recorded is None or recorded.get("stop_price") is None:
            state.issues.append({"symbol": symbol, "issue": "STOP_PLACEMENT_FAILED"})
            state.close(row, "STOP_PLACEMENT_FAILED", candidate_id)
            continue
        _, last = _reference_price(symbol, state.market, row, state.quote_mode,
                                   state.symbols)
        if last <= _number(recorded["stop_price"], "stop_price", positive=True):
            state.close(row, "STOP_HIT", candidate_id)


def _flatten(state):
    if state.previous_action == "FLATTEN":
        return False
    reason = MODE_REASONS.get(state.risk_mode, "TIME_EXIT")
    closing = {row.get("symbol")
               for row in orb.field(state.account, "positions", "account")}
    for order in _working(state.account):
        if order.get("symbol") not in closing:
            state.cancel.append({"order_id": str(order.get("order_id")), "reason": reason})
    for row in orb.field(state.account, "positions", "account"):
        recorded = state.book.position(row.get("symbol"))
        state.close(row, reason, (recorded or {}).get("candidate_id"))
    return True


def evaluate(*, mode, now_text, config, operator, universe, account, positions,
             open_orders, orders_today, market=None, verdicts=None, run=None,
             risk_state=None, previous_verification=None, previous_action=None):
    """Return ``(exit_orders, verification, state_documents, log_entries)``.

    ``exit_orders`` is ``None`` when the mode writes no order file.
    """
    if mode not in MODES:
        raise ExitsError("mode must be one of: " + ", ".join(MODES))
    if orb.field(operator, "stop_mode", "operator") != "SYNTHETIC":
        raise ExitsError("only the SYNTHETIC stop mode is available on this account")
    moment = orb.parse_now(now_text)
    trade_date = orb.trade_date_of(moment, config)
    book = Book(positions=positions, open_orders=open_orders, orders_today=orders_today,
                trade_date=trade_date)
    state = _Round(mode=mode, now_text=now_text, config=config, operator=operator,
                   universe=universe, account=account, market=market, book=book, run=run,
                   risk_state=risk_state, verdicts=verdicts,
                   previous=previous_verification)
    state.previous_action = previous_action
    if str(account.get("account_id")) != state.account_id or account.get(
        "trade_env"
    ) != orb.field(config, "trade_env", "config"):
        raise ExitsError("ACCOUNT_MISMATCH: the captured account is not the configured one")
    if mode in ("pre-entry", "post-entry") and not isinstance(verdicts, dict):
        raise ExitsError("verdicts.json is required")

    writes_orders = True
    if mode == "pre-entry":
        _pre_entry(state)
        writes_orders = False
    elif mode == "post-entry":
        _post_entry(state)
    elif mode == "verify-stops":
        _verify_stops(state)
    elif mode == "check-stops":
        _check_stops(state)
    else:
        writes_orders = _flatten(state)

    exit_orders = None
    if writes_orders:
        exit_orders = {"now": now_text, "action": ACTIONS[mode], "cancel": state.cancel,
                       "submit": state.submit}
    verification = None
    if mode != "pre-entry":
        verification = {
            "now": now_text,
            "orders_match": state.orders_match,
            "stops_live": state.stops_live(),
            "flat": _flat(account),
            "issues": state.issues,
        }
    return exit_orders, verification, book.documents(), state.entries


def _optional(path):
    return orb.load_json(path) if os.path.exists(path) else None


def main(argv=None):
    parser = argparse.ArgumentParser(description="Exit and stop orders (PRD 6.8, 6.9).")
    parser.add_argument("--run-dir", required=True, help="run directory")
    parser.add_argument("--now", required=True, help="UTC time, ISO 8601 ending in Z")
    choice = parser.add_mutually_exclusive_group(required=True)
    for name in MODES:
        choice.add_argument(f"--{name}", dest="mode", action="store_const", const=name)
    parser.add_argument("--data-dir", default="data", help="data directory")
    parser.add_argument("--state-dir", default="state", help="state directory")
    parser.add_argument("--log", default=os.path.join("logs", "decisions.jsonl"),
                        help="decision log")

    try:
        args = parser.parse_args(argv)
        run_dir = args.run_dir
        state_dir = args.state_dir
        orders_path = os.path.join(run_dir, "exit_orders.json")
        earlier = _optional(orders_path) or {}
        exit_orders, verification, documents, entries = evaluate(
            mode=args.mode,
            now_text=args.now,
            config=orb.load_json(os.path.join(args.data_dir, "config.json")),
            operator=orb.load_json(os.path.join(args.data_dir, "operator.json")),
            universe=orb.load_json(os.path.join(args.data_dir, "universe.json")),
            account=orb.load_json(os.path.join(run_dir, "account_snapshot.json")),
            positions=orb.load_json(os.path.join(state_dir, "positions.json")),
            open_orders=orb.load_json(os.path.join(state_dir, "open_orders.json")),
            orders_today=orb.load_json(os.path.join(state_dir, "orders_today.json")),
            market=_optional(os.path.join(run_dir, "market_snapshot.json")),
            verdicts=_optional(os.path.join(run_dir, "verdicts.json")),
            run=_optional(os.path.join(run_dir, "run.json")),
            risk_state=_optional(os.path.join(state_dir, "risk_state.json")),
            previous_verification=_optional(os.path.join(run_dir, "verification.json")),
            previous_action=earlier.get("action"),
        )
        for entry in entries:
            decision_log.make_entry(**entry)
        positions, open_orders, orders_today = documents
        orb.write_json(os.path.join(state_dir, "positions.json"), positions)
        orb.write_json(os.path.join(state_dir, "open_orders.json"), open_orders)
        orb.write_json(os.path.join(state_dir, "orders_today.json"), orders_today)
        if exit_orders is not None:
            orb.write_json(orders_path, exit_orders)
        if verification is not None:
            orb.write_json(os.path.join(run_dir, "verification.json"), verification)
        for entry in entries:
            decision_log.append(args.log, **entry)
    except (orb.StrategyError, OSError, ValueError) as exc:
        print(f"exits: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
