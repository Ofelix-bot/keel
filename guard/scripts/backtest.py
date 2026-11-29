"""Backtest of the opening-range breakout strategy (PRD Section 18.1).

Simulates the pre-registered variants (BT-03) on 15-minute RTH bars with both
stop models (BT-02), writes the report (BT-04) and applies the decision rule
(BT-05). Qualification uses ``strategy_orb`` and sizing uses ``sizing``, so the
simulated orders are the ones the trading path would approve.

Standard library only; no network and no clock reads (PRD NFR-01, NFR-06).
Trading thresholds are read from ``data/config.json``. The simulation constants
of BT-01, BT-02 and BT-05 are fixed in ``MODEL`` and the variants in
``VARIANTS``; neither can be changed from the command line.

Command line::

    python scripts/backtest.py [--data-dir data] [--history data/history] \
        [--report docs/backtest-report.md] [--out docs/backtest-report.json] \
        [--source TEXT] [--retrieved YYYY-MM-DD]

History: one file per enabled universe symbol, ``<history>/<symbol>.csv`` (for
example ``US.SPY.csv``), with a header row naming at least ``start``, ``open``,
``high``, ``low`` and ``close``. ``start`` is the start of the bar in UTC, ISO
8601 ending in ``Z``. Rows outside regular trading hours are ignored; a row
inside them that does not start on the 15-minute grid is an error.
``<history>/source.json`` may hold ``{"source": ..., "retrieved": ...}``; the
command line overrides it.

The earliest trade date in the files supplies the prior close and is not
simulated. A trade date is left out of the sample when the regime symbol lacks
a bar between the open and the flatten time or has no prior close; a symbol is
left out of a trade date when it lacks such a bar. The sample is the most
recent ``MODEL["target_trade_dates"]`` remaining dates. Dates absent from
``data/calendar.json`` are treated as full sessions.

Fees follow CR-08: ``config.fees`` when present, otherwise ``MODEL["fees"]``.

Writes the report and the result document, prints a one-line summary, and
exits 0 whatever the outcome. Exits 2 on unreadable or invalid input.
"""

import argparse
import csv
import json
import os
import sys
from collections import namedtuple
from datetime import date
from decimal import Decimal

import sizing
import strategy_orb as orb

ZERO = Decimal(0)
ONE = Decimal(1)
TWO = Decimal(2)
HUNDRED = Decimal(100)
Bar = namedtuple("Bar", "open high low close")
COLUMNS = ("start", "open", "high", "low", "close")
SESSION_KEYS = ("or_start", "or_end", "entry_start", "entry_end", "flatten", "close")
STOP_MODELS = ("NATIVE", "SYNTHETIC")
SAMPLES = (("full", "Full"), ("first_half", "First half"), ("second_half", "Second half"))
GAP_WEEKDAYS = 2

MODEL = {
    "nav": Decimal("100000"),
    "ask_markup_pct": Decimal("0.0002"),
    "stop_slippage": Decimal("0.01"),
    "bar_minutes": 15,
    "target_trade_dates": 60,
    "min_trade_dates": 40,
    "min_trades_per_day": Decimal("0.5"),
    "sharpe_periods": 252,
    "fees": {
        "platform_fee_per_order": Decimal("0.99"),
        "sell_fee_per_share": Decimal("0.000166"),
        "sell_fee_cap": Decimal("8.30"),
    },
}

VARIANTS = (
    {"name": "V0", "label": "Baseline as specified.", "session": {},
     "regime_filter": True},
    {"name": "V1",
     "label": "15-minute opening range (09:30-09:45); entry window [09:45, 12:00).",
     "session": {"or_end": "09:45", "entry_start": "09:45"}, "regime_filter": True},
    {"name": "V2", "label": "No regime filter.", "session": {}, "regime_filter": False},
)


class BacktestError(orb.StrategyError):
    """An input is missing or invalid, so nothing was written."""


def _threshold(config, key, **kind):
    return orb.number(orb.field(config, key, "config"), f"config.{key}", **kind)


def _count(container, key, name):
    value = orb.field(container, key, name)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise BacktestError(f"{name}.{key} must be a whole number")
    return value


def _clock(minute):
    return f"{minute // 60:02d}:{minute % 60:02d}"


def fee_schedule(config):
    """CR-08 fees: ``config.fees`` when present, otherwise the fixed schedule."""
    source = config.get("fees")
    if source is None:
        source = MODEL["fees"]
    return {
        key: orb.number(orb.field(source, key, "config.fees"), f"config.fees.{key}",
                        non_negative=True)
        for key in MODEL["fees"]
    }


