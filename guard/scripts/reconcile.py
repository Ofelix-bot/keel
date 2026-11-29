"""Reconciliation of ``state/`` with the broker account (PRD Section 9.4).

The broker account is the system of record (PRD PER-03). Every run compares
the captured account with the recorded positions and order intents and
classifies each difference:

``EXPECTED_EXIT``            a position closed by this system's exit order; the
                             trade is appended to ``state/trades.json``
``FILLED_ENTRY_UNRECORDED``  a recorded entry intent filled at the broker with
                             no recorded position; the position is recorded
                             with the stop price saved with the intent
``STALE_ENTRY``              an entry order from an earlier run is still
                             working; it is listed for cancellation
``UNKNOWN_POSITION``, ``UNKNOWN_ORDER``, ``QTY_MISMATCH``, ``NON_UNIVERSE``
                             not created by, or inconsistent with, this system

The result is ``MISMATCH`` if any difference of the last kind exists,
``REPAIR`` if something was repaired or must be cancelled, otherwise ``OK``.
Stop mode is ``SYNTHETIC``, so no stop order rests at the broker.

Standard library only; no network and no clock reads (PRD NFR-01, NFR-06).
The time recorded for exits is ``--now`` or, without it, the capture time of
the account snapshot.

Command line::

    python scripts/reconcile.py --run-dir D [--close] [--now T] \
        [--data-dir data] [--state-dir state] [--log logs/decisions.jsonl]

Reads ``account_snapshot.json`` and, if present, ``run.json`` in the run
directory, and the state files. Writes ``reconcile.json`` to the run
directory and updates ``positions.json``, ``trades.json``,
``open_orders.json`` and ``orders_today.json`` in the state directory. Exits
0 whatever the result, and non-zero on unreadable or invalid input.
"""

import argparse
import os
import sys
from decimal import Decimal

import decision_log
import strategy_orb as orb

ACTOR = "reconcile.py"
ZERO = Decimal(0)
MISMATCH_CLASSES = ("UNKNOWN_POSITION", "UNKNOWN_ORDER", "QTY_MISMATCH", "NON_UNIVERSE")
TRADE_FIELDS = (
    "candidate_id", "symbol", "size", "qty", "entry_price", "entry_ts", "exit_price",
    "exit_ts", "fees", "pnl_net_usd", "r_multiple", "exit_reason", "entry_slippage",
    "exit_slippage", "entry_order_id", "exit_order_id",
)


class ReconcileError(orb.StrategyError):
    """An input is missing or invalid, so nothing was written."""


def _number(value, name, **kind):
    try:
        return orb.number(value, name, **kind)
    except orb.StrategyError as exc:
        raise ReconcileError(str(exc)) from exc


def _whole(value, name):
    number = _number(value or 0, name, non_negative=True)
    if number != number.to_integral_value():
        raise ReconcileError(f"{name} must be a whole number")
    return int(number)


def fees_for(config, sells):
    """Simulated fees of one round trip, or ``None`` when no fee schedule is set.

    ``sells`` lists the shares sold by each exit order. ``config.fees`` holds
    ``platform_fee_per_order``, ``sell_fee_per_share`` and ``sell_fee_cap``.
    """
    schedule = config.get("fees")
    if not isinstance(schedule, dict):
        return None
    platform = _number(orb.field(schedule, "platform_fee_per_order", "config.fees"),
                       "platform_fee_per_order", non_negative=True)
    per_share = _number(orb.field(schedule, "sell_fee_per_share", "config.fees"),
                        "sell_fee_per_share", non_negative=True)
    cap = _number(orb.field(schedule, "sell_fee_cap", "config.fees"), "sell_fee_cap",
                  non_negative=True)
    total = platform
    for shares in sells:
        total += platform + min(cap, per_share * shares)
    return total


