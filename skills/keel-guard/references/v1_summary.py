#!/usr/bin/env python3
"""V1 daily summary: one Markdown report per trade date, from files only.

Reads what the V1 ticks left on the drive and writes ``reports/<date>.md``:

* ``<root>/runs/<date>/<HHMM>/`` — ``actions.json``, ``executed.json``,
  ``verify.json``, ``status.txt`` and the ``after/`` (else ``captures/``)
  ``orders.json`` of the last fire that has one;
* ``<state-dir>/day-<date>.json`` and ``<state-dir>/HALT``;
* ``<root>/logs/decisions.jsonl``.

No broker call, no network, no clock: the date is an argument. A missing or
unreadable file is reported in the summary, never raised, so the report is
written even after a bad night. Exit code 0 unless the report cannot be
written.
"""

import argparse
import json
import os
import sys
from collections import Counter
from decimal import Decimal, InvalidOperation

SIDE_NAMES = {1: "BUY", 2: "SELL"}


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return None


def _dec(value):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


def _money(value):
    return "n/a" if value is None else f"{value:,.2f}"


def load_fires(runs_dir, trade_date):
    """One dict per run directory of the date, in time order."""
    day_dir = os.path.join(runs_dir, trade_date)
    try:
        names = sorted(name for name in os.listdir(day_dir) if os.path.isdir(os.path.join(day_dir, name)))
    except OSError:
        return []
    fires = []
    for name in names:
        folder = os.path.join(day_dir, name)
        actions = _read_json(os.path.join(folder, "actions.json"))
        executed = _read_json(os.path.join(folder, "executed.json"))
        verify = _read_json(os.path.join(folder, "verify.json"))
        try:
            with open(os.path.join(folder, "status.txt"), encoding="utf-8") as handle:
                status = handle.read().strip()
        except OSError:
            status = None
        orders = None
        for sub in ("after", "captures"):
            payload = _read_json(os.path.join(folder, sub, "orders.json"))
            if isinstance(payload, dict) and isinstance(payload.get("orders"), list):
                orders = payload["orders"]
                break
        fires.append(
            {
                "hhmm": name,
                "actions": actions if isinstance(actions, dict) else None,
                "executed": executed if isinstance(executed, dict) else None,
                "verify": verify if isinstance(verify, dict) else None,
                "status": status,
                "orders": orders,
            }
        )
    return fires


def load_decisions(log_path, trade_date):
    rows = []
    try:
        with open(log_path, encoding="utf-8") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict) and str(row.get("run_id", "")).startswith(trade_date):
                    rows.append(row)
    except OSError:
        pass
    return rows


def fills_by_symbol(orders):
    """symbol -> bought qty/cost and sold qty/proceeds, from filled quantities."""
    table = {}
    for order in orders or []:
        if not isinstance(order, dict):
            continue
        qty = _dec(order.get("cum_qty"))
        price = _dec(order.get("avg_fill_price"))
        side = SIDE_NAMES.get(order.get("order_side"))
        if not qty or qty <= 0 or price is None or side is None:
            continue
        row = table.setdefault(
            str(order.get("code")),
            {"buy_qty": Decimal(0), "buy_usd": Decimal(0), "sell_qty": Decimal(0), "sell_usd": Decimal(0), "orders": 0},
        )
        key = "buy" if side == "BUY" else "sell"
        row[key + "_qty"] += qty
        row[key + "_usd"] += qty * price
        row["orders"] += 1
    return table