def session_minutes(config, status, overrides=None):
    """Return the session times of ``status`` as minutes after midnight."""
    name = f"config.session.{status}"
    row = dict(orb.mapping(orb.field(orb.field(config, "session", "config"), status,
                                     "config.session"), name))
    row.update(overrides or {})
    minutes = {key: orb.clock_minutes(orb.field(row, key, name), f"{name}.{key}")
               for key in SESSION_KEYS}
    step = MODEL["bar_minutes"]
    if any((minutes[key] - minutes["or_start"]) % step for key in SESSION_KEYS):
        raise BacktestError(f"{name} is not on the {step}-minute grid")
    if not (minutes["or_start"] < minutes["or_end"] <= minutes["entry_start"]
            < minutes["entry_end"] <= minutes["flatten"] <= minutes["close"]):
        raise BacktestError(f"{name} times are out of order")
    return minutes


def status_of(calendar, trade_date):
    """The calendar status of a date; dates the calendar omits are full sessions."""
    for day in orb.field(calendar, "days", "calendar"):
        if orb.mapping(day, "calendar.days[]").get("date") == trade_date:
            return orb.field(day, "status", "calendar.days[]")
    return "FULL"


def read_bars(path, config, window):
    """Return ``({trade_date: {minute: Bar}}, ignored_rows)`` for one history file."""
    first, last = window
    step = MODEL["bar_minutes"]
    days = {}
    ignored = 0
    try:
        with open(path, "r", encoding="utf-8-sig", newline="") as handle:
            rows = csv.reader(handle)
            names = [cell.strip().lower() for cell in next(rows, [])]
            missing = [name for name in COLUMNS if name not in names]
            if missing:
                raise BacktestError(f"{path} lacks column(s): " + ", ".join(missing))
            index = {name: names.index(name) for name in COLUMNS}
            for line, row in enumerate(rows, start=2):
                if not any(cell.strip() for cell in row):
                    continue
                where = f"{path} line {line}"
                if len(row) <= max(index.values()):
                    raise BacktestError(f"{where}: the row is too short")
                cells = {name: row[index[name]].strip() for name in COLUMNS}
                try:
                    local = orb.market_time(orb.parse_now(cells["start"]), config)
                    bar = Bar(*(orb.number(cells[name], name, positive=True)
                                for name in COLUMNS[1:]))
                except orb.StrategyError as exc:
                    raise BacktestError(f"{where}: {exc}") from exc
                minute = local.hour * 60 + local.minute
                if minute < first or minute >= last:
                    ignored += 1
                    continue
                if local.second or (minute - first) % step:
                    raise BacktestError(
                        f"{where}: {cells['start']} is not a {step}-minute bar start")
                if bar.high < max(bar.open, bar.close) or bar.low > min(bar.open, bar.close):
                    raise BacktestError(
                        f"{where}: high and low do not contain open and close")
                day = days.setdefault(local.date().isoformat(), {})
                if day.get(minute, bar) != bar:
                    raise BacktestError(f"{where}: conflicting bars for {cells['start']}")
                day[minute] = bar
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        raise BacktestError(f"cannot read {path}: {exc}") from exc
    return days, ignored


def load_history(directory, config, universe):
    """Return ``(history, ignored_rows)``; ``history[symbol][trade_date][minute]``."""
    sessions = [session_minutes(config, status) for status in orb.OPEN_STATUSES]
    window = (min(row["or_start"] for row in sessions),
              max(row["close"] for row in sessions))
    symbols = [symbol for symbol, _ in orb.enabled_symbols(universe)]
    regime_symbol = orb.field(universe, "regime_symbol", "universe")
    if regime_symbol not in symbols:
        symbols.append(regime_symbol)
    paths = {symbol: os.path.join(directory, f"{symbol}.csv") for symbol in symbols}
    missing = [symbol for symbol in symbols if not os.path.isfile(paths[symbol])]
    if missing:
        raise BacktestError(f"no history file in {directory} for: " + ", ".join(missing))
    history = {}
    ignored = 0
    for symbol in symbols:
        history[symbol], skipped = read_bars(paths[symbol], config, window)
        ignored += skipped
    return history, ignored


def _weekdays_between(earlier, later):
    start = date.fromisoformat(earlier).toordinal() + 1
    end = date.fromisoformat(later).toordinal()
    return sum(1 for ordinal in range(start, end) if date.fromordinal(ordinal).weekday() < 5)