def build_trade(position, config, now_text):
    """Return the closed-trade record for a fully exited position."""
    qty = Decimal(_whole(position.get("qty"), "position.qty"))
    entry = _number(position.get("entry_price"), "position.entry_price", positive=True)
    risk = _number(position.get("r_per_share"), "position.r_per_share", positive=True)
    value = _number(position.get("exit_value"), "position.exit_value", non_negative=True)
    exit_price = value / qty
    fees = fees_for(config, [Decimal(item) for item in position.get("exit_fills") or []])
    pnl = (exit_price - entry) * qty - (fees or ZERO)
    limit = position.get("entry_limit")
    exit_limit = position.get("exit_limit")
    record = {
        "candidate_id": position.get("candidate_id"),
        "symbol": position.get("symbol"),
        "size": position.get("size"),
        "qty": int(qty),
        "entry_price": entry,
        "entry_ts": position.get("entry_ts"),
        "exit_price": exit_price,
        "exit_ts": now_text,
        "fees": fees,
        "pnl_net_usd": pnl,
        "r_multiple": pnl / (qty * risk),
        "exit_reason": position.get("exit_reason"),
        "entry_slippage": None if limit is None else entry - _number(limit, "entry_limit"),
        "exit_slippage": None if exit_limit is None else exit_price - _number(
            exit_limit, "exit_limit"),
        "entry_order_id": position.get("entry_order_id"),
        "exit_order_id": position.get("exit_order_id"),
    }
    return {name: record[name] for name in TRADE_FIELDS}


