"""Raw capture normalisation (PRD Sections 8.1, 8.5 and 11).

Reads the verbatim Moomoo tool outputs in ``raw/`` and writes the normalised
documents that ``strategy_orb.py`` and ``gate.py`` consume:

* ``account_snapshot.json`` in the run directory;
* ``market_snapshot.json`` in the run directory (once per capture);
* ``pregate_a.json`` and ``pregate_b.json`` in the run directory with
  ``--agree`` (the twice-captured pre-gate quotes, PRD step 13);
* ``opening_range.json`` in the trade-date directory, from the two
  opening-range captures required by STR-10;
* ``raw/index.json`` recording each raw file's capture time.

A raw file is either wrapped as ``{"tool", "params", "output"}`` or is the
tool output itself with a ``_capture`` block, as the live captures are. Its
name starts with a sequence number and a label, optionally suffixed ``_a`` or
``_b`` for a double capture: ``01_ACCOUNT.json``, ``02_QUOTES_a.json``,
``03_OR_b.json``.

The capture time is the file's modification time on the first processing,
recorded in ``raw/index.json``; later processing and replay use the recorded
value (PRD 8.1). Standard library only; no network and no clock reads apart
from the documented raw-file timestamps (NFR-01, NFR-06).

Command line::

    python scripts/normalize.py --run-dir runs/2026-11-20/1017
        [--agree] [--data-dir data]

Exits 0 when the normalised documents were written, whatever the data
anomalies; exits 2 on unreadable or invalid input, and then writes nothing.
"""

import argparse
import os
import re
import sys
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation

import strategy_orb as orb

ZERO = Decimal(0)
ONE = Decimal(1)

ACCOUNT_TOOLS = (
    "sim_trade_account_list",
    "sim_trade_cash_info",
    "sim_trade_position_list",
    "sim_trade_history_order_list",
)
QUOTE_TOOLS = ("quote_market_snapshot", "quote_stock_quote")
RANGE_TOOLS = ("quote_cur_kline", "quote_history_kline")
ORDER_TYPE = {1: "LIMIT", 2: "STOP", 3: "MARKET", 4: "STOP_LIMIT"}
ORDER_STATUS = {1: "SUBMITTED", 2: "WORKING", 3: "SUBMITTING", 4: "FILLED",
                5: "CANCELLED"}
SIDE = {1: "BUY", 2: "SELL"}
KTYPE_MINUTES = {1: 1, 2: 3, 3: 5, 4: 10, 5: 15, 6: 30, 7: 15, 8: 30}
TOKEN_KEY = re.compile(
    r"(?i)(^|[_-])(token|secret|password|passwd|bearer|cookie|authorization|"
    r"auth|api[_-]?key|private[_-]?key|session[_-]?key)($|[_-])"
)
BEARER_VALUE = re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{12,}")
DIGITS = re.compile(r"^\d+(\.\d+)?$")


class NormalizeError(orb.StrategyError):
    """An input is missing or invalid, so nothing was written."""


# --------------------------------------------------------------------------
# raw files


def split_name(name):
    """Return ``(seq, label, side)`` for ``<seq>_<label>[_a|_b].json``."""
    if not name.lower().endswith(".json") or name == "index.json":
        return None
    stem = name[:-5]
    seq_text, _, rest = stem.partition("_")
    if not seq_text.isdigit() or not rest:
        return None
    side = None
    if rest.endswith("_a") or rest.endswith("_b"):
        side = rest[-1]
        rest = rest[:-2]
    if not rest:
        return None
    return int(seq_text), rest.upper(), side


def tool_name(text):
    text = str(text or "").strip()
    return text.split("__")[-1].split(".")[-1]


def unwrap(document, label):
    """Return ``(tool, params, output)`` for a wrapped or plain raw file."""
    if not isinstance(document, dict):
        raise NormalizeError("a raw file must hold an object")
    if isinstance(document.get("output"), dict):
        tool = tool_name(document.get("tool") or label)
        params = document.get("params") or {}
        return tool, mapping(params, "params"), document["output"]
    capture = document.get("_capture") or {}
    tool = tool_name(capture.get("tool") or label)
    params = capture.get("params") or {}
    return tool, mapping(params, "params"), document