def build_sample(history, *, config, calendar, universe):
    """Select the trade dates to simulate and the symbols usable on each."""
    listed = orb.enabled_symbols(universe)
    regime_symbol = orb.field(universe, "regime_symbol", "universe")
    regime = history.get(regime_symbol)
    if regime is None:
        raise BacktestError(f"no history for the regime symbol {regime_symbol}")
    step = MODEL["bar_minutes"]
    all_dates = sorted({trade_date for days in history.values() for trade_date in days})

    def prior_close(trade_date):
        status = status_of(calendar, trade_date)
        if status not in orb.OPEN_STATUSES:
            return None
        closing = session_minutes(config, status)["close"] - step
        bar = regime.get(trade_date, {}).get(closing)
        return None if bar is None else bar.close

    days, excluded, symbol_days = [], [], []
    for previous, trade_date in zip(all_dates, all_dates[1:]):
        status = status_of(calendar, trade_date)
        if status not in orb.OPEN_STATUSES:
            excluded.append({"trade_date": trade_date, "reason": "CALENDAR_CLOSED"})
            continue
        session = session_minutes(config, status)
        slots = range(session["or_start"], session["flatten"], step)
        regime_bars = regime.get(trade_date, {})
        if any(minute not in regime_bars for minute in slots):
            excluded.append({"trade_date": trade_date,
                             "reason": "REGIME_BARS_INCOMPLETE"})
            continue
        previous_close = prior_close(previous)
        if previous_close is None:
            excluded.append({"trade_date": trade_date, "reason": "NO_PRIOR_CLOSE"})
            continue
        symbols, bars = [], {}
        for symbol, group in listed:
            rows = history.get(symbol, {}).get(trade_date, {})
            if all(minute in rows for minute in slots):
                symbols.append((symbol, group))
                bars[symbol] = rows
            else:
                symbol_days.append({"trade_date": trade_date, "symbol": symbol})
        days.append({"trade_date": trade_date, "status": status,
                     "prev_close": previous_close, "regime_bars": regime_bars,
                     "symbols": symbols, "bars": bars})

    usable = len(days)
    days = days[-MODEL["target_trade_dates"]:]
    start = days[0]["trade_date"] if usable > len(days) else ""
    gaps = []
    for earlier, later in zip(all_dates, all_dates[1:]):
        absent = _weekdays_between(earlier, later)
        if later >= start and absent >= GAP_WEEKDAYS:
            gaps.append({"after": earlier, "before": later, "weekdays_missing": absent})
    return {
        "days": days,
        "dates_in_files": len(all_dates),
        "dates_usable": usable,
        "excluded_dates": [row for row in excluded if row["trade_date"] >= start],
        "excluded_symbol_days": [row for row in symbol_days
                                 if row["trade_date"] >= start],
        "gaps": gaps,
    }


def sizing_operator(operator, stop_model):
    """The operator switches of the simulation: full size under one stop model."""
    return {
        "rollout_stage": "FULL",
        "stop_mode": stop_model,
        "size_floor": "NORMAL",
        "account_profile": orb.field(operator, "account_profile", "operator"),
    }


