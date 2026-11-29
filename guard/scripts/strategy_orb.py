"""Opening-range breakout strategy plug-in (PRD Sections 6.4 to 6.6).

Computes the regime (STR-09), the qualification checks (STR-11) and the
candidate order (STR-12) from the normalised market snapshot and the opening
range, and provides gate rules G07 to G10 (PRD Section 12).

Standard library only; no network and no clock reads (PRD NFR-01, NFR-06).
The current time is supplied through ``--now`` (PRD INV-14). Every threshold
is read from ``data/config.json``.

Command line::

    python scripts/strategy_orb.py --run-dir runs/2026-11-20/1017 \
        --now 2026-11-20T15:17:05Z \
        [--data-dir data] [--state-dir state] [--log logs/decisions.jsonl]

Reads ``market_snapshot.json`` in the run directory, ``opening_range.json``
in its parent, ``positions.json``, ``open_orders.json`` and
``orders_today.json`` in the state directory, and the data files. Writes
``regime.json`` and ``candidates.json`` to the run directory, and
``redteam_input.json`` when ``operator.redteam_mode`` is not ``OFF``. When the
run directory holds ``run.json`` the outcome is appended to the decision log.
Exits non-zero on unreadable or invalid input.
"""

import argparse
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

import decision_log

ZERO = Decimal(0)
ONE = Decimal(1)
TWO = Decimal(2)
ACTOR = "strategy_orb.py"
QUOTE_MODES = ("BID_ASK", "LAST_ONLY")
REDTEAM_MODES = ("OFF", "ADVISORY", "BLOCKING")
OPEN_STATUSES = ("FULL", "HALF")
CHECKS = ("has_range", "quote_ok", "breakout", "not_extended", "positive", "available")

_NOW = re.compile(
    r"^(?P<day>\d{4}-\d{2}-\d{2})T(?P<clock>\d{2}:\d{2}:\d{2})(?:\.\d+)?Z$"
)
_CLOCK = re.compile(r"^(?P<hour>\d{2}):(?P<minute>\d{2})$")


class StrategyError(ValueError):
    """An input is missing or invalid, so nothing was written."""