def mapping(value, name):
    if not isinstance(value, dict):
        raise NormalizeError(f"{name} must be an object")
    return value


def reject_secrets(value, where="raw"):
    """SEC-03: refuse token-like fields anywhere in a raw capture."""
    if isinstance(value, dict):
        for key, item in value.items():
            if TOKEN_KEY.search(str(key)):
                raise NormalizeError(f"token-like field {key!r} in {where}")
            reject_secrets(item, where)
    elif isinstance(value, list):
        for item in value:
            reject_secrets(item, where)
    elif isinstance(value, str) and BEARER_VALUE.search(value):
        raise NormalizeError(f"bearer token in {where}")


def read_index(path):
    if not os.path.exists(path):
        return {}
    index = orb.load_json(path)
    if not isinstance(index, dict):
        raise NormalizeError("raw/index.json must be an object")
    for name, stamp in index.items():
        orb.parse_now(stamp)
    return index


def collect(raw_dir, index):
    """Read every raw capture; return a list of file records in sequence order."""
    if not os.path.isdir(raw_dir):
        raise NormalizeError(f"cannot read {raw_dir}")
    records = []
    for name in sorted(os.listdir(raw_dir)):
        parts = split_name(name)
        if parts is None:
            continue
        seq, label, side = parts
        path = os.path.join(raw_dir, name)
        if not os.path.isfile(path):
            continue
        document = orb.load_json(path)
        reject_secrets(document, name)
        tool, params, output = unwrap(document, label)
        if name not in index:
            stamp = datetime.fromtimestamp(os.stat(path).st_mtime, tz=timezone.utc)
            index[name] = orb.format_time(stamp.replace(microsecond=0))
        records.append({
            "name": name,
            "seq": seq,
            "label": label,
            "side": side,
            "tool": tool,
            "params": params,
            "output": output,
            "captured": index[name],
        })
    if not records:
        raise NormalizeError(f"no raw captures in {raw_dir}")
    records.sort(key=lambda item: (item["seq"], item["name"]))
    return records


def latest_by_tool(records, tool):
    found = [item for item in records if item["tool"] == tool]
    if not found:
        return None
    found.sort(key=lambda item: (item["captured"], item["seq"]))
    return found[-1]


def labelled(records, tools, label=None):
    return [
        item for item in records
        if item["tool"] in tools or (label is not None and item["label"] == label)
    ]


# --------------------------------------------------------------------------
# small conversions


def pick(row, *names):
    for name in names:
        if isinstance(row, dict) and row.get(name) is not None:
            return row[name]
    return None


def symbol_of(value):
    text = str(value or "").strip().upper()
    if not text:
        return None
    return text if "." in text else f"US.{text}"


def decimal(value, name, **kind):
    try:
        return orb.number(value, name, **kind)
    except orb.StrategyError as exc:
        raise NormalizeError(str(exc)) from exc


def integral(value, name, **kind):
    number = decimal(value, name, **kind)
    if number != number.to_integral_value():
        raise NormalizeError(f"{name} must be a whole number")
    return int(number)