def simulate_day(day, *, config, operator, universe, variant, stop_model, fees):
    """Simulate one trade date (BT-02) and return its trades and counts."""
    if stop_model not in STOP_MODELS:
        raise BacktestError("stop model must be one of: " + ", ".join(STOP_MODELS))
    step = MODEL["bar_minutes"]
    nav_start = MODEL["nav"]
    session = session_minutes(config, day["status"], variant["session"])
    trade_date = day["trade_date"]
    bars = day["bars"]
    regime_bars = day["regime_bars"]
    markup = ONE + MODEL["ask_markup_pct"]
    price_floor = _threshold(config, "price_floor", non_negative=True)
    loss_limit = nav_start * _threshold(config, "daily_loss_limit_pct", positive=True)
    max_positions = _count(config, "max_concurrent_positions", "config")
    max_entries = _count(config, "max_entries_per_day", "config")
    max_orders = _count(config, "max_orders_per_day", "config")
    max_approvals = _count(config, "max_approvals_per_run", "config")
    groups = orb.field(universe, "groups", "universe")
    group_limit = {name: _count(orb.mapping(row, "universe.groups[]"), "max_concurrent",
                                "universe.groups") for name, row in groups.items()}
    platform = fees["platform_fee_per_order"]

    opens, ranges = {}, {}
    for symbol, _ in day["symbols"]:
        rows = [bars[symbol][minute]
                for minute in range(session["or_start"], session["or_end"], step)]
        high = max(bar.high for bar in rows)
        low = min(bar.low for bar in rows)
        opens[symbol] = rows[0].open
        if high > low:
            ranges[symbol] = {"or_high": high, "or_low": low, "or_mid": (high + low) / TWO}

    positions, pending, trades = [], [], []
    traded = set()
    count = {"entries": 0, "orders": 0, "submitted": 0, "unfilled": 0, "checkpoints": 0,
             "sunny": 0, "qualifying": 0, "rejected": 0}
    money = {"realised": ZERO, "low": ZERO}

    def close(position, minute, price, reason):
        positions.remove(position)
        qty = position["qty"]
        sell_fee = platform + min(fees["sell_fee_cap"], fees["sell_fee_per_share"] * qty)
        gross = qty * (price - position["entry_price"])
        money["realised"] += gross - sell_fee
        count["orders"] += 1
        pnl = gross - platform - sell_fee
        trades.append({
            "trade_date": trade_date,
            "symbol": position["symbol"],
            "qty": int(qty),
            "signal_time": position["signal_time"],
            "entry_price": position["entry_price"],
            "stop_price": position["stop_price"],
            "r_per_share": position["r_per_share"],
            "binding_constraint": position["binding_constraint"],
            "exit_time": _clock(minute),
            "exit_price": price,
            "exit_reason": reason,
            "fees": platform + sell_fee,
            "pnl_net_usd": pnl,
            "r_multiple": pnl / (qty * position["r_per_share"]),
        })

    def entry_round(minute):
        count["checkpoints"] += 1
        regime = orb.regime_of({
            "last": regime_bars[minute].close,
            "open": regime_bars[session["or_start"]].open,
            "prev_close": day["prev_close"],
        })
        if regime == "SUNNY":
            count["sunny"] += 1
        elif variant["regime_filter"]:
            return
        qualifying = []
        for order, (symbol, group) in enumerate(day["symbols"]):
            opening = ranges.get(symbol)
            if opening is None or symbol in traded:
                continue
            last = bars[symbol][minute].close
            values = {"last": last, "open": opens[symbol], "ask": last * markup}
            if last < price_floor or not orb.is_breakout(values, opening):
                continue
            if not orb.is_not_extended(values, opening, config):
                continue
            gain = orb.ret_from_open(values)
            if gain > ZERO:
                qualifying.append((-gain, order, symbol, group, values, opening))
        qualifying.sort(key=lambda row: row[:2])
        count["qualifying"] += len(qualifying)

        marks = {position["symbol"]: bars[position["symbol"]][minute].close
                 for position in positions}
        gross = sum((row["qty"] * marks[row["symbol"]] for row in positions), ZERO)
        open_risk = sum((row["qty"] * max(ZERO, marks[row["symbol"]] - row["stop_price"])
                         for row in positions), ZERO)
        nav = nav_start + money["realised"] + sum(
            (row["qty"] * (marks[row["symbol"]] - row["entry_price"]) for row in positions),
            ZERO)
        in_group = {}
        for position in positions:
            in_group[position["group"]] = in_group.get(position["group"], 0) + 1
        approved = 0
        approved_risk = ZERO
        for _, _, symbol, group, values, opening in qualifying:
            if approved >= max_approvals:
                count["rejected"] += 1
                continue
            allowed = (
                len(positions) + approved + 1 <= max_positions
                and count["entries"] + approved < max_entries
                and in_group.get(group, 0) + 1 <= group_limit[group]
                and count["orders"] + approved + 1 <= max_orders
            )
            result = None
            if allowed:
                try:
                    result = sizing.size_order(
                        config=config, operator=operator, size_tier="NORMAL",
                        intent_id=f"{trade_date}-{symbol}-BUY-{_clock(minute + step)}",
                        symbol=symbol, ask=values["ask"], or_high=opening["or_high"],
                        or_mid=opening["or_mid"], nav=nav, nav_day_start=nav_start,
                        gross_used=gross, open_risk_usd=open_risk,
                        approved_risk_usd=approved_risk,
                    )
                except sizing.SizingError:
                    result = None
            if result is None or result.order is None:
                count["rejected"] += 1
                continue
            qty = Decimal(result.order["qty"])
            pending.append({
                "symbol": symbol, "group": group, "qty": qty,
                "limit": result.entry_limit, "stop_price": result.stop_price,
                "r_per_share": result.r_per_share,
                "binding_constraint": result.binding_constraint,
                "signal_time": _clock(minute + step),
            })
            approved += 1
            approved_risk += qty * result.r_per_share
            gross += qty * result.entry_limit
            in_group[group] = in_group.get(group, 0) + 1
        count["orders"] += approved
        count["submitted"] += approved

    for minute in range(session["or_start"], session["flatten"], step):
        end = minute + step
        for order in pending:
            if bars[order["symbol"]][minute].low <= order["limit"]:
                positions.append(dict(order, entry_price=order["limit"]))
                traded.add(order["symbol"])
                count["entries"] += 1
                money["realised"] -= platform
            else:
                count["unfilled"] += 1
        pending.clear()

        for position in list(positions):
            bar = bars[position["symbol"]][minute]
            if stop_model == "NATIVE":
                hit = bar.low <= position["stop_price"]
                price = min(position["stop_price"], bar.open) - MODEL["stop_slippage"]
            else:
                hit = bar.close <= position["stop_price"]
                price = bar.close - MODEL["stop_slippage"]
            if hit:
                close(position, end, price, "STOP_HIT")
        if end >= session["flatten"]:
            for position in list(positions):
                close(position, end, bars[position["symbol"]][minute].close, "TIME_EXIT")

        running = money["realised"] + sum(
            (row["qty"] * (bars[row["symbol"]][minute].close - row["entry_price"])
             for row in positions), ZERO)
        money["low"] = min(money["low"], running)
        if session["entry_start"] <= end < session["entry_end"]:
            entry_round(minute)

    if positions or pending:
        raise BacktestError(f"{trade_date}: the simulated book is not flat at the flatten")
    return {
        "trade_date": trade_date,
        "pnl_net_usd": money["realised"],
        "trades": trades,
        "submitted": count["submitted"],
        "unfilled": count["unfilled"],
        "checkpoints": count["checkpoints"],
        "sunny_checkpoints": count["sunny"],
        "qualifying": count["qualifying"],
        "rejected": count["rejected"],
        "loss_limit_reached": money["low"] <= -loss_limit,
    }