def reconcile(*, now_text, config, operator, universe, account, positions, open_orders,
              orders_today, trades, close=False):
    """Return ``(document, state_documents, log_details)``."""
    if orb.field(operator, "stop_mode", "operator") != "SYNTHETIC":
        raise ReconcileError("only the SYNTHETIC stop mode is available on this account")
    orb.parse_now(now_text)
    group_of = dict(orb.enabled_symbols(universe))
    held = {orb.field(row, "symbol", "account.positions[]"): row
            for row in orb.field(account, "positions", "account")}
    working = {str(row.get("order_id")): row
               for row in orb.field(account, "open_orders", "account")}
    today = {str(row.get("order_id")): row
             for row in orb.field(account, "orders_today", "account")}
    recorded = {orb.field(row, "symbol", "positions[]"): dict(row)
                for row in orb.field(positions, "positions", "positions")}
    rows = [dict(row) for row in orb.field(open_orders, "orders", "open_orders")]
    ledger = dict(orders_today)
    ledger["symbols_traded_today"] = list(
        orb.field(orders_today, "symbols_traded_today", "orders_today"))
    ledger["intent_ids"] = list(orb.field(orders_today, "intent_ids", "orders_today"))
    known = [str(item) for item in orders_today.get("order_ids") or []]
    closed = list(orb.field(trades, "trades", "trades"))

    items = []
    cancel = []
    recorded_exits = []

    def note(kind, symbol=None, order_id=None, detail="", action=""):
        items.append({"class": kind, "symbol": symbol, "order_id": order_id,
                      "detail": detail, "action": action})

    for row in rows:
        if row.get("order_id") is not None:
            continue
        side = "BUY" if row.get("role") == "ENTRY" else "SELL"
        match = [order for key, order in today.items()
                 if order.get("symbol") == row.get("symbol") and order.get("side") == side
                 and key not in known]
        if match:
            row["order_id"] = str(match[-1].get("order_id"))
            known.append(row["order_id"])

    kept = []
    for row in rows:
        symbol = row.get("symbol")
        order_id = None if row.get("order_id") is None else str(row["order_id"])
        order = today.get(order_id) if order_id else None
        still_working = order_id in working
        if order is None and not still_working:
            continue
        filled = _whole((order or {}).get("filled_qty"), "order.filled_qty")
        if row.get("role") == "ENTRY":
            if filled > 0 and symbol not in recorded:
                stop = row.get("stop_price")
                if stop is not None and row.get("r_per_share") is not None:
                    recorded[symbol] = {
                        "symbol": symbol, "group": row.get("group") or group_of.get(symbol),
                        "qty": filled, "entry_price": order.get("avg_fill_price"),
                        "entry_ts": now_text, "stop_price": stop,
                        "r_per_share": row.get("r_per_share"), "stop_order_id": None,
                        "candidate_id": row.get("candidate_id"),
                        "size": row.get("size") or "FULL",
                        "entry_limit": row.get("limit"), "entry_order_id": order_id,
                        "intent_id": row.get("intent_id"),
                    }
                    ledger["entries_today"] = _whole(ledger.get("entries_today"),
                                                     "entries_today") + 1
                    if symbol not in ledger["symbols_traded_today"]:
                        ledger["symbols_traded_today"].append(symbol)
                    note("FILLED_ENTRY_UNRECORDED", symbol, order_id,
                         f"position of {filled} recorded with stop {stop}", "RECORDED")
                else:
                    note("FILLED_ENTRY_UNRECORDED", symbol, order_id,
                         "no stop price saved with the intent", "CLOSE")
            if still_working:
                cancel.append({"order_id": order_id, "reason": "ENTRY_UNFILLED"})
                note("FILLED_ENTRY_UNRECORDED" if filled else "STALE_ENTRY", symbol,
                     order_id, "entry order from an earlier run is still working",
                     "CANCEL")
                kept.append(row)
            continue

        before = _whole(row.get("filled_recorded"), "filled_recorded")
        if filled > before and symbol in recorded:
            position = recorded[symbol]
            average = _number(order.get("avg_fill_price"), "order.avg_fill_price",
                              positive=True)
            earlier = _number(row.get("value_recorded") or 0, "value_recorded")
            value = average * filled
            position["exit_qty"] = _whole(position.get("exit_qty"), "exit_qty") + (
                filled - before)
            position["exit_value"] = _number(position.get("exit_value") or 0,
                                             "exit_value") + (value - earlier)
            position["exit_fills"] = list(position.get("exit_fills") or []) + [
                filled - before]
            position["exit_reason"] = row.get("reason_code")
            position["exit_order_id"] = order_id
            position["exit_limit"] = row.get("limit")
            row["filled_recorded"] = filled
            row["value_recorded"] = value
        if still_working:
            kept.append(row)

    known_orders = {str(row["order_id"]) for row in kept if row.get("order_id") is not None}
    remaining = {}
    for symbol in sorted(set(held) | set(recorded)):
        broker_qty = _whole((held.get(symbol) or {}).get("qty"), "position.qty")
        position = recorded.get(symbol)
        if position is None:
            kind = "UNKNOWN_POSITION" if symbol in group_of else "NON_UNIVERSE"
            repaired = any(item["class"] == "FILLED_ENTRY_UNRECORDED"
                           and item["symbol"] == symbol for item in items)
            if not repaired:
                note(kind, symbol, None, f"{broker_qty} held at the broker, none recorded",
                     "FLATTEN")
            continue
        entry_order = today.get(str(position.get("entry_order_id")))
        if entry_order is not None:
            entry_filled = _whole(entry_order.get("filled_qty"), "order.filled_qty")
            exited = _whole(position.get("exit_qty"), "exit_qty")
            if entry_filled != _whole(position.get("qty"), "position.qty") and (
                broker_qty == entry_filled - exited
            ):
                note("FILLED_ENTRY_UNRECORDED", symbol, str(position["entry_order_id"]),
                     f"entry filled {entry_filled}, recorded {position.get('qty')}",
                     "RECORDED")
                position["qty"] = entry_filled
        open_qty = _whole(position.get("qty"), "position.qty") - _whole(
            position.get("exit_qty"), "exit_qty")
        if broker_qty != open_qty:
            note("QTY_MISMATCH", symbol, None,
                 f"{broker_qty} held at the broker, {open_qty} recorded", "FLATTEN")
            remaining[symbol] = position
        elif open_qty == 0:
            record = build_trade(position, config, now_text)
            closed.append(record)
            recorded_exits.append(record)
            note("EXPECTED_EXIT", symbol, position.get("exit_order_id"),
                 f"closed {record['qty']} at {record['exit_price']:.4f}", "RECORDED")
        else:
            remaining[symbol] = position

    for order_id, order in sorted(working.items()):
        if order_id not in known_orders:
            note("UNKNOWN_ORDER", order.get("symbol"), order_id,
                 "open order was not created by this system", "CANCEL")

    classes = {item["class"] for item in items}
    if classes & set(MISMATCH_CLASSES):
        result = "MISMATCH"
    elif classes - {"EXPECTED_EXIT"}:
        result = "REPAIR"
    else:
        result = "OK"
    ledger["order_ids"] = known
    document = {
        "now": now_text,
        "result": result,
        "close": bool(close),
        "flat": not held and not working,
        "items": items,
        "cancel": cancel,
        "closed": [record["candidate_id"] for record in recorded_exits],
    }
    documents = (
        {"positions": [remaining[symbol] for symbol in sorted(remaining)]},
        {"orders": kept},
        ledger,
        {"trades": closed},
    )
    return document, documents, recorded_exits