def epoch_moment(value):
    """Convert an epoch in seconds, milliseconds or microseconds to UTC."""
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    if not DIGITS.fullmatch(text):
        return None
    try:
        number = Decimal(text)
    except InvalidOperation:
        return None
    if number <= ZERO:
        return None
    seconds = number
    if number >= Decimal("1e14"):
        seconds = number / Decimal("1000000")
    elif number >= Decimal("1e11"):
        seconds = number / Decimal("1000")
    try:
        return datetime.fromtimestamp(float(seconds), tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None


def timestamp_of(value):
    moment = epoch_moment(value)
    if moment is not None:
        return orb.format_time(moment)
    if isinstance(value, str) and value.endswith("Z"):
        try:
            return orb.format_time(orb.parse_now(value))
        except orb.StrategyError:
            return None
    return None


def rows_of(output, keys):
    data = output.get("data") if isinstance(output, dict) else None
    for container in (data, output):
        if isinstance(container, list):
            return container
        if isinstance(container, dict):
            for key in keys:
                if isinstance(container.get(key), list):
                    return container[key]
    return []


def account_of(record):
    for source in (record["params"], record["output"].get("_capture") or {}):
        if isinstance(source, dict) and source.get("acc_id") is not None:
            return str(source["acc_id"])
    return None


# --------------------------------------------------------------------------
# quotes


def quote_row(row, quote_mode, universe, anomalies):
    symbol = symbol_of(pick(row, "code", "symbol", "ticker"))
    if symbol is None:
        anomalies.append("a quote row has no symbol")
        return None
    if symbol not in universe:
        return None
    try:
        values = {
            "last": decimal(pick(row, "last_price", "last"), f"{symbol}.last",
                            positive=True),
            "open": decimal(pick(row, "open_price", "open"), f"{symbol}.open",
                            positive=True),
            "prev_close": decimal(
                pick(row, "prev_close_price", "prev_close"), f"{symbol}.prev_close",
                positive=True),
        }
    except NormalizeError as exc:
        anomalies.append(f"{symbol}: {exc}")
        return None
    bid = pick(row, "bid_price", "bid")
    ask = pick(row, "ask_price", "ask")
    try:
        bid = (decimal(bid, f"{symbol}.bid", positive=True)
               if bid not in (None, 0, "0") else None)
        ask = (decimal(ask, f"{symbol}.ask", positive=True)
               if ask not in (None, 0, "0") else None)
    except NormalizeError:
        bid = ask = None
    if quote_mode == "BID_ASK" and (bid is None or ask is None or not bid < ask):
        anomalies.append(f"{symbol}: bid and ask are not usable")
        bid = ask = None
    if quote_mode == "LAST_ONLY":
        bid = ask = None
    quote = dict(values, symbol=symbol, bid=bid, ask=ask,
                 quote_ts=timestamp_of(pick(row, "update_time", "data_time",
                                            "quote_ts", "timestamp")))
    return quote


def build_quotes(record, config, operator, universe, anomalies=None):
    """Return a market snapshot document for one quote capture."""
    anomalies = [] if anomalies is None else anomalies
    quote_mode = orb.quote_mode_of(operator)
    rows = rows_of(record["output"], ("snapshot_list", "quotes", "quote_list",
                                      "data_list"))
    if not rows:
        raise NormalizeError(f"{record['name']} holds no quote rows")
    quotes = {}
    for row in rows:
        if not isinstance(row, dict):
            anomalies.append(f"a quote row in {record['name']} is not an object")
            continue
        quote = quote_row(row, quote_mode, universe, anomalies)
        if quote is None:
            continue
        if quote["symbol"] in quotes:
            anomalies.append(f"{quote['symbol']}: duplicate quote row")
            continue
        quotes[quote["symbol"]] = quote
    return {
        "captured": record["captured"],
        "quotes": list(quotes.values()),
        "agreement": {"checked": False, "disagreeing_symbols": []},
        "checks": {"anomalies": anomalies},
    }


def compare_quotes(first, second, config):
    """G06/QTE-02 agreement; return ``(disagreeing, anomalies)``."""
    tolerance = decimal(orb.field(config, "capture_agree_tol_pct", "config"),
                        "config.capture_agree_tol_pct", non_negative=True)
    jump_limit = decimal(orb.field(config, "anomaly_price_jump_pct", "config"),
                         "config.anomaly_price_jump_pct", non_negative=True)
    left = {quote["symbol"]: quote for quote in first["quotes"]}
    right = {quote["symbol"]: quote for quote in second["quotes"]}
    disagreeing = []
    anomalies = []
    for symbol in sorted(set(left) | set(right)):
        if symbol not in left or symbol not in right:
            disagreeing.append(symbol)
            continue
        one, two = left[symbol], right[symbol]
        if one["open"] != two["open"] or one["prev_close"] != two["prev_close"]:
            anomalies.append(f"{symbol}: static fields differ between captures")
            disagreeing.append(symbol)
            continue
        moved = False
        for name in ("last", "bid", "ask"):
            if one[name] is None or two[name] is None:
                if one[name] is not two[name]:
                    disagreeing.append(symbol)
                continue
            if abs(one[name] - two[name]) > tolerance * two[name]:
                moved = True
        if moved:
            disagreeing.append(symbol)
        if abs(two["last"] / one["last"] - ONE) > jump_limit:
            anomalies.append(f"{symbol}: last moved beyond anomaly_price_jump_pct")
    return sorted(set(disagreeing)), anomalies


# --------------------------------------------------------------------------
# account


def select_account(records):
    """Return the account id the captures were made for."""
    for tool in ("sim_trade_cash_info", "sim_trade_position_list",
                 "sim_trade_history_order_list"):
        record = latest_by_tool(records, tool)
        if record is not None:
            account = account_of(record)
            if account:
                return account
    return None


def order_time(value, config):
    moment = epoch_moment(value)
    if moment is not None:
        return orb.market_time(moment, config)
    if isinstance(value, str):
        text = value.strip().replace(" ", "T")
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is not None:
            return orb.market_time(parsed.astimezone(timezone.utc), config)
        return parsed
    return None


def build_order(row, config):
    if not isinstance(row, dict):
        raise NormalizeError("an order row is not an object")
    order_id = pick(row, "order_id", "id")
    if order_id is None:
        raise NormalizeError("an order has no order_id")
    side = integral(pick(row, "order_side", "side"), f"order {order_id} side")
    if side not in SIDE:
        raise NormalizeError(f"order {order_id} has an unknown side {side}")
    order_type = integral(pick(row, "order_type", "type"),
                          f"order {order_id} type")
    qty = integral(pick(row, "qty", "quantity"), f"order {order_id} qty",
                   positive=True)
    filled = integral(pick(row, "cum_qty", "filled_qty") or 0,
                      f"order {order_id} cum_qty", non_negative=True)
    status_number = integral(pick(row, "status"), f"order {order_id} status")
    price_value = pick(row, "price")
    price = None
    if price_value not in (None, "", 0, "0"):
        price = decimal(price_value, f"order {order_id} price", positive=True)
    if order_type == 1 and price is None:
        raise NormalizeError(f"limit order {order_id} has no price")
    stop_value = pick(row, "aux_price", "stop_price")
    stop = None
    if stop_value not in (None, "", 0, "0"):
        stop = decimal(stop_value, f"order {order_id} stop_price", positive=True)
    fill_value = pick(row, "avg_fill_price", "fill_price")
    fill = None
    if fill_value not in (None, "", 0, "0"):
        fill = decimal(fill_value, f"order {order_id} avg_fill_price",
                       positive=True)
    return {
        "order_id": str(order_id),
        "symbol": symbol_of(pick(row, "code", "symbol")),
        "side": SIDE[side],
        "type": ORDER_TYPE.get(order_type, f"UNKNOWN_{order_type}"),
        "qty": qty,
        "filled_qty": filled,
        "price": price,
        "stop_price": stop,
        "avg_fill_price": fill,
        "status": ORDER_STATUS.get(status_number, f"STATUS_{status_number}"),
        "status_number": status_number,
        "create_time": order_time(pick(row, "create_time"), config),
    }


def is_working(order):
    return order["status_number"] in (1, 2) and order["filled_qty"] < order["qty"]


def build_account(records, config, operator, quotes, trade_date):
    """Return the account snapshot document (PRD 11)."""
    needed = latest_by_tool(records, "sim_trade_account_list")
    cash_record = latest_by_tool(records, "sim_trade_cash_info")
    position_record = latest_by_tool(records, "sim_trade_position_list")
    order_record = latest_by_tool(records, "sim_trade_history_order_list")
    for name, record in (("sim_trade_account_list", needed),
                         ("sim_trade_cash_info", cash_record),
                         ("sim_trade_position_list", position_record),
                         ("sim_trade_history_order_list", order_record)):
        if record is None:
            raise NormalizeError(f"no {name} capture in raw/")
    account_id = select_account(records)
    if not account_id:
        raise NormalizeError("the account captures do not name an account")
    for record in (cash_record, position_record, order_record):
        other = account_of(record)
        if other and other != account_id:
            raise NormalizeError("the account captures name different accounts")

    accounts = rows_of(needed["output"], ("accounts", "account_list"))
    if not any(str(pick(row, "account_id", "acc_id")) == account_id
               for row in accounts if isinstance(row, dict)):
        raise NormalizeError(f"account {account_id} is not in the account list")

    cash_doc = cash_record["output"].get("data") or cash_record["output"]
    cash = decimal(orb.field(cash_doc, "balance", "cash"),
                   "cash.balance", non_negative=True)
    nav = decimal(orb.field(cash_doc, "total_asset", "cash"),
                  "cash.total_asset", positive=True)

    quote_last = {
        quote["symbol"]: quote["last"] for quote in quotes.get("quotes", [])
    }
    positions = []
    market_total = ZERO
    errors = []
    for row in rows_of(position_record["output"], ("positions", "position_list")):
        if not isinstance(row, dict):
            errors.append("a position row is not an object")
            continue
        symbol = symbol_of(pick(row, "code", "symbol"))
        if symbol is None:
            errors.append("a position has no symbol")
            continue
        try:
            qty = integral(pick(row, "qty", "quantity"), f"{symbol}.qty",
                           non_negative=True)
            cost = decimal(pick(row, "cost_price", "buy_avg_price", "avg_cost") or 0,
                           f"{symbol}.cost_price", non_negative=True)
        except NormalizeError as exc:
            errors.append(str(exc))
            continue
        if qty == 0:
            continue
        last = quote_last.get(symbol)
        if last is None:
            value = pick(row, "cur_price", "nominal_price", "last_price", "last")
            if value not in (None, "", 0, "0"):
                last = decimal(value, f"{symbol}.last", positive=True)
        value = pick(row, "mv", "market_val", "market_value")
        if value in (None, "", 0, "0") and last is not None:
            value = qty * last
        if value in (None, ""):
            errors.append(f"{symbol}: position has no market value")
            continue
        market_value = decimal(value, f"{symbol}.market_value", non_negative=True)
        if last is None:
            last = market_value / qty
        market_total += market_value
        positions.append({"symbol": symbol, "qty": qty, "avg_cost": cost,
                          "last": last, "market_value": market_value})

    open_orders = []
    orders_today = []
    for row in rows_of(order_record["output"], ("orders", "order_list")):
        order = build_order(row, config)
        if order["symbol"] is None:
            raise NormalizeError(f"order {order['order_id']} has no symbol")
        if is_working(order):
            open_orders.append({
                "order_id": order["order_id"], "symbol": order["symbol"],
                "side": order["side"], "type": order["type"], "qty": order["qty"],
                "price": order["price"], "stop_price": order["stop_price"],
                "status": order["status"],
            })
        created = order["create_time"]
        if created is None or created.date().isoformat() == trade_date:
            orders_today.append({
                "order_id": order["order_id"], "symbol": order["symbol"],
                "side": order["side"], "type": order["type"], "qty": order["qty"],
                "filled_qty": order["filled_qty"],
                "avg_fill_price": order["avg_fill_price"],
                "status": order["status"],
            })

    tolerance = decimal(orb.field(config, "nav_consistency_tol_pct", "config"),
                        "config.nav_consistency_tol_pct", non_negative=True)
    expected = cash + market_total
    consistent = not errors and abs(nav - expected) <= tolerance * nav
    if not consistent:
        errors.append(
            f"NAV {nav} differs from cash plus positions {expected}"
        )
    captured = max(item["captured"] for item in
                   (cash_record, position_record, order_record, needed))
    return {
        "captured": captured,
        "account_id": account_id,
        "trade_env": orb.field(config, "trade_env", "config"),
        "nav": nav,
        "cash": cash,
        "positions": positions,
        "open_orders": open_orders,
        "orders_today": orders_today,
        "checks": {"nav_consistent": consistent, "errors": errors},
    }


# --------------------------------------------------------------------------
# opening range


def kline_rows(output):
    return rows_of(output, ("kline_list", "klines", "bars"))


def range_symbol(record, row):
    for source in (row, record["output"].get("_capture") or {}, record["params"]):
        if isinstance(source, dict):
            symbol = symbol_of(pick(source, "code", "symbol"))
            if symbol:
                return symbol
    return None


def bar_end(bar, config):
    moment = epoch_moment(pick(bar, "time_key", "timestamp", "time"))
    if moment is None:
        text = pick(bar, "time_key", "time")
        if isinstance(text, str) and text.endswith("Z"):
            try:
                moment = orb.parse_now(text)
            except orb.StrategyError:
                return None
    if moment is None:
        return None
    return orb.market_time(moment, config)


def select_opening(bars, ktype, config, trade_date, session):
    """Return ``(high, low)`` for the opening-range period, or ``None``."""
    starts = orb.clock_minutes(orb.field(session, "or_start", "session"), "or_start")
    ends = orb.clock_minutes(orb.field(session, "or_end", "session"), "or_end")
    chosen = []
    for bar in bars:
        if not isinstance(bar, dict):
            continue
        moment = bar_end(bar, config)
        if moment is None or moment.date().isoformat() != trade_date:
            continue
        minute = moment.hour * 60 + moment.minute
        if starts < minute <= ends and moment.second == 0:
            chosen.append((minute, bar))
    if not chosen:
        return None
    chosen.sort(key=lambda item: item[0])
    duration = KTYPE_MINUTES.get(ktype)
    if duration is None:
        gaps = [later - earlier for (earlier, _), (later, _)
                in zip(chosen, chosen[1:])]
        duration = min(gaps) if gaps else ends - starts
    if duration <= 0 or chosen[-1][0] != ends:
        return None
    if chosen[0][0] - duration != starts:
        return None
    previous = starts
    for minute, _ in chosen:
        if minute - duration != previous:
            return None
        previous = minute
    try:
        highs = [decimal(pick(bar, "high_price", "high"), "bar.high", positive=True)
                 for _, bar in chosen]
        lows = [decimal(pick(bar, "low_price", "low"), "bar.low", positive=True)
                for _, bar in chosen]
    except NormalizeError:
        return None
    high, low = max(highs), min(lows)
    return (high, low) if high > low else None


def pair_captures(items):
    """Return the latest ``(a, b)`` pair, or ``None``."""
    items = sorted(items, key=lambda item: (item["captured"], item["seq"]))
    sided = {item["side"]: item for item in items if item["side"]}
    if "a" in sided and "b" in sided:
        return sided["a"], sided["b"]
    if len(items) < 2:
        return None
    return items[-2], items[-1]


def build_range(records, config, calendar, universe, trade_date):
    """Return the opening-range document, or ``None`` when no OR capture exists."""
    ranges_files = labelled(records, RANGE_TOOLS, "OR")
    if not ranges_files:
        return None
    status = orb.session_status(calendar, trade_date)
    if status not in orb.OPEN_STATUSES:
        return None
    session = orb.field(orb.field(config, "session", "config"), status, "session")
    enabled = [symbol for symbol, _ in orb.enabled_symbols(universe)]

    grouped = {}
    for record in ranges_files:
        rows = kline_rows(record["output"])
        by_symbol = {}
        for row in rows:
            if not isinstance(row, dict):
                continue
            symbol = range_symbol(record, row) or range_symbol(record, {})
            if symbol:
                by_symbol.setdefault(symbol, []).append(row)
        for symbol, symbol_rows in by_symbol.items():
            grouped.setdefault(symbol, []).append(
                dict(record, rows=symbol_rows)
            )

    ranges = []
    for symbol in enabled:
        captures = grouped.get(symbol)
        if not captures:
            continue
        pair = pair_captures(captures)
        row = {"symbol": symbol, "or_high": None, "or_low": None,
               "or_mid": None, "valid": False}
        if pair is not None:
            first, second = pair
            ktype = integral(first["params"].get("ktype") or 0,
                             f"{symbol}.ktype", non_negative=True)
            one = select_opening(first["rows"], ktype, config, trade_date, session)
            two = select_opening(second["rows"], ktype, config, trade_date, session)
            if one is not None and two is not None:
                if one != two:
                    row["anomaly"] = "opening-range captures differ"
                else:
                    high, low = one
                    row.update({"or_high": high, "or_low": low,
                                "or_mid": (high + low) / Decimal(2),
                                "valid": True})
        ranges.append(row)
    return {"trade_date": trade_date, "ranges": ranges}


# --------------------------------------------------------------------------
# command line


def run_dir_day(run_dir):
    day = os.path.basename(os.path.dirname(os.path.abspath(run_dir)))
    try:
        return date.fromisoformat(day).isoformat()
    except ValueError as exc:
        raise NormalizeError("run directory is not runs/<trade_date>/<HHMM>") from exc


def main(argv=None):
    parser = argparse.ArgumentParser(description="Normalise raw captures (PRD 11).")
    parser.add_argument("--run-dir", required=True, help="run directory")
    parser.add_argument("--agree", action="store_true",
                        help="normalise the twice-captured pre-gate quotes")
    parser.add_argument("--data-dir", default="data", help="data directory")

    try:
        args = parser.parse_args(argv)
        run_dir = args.run_dir
        day_dir = os.path.dirname(os.path.abspath(run_dir))
        trade_date = run_dir_day(run_dir)
        config = orb.load_json(os.path.join(args.data_dir, "config.json"))
        operator = orb.load_json(os.path.join(args.data_dir, "operator.json"))
        universe = orb.load_json(os.path.join(args.data_dir, "universe.json"))
        calendar = orb.load_json(os.path.join(args.data_dir, "calendar.json"))
        enabled = {symbol for symbol, _ in orb.enabled_symbols(universe)}

        raw_dir = os.path.join(run_dir, "raw")
        index_path = os.path.join(raw_dir, "index.json")
        index = read_index(index_path)
        records = collect(raw_dir, index)

        quote_records = labelled(records, QUOTE_TOOLS, "QUOTES")
        if args.agree:
            if len(quote_records) < 2:
                raise NormalizeError("--agree needs two quote captures")
            pair = pair_captures(quote_records)
            if pair is None:
                raise NormalizeError("--agree needs two quote captures")
            first, second = pair
            pregate_a = build_quotes(first, config, operator, enabled)
            pregate_b = build_quotes(second, config, operator, enabled)
            disagreeing, anomalies = compare_quotes(pregate_a, pregate_b, config)
            pregate_a["agreement"] = {"checked": True,
                                      "disagreeing_symbols": disagreeing}
            pregate_b["agreement"] = {"checked": True,
                                      "disagreeing_symbols": disagreeing}
            for document in (pregate_a, pregate_b):
                document["checks"]["anomalies"].extend(anomalies)
            market = pregate_b
        else:
            if not quote_records:
                raise NormalizeError("no quote capture in raw/")
            latest = max(quote_records,
                         key=lambda item: (item["captured"], item["seq"]))
            market = build_quotes(latest, config, operator, enabled)
            previous_path = os.path.join(run_dir, "market_snapshot.json")
            if os.path.exists(previous_path):
                previous = orb.load_json(previous_path)
                _, anomalies = compare_quotes(previous, market, config)
                market["checks"]["anomalies"].extend(anomalies)

        account = build_account(records, config, operator, market, trade_date)
        range_doc = build_range(records, config, calendar, universe, trade_date)

        if args.agree:
            orb.write_json(os.path.join(run_dir, "pregate_a.json"), pregate_a)
            orb.write_json(os.path.join(run_dir, "pregate_b.json"), pregate_b)
        else:
            orb.write_json(os.path.join(run_dir, "market_snapshot.json"), market)
        orb.write_json(os.path.join(run_dir, "account_snapshot.json"), account)
        if range_doc is not None:
            orb.write_json(os.path.join(day_dir, "opening_range.json"), range_doc)
        orb.write_json(index_path, dict(sorted(index.items())))
    except (NormalizeError, orb.StrategyError, OSError, ValueError) as exc:
        print(f"normalize: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())