def _drawdown(series):
    level = peak = worst = ZERO
    for value in series:
        level += value
        peak = max(peak, level)
        worst = max(worst, peak - level)
    return worst


def _sharpe(returns):
    size = len(returns)
    if size < 2:
        return None
    mean = sum(returns, ZERO) / size
    variance = sum(((value - mean) ** 2 for value in returns), ZERO) / (size - 1)
    if variance <= ZERO:
        return None
    return mean / variance.sqrt() * Decimal(MODEL["sharpe_periods"]).sqrt()


def metrics(outcomes):
    """The BT-04 figures for a run of simulated trade dates."""
    trades = [trade for outcome in outcomes for trade in outcome["trades"]]
    results = [trade["r_multiple"] for trade in trades]
    returns = [outcome["pnl_net_usd"] / MODEL["nav"] for outcome in outcomes]
    submitted = sum(outcome["submitted"] for outcome in outcomes)
    unfilled = sum(outcome["unfilled"] for outcome in outcomes)
    dates = len(outcomes)
    number = len(trades)
    return {
        "first_date": outcomes[0]["trade_date"] if outcomes else None,
        "last_date": outcomes[-1]["trade_date"] if outcomes else None,
        "trade_dates": dates,
        "trades": number,
        "trades_per_day": Decimal(number) / dates if dates else None,
        "win_rate": (Decimal(sum(1 for value in results if value > ZERO)) / number
                     if number else None),
        "mean_r": sum(results, ZERO) / number if number else None,
        "cumulative_r": sum(results, ZERO),
        "max_drawdown_pct": _drawdown(returns),
        "max_drawdown_r": _drawdown(results),
        "sharpe": _sharpe(returns),
        "entries_submitted": submitted,
        "entries_unfilled": unfilled,
        "unfilled_share": Decimal(unfilled) / submitted if submitted else None,
        "stop_exits": sum(1 for trade in trades if trade["exit_reason"] == "STOP_HIT"),
        "time_exits": sum(1 for trade in trades if trade["exit_reason"] == "TIME_EXIT"),
        "pnl_net_usd": sum((outcome["pnl_net_usd"] for outcome in outcomes), ZERO),
        "loss_limit_dates": sum(1 for outcome in outcomes
                                if outcome["loss_limit_reached"]),
    }


def decide(by_variant, trade_dates):
    """Apply BT-05 to the results of one stop model."""
    rows = {}
    for variant in VARIANTS:
        entry = by_variant[variant["name"]]
        halves = [entry[key]["mean_r"] for key in ("first_half", "second_half")]
        rate = entry["full"]["trades_per_day"]
        rows[variant["name"]] = {
            "mean_r_first_half": halves[0],
            "mean_r_second_half": halves[1],
            "mean_r_full": entry["full"]["mean_r"],
            "trades_per_day": rate,
            "eligible": all(value is not None and value > ZERO for value in halves)
            and rate is not None and rate >= MODEL["min_trades_per_day"],
        }
    baseline = VARIANTS[0]["name"]
    complete = trade_dates >= MODEL["min_trade_dates"]
    adopted = None
    for variant in VARIANTS:
        row = rows[variant["name"]]
        if row["eligible"] and (adopted is None
                                or row["mean_r_full"] > rows[adopted]["mean_r_full"]):
            adopted = variant["name"]
    if not complete:
        outcome, reason, adopted = "C", "INSUFFICIENT_DATA", None
    elif adopted is not None:
        outcome, reason = "A", "ELIGIBLE_VARIANT"
    elif rows[baseline]["mean_r_full"] is not None and rows[baseline]["mean_r_full"] >= ZERO:
        outcome, reason, adopted = "B", "BASELINE_NOT_NEGATIVE", baseline
    else:
        outcome, reason = "C", "NO_ELIGIBLE_VARIANT"
    return {
        "outcome": outcome,
        "reason": reason,
        "adopted_variant": adopted,
        "size_floor": {"A": "NORMAL", "B": "REDUCED", "C": None}[outcome],
        "full_size_permitted": outcome != "C",
        "trade_dates": trade_dates,
        "variants": rows,
    }