def log_entries(document, recorded_exits, *, run_id, job):
    common = {"now": document["now"], "run_id": run_id, "job": job, "stage": "reconcile",
              "actor": ACTOR}
    entries = []
    for record in recorded_exits:
        entries.append(dict(
            common, decision="EXIT", reason_code=record["exit_reason"] or "EXPECTED_EXIT",
            symbol=record["symbol"], candidate_id=record["candidate_id"],
            detail=(f"qty {record['qty']} entry {record['entry_price']} exit "
                    f"{record['exit_price']:.4f} pnl {record['pnl_net_usd']:.2f} "
                    f"R {record['r_multiple']:.3f}"),
        ))
    for item in document["items"]:
        if item["class"] == "EXPECTED_EXIT":
            continue
        mismatch = item["class"] in MISMATCH_CLASSES
        entries.append(dict(
            common, decision="ALERT" if mismatch else "REPAIR", reason_code=item["class"],
            symbol=item["symbol"], detail=f"{item['detail']}; action {item['action']}",
        ))
    if not entries:
        entries.append(dict(common, decision="SKIP", reason_code="RECON_OK",
                            detail="state matches the account"))
    return entries


def _optional(path):
    return orb.load_json(path) if os.path.exists(path) else None


def main(argv=None):
    parser = argparse.ArgumentParser(description="Reconcile state with the account.")
    parser.add_argument("--run-dir", required=True, help="run directory")
    parser.add_argument("--close", action="store_true", help="final reconciliation")
    parser.add_argument("--now", help="UTC time, ISO 8601 ending in Z")
    parser.add_argument("--data-dir", default="data", help="data directory")
    parser.add_argument("--state-dir", default="state", help="state directory")
    parser.add_argument("--log", default=os.path.join("logs", "decisions.jsonl"),
                        help="decision log")

    try:
        args = parser.parse_args(argv)
        state_dir = args.state_dir
        config = orb.load_json(os.path.join(args.data_dir, "config.json"))
        account = orb.load_json(os.path.join(args.run_dir, "account_snapshot.json"))
        now_text = args.now or orb.field(account, "captured", "account")
        document, documents, recorded_exits = reconcile(
            now_text=now_text,
            config=config,
            operator=orb.load_json(os.path.join(args.data_dir, "operator.json")),
            universe=orb.load_json(os.path.join(args.data_dir, "universe.json")),
            account=account,
            positions=orb.load_json(os.path.join(state_dir, "positions.json")),
            open_orders=orb.load_json(os.path.join(state_dir, "open_orders.json")),
            orders_today=orb.load_json(os.path.join(state_dir, "orders_today.json")),
            trades=_optional(os.path.join(state_dir, "trades.json")) or {"trades": []},
            close=args.close,
        )
        run = _optional(os.path.join(args.run_dir, "run.json"))
        if isinstance(run, dict) and run.get("run_id") and run.get("job"):
            identity = (run["run_id"], run["job"])
        else:
            local = orb.market_time(orb.parse_now(now_text), config)
            identity = (f"{local.date().isoformat()}/{local.hour:02d}{local.minute:02d}",
                        "CLOSE" if args.close else "RECONCILE")
        entries = log_entries(document, recorded_exits, run_id=identity[0],
                              job=identity[1])
        for entry in entries:
            decision_log.make_entry(**entry)
        names = ("positions.json", "open_orders.json", "orders_today.json", "trades.json")
        for name, payload in zip(names, documents):
            orb.write_json(os.path.join(state_dir, name), payload)
        orb.write_json(os.path.join(args.run_dir, "reconcile.json"), document)
        for entry in entries:
            decision_log.append(args.log, **entry)
        print(document["result"])
    except (orb.StrategyError, OSError, ValueError) as exc:
        print(f"reconcile: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