def load_json(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle, parse_float=Decimal)
    except OSError as exc:
        raise StrategyError(f"cannot read {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise StrategyError(f"invalid JSON in {path}: {exc}") from exc


def _encode(value):
    if isinstance(value, Decimal):
        return float(value)
    raise TypeError(f"cannot serialise {type(value).__name__}")


def write_json(path, payload):
    temporary = f"{path}.tmp"
    with open(temporary, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=1, default=_encode)
        handle.write("\n")
    os.replace(temporary, path)


def mapping(value, name):
    if not isinstance(value, dict):
        raise StrategyError(f"{name} must be an object")
    return value


def field(container, key, name):
    if key not in mapping(container, name):
        raise StrategyError(f"{name}.{key} is missing")
    return container[key]


def number(value, name, *, positive=False, non_negative=False):
    if isinstance(value, bool) or value is None:
        raise StrategyError(f"{name} must be a number")
    if isinstance(value, Decimal):
        result = value
    elif isinstance(value, (int, float, str)):
        try:
            result = Decimal(str(value))
        except InvalidOperation as exc:
            raise StrategyError(f"{name} is not a number") from exc
    else:
        raise StrategyError(f"{name} must be a number")
    if not result.is_finite():
        raise StrategyError(f"{name} must be finite")
    if positive and result <= ZERO:
        raise StrategyError(f"{name} must be greater than zero")
    if non_negative and result < ZERO:
        raise StrategyError(f"{name} must not be negative")
    return result


def parse_now(text):
    match = _NOW.fullmatch(text) if isinstance(text, str) else None
    if match is None:
        raise StrategyError("time must be UTC ISO 8601 ending in Z")
    try:
        naive = datetime.fromisoformat(f"{match['day']}T{match['clock']}")
    except ValueError as exc:
        raise StrategyError("time is not a valid date and time") from exc
    return naive.replace(tzinfo=timezone.utc)


def format_time(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def plus_seconds(moment, seconds):
    return moment + timedelta(seconds=seconds)


def _nth_sunday(year, month, index):
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (index - 1))


def _utc_offset_hours(moment, zone):
    if zone != "America/New_York":
        raise StrategyError(f"unsupported market_timezone {zone}")
    begins = _nth_sunday(moment.year, 3, 2)
    ends = _nth_sunday(moment.year, 11, 1)
    start = datetime(begins.year, begins.month, begins.day, 7, tzinfo=timezone.utc)
    end = datetime(ends.year, ends.month, ends.day, 6, tzinfo=timezone.utc)
    return -4 if start <= moment < end else -5


def market_time(moment, config):
    """Return ``moment`` as a naive date and time in the market time zone."""
    zone = field(config, "market_timezone", "config")
    shifted = moment + timedelta(hours=_utc_offset_hours(moment, zone))
    return shifted.replace(tzinfo=None)


def trade_date_of(moment, config):
    return market_time(moment, config).date().isoformat()


def clock_minutes(text, name):
    match = _CLOCK.fullmatch(text) if isinstance(text, str) else None
    if match is None or int(match["hour"]) > 23 or int(match["minute"]) > 59:
        raise StrategyError(f"{name} must be HH:MM")
    return int(match["hour"]) * 60 + int(match["minute"])


def session_status(calendar, trade_date):
    for day in field(calendar, "days", "calendar"):
        if mapping(day, "calendar.days[]").get("date") == trade_date:
            return field(day, "status", "calendar.days[]")
    return field(calendar, "default_status", "calendar")


def quote_mode_of(operator):
    mode = field(operator, "quote_mode", "operator")
    if mode not in QUOTE_MODES:
        raise StrategyError("operator.quote_mode must be one of: " + ", ".join(QUOTE_MODES))
    return mode


def redteam_mode_of(operator):
    mode = field(operator, "redteam_mode", "operator")
    if mode not in REDTEAM_MODES:
        raise StrategyError(
            "operator.redteam_mode must be one of: " + ", ".join(REDTEAM_MODES)
        )
    return mode


def enabled_symbols(universe):
    """Return ``[(symbol, group)]`` for enabled symbols, in file order."""
    groups = mapping(field(universe, "groups", "universe"), "universe.groups")
    result = []
    for row in field(universe, "symbols", "universe"):
        symbol = field(row, "symbol", "universe.symbols[]")
        group = field(row, "group", "universe.symbols[]")
        if group not in groups:
            raise StrategyError(f"universe group {group} is not defined")
        if field(row, "enabled", "universe.symbols[]") is True:
            result.append((symbol, group))
    return result


def quote_of(snapshot, symbol):
    for quote in field(snapshot, "quotes", "market snapshot"):
        if mapping(quote, "quote").get("symbol") == symbol:
            return quote
    return None


def quote_values(quote, quote_mode):
    """Return the prices of one quote as decimals; raise if any is unusable."""
    values = {
        name: number(quote.get(name), f"quote.{name}", positive=True)
        for name in ("last", "open", "prev_close")
    }
    if quote_mode == "LAST_ONLY":
        values["bid"] = values["last"]
        values["ask"] = values["last"]
        return values
    values["bid"] = number(quote.get("bid"), "quote.bid", positive=True)
    values["ask"] = number(quote.get("ask"), "quote.ask", positive=True)
    if not values["bid"] < values["ask"]:
        raise StrategyError("quote.bid must be below quote.ask")
    return values


def _names(entry, symbol):
    pattern = r"(?<![A-Za-z0-9.])" + re.escape(symbol) + r"(?![A-Za-z0-9])"
    return re.search(pattern, entry) is not None


def flagged(snapshot, symbol, symbols):
    """True if the snapshot marks ``symbol`` as anomalous or disagreeing."""
    checks = snapshot.get("checks") or {}
    for entry in checks.get("anomalies") or []:
        entry = str(entry)
        if _names(entry, symbol) or not any(_names(entry, other) for other in symbols):
            return True
    agreement = snapshot.get("agreement") or {}
    return symbol in (agreement.get("disagreeing_symbols") or [])


def usable_quote(snapshot, symbol, quote_mode, symbols):
    """Return the quote's prices, or ``None`` when the quote must not be used."""
    quote = quote_of(snapshot, symbol)
    if quote is None or flagged(snapshot, symbol, symbols):
        return None
    try:
        return quote_values(quote, quote_mode)
    except StrategyError:
        return None


def regime_of(values):
    """STR-09 and G07."""
    last, opened, previous = values["last"], values["open"], values["prev_close"]
    if last > opened and last > previous:
        return "SUNNY"
    if last < opened and last < previous:
        return "RAINY"
    return "CLOUDY"


def valid_range(opening_range, symbol, trade_date):
    """G08: the symbol's range for this trade date, or ``None``."""
    if not isinstance(opening_range, dict) or opening_range.get("trade_date") != trade_date:
        return None
    for row in opening_range.get("ranges") or []:
        if not isinstance(row, dict) or row.get("symbol") != symbol:
            continue
        if row.get("valid") is not True:
            return None
        try:
            high = number(row.get("or_high"), "or_high", positive=True)
            low = number(row.get("or_low"), "or_low", positive=True)
        except StrategyError:
            return None
        if high <= low:
            return None
        return {"or_high": high, "or_low": low, "or_mid": (high + low) / TWO}
    return None


def is_breakout(values, opening):
    return values["last"] > opening["or_high"]


def is_not_extended(values, opening, config):
    chase = number(field(config, "max_chase_pct", "config"), "config.max_chase_pct",
                   non_negative=True)
    return values["ask"] <= opening["or_high"] * (ONE + chase)


def ret_from_open(values):
    return values["last"] / values["open"] - ONE


def strategy_rules(*, snapshot, opening_range, symbol, trade_date, config, operator,
                   universe):
    """Evaluate G07 to G10 for one symbol; return ``{rule: (passed, detail)}``."""
    quote_mode = quote_mode_of(operator)
    symbols = [name for name, _ in enabled_symbols(universe)]
    regime_symbol = field(universe, "regime_symbol", "universe")
    regime_values = usable_quote(snapshot, regime_symbol, quote_mode, symbols)
    regime = regime_of(regime_values) if regime_values else None
    values = usable_quote(snapshot, symbol, quote_mode, symbols)
    opening = valid_range(opening_range, symbol, trade_date)

    results = {
        "G07": (regime == "SUNNY", f"regime {regime or 'unavailable'}"),
        "G08": (opening is not None, "no valid opening range"),
    }
    if values is None or opening is None:
        results["G09"] = (False, "breakout cannot be evaluated")
        results["G10"] = (
            (False, "no usable quote") if values is None
            else (ret_from_open(values) > ZERO, "return from open is not positive")
        )
        return results
    broke = is_breakout(values, opening)
    near = is_not_extended(values, opening, config)
    results["G09"] = (
        broke and near,
        "last is not above or_high" if not broke else "ask is beyond the chase limit",
    )
    results["G10"] = (ret_from_open(values) > ZERO, "return from open is not positive")
    return results


def _sequence(symbol, trade_date, intent_ids):
    prefix = f"{trade_date}-{symbol}-BUY-"
    return sum(1 for item in intent_ids if str(item).startswith(prefix)) + 1


def _symbols_in(rows):
    return {row.get("symbol") for row in rows if isinstance(row, dict)}


def evaluate(*, now_text, config, operator, universe, market_snapshot, opening_range,
             positions, open_orders, orders_today):
    """Return ``(regime, candidates)`` documents (PRD Section 11)."""
    moment = parse_now(now_text)
    trade_date = trade_date_of(moment, config)
    quote_mode = quote_mode_of(operator)
    listed = enabled_symbols(universe)
    symbols = [name for name, _ in listed]
    regime_symbol = field(universe, "regime_symbol", "universe")

    if field(orders_today, "trade_date", "orders_today") != trade_date:
        raise StrategyError("state/orders_today.json is for another trade date")
    traded = set(field(orders_today, "symbols_traded_today", "orders_today"))
    intent_ids = list(field(orders_today, "intent_ids", "orders_today"))
    held = _symbols_in(field(positions, "positions", "positions"))
    working = _symbols_in(field(open_orders, "orders", "open_orders"))

    regime_values = usable_quote(market_snapshot, regime_symbol, quote_mode, symbols)
    if regime_values is None:
        raise StrategyError(f"no usable quote for {regime_symbol}")
    regime = regime_of(regime_values)

    rows = []
    for position, (symbol, group) in enumerate(listed):
        values = usable_quote(market_snapshot, symbol, quote_mode, symbols)
        opening = valid_range(opening_range, symbol, trade_date)
        ready = values is not None and opening is not None
        gain = ret_from_open(values) if values is not None else None
        checks = {
            "has_range": opening is not None,
            "quote_ok": values is not None,
            "breakout": ready and is_breakout(values, opening),
            "not_extended": ready and is_not_extended(values, opening, config),
            "positive": gain is not None and gain > ZERO,
            "available": symbol not in traded and symbol not in held
            and symbol not in working,
        }
        sequence = _sequence(symbol, trade_date, intent_ids)
        rows.append({
            "candidate_id": f"{trade_date}-{symbol}-{sequence}",
            "intent_id": f"{trade_date}-{symbol}-BUY-{sequence}",
            "symbol": symbol,
            "group": group,
            "order": 0,
            "last": values["last"] if values else None,
            "ask": values["ask"] if values else None,
            "open": values["open"] if values else None,
            "or_high": opening["or_high"] if opening else None,
            "or_mid": opening["or_mid"] if opening else None,
            "ret_from_open": gain,
            "checks": {name: bool(checks[name]) for name in CHECKS},
            "qualifies": regime == "SUNNY" and all(checks.values()),
            "_position": position,
        })

    ranked = sorted(
        (row for row in rows if row["qualifies"]),
        key=lambda row: (-row["ret_from_open"], row["_position"]),
    )
    for rank, row in enumerate(ranked, start=1):
        row["order"] = rank
    ordered = ranked + [row for row in rows if not row["qualifies"]]
    for row in ordered:
        del row["_position"]

    regime_doc = {
        "now": now_text,
        "symbol": regime_symbol,
        "last": regime_values["last"],
        "open": regime_values["open"],
        "prev_close": regime_values["prev_close"],
        "regime": regime,
    }
    candidates_doc = {"now": now_text, "regime": regime, "candidates": ordered}
    return regime_doc, candidates_doc


def redteam_input(*, now_text, candidates_doc, positions, context):
    """The Red Team's only input file (PRD Section 9.5)."""
    return {
        "now": now_text,
        "regime": candidates_doc["regime"],
        "candidates": [row for row in candidates_doc["candidates"] if row["qualifies"]],
        "held_symbols": sorted(
            symbol for symbol in _symbols_in(positions.get("positions") or []) if symbol
        ),
        "context": context,
    }


def log_entries(*, now_text, run, candidates_doc):
    """Decision-log lines for this stage (PRD OBS-01)."""
    common = {
        "now": now_text,
        "run_id": field(run, "run_id", "run"),
        "job": field(run, "job", "run"),
        "actor": ACTOR,
    }
    regime = candidates_doc["regime"]
    if regime != "SUNNY":
        return [dict(common, stage="regime", decision="NO_ENTRY",
                     reason_code="NO_ENTRY_REGIME", detail=f"regime {regime}")]
    qualifying = [row for row in candidates_doc["candidates"] if row["qualifies"]]
    if not qualifying:
        return [dict(common, stage="candidates", decision="NO_ENTRY",
                     reason_code="NO_QUALIFYING_CANDIDATE", detail="regime SUNNY")]
    return [
        dict(common, stage="candidates", decision="CANDIDATE", reason_code="CANDIDATE",
             symbol=row["symbol"], candidate_id=row["candidate_id"],
             detail=f"order {row['order']} ret_from_open {row['ret_from_open']:.6f}")
        for row in qualifying
    ]


def main(argv=None):
    parser = argparse.ArgumentParser(description="Regime and candidates (PRD 6.4-6.6).")
    parser.add_argument("--run-dir", required=True, help="run directory")
    parser.add_argument("--now", required=True, help="UTC time, ISO 8601 ending in Z")
    parser.add_argument("--data-dir", default="data", help="data directory")
    parser.add_argument("--state-dir", default="state", help="state directory")
    parser.add_argument("--log", default=os.path.join("logs", "decisions.jsonl"),
                        help="decision log")

    try:
        args = parser.parse_args(argv)
        run_dir = args.run_dir
        day_dir = os.path.dirname(os.path.abspath(run_dir))
        config = load_json(os.path.join(args.data_dir, "config.json"))
        operator = load_json(os.path.join(args.data_dir, "operator.json"))
        universe = load_json(os.path.join(args.data_dir, "universe.json"))
        positions = load_json(os.path.join(args.state_dir, "positions.json"))
        regime_doc, candidates_doc = evaluate(
            now_text=args.now,
            config=config,
            operator=operator,
            universe=universe,
            market_snapshot=load_json(os.path.join(run_dir, "market_snapshot.json")),
            opening_range=load_json(os.path.join(day_dir, "opening_range.json")),
            positions=positions,
            open_orders=load_json(os.path.join(args.state_dir, "open_orders.json")),
            orders_today=load_json(os.path.join(args.state_dir, "orders_today.json")),
        )
        entries = []
        run_path = os.path.join(run_dir, "run.json")
        if os.path.exists(run_path):
            entries = log_entries(now_text=args.now, run=load_json(run_path),
                                  candidates_doc=candidates_doc)
            for entry in entries:
                decision_log.make_entry(**entry)
        briefing = None
        if redteam_mode_of(operator) != "OFF":
            context_path = os.path.join(day_dir, "context.json")
            context = load_json(context_path) if os.path.exists(context_path) else None
            briefing = redteam_input(now_text=args.now, candidates_doc=candidates_doc,
                                     positions=positions, context=context)

        write_json(os.path.join(run_dir, "regime.json"), regime_doc)
        write_json(os.path.join(run_dir, "candidates.json"), candidates_doc)
        if briefing is not None:
            write_json(os.path.join(run_dir, "redteam_input.json"), briefing)
        for entry in entries:
            decision_log.append(args.log, **entry)
    except (StrategyError, OSError, ValueError) as exc:
        print(f"strategy_orb: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