def run(history, *, config, operator, universe, calendar, source=None, retrieved=None,
        ignored_rows=0):
    """Simulate every variant under both stop models and return the result document."""
    decision_model = orb.field(operator, "stop_mode", "operator")
    if decision_model not in STOP_MODELS:
        raise BacktestError("operator.stop_mode must be one of: " + ", ".join(STOP_MODELS))
    fees = fee_schedule(config)
    sample = build_sample(history, config=config, calendar=calendar, universe=universe)
    days = sample.pop("days")
    half = len(days) // 2

    results = {}
    for stop_model in STOP_MODELS:
        book = sizing_operator(operator, stop_model)
        results[stop_model] = {}
        for variant in VARIANTS:
            outcomes = [
                simulate_day(day, config=config, operator=book, universe=universe,
                             variant=variant, stop_model=stop_model, fees=fees)
                for day in days
            ]
            results[stop_model][variant["name"]] = {
                "full": metrics(outcomes),
                "first_half": metrics(outcomes[:half]),
                "second_half": metrics(outcomes[half:]),
                "funnel": {key: sum(outcome[key] for outcome in outcomes)
                           for key in ("checkpoints", "sunny_checkpoints", "qualifying",
                                       "rejected", "submitted", "unfilled")},
                "daily": [{"trade_date": outcome["trade_date"],
                           "pnl_net_usd": outcome["pnl_net_usd"],
                           "trades": len(outcome["trades"])} for outcome in outcomes],
                "trades": [trade for outcome in outcomes for trade in outcome["trades"]],
            }

    sample.update({
        "source": source,
        "retrieved": retrieved,
        "symbols": [symbol for symbol, _ in orb.enabled_symbols(universe)],
        "regime_symbol": orb.field(universe, "regime_symbol", "universe"),
        "first_date": days[0]["trade_date"] if days else None,
        "last_date": days[-1]["trade_date"] if days else None,
        "trade_dates": len(days),
        "half_days": [day["trade_date"] for day in days if day["status"] == "HALF"],
        "ignored_rows": ignored_rows,
        "complete": len(days) >= MODEL["min_trade_dates"],
    })
    return {
        "sample": sample,
        "model": {
            "nav": MODEL["nav"],
            "ask_markup_pct": MODEL["ask_markup_pct"],
            "stop_slippage": MODEL["stop_slippage"],
            "bar_minutes": MODEL["bar_minutes"],
            "target_trade_dates": MODEL["target_trade_dates"],
            "min_trade_dates": MODEL["min_trade_dates"],
            "min_trades_per_day": MODEL["min_trades_per_day"],
            "sharpe_periods": MODEL["sharpe_periods"],
            "fees": fees,
            "synthetic_cap_multiplier": _threshold(config, "synthetic_cap_multiplier",
                                                   positive=True),
        },
        "variants": [{"name": variant["name"], "label": variant["label"]}
                     for variant in VARIANTS],
        "decision_model": decision_model,
        "decision": decide(results[decision_model], len(days)),
        "results": results,
    }


def _plain(value, digits):
    return "n/a" if value is None else f"{value:.{digits}f}"


def _signed(value, digits):
    return "n/a" if value is None else f"{value:+.{digits}f}"


def _share(value, digits):
    return "n/a" if value is None else f"{value * HUNDRED:.{digits}f}%"


def _dates(first, last, number):
    if not number:
        return "none"
    return f"{first} to {last} ({number} trade dates)"