def build_report(trade_date, fires, decisions, day, halt, problems):
    lines = [f"# V1 daily summary — {trade_date}", ""]

    account = next((f["actions"].get("account_id") for f in fires if f["actions"] and f["actions"].get("account_id")), None)
    start = _dec(day.get("nav_day_start")) if day else None
    last = _dec(day.get("nav_last")) if day else None
    pnl = last - start if start is not None and last is not None else None
    pct = f"{pnl / start * 100:+.3f}%" if pnl is not None and start else "n/a"
    lines += [
        "## Result",
        "",
        f"- Account: `{account or 'unknown'}`",
        f"- NAV at the first tick: {_money(start)}",
        f"- NAV at the last tick that captured the account: {_money(last)}",
        f"- Day P&L: {format(pnl, '+,.2f') if pnl is not None else 'n/a'} ({pct})",
        f"- DAY_STOP: {'yes — ' + str(day.get('day_stop_reason')) if day and day.get('day_stop') else 'no'}",
        f"- HALT: {'YES — ' + json.dumps(halt, sort_keys=True) if halt is not None else 'no'}",
        f"- Flat at: {day.get('flat_at') or 'not recorded'}" if day else "- Day file: missing",
        "",
    ]

    jobs = Counter((f["actions"] or {}).get("job") or "NO_ACTIONS" for f in fires)
    lines += ["## Fires", "", f"{len(fires)} run directories: " + (", ".join(f"{k} {v}" for k, v in sorted(jobs.items())) or "none"), ""]
    lines += ["| ET | Job | Cancels | Submits | Verify | Notes |", "|---|---|---|---|---|---|"]
    for fire in fires:
        actions = fire["actions"] or {}
        verify = (fire["verify"] or {}).get("status") or ("NA" if fire["actions"] else "MISSING")
        notes = "; ".join(str(n) for n in actions.get("notes", [])) or ""
        if fire["status"] is None:
            notes = (notes + "; " if notes else "") + "no status.txt"
        lines.append(
            f"| {fire['hhmm']} | {actions.get('job', 'n/a')} | {len(actions.get('cancel', []))} | "
            f"{len(actions.get('submit', []))} | {verify} | {notes} |"
        )
    lines.append("")

    lines += ["## Orders the desk sent", ""]
    sent = []
    for fire in fires:
        results = {}
        for item in (fire["executed"] or {}).get("results", []) or []:
            if isinstance(item, dict):
                results[item.get("intent_id")] = item
        for entry in (fire["actions"] or {}).get("submit", []):
            params = entry.get("params", {}) if isinstance(entry, dict) else {}
            outcome = results.get(entry.get("intent_id"), {})
            sent.append(
                f"| {fire['hhmm']} | {entry.get('role', '')} | {entry.get('symbol', '')} | {params.get('qty', '')} | "
                f"{params.get('price', '')} | {entry.get('reason', '') or params.get('text', '')} | "
                f"{outcome.get('order_id', 'n/a')} | {outcome.get('ret_code', 'n/a')} |"
            )
    if sent:
        lines += ["| ET | Role | Symbol | Qty | Limit | Reason / text | order_id | ret_code |", "|---|---|---|---|---|---|---|---|"] + sent
    else:
        lines.append("None.")
    lines.append("")

    last_orders = next((f["orders"] for f in reversed(fires) if f["orders"] is not None), None)
    lines += ["## Fills (last order capture of the date, 24-hour window)", ""]
    table = fills_by_symbol(last_orders)
    if last_orders is None:
        lines.append("No order capture found.")
    elif not table:
        lines.append("No fills.")
    else:
        lines += ["| Symbol | Bought | Avg buy | Sold | Avg sell | Realised on closed qty | Open qty |", "|---|---|---|---|---|---|---|"]
        total = Decimal(0)
        for symbol in sorted(table):
            row = table[symbol]
            avg_buy = row["buy_usd"] / row["buy_qty"] if row["buy_qty"] else None
            avg_sell = row["sell_usd"] / row["sell_qty"] if row["sell_qty"] else None
            closed = min(row["buy_qty"], row["sell_qty"])
            realised = closed * (avg_sell - avg_buy) if closed and avg_buy is not None and avg_sell is not None else None
            if realised is not None:
                total += realised
            lines.append(
                f"| {symbol} | {row['buy_qty']} | {_money(avg_buy)} | {row['sell_qty']} | {_money(avg_sell)} | "
                f"{_money(realised)} | {row['buy_qty'] - row['sell_qty']} |"
            )
        lines += ["", f"Realised before fees: {_money(total)} USD. The NAV figures above are the broker's and include fees."]
    lines.append("")

    counts = Counter((row.get("decision"), row.get("reason_code")) for row in decisions)
    lines += ["## Decisions", "", f"{len(decisions)} log lines for the date.", ""]
    if counts:
        lines += ["| Decision | Reason | Count |", "|---|---|---|"]
        lines += [f"| {decision} | {reason} | {count} |" for (decision, reason), count in sorted(counts.items(), key=lambda kv: (-kv[1], str(kv[0])))]
        lines.append("")
    alerts = [row for row in decisions if row.get("decision") == "ALERT"]
    lines += ["## Alerts and problems", ""]
    for row in alerts:
        lines.append(f"- ALERT {row.get('reason_code')} at {row.get('ts')}: {row.get('detail', '')}")
    for fire in fires:
        status = (fire["verify"] or {}).get("status")
        if status and status != "OK":
            lines.append(f"- verify {status} at {fire['hhmm']}")
        if fire["actions"] is None:
            lines.append(f"- {fire['hhmm']}: no readable actions.json")
    lines += [f"- {text}" for text in problems]
    if not alerts and not problems and lines[-1] == "":
        lines.append("None.")
    lines.append("")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--date", required=True, help="trade date, YYYY-MM-DD (ET)")
    parser.add_argument("--root", default="/data/drive/v1", help="drive root holding runs/, logs/ and reports/")
    parser.add_argument("--state-dir", default=None, help="state directory (default <root>/state-comp)")
    parser.add_argument("--out", default=None, help="report path (default <root>/reports/<date>.md)")
    args = parser.parse_args(argv)

    state_dir = args.state_dir or os.path.join(args.root, "state-comp")
    out = args.out or os.path.join(args.root, "reports", f"{args.date}.md")
    problems = []

    fires = load_fires(os.path.join(args.root, "runs"), args.date)
    if not fires:
        problems.append(f"no run directory for {args.date}")
    decisions = load_decisions(os.path.join(args.root, "logs", "decisions.jsonl"), args.date)
    day = _read_json(os.path.join(state_dir, f"day-{args.date}.json"))
    if not isinstance(day, dict):
        day = None
        problems.append(f"no readable day file in {state_dir}")
    halt_path = os.path.join(state_dir, "HALT")
    halt = None
    if os.path.exists(halt_path):
        halt = _read_json(halt_path)
        halt = halt if isinstance(halt, dict) else {"reason": "unreadable HALT file"}

    report = build_report(args.date, fires, decisions, day, halt, problems)
    try:
        os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
        with open(out, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(report)
    except OSError as exc:
        print(f"v1_summary: cannot write {out}: {exc}", file=sys.stderr)
        return 2
    print(report)
    print(f"SUMMARY_WRITTEN {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