def _results_table(by_variant):
    lines = [
        "| Variant | Sample | Trade dates | Trades | Trades per day | Win rate | Mean R "
        "| Cumulative R | Maximum drawdown | Sharpe | Entries not filled |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for variant in VARIANTS:
        for key, label in SAMPLES:
            row = by_variant[variant["name"]][key]
            lines.append(
                f"| {variant['name']} | {label} | {row['trade_dates']} | {row['trades']} "
                f"| {_plain(row['trades_per_day'], 2)} | {_share(row['win_rate'], 1)} "
                f"| {_signed(row['mean_r'], 3)} | {_signed(row['cumulative_r'], 2)} "
                f"| {_share(row['max_drawdown_pct'], 2)} | {_plain(row['sharpe'], 2)} "
                f"| {_share(row['unfilled_share'], 1)} |"
            )
    return lines


def _decision_lines(result):
    decision = result["decision"]
    model = result["model"]
    adopted = decision["adopted_variant"]
    lines = [
        f"Evaluated on the `{result['decision_model']}` stop model, which matches "
        "`operator.stop_mode`.",
        "",
        "| Variant | Mean R, first half | Mean R, second half | Trades per day "
        "| Mean R, full sample | Eligible |",
        "|---|---|---|---|---|---|",
    ]
    for variant in VARIANTS:
        row = decision["variants"][variant["name"]]
        lines.append(
            f"| {variant['name']} | {_signed(row['mean_r_first_half'], 3)} "
            f"| {_signed(row['mean_r_second_half'], 3)} "
            f"| {_plain(row['trades_per_day'], 2)} | {_signed(row['mean_r_full'], 3)} "
            f"| {'yes' if row['eligible'] else 'no'} |"
        )
    lines.append("")
    if decision["outcome"] == "A":
        lines.append(
            f"**Outcome (a).** {adopted} is the eligible variant with the highest "
            "full-sample mean R and is adopted. `size_floor = NORMAL`.")
    elif decision["outcome"] == "B":
        lines.append(
            "**Outcome (b).** No variant is eligible and the baseline's full-sample mean "
            f"R is not negative. {adopted} is traded with `size_floor = REDUCED` for the "
            "whole competition.")
    elif decision["reason"] == "INSUFFICIENT_DATA":
        lines.append(
            f"**Outcome (c).** The sample has {decision['trade_dates']} trade dates; "
            f"BT-01 requires at least {model['min_trade_dates']}, so the backtest is not "
            "complete. The rollout stage stays `OBSERVE`.")
    else:
        lines.append(
            "**Outcome (c).** No variant is eligible and the baseline's full-sample mean "
            "R is negative or undefined. The rollout stage stays `OBSERVE`.")
    if decision["outcome"] != "C" and adopted == "V1":
        lines.append("")
        lines.append(
            "Adopting V1 sets `or_end` to 09:45, `or_capture_not_before` to 09:47 and "
            "`entry_start` to 09:45 in `data/config.json` (SCH-04).")
    if decision["outcome"] != "C" and adopted == "V2":
        lines.append("")
        lines.append("Adopting V2 removes the regime condition from STR-11 and G07.")
    return lines


def render(result):
    """Return ``docs/backtest-report.md`` as text."""
    sample = result["sample"]
    model = result["model"]
    fees = model["fees"]
    decided = result["results"][result["decision_model"]][VARIANTS[0]["name"]]
    spans = {key: _dates(decided[key]["first_date"], decided[key]["last_date"],
                         decided[key]["trade_dates"]) for key, _ in SAMPLES}
    lines = [
        "# Backtest Report",
        "",
        "Opening-range breakout on 15-minute bars, PRD Section 18.1.",
        "",
        "## Data (BT-01)",
        "",
        "| Item | Value |",
        "|---|---|",
        f"| Source | {sample['source'] or 'not recorded'} |",
        f"| Retrieved | {sample['retrieved'] or 'not recorded'} |",
        f"| Bars | {model['bar_minutes']}-minute, regular trading hours |",
        f"| Symbols | {', '.join(sample['symbols'])} |",
        f"| Regime symbol | {sample['regime_symbol']} |",
        f"| Sample | {spans['full']} |",
        f"| First half | {spans['first_half']} |",
        f"| Second half | {spans['second_half']} |",
        f"| Trade dates in the files | {sample['dates_in_files']} |",
        f"| Trade dates usable | {sample['dates_usable']} |",
        f"| Half days in the sample | {', '.join(sample['half_days']) or 'none'} |",
        f"| Rows outside regular trading hours, ignored | {sample['ignored_rows']} |",
    ]
    if not sample["complete"]:
        lines += ["", f"The sample is below the minimum of {model['min_trade_dates']} "
                      "trade dates. The figures below are shown for information only."]
    if sample["excluded_dates"]:
        lines += ["", "Trade dates left out of the sample:", ""]
        lines += [f"- {row['trade_date']}: {row['reason']}"
                  for row in sample["excluded_dates"]]
    if sample["excluded_symbol_days"]:
        lines += ["", "Symbols left out of a trade date for missing bars:", ""]
        lines += [f"- {row['trade_date']}: {row['symbol']}"
                  for row in sample["excluded_symbol_days"]]
    if sample["gaps"]:
        lines += ["", "Possible holes in the files:", ""]
        lines += [f"- between {row['after']} and {row['before']}: "
                  f"{row['weekdays_missing']} weekdays without bars"
                  for row in sample["gaps"]]

    lines += [
        "",
        "## Simulation (BT-02)",
        "",
        "| Item | Rule |",
        "|---|---|",
        f"| NAV | Constant USD {model['nav']:,.0f} at the start of every trade date; "
        "limits and budgets run within the date |",
        "| Opening range | High and low of the bars covering the opening-range period |",
        f"| Checkpoints | Every {model['bar_minutes']}-minute bar close in the entry "
        "window |",
        f"| Quote | `last` is the bar close; `ask` is the close x "
        f"(1 + {model['ask_markup_pct']}) |",
        "| Qualification and order | STR-11 and STR-12 |",
        "| Sizing | STR-13 at `FULL` size, tier `NORMAL` |",
        "| Entry fill | At `entry_limit` if the low of the next bar is at or below it; "
        "otherwise the order is not filled and the symbol stays eligible |",
        "| Stop, `NATIVE` model | Hit when the low of the fill bar or of a later bar is "
        "at or below `stop_price`; fills at the lower of `stop_price` and the bar open, "
        f"minus {model['stop_slippage']} |",
        "| Stop, `SYNTHETIC` model | Checked at bar closes only; fills at that close "
        f"minus {model['stop_slippage']}; position cap x "
        f"{model['synthetic_cap_multiplier']} |",
        "| Time exit | At the close of the bar ending at the flatten time |",
        f"| Fees | USD {fees['platform_fee_per_order']} per filled order; USD "
        f"{fees['sell_fee_per_share']} per share sold, at most USD "
        f"{fees['sell_fee_cap']} per sale (CR-08) |",
        "| R | Net result of a trade after fees, divided by quantity x "
        "(`entry_limit` - `stop_price`) |",
        "| Maximum drawdown | Largest fall of cumulative net result from its peak, as a "
        "share of NAV |",
        f"| Sharpe | Mean of daily net result over NAV divided by its sample standard "
        f"deviation, x the square root of {model['sharpe_periods']}; every trade date "
        "counts, including dates without a trade |",
        "",
        "## Variants (BT-03)",
        "",
        "| Variant | Difference from baseline |",
        "|---|---|",
    ]
    lines += [f"| {row['name']} | {row['label']} |" for row in result["variants"]]

    for stop_model in (result["decision_model"],
                       *(name for name in STOP_MODELS if name != result["decision_model"])):
        role = ("decision model" if stop_model == result["decision_model"]
                else "for comparison")
        lines += ["", f"## Results (BT-04): `{stop_model}` stop model, {role}", ""]
        lines += _results_table(result["results"][stop_model])
        reached = result["results"][stop_model][VARIANTS[0]["name"]]["full"]
        lines += ["", f"V0 trade dates on which the simulated loss reached the daily loss "
                      f"limit: {reached['loss_limit_dates']}. The simulation does not "
                      "close positions on that condition; the trading system does."]

    lines += ["", "## Decision (BT-05)", ""]
    lines += _decision_lines(result)
    lines += [
        "",
        "## Limits of this evidence",
        "",
        f"{sample['trade_dates']} trade dates and {len(VARIANTS)} variants cannot "
        "prove an edge. The two-halves test has little power: a variant with a true "
        "mean of +0.1R and a standard deviation of 1.2R passes it less than half the "
        "time, and a variant with no edge can pass it by chance. Fills are assumed from "
        "15-minute bars, not observed. The result sets the size at which the strategy "
        "is traded; it does not forecast the competition result.",
    ]
    return "\n".join(lines) + "\n"


def _write_text(path, text):
    temporary = f"{path}.tmp"
    with open(temporary, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    os.replace(temporary, path)


def _source_note(directory):
    path = os.path.join(directory, "source.json")
    if not os.path.isfile(path):
        return {}
    return orb.mapping(orb.load_json(path), path)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Backtest the opening-range breakout strategy (PRD Section 18.1).")
    parser.add_argument("--data-dir", default="data", help="directory of the data files")
    parser.add_argument("--history", help="directory of the bar files "
                                          "(default: <data-dir>/history)")
    parser.add_argument("--report", default="docs/backtest-report.md",
                        help="report file to write")
    parser.add_argument("--out", help="result document to write "
                                      "(default: the report path with .json)")
    parser.add_argument("--source", help="where the bars came from")
    parser.add_argument("--retrieved", help="date the bars were retrieved")

    try:
        args = parser.parse_args(argv)
        directory = args.history or os.path.join(args.data_dir, "history")
        out = args.out or os.path.splitext(args.report)[0] + ".json"
        config = orb.mapping(orb.load_json(os.path.join(args.data_dir, "config.json")),
                             "config")
        operator = orb.mapping(orb.load_json(os.path.join(args.data_dir, "operator.json")),
                               "operator")
        universe = orb.mapping(orb.load_json(os.path.join(args.data_dir, "universe.json")),
                               "universe")
        calendar = orb.mapping(orb.load_json(os.path.join(args.data_dir, "calendar.json")),
                               "calendar")
        if not os.path.isdir(directory):
            raise BacktestError(f"history directory {directory} does not exist")
        note = _source_note(directory)
        history, ignored = load_history(directory, config, universe)
        result = run(
            history, config=config, operator=operator, universe=universe,
            calendar=calendar, source=args.source or note.get("source"),
            retrieved=args.retrieved or note.get("retrieved"), ignored_rows=ignored,
        )
        text = render(result)
        orb.write_json(out, result)
        _write_text(args.report, text)
    except (orb.StrategyError, sizing.SizingError, OSError) as exc:
        print(f"backtest: {exc}", file=sys.stderr)
        return 2

    decision = result["decision"]
    json.dump(
        {"outcome": decision["outcome"], "reason": decision["reason"],
         "adopted_variant": decision["adopted_variant"],
         "size_floor": decision["size_floor"], "stop_model": result["decision_model"],
         "trade_dates": decision["trade_dates"], "report": args.report, "out": out},
        sys.stdout, ensure_ascii=False, separators=(",", ":"),
    )
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
