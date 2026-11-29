#!/usr/bin/env python3
"""Desk v2 guard: hard limits, mechanical backstops and records.

The Desk Chief (an LLM agent) decides what to trade. This script decides
nothing about the market: it checks the agent's plan (or the Risk Manager's
command, ``"source": "HUMAN"``) against the limits, adds the sells no plan can
switch off, and writes the exact tool arguments of every order that may be
placed. Standard library only, no network. ``--now`` is injected; the wall
clock is read for one thing only, the placement lock.

Commands (every one takes ``--now <UTC ISO 8601 Z>``)::

    begin   [--source AGENT|HUMAN] [--rehearsal] [--root /data/drive/v1]
            makes the run folder, prints ``RUN <path>`` and ``V2 CAPTURES`` or
            ``V2 SKIP <reason>``; writes a preliminary status.txt
    state   --run <path>     prints the briefing from the captures
    check   --run <path> [--plan <path>]   writes approved.json / actions.json
    placed  --run <path>     releases the placement lock (after the order calls)
    verify  --run <path>     compares the broker with approved.json, writes
                             verify.json and the final status.txt

Captures, one file per tool call, in ``<run>/captures`` (``<run>/after`` for
verify), in the formats of the V1 procedure::

    account.json    {"account_id", "trade_env"}
    cash.json       {"balance", "mv", "total_asset"}
    positions.json  {"positions": [{"code", "qty", "buy_avg_price", "cur_price"}]}
    orders.json     {"orders": [{"order_id", "code", "order_side", "qty", "price",
                                 "status", "cum_qty", "avg_fill_price",
                                 "create_time", "text"}]}
    quotes*.json    {"quotes": [{"symbol", "bid", "ask", "last", "open",
                                 "prev_close", "update_time", "sec_status",
                                 "suspension", "market_cap"}]}

Every ``quotes*.json`` file of the folder is read; for a symbol quoted more
than once the row with the newest ``update_time`` is used.

Plan (``<run>/plan.json``)::

    {"source": "AGENT",
     "view": "one line on the market",
     "journal": ["3 to 6 lines for the next fire"],
     "actions": [
       {"action": "SELL", "symbol": "US.AMZN", "qty": "ALL", "limit": "MKT", "reason": "..."},
       {"action": "BUY",  "symbol": "US.NVDA", "pct": 0.20, "limit": 154.30, "reason": "..."},
       {"action": "BUY",  "symbol": "US.SPY261119P730000", "qty": 5, "limit": "MKT", "reason": "..."},
       {"action": "TP",   "symbol": "US.NVDA", "qty": "ALL", "limit": 156.00, "reason": "..."},
       {"action": "TP",   "symbol": "US.AMZN", "limit": "AUTO"},
       {"action": "STOP", "symbol": "US.NVDA", "pct": 0.008, "reason": "..."},
       {"action": "SHORT", "symbol": "US.XYZ", "pct": 0.20, "limit": "MKT", "stop_pct": 0.01, "reason": "..."},
       {"action": "COVER", "symbol": "US.XYZ", "qty": "ALL", "limit": "MKT", "reason": "..."},
       {"action": "CANCEL", "order_id": 3299001, "reason": "..."}]}

SHORT and COVER need ``v2.short_enabled`` (else ``SHORT_OFF``); their order
sides are ``v2.short_open_side`` / ``short_cover_side``. A short is a
positions.json row with a negative qty (or ``position_side`` SHORT); a TP on
it is a resting cover below the price (AUTO: cost x (1 - k x range)).

A TP with ``"limit": "AUTO"`` rests at cost x (1 + 0.5 x the stock's mean daily
range of the last 10 sessions), read from ``captures/kline_day_<TICKER>.json``
``{"bars": [{"time_key", "high", "low", "close"}]}`` (daily bars). ``STOP``
(or ``"stop_pct"`` on a BUY) sets that position's hard stop as a fraction
below cost, anywhere up to the guard's maximum.

``limit`` is a price or ``"MKT"`` (a marketable limit the guard computes from
the bid or ask). A BUY is sized by ``qty`` (shares or contracts), ``pct`` (a
fraction of NAV) or ``usd``. HUMAN plans may also use ``FLATTEN_ALL``,
``CANCEL_ALL``, ``HOLD``, ``RELEASE``, ``PAUSE`` and ``RESUME``.

Exit codes: 0 done; 2 unusable input (the message names it); 4 another run
placed orders after this run began, or (``v2.orders_recapture``) orders.json
misses rows an earlier check of the date saw: take new captures.
"""

import argparse
import json
import os
import re
import sys
import time
import traceback
import uuid
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:  # the installed desk has it; the guard still runs without it
    import decision_log  # noqa: E402
except Exception:  # noqa: BLE001
    decision_log = None

FUTURE_QUOTE_SEC = 900  # a quote stamped after --now only means --now was taken at the start of a long fire
ZERO = Decimal(0)
ONE = Decimal(1)
CENT = Decimal("0.01")
ACCOUNT_ID = "COMP-ACCT"
MARKET = 100
LIMIT_ORDER = 1
SIDE_BUY = 1
SIDE_SELL = 2
SESSION_EXTENDED = 2  # V1 sends share orders with 2
SESSION_REGULAR = 1  # and option orders with 1
STATUS_WORKING = 2
STATUS_FILLED = 4
STATUS_CANCELLED = 5

MODE_OPEN = "OPEN"
MODE_MANAGE = "MANAGE_ONLY"
MODE_FLATTEN = "FLATTEN"
MODE_DAY_STOP = "DAY_STOP"
MODE_CLOSED = "CLOSED"

SOURCE_AGENT = "AGENT"
SOURCE_HUMAN = "HUMAN"

DEFAULTS = {
    "account_id": ACCOUNT_ID,
    # competition rules
    "max_stock_weight_pct": "0.40",
    "initial_assets_usd": "100000",  # the 40% is of min(NAV, the initial assets)
    "price_floor": "1.00",
    "min_market_cap_usd": "500000000",
    "competition_max_orders_per_day": 200,
    # desk limits
    "max_stock_positions": 4,
    "max_orders_per_day": 190,
    "option_premium_per_trade_pct": "0.10",
    "option_premium_total_pct": "0.20",
    "option_max_contracts": 1000,
    # short selling: off until the practice-account probe has set the sides
    "short_enabled": False,
    # margin for stock longs: off until the Risk Manager approves it; the competition allows 50% initial margin (2x)
    "margin_enabled": False,
    "max_long_exposure_pct": "1.5",  # with margin on: held long stocks + working stock BUYs <= this x NAV
    "short_open_side": SIDE_SELL,
    "short_cover_side": SIDE_BUY,
    "max_short_exposure_pct": "0.60",
    "short_cash_buffer_pct": "0.60",  # free cash >= 60% of a new short (initial margin)
    "short_bid_floor_pct": "0.005",
    "cover_ask_buffer_pct": "0.01",
    "option_multiplier": 100,
    "option_underlyings": ["*"],
    "known_large_caps": ["US.ANT"],  # just-listed large caps: a missing/zero market cap in the quote is not a reject
    "stock_stop_overrides": {},  # symbol -> wider stock stop ceiling approved by the Risk Manager, e.g. {"US.SOXL": "0.151"}
    # symbol -> per-symbol weight cap for an ETF the organiser exempts from the 40% per-stock rule, e.g. {"US.SPY": "0.80"};
    # of min(NAV, the initial assets) like the 40%; every other symbol keeps max_stock_weight_pct
    "etf_weight_overrides": {},
    "option_max_spread_pct": "0.15",
    "day_gain_lock_pct": "0",
    # price sanity
    "stock_buy_ask_buffer_pct": "0.005",
    "stock_buy_last_band_pct": "0.02",
    "option_buy_ask_buffer_pct": "0.05",
    "stock_sell_bid_floor_pct": "0.01",
    "option_sell_bid_floor_pct": "0.15",
    "quote_max_age_sec": 120,
    "market_buy_buffer_pct": "0.001",
    "option_tick_below_3": "0.05",
    "option_tick_from_3": "0.10",
    "fee_reserve_usd": "25",
    # session, New York time, FULL day; a HALF day is shifted earlier
    "open": "09:30",
    "entry_start": "09:45",
    "entry_end": "15:00",
    "zero_dte_flatten": "15:02",
    "flatten": "15:32",
    "flatten_retry": "15:47",
    "close": "16:00",
    "half_day_shift_min": 180,
    # backstops
    "day_stop_pct": "0.03",
    # total-return protect floor, of initial_assets_usd: armed once the peak NAV reaches +trigger; then DAY_STOP when the NAV
    # falls to max(+floor, peak - giveback). trigger 0 = off; giveback 0 = the fixed floor only. The peak (total-peak.json) is
    # the highest NAV that captures of two runs in a row both showed: see update_total_peak, also for the reset.
    "protect_trigger_pct": "0",
    "protect_floor_pct": "0",
    "protect_giveback_pct": "0",
    # with the floor on, one run raises the peak by at most this (of initial_assets_usd): 0 = no limit (off)
    "protect_peak_step_pct": "0",
    "stock_stop_pct": "0.015",
    "option_stop_pct": "0.40",
    "stock_exit_offset_pct": "0.003",
    "stock_exit_retry_offset_pct": "0.01",
    "option_exit_offset_pct": "0.05",
    "option_exit_retry_offset_pct": "0.15",
    # default resting take-profit (TP with "limit": "AUTO"): cost x (1 + k x mean daily range)
    "take_profit_range_k": "0.5",
    "take_profit_range_days": 10,
    # procedure
    "max_checks_per_run": 2,
    # orders.json completeness: a check whose capture has fewer of the date's orders than an earlier check saw, or no
    # row for an order working then, asks once per run for new captures (exit 4); the record is orders-seen-<date>.json
    "orders_recapture": False,
    # cash.json total_asset must be balance + mv (long-only or flat): a capture that does not add up is suspect
    "nav_sum_check": True,
    # check asks once per run for a new cash.json (exit 4) when the capture is suspect, or cannot be checked and would
    # trip a backstop; the check after it goes on with what that capture shows
    "cash_recapture": False,
    "lock_stale_sec": 180,
    "working_statuses": [STATUS_WORKING],
    "human": {
        "sender": "<slack-user>",
        "max_orders_per_day": 190,
        "stock_buy_ask_buffer_pct": "0.02",
        "stock_buy_last_band_pct": "0.05",
        "option_buy_ask_buffer_pct": "0.15",
        "stock_sell_bid_floor_pct": "0.03",
        "option_sell_bid_floor_pct": "0.30",
        "lock_wait_sec": 30,
    },
}

_DECIMAL_KEYS = {
    "max_stock_weight_pct", "price_floor", "min_market_cap_usd",
    "option_premium_per_trade_pct", "option_premium_total_pct", "option_max_spread_pct",
    "day_gain_lock_pct", "stock_buy_ask_buffer_pct", "stock_buy_last_band_pct",
    "option_buy_ask_buffer_pct", "stock_sell_bid_floor_pct", "option_sell_bid_floor_pct",
    "market_buy_buffer_pct", "option_tick_below_3", "option_tick_from_3", "fee_reserve_usd",
    "day_stop_pct", "stock_stop_pct", "option_stop_pct", "stock_exit_offset_pct",
    "stock_exit_retry_offset_pct", "option_exit_offset_pct", "option_exit_retry_offset_pct",
    "take_profit_range_k",
    "initial_assets_usd", "max_short_exposure_pct", "short_cash_buffer_pct", "short_bid_floor_pct", "cover_ask_buffer_pct",
    "max_long_exposure_pct", "protect_trigger_pct", "protect_floor_pct", "protect_giveback_pct", "protect_peak_step_pct",
}
_CLOCK_KEYS = ("open", "entry_start", "entry_end", "zero_dte_flatten", "flatten", "flatten_retry", "close")

_TS = re.compile(r"^(?P<day>\d{4}-\d{2}-\d{2})T(?P<clock>\d{2}:\d{2}:\d{2})Z$")
_SYMBOL = re.compile(r"^US\.[A-Z][A-Z0-9.]{0,9}$")
_OPTION_CODE = re.compile(r"^US\.(?P<root>[A-Z]{1,6})(?P<ymd>\d{6})(?P<right>[CP])(?P<strike>\d{1,8})$")
_CLOCK = re.compile(r"^\d{2}:\d{2}$")

PLAN_ACTIONS = ("BUY", "SELL", "TP", "CANCEL", "STOP", "SHORT", "COVER")
ENTRY_ROLES = ("BUY", "BUY-OPT", "SHORT")  # every other submit role is an exit
HUMAN_ACTIONS = ("FLATTEN_ALL", "CANCEL_ALL", "HOLD", "RELEASE", "PAUSE", "RESUME")


class GuardError(ValueError):
    """Unusable input: exit code 2."""


class Recapture(Exception):
    """Another run placed orders after this run began: exit code 4."""


# -- small helpers ------------------------------------------------------------


def _wall():
    return time.time()


def _sleep(seconds):
    time.sleep(seconds)


def _dec(value, name, *, positive=False, non_negative=False):
    if isinstance(value, bool) or value is None or value == "":
        raise GuardError(f"{name} must be a number")
    try:
        number = Decimal(str(value).replace(",", "").strip())
    except Exception as exc:  # noqa: BLE001 - Decimal raises several types
        raise GuardError(f"{name} is not a number") from exc
    if not number.is_finite():
        raise GuardError(f"{name} must be finite")
    if positive and number <= ZERO:
        raise GuardError(f"{name} must be greater than zero")
    if non_negative and number < ZERO:
        raise GuardError(f"{name} must not be negative")
    return number


def _opt_dec(value):
    try:
        number = _dec(value, "value")
    except GuardError:
        return None
    return number


def _read_json(path, name=None):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except FileNotFoundError as exc:
        raise GuardError(f"missing {name or path}") from exc
    except OSError as exc:
        raise GuardError(f"cannot read {name or path}: {exc}") from exc
    except ValueError as exc:
        raise GuardError(f"invalid JSON in {name or path}: {exc}") from exc


def _read_optional(path):
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:  # a byte-order mark from a hand edit is tolerated
            return json.load(handle)
    except (OSError, ValueError):
        return None


def _write_json(path, payload):
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    # a temp name unique per write (runs in other sandboxes can share a PID): the file is replaced whole, never mixed;
    # two runs that read, change and write one file at once still lose one update (the last writer wins)
    temp = f"{path}.{uuid.uuid4().hex}.tmp"
    try:
        with open(temp, "x", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, ensure_ascii=True, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(temp, path)
    except BaseException:
        try:
            os.remove(temp)
        except OSError:
            pass
        raise


def _write_text(path, text):
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def parse_now(text):
    match = _TS.fullmatch(text or "")
    if match is None:
        raise GuardError("now must be a UTC ISO 8601 timestamp ending in Z")
    try:
        naive = datetime.fromisoformat(f"{match['day']}T{match['clock']}")
    except ValueError as exc:
        raise GuardError("now is not a valid timestamp") from exc
    return naive.replace(tzinfo=timezone.utc)


def _nth_sunday(year, month, index):
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (index - 1))


def et_offset(dt_utc):
    """UTC-4 during US daylight saving, otherwise UTC-5 (no tzdata needed)."""
    year = dt_utc.year
    start = datetime.combine(_nth_sunday(year, 3, 2), datetime.min.time()).replace(hour=7, tzinfo=timezone.utc)
    end = datetime.combine(_nth_sunday(year, 11, 1), datetime.min.time()).replace(hour=6, tzinfo=timezone.utc)
    return -4 if start <= dt_utc < end else -5


def et_time(dt_utc):
    return (dt_utc + timedelta(hours=et_offset(dt_utc))).replace(tzinfo=None)


def symbol_key(value):
    text = str(value or "").strip().upper()
    if not text:
        return ""
    return text if "." in text else f"US.{text}"


def order_stamp(value):
    """``create_time`` as naive New York time from an epoch or an ISO string."""
    if value is None:
        return None
    text = str(value).strip()
    if text.isdigit():
        if len(text) >= 16:
            seconds = Decimal(text) / Decimal(1_000_000)
        elif len(text) >= 13:
            seconds = Decimal(text) / Decimal(1_000)
        else:
            seconds = Decimal(text)
        try:
            return et_time(datetime.fromtimestamp(float(seconds), tz=timezone.utc))
        except (OverflowError, OSError, ValueError):
            return None
    if len(text) >= 16:
        try:
            return datetime.fromisoformat(text.replace("T", " ")[:19])
        except ValueError:
            return None
    return None


def parse_option_code(value):
    """(underlying, expiry, right, strike) for ``US.SPY261118C750000``, else None."""
    match = _OPTION_CODE.fullmatch(str(value or ""))
    if match is None:
        return None
    ymd = match["ymd"]
    try:
        expiry = date(2000 + int(ymd[:2]), int(ymd[2:4]), int(ymd[4:])).isoformat()
    except ValueError:
        return None
    return "US." + match["root"], expiry, match["right"], Decimal(match["strike"]) / 1000


def is_option(code):
    return parse_option_code(code) is not None


def floor_cent(value):
    return value.quantize(CENT, rounding=ROUND_FLOOR)


def ceil_cent(value):
    return value.quantize(CENT, rounding=ROUND_CEILING)


def _minutes(text):
    hour, minute = text.split(":")[:2]
    return int(hour) * 60 + int(minute)


def _clock(minutes):
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def _fmt(value, places=2):
    if value is None:
        return "n/a"
    return f"{value:.{places}f}"


def _pct(value):
    return "n/a" if value is None else f"{value * 100:+.2f}%"


def _share(value):
    """A fraction as a percent without trailing zeros: 0.40 -> 40%, 0.825 -> 82.5%."""
    text = f"{value * 100:f}"
    return (text.rstrip("0").rstrip(".") if "." in text else text) + "%"


def side_name(side):
    return {SIDE_BUY: "BUY", SIDE_SELL: "SELL", 3: "SELL_SHORT", 4: "BUY_BACK"}.get(side, f"SIDE_{side}")


# -- settings -----------------------------------------------------------------


def load_settings(config_path=None):
    """DEFAULTS overridden by the ``v2`` block of config.json, when there is one."""
    block, problem = {}, None
    if config_path:
        document = _read_optional(config_path)
        if isinstance(document, dict) and isinstance(document.get("v2"), dict):
            block = document["v2"]
        elif (document is None and os.path.exists(config_path)) or (isinstance(document, dict) and "v2" in document):
            # unreadable, or a v2 entry that is not an object (valid JSON without any v2 entry is a V1 config: DEFAULTS)
            problem = (f"CONFIG_UNREADABLE {config_path} is not readable JSON with a v2 object: the guard runs on its DEFAULTS "
                       "(no ETF caps, no protect floor, shorts off so a held short is not managed) and refuses every new "
                       "position until it is fixed - report this line to the Risk Manager")
    merged = json.loads(json.dumps(DEFAULTS))
    for key, value in block.items():
        if key == "human" and isinstance(value, dict):
            merged["human"].update(value)
        elif key in merged:
            merged[key] = value
        else:
            raise GuardError(f"config v2.{key} is not a known setting")
    if str(merged["account_id"]) != ACCOUNT_ID:
        raise GuardError(f"config v2.account_id must be {ACCOUNT_ID}")
    settings = {"config_problem": problem}
    for key, value in merged.items():
        if key in _DECIMAL_KEYS:
            settings[key] = _dec(value, f"v2.{key}", non_negative=True)
        elif key in _CLOCK_KEYS:
            if not isinstance(value, str) or not _CLOCK.fullmatch(value):
                raise GuardError(f"config v2.{key} must be HH:MM")
            settings[key] = value
        elif key == "human":
            settings[key] = {
                name: (_dec(item, f"v2.human.{name}", non_negative=True) if name.endswith("_pct") else item)
                for name, item in value.items()
            }
        else:
            settings[key] = value
    for key in ("max_stock_positions", "max_orders_per_day", "option_max_contracts", "option_multiplier",
                "quote_max_age_sec", "half_day_shift_min", "max_checks_per_run", "lock_stale_sec",
                "competition_max_orders_per_day"):
        if isinstance(settings[key], bool) or not isinstance(settings[key], int) or settings[key] < 0:
            raise GuardError(f"config v2.{key} must be a whole number")
    if settings["max_stock_weight_pct"] > Decimal("0.40"):
        raise GuardError("config v2.max_stock_weight_pct cannot exceed the competition's 0.40")
    sides = (settings["short_open_side"], settings["short_cover_side"])
    if not isinstance(settings["short_enabled"], bool) or sides[0] == sides[1] or not all(type(s) is int and 1 <= s <= 4 for s in sides):
        raise GuardError("config v2.short_enabled must be true or false; short_open_side and short_cover_side two different codes 1-4")
    overrides = settings["stock_stop_overrides"]
    if not isinstance(overrides, dict):
        raise GuardError("config v2.stock_stop_overrides must be an object of symbol -> fraction")
    settings["stock_stop_overrides"] = {}
    for symbol, value in overrides.items():
        if not isinstance(symbol, str) or not symbol.startswith("US.") or is_option(symbol):
            raise GuardError(f"config v2.stock_stop_overrides: {symbol!r} is not a US stock symbol")
        pct = _dec(value, f"v2.stock_stop_overrides.{symbol}", positive=True)
        if pct > Decimal("0.30"):
            raise GuardError(f"config v2.stock_stop_overrides.{symbol} must be at most 0.30")
        settings["stock_stop_overrides"][symbol] = pct
    etf_caps = settings["etf_weight_overrides"]
    if not isinstance(etf_caps, dict):
        raise GuardError("config v2.etf_weight_overrides must be an object of symbol -> fraction")
    settings["etf_weight_overrides"] = {}
    for symbol, value in etf_caps.items():
        if not isinstance(symbol, str) or not symbol.startswith("US.") or is_option(symbol):
            raise GuardError(f"config v2.etf_weight_overrides: {symbol!r} is not a US ETF symbol")
        pct = _dec(value, f"v2.etf_weight_overrides.{symbol}", positive=True)
        if pct > ONE:
            raise GuardError(f"config v2.etf_weight_overrides.{symbol} must be at most 1.00")
        settings["etf_weight_overrides"][symbol] = pct
    if settings["protect_trigger_pct"] > ZERO and not settings["protect_floor_pct"] < settings["protect_trigger_pct"]:
        raise GuardError("config v2.protect_floor_pct must be below v2.protect_trigger_pct (the floor is armed when the peak reaches the trigger)")
    if not isinstance(settings["margin_enabled"], bool):
        raise GuardError("config v2.margin_enabled must be true or false")
    if not isinstance(settings["cash_recapture"], bool):
        raise GuardError("config v2.cash_recapture must be true or false")
    if not isinstance(settings["nav_sum_check"], bool):
        raise GuardError("config v2.nav_sum_check must be true or false")
    if not isinstance(settings["orders_recapture"], bool):
        raise GuardError("config v2.orders_recapture must be true or false")
    if not ZERO < settings["max_long_exposure_pct"] <= Decimal("2"):
        raise GuardError("config v2.max_long_exposure_pct must be above 0 and at most 2 (the competition's 50% initial margin)")
    if settings["max_orders_per_day"] > settings["competition_max_orders_per_day"]:
        raise GuardError("config v2.max_orders_per_day cannot exceed the competition's 200")
    order = [_minutes(settings[key]) for key in _CLOCK_KEYS]
    if order != sorted(order):
        raise GuardError("config v2 session times are out of order")
    return settings


def calendar_status(calendar_path, trade_date):
    """FULL, HALF or CLOSED. Without a calendar: weekdays FULL, 11-26 CLOSED, 11-27 HALF."""
    document = _read_optional(calendar_path) if calendar_path else None
    if isinstance(document, dict) and isinstance(document.get("days"), list):
        for day in document["days"]:
            if isinstance(day, dict) and day.get("date") == trade_date:
                return str(day.get("status", "CLOSED"))
        return str(document.get("default_status", "CLOSED"))
    if trade_date == "2026-11-26":
        return "CLOSED"
    if trade_date == "2026-11-27":
        return "HALF"
    return "FULL" if date.fromisoformat(trade_date).weekday() < 5 else "CLOSED"


def session_minutes(settings, status):
    shift = settings["half_day_shift_min"] if status == "HALF" else 0
    times = {key: _minutes(settings[key]) for key in _CLOCK_KEYS}
    for key in ("entry_end", "zero_dte_flatten", "flatten", "flatten_retry", "close"):
        times[key] -= shift
    return times


def clock_mode(now_et, status, times):
    """The mode the clock alone gives: CLOSED, FLATTEN, MANAGE_ONLY or OPEN."""
    if status not in ("FULL", "HALF"):
        return MODE_CLOSED, f"calendar {status}"
    minute = now_et.hour * 60 + now_et.minute
    if minute < times["open"] or minute >= times["close"]:
        return MODE_CLOSED, "outside the regular session"
    if minute >= times["flatten"]:
        return MODE_FLATTEN, f"flatten from {_clock(times['flatten'])} ET"
    if minute < times["entry_start"] or minute >= times["entry_end"]:
        return MODE_MANAGE, f"entries only {_clock(times['entry_start'])}-{_clock(times['entry_end'])} ET"
    return MODE_OPEN, ""


# -- run context --------------------------------------------------------------


class Run:
    """Paths and facts of one run, kept in ``<run>/run.json``."""

    def __init__(self, folder):
        self.folder = folder
        self.meta = _read_json(os.path.join(folder, "run.json"), "run.json (run `begin` first)")
        if not isinstance(self.meta, dict) or "run_id" not in self.meta:
            raise GuardError("run.json is not a v2 run file")

    def __getitem__(self, key):
        return self.meta[key]

    def get(self, key, default=None):
        return self.meta.get(key, default)

    def save(self):
        _write_json(os.path.join(self.folder, "run.json"), self.meta)

    def path(self, *names):
        return os.path.join(self.folder, *names)

    def state_path(self, name):
        return os.path.join(self.meta["state_dir"], name)


def status_line(job, run_id, cancels, submits, order_ids, verify, notes):
    ids = ",".join(str(item) for item in order_ids) if order_ids else "none"
    text = "; ".join(str(note) for note in notes if note) if not isinstance(notes, str) else notes
    text = " ".join(text.split())[:300] or "none"
    return f"job={job} run={run_id} cancels={cancels} submits={submits} order_ids={ids} verify={verify} notes={text}"


def write_status(folder, line):
    _write_text(os.path.join(folder, "status.txt"), line + "\n")


class Log:
    """Decision log lines through scripts/decision_log.py; never fatal."""

    def __init__(self, path, now_text, run_id, job, dry_run):
        self.path, self.now, self.run_id, self.job, self.dry_run = path, now_text, run_id, job, dry_run
        self.failed = 0

    def add(self, stage, decision, reason, *, symbol=None, detail=""):
        if decision_log is None or not self.path:
            return
        detail = " ".join(str(detail).split())
        if self.dry_run:
            detail = ("dry-run: " + detail).strip()
        try:
            decision_log.append(
                self.path, now=self.now, run_id=self.run_id, job=self.job, stage=stage, actor="v2_guard.py",
                decision=decision, reason_code=reason, symbol=symbol, candidate_id=None, detail=detail[:480],
            )
        except Exception:  # noqa: BLE001 - a log line never stops a fire
            self.failed += 1


# -- day file, peaks, flags, journal -------------------------------------------


def _day_path(state_dir, trade_date):
    return os.path.join(state_dir, f"day-{trade_date}.json")


def read_day(state_dir, trade_date):
    data = _read_optional(_day_path(state_dir, trade_date))
    if not isinstance(data, dict) or data.get("trade_date") != trade_date:
        return None
    start, last = _opt_dec(data.get("nav_day_start")), _opt_dec(data.get("nav_last"))
    if start is None or start <= ZERO:
        return None
    return {
        "nav_day_start": start,
        "nav_last": last if last is not None else start,
        "day_stop": data.get("day_stop") is True,
        "day_stop_reason": data.get("day_stop_reason"),
        "day_stop_since": data.get("day_stop_since"),
        "flat_at": data.get("flat_at"),
        "flat_reason": data.get("flat_reason"),
    }


def write_day(state_dir, trade_date, day, now_text):
    _write_json(
        _day_path(state_dir, trade_date),
        {
            "trade_date": trade_date,
            "nav_day_start": str(day["nav_day_start"]),
            "nav_last": str(day["nav_last"]),
            "day_stop": bool(day["day_stop"]),
            "day_stop_reason": day.get("day_stop_reason"),
            "day_stop_since": day.get("day_stop_since"),
            "flat_at": day.get("flat_at"),
            "flat_reason": day.get("flat_reason"),
            "updated_ts": now_text,
            "written_by": "v2_guard.py",
        },
    )


def capture_suspect(book):
    """Why this cash.json looks miscopied, or None.

    On this broker a long-only or flat account's total_asset is exactly balance + mv (one response): a capture
    that does not add up is suspect, one that does is not. With a short, or without mv, the sum is not tested;
    then a total_asset equal to max_power_long but not to the balance is the 11-19 slip (max_power_long typed as
    total_asset).
    """
    if book.nav_ok is True:
        return None
    if book.nav_ok is False:
        return f"cash.json total_asset {_fmt(book.nav)} is not balance + mv ({_fmt(book.nav_sum)})"
    if _power_slip(book):
        return f"cash.json total_asset {_fmt(book.nav)} equals its max_power_long and not its cash balance"
    if book.held and book.nav == book.cash:  # a copy slip repeats the number exactly
        return f"cash.json total_asset {_fmt(book.nav)} equals its cash balance while positions are held"
    return None


def _power_slip(book):
    return book.power_long is not None and book.power_long == book.nav and book.cash != book.nav


def _trip(run, day, nav, settings, now_text, log, notes, floor_only=False, first=False):
    """DAY_STOP for the date at this NAV: the day's red line, then the armed total-return protect floor. True when it trips now.

    ``floor_only``: the date has no start yet (only the floor is checked). ``first``: the date's first capture after
    an earlier date's PROTECT_FLOOR trip, where a NAV under the floor is that lock holding, not a jump within the day.
    """
    if day["day_stop"]:
        return False
    pnl = nav - day["nav_day_start"]
    if not floor_only and pnl <= -(settings["day_stop_pct"] * day["nav_day_start"]):
        day["day_stop"] = True
        day["day_stop_reason"] = "DAILY_LOSS_LIMIT"
        day["day_stop_since"] = now_text
        log.add("state", "STATE_CHANGE", "DAILY_LOSS_LIMIT", detail=f"nav {nav} nav_day_start {day['nav_day_start']} pnl {pnl}")
        return True
    protect = day.get("protect")
    if protect is None or not protect["armed"] or nav > protect["floor_nav"]:
        return False
    day["day_stop"] = True
    day["day_stop_reason"] = "PROTECT_FLOOR"
    day["day_stop_since"] = now_text
    log.add("state", "STATE_CHANGE", "PROTECT_FLOOR",
            detail=f"nav {nav} floor {protect['floor_nav']} peak {protect['peak_nav']} initial {settings['initial_assets_usd']}")
    gap = protect["floor_nav"] - nav
    if first:
        notes.append(f"PROTECT_FLOOR the NAV {_fmt(nav)} is {_fmt(gap)} under the protect floor {_fmt(protect['floor_nav'])} "
                     f"(peak {_fmt(protect['peak_nav'])}) at the date's first capture: the lock of the earlier trip holds (only the "
                     "Risk Manager releases it)")
    elif gap > settings["initial_assets_usd"] * PROTECT_GAP_PCT:
        text = (f"PROTECT_FLOOR_GAP the NAV {_fmt(nav)} is {_fmt(gap)} under the protect floor {_fmt(protect['floor_nav'])} "
                f"(peak {_fmt(protect['peak_nav'])}) at the trip, more than one fire usually moves: Risk Manager, check the peak and "
                "this capture's cash.json; if the peak is wrong, write the right {\"peak_nav\": \"<NAV>\"} into total-peak.json and "
                f"total-peak.bak.json in {run['state_dir']} and release the date (day_stop false, flat_at and flat_reason null in "
                "state-v2 and state-comp day-<date>.json)")
        notes.append(text)
        log.add("state", "ALERT", "PROTECT_FLOOR_GAP", detail=text)
    return True


def _would_trip(day, nav, settings):
    """Whether _trip would trip the date at this NAV (nothing is changed)."""
    if day["day_stop"]:
        return False
    if nav - day["nav_day_start"] <= -(settings["day_stop_pct"] * day["nav_day_start"]):
        return True
    protect = day.get("protect")
    return protect is not None and protect["armed"] and nav <= protect["floor_nav"]


def _earlier_protect_trip(run, floor_nav=None):
    """Whether an earlier date's day file shows a lock: a PROTECT_FLOOR trip, or a day stop that left the account
    (its last NAV) at or under the protect floor."""
    try:
        names = os.listdir(run["state_dir"])
    except OSError:
        return False
    for name in names:
        match = re.fullmatch(r"day-(\d{4}-\d{2}-\d{2})\.json", name)
        if match and match.group(1) < run["trade_date"]:
            day = read_day(run["state_dir"], match.group(1))
            if day is not None and day["day_stop"] and (day.get("day_stop_reason") == "PROTECT_FLOOR" or (
                    floor_nav is not None and day["nav_last"] <= floor_nav)):
                return True
    return False


def update_day(run, nav, settings, now_text, log, notes, suspect=None, trip_nav=None, peak_ok=True, trip_ok=True):
    """Record nav_day_start on the date's first capture; trip DAY_STOP; mirror to V1's folder.

    A ``suspect`` capture (Book.suspect: a cash.json that does not add up, or a known slip) moves nothing and trips
    nothing: no day start, no nav_last, no peak, no backstop (check asks once for a new cash.json, v2.cash_recapture;
    each position's own stop still works). ``peak_ok`` false: the capture is used for the day but cannot raise the
    peak (it could not be tested). ``trip_ok`` false (state, before check may ask for a new capture): the backstops
    are not tripped on this capture; a NOTE says when they would be.
    """
    trade_date = run["trade_date"]
    day = read_day(run["state_dir"], trade_date)
    known = day is not None
    if day is None:
        adopted = read_day(run["mirror_state_dir"], trade_date) if run.get("mirror_state_dir") else None
        if adopted is not None:
            day, known = adopted, True
            notes.append(f"nav_day_start {adopted['nav_day_start']} adopted from the V1 day file")
        else:
            day = {"nav_day_start": nav, "nav_last": nav, "day_stop": False, "day_stop_reason": None,
                   "day_stop_since": None, "flat_at": None, "flat_reason": None}
            if not suspect:
                log.add("state", "STATE_CHANGE", "DAY_START_RECORDED", detail=f"nav_day_start {nav}")
    if suspect:
        text = (f"PEAK_SUSPECT {suspect}: this capture moves nothing (day start, the day's last NAV, the total-return peak), "
                "trips no backstop and opens no position and no add; each position's own stop still works - take cash.json "
                "again, every number from one response")
        notes.append(text)
        log.add("state", "ALERT", "PEAK_SUSPECT", detail=text)
        peak, _ = update_total_peak(run, nav, settings, now_text, log, notes, True)
        day["protect"] = protect_floor(settings, peak)
        day["suspect"] = True  # in memory only
        if not known:
            day["unrecorded"] = True  # in memory only: the briefing prints no day stop level
        return day
    day["nav_last"] = nav
    day["peak_ok"] = peak_ok  # in memory only
    peak, before = update_total_peak(run, nav, settings, now_text, log, notes, not peak_ok)
    protect = day["protect"] = protect_floor(settings, peak)  # in memory only: the day file keeps V1's fields
    if protect is not None and protect["armed"] and not protect_floor(settings, before)["armed"]:
        text = (f"PROTECT_ARMED the total-return peak {_fmt(peak)} reached the trigger {_fmt(protect['trigger_nav'])}: the protect "
                f"floor {_fmt(protect['floor_nav'])} is armed - report this line to the Risk Manager")
        notes.append(text)
        log.add("state", "ALERT", "PROTECT_ARMED", detail=text)
    if trip_ok:
        floor_nav = day["protect"]["floor_nav"] if day.get("protect") else None
        _trip(run, day, nav, settings, now_text, log, notes, first=not known and _earlier_protect_trip(run, floor_nav))
    elif _would_trip(day, nav, settings):
        notes.append(f"BREACH_UNVERIFIED the NAV {_fmt(nav)} is at or under a backstop, but this cash.json cannot be checked "
                     "(a short held or no mv): check asks for cash.json again before the backstop trips on it")
    save_day(run, day, now_text, notes)
    return day


NAV_SUM_TOLERANCE_PCT = Decimal("0.002")  # total_asset this far from balance + mv (of total_asset) does not add up
NAV_SUM_TOLERANCE_USD = Decimal("5")
PEAK_ALERT_PCT = Decimal("0.01")  # a candidate this far (of initial_assets_usd) above the NAV that did not confirm it: ALERT
PROTECT_GAP_PCT = Decimal("0.04")  # a protect trip with the NAV this far (of initial_assets_usd) under the floor: ALERT
PEAK_JUMP_PCT = Decimal("0.02")  # a confirmed raise of the peak this far (of initial_assets_usd) in one run: ALERT


def _peak_paths(state_dir):
    return os.path.join(state_dir, "total-peak.json"), os.path.join(state_dir, "total-peak.bak.json")


def _read_peak(path):
    """A total-peak file as a dict, or None when it is missing or unreadable (a pending candidate is optional)."""
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:  # a byte-order mark from a hand edit is tolerated
            data = json.load(handle)
    except (OSError, ValueError):
        data = None
    peak = _opt_dec(data.get("peak_nav")) if isinstance(data, dict) else None
    if peak is None or peak <= ZERO:
        return None
    pending, key = _opt_dec(data.get("pending_nav")), data.get("pending_key")
    if pending is None or pending <= ZERO or not isinstance(key, str) or not key:
        pending, key = None, None
    return {"peak_nav": peak, "at": data.get("at"), "confirmed_by": data.get("confirmed_by"), "pending_nav": pending,
            "pending_key": key, "pending_run": data.get("pending_run") if key else None, "pending_at": data.get("pending_at") if key else None}


def update_total_peak(run, nav, settings, now_text, log, notes, suspect=False):
    """(peak, peak before this capture): the competition's total-return peak NAV, across dates; never fatal.

    A NAV above the peak is only a candidate until a capture of another run (another run folder) confirms it:
    the peak then rises to min(candidate, that capture's NAV); a raise of more than initial_assets_usd x
    PEAK_JUMP_PCT in one run is an ALERT PEAK_JUMP, and with v2.protect_peak_step_pct (0 = off) the raise stops
    there, the rest staying a candidate. One wrong total_asset (a typo, a stale option mark) therefore never
    raises the peak on its own; state and check of one run share one capture and never confirm each other. Two
    wrong ones in a row do, unless a capture is suspect (Book.suspect: its cash.json does not add up): a suspect
    capture never confirms a candidate or becomes one. With the floor off (v2.protect_trigger_pct 0) nothing is
    read or written: the peak counts only while the floor is on.
    The peak starts at initial_assets_usd. Every write goes to total-peak.json and then to total-peak.bak.json;
    a readable total-peak.json that the backup does not match (a hand edit, a missing or damaged backup) is
    written to both at that run. The backup is read when total-peak.json is missing or unreadable; an unreadable
    file is moved aside to total-peak.json.unreadable; these cases are an ALERT in the decision log.

    Reset by the Risk Manager (protection stays on), between two fires: write the same {"peak_nav": "<NAV>"}
    (ASCII digits, no $ or commas) into BOTH <root>/state-v2/total-peak.json and total-peak.bak.json (root
    /data/drive/v1, not the app folder), or delete both to start again from initial_assets_usd. A date that a
    wrong peak already tripped also needs "day_stop": false, "flat_at": null and "flat_reason": null in
    <root>/state-v2/day-<date>.json and <root>/state-comp/day-<date>.json.
    """
    path, backup = _peak_paths(run["state_dir"])
    key, initial = run.get("run_key") or run.folder, settings["initial_assets_usd"]
    if settings["protect_trigger_pct"] <= ZERO:
        return initial, initial
    step = initial * settings["protect_peak_step_pct"]

    def alert(code, text):
        notes.append(text)
        log.add("state", "ALERT", code, detail=text)

    data, dirty = _read_peak(path), False
    if data is not None:
        copy = _read_peak(backup)
        if copy != data:
            dirty = True  # a hand reset, or a missing, damaged or stale backup: both files get this record at this run
            if copy is None:
                alert("PEAK_BACKUP_REPAIRED", "total-peak.bak.json is missing or unreadable: it is written again from total-peak.json")
    if data is None:
        exists, data, dirty = os.path.exists(path), _read_peak(backup), True
        kept = ""
        if exists:
            try:
                os.replace(path, path + ".unreadable")
                kept = " (kept as total-peak.json.unreadable)"
            except OSError:
                pass
        if data is not None:
            text = (f"total-peak.json is {'unreadable' + kept if exists else 'missing'}: the total-return peak "
                    f"{data['peak_nav']} is taken from total-peak.bak.json")
        elif exists:
            text = (f"total-peak.json is unreadable{kept} and total-peak.bak.json is not readable: the total-return peak "
                    f"restarts at the USD {initial} start - Risk Manager: write the right peak into total-peak.json")
        else:
            text = None
            log.add("state", "STATE_CHANGE", "PEAK_STARTED", detail=f"no total-peak.json: the total-return peak starts at {initial}")
        if text:
            alert("PEAK_UNREADABLE" if exists else "PEAK_MISSING", text)
        if data is None:
            data = {"peak_nav": initial, "at": now_text, "confirmed_by": None, "pending_nav": None, "pending_key": None,
                    "pending_run": None, "pending_at": None}
    before = peak = data["peak_nav"]
    if not suspect:  # a suspect or untested capture (Book.peak_ok false) neither confirms a candidate nor becomes one
        pending = data["pending_nav"]
        if pending is not None and data["pending_key"] != key:
            confirmed = min(pending, nav)
            if confirmed > peak:
                peak = confirmed if step <= ZERO else min(confirmed, before + step)
                data.update(peak_nav=peak, at=now_text, confirmed_by=run["run_id"])
                log.add("state", "STATE_CHANGE", "PEAK_RAISED",
                        detail=f"total-return peak {before} -> {peak}: {pending} of run {data['pending_run']} confirmed by {nav}")
                if peak < confirmed:
                    alert("PEAK_JUMP", f"PEAK_JUMP the NAV {_fmt(pending)} of run {data['pending_run']}, confirmed by {_fmt(nav)}, is "
                                       f"{_fmt(confirmed - before)} over the total-return peak {_fmt(before)} in one step: the peak rises only to "
                                       f"{_fmt(peak)} (at most {_fmt(step, 0)} USD a run) - report this line to the Risk Manager")
                elif peak - before > initial * PEAK_JUMP_PCT:
                    alert("PEAK_JUMP", f"PEAK_JUMP the NAV {_fmt(pending)} of run {data['pending_run']}, confirmed by {_fmt(nav)}, raised the "
                                       f"total-return peak by {_fmt(peak - before)} in one step ({_fmt(before)} -> {_fmt(peak)}) - report this "
                                       "line to the Risk Manager")
            if pending - nav > initial * PEAK_ALERT_PCT:
                alert("PEAK_UNCONFIRMED", f"the NAV {pending} of run {data['pending_run']} was not confirmed by this capture ({nav}): "
                                          f"the total-return peak is {peak}")
        candidate = (nav, key, run["run_id"], now_text) if nav > peak else (None, None, None, None)
        if (data["pending_nav"], data["pending_key"]) != candidate[:2]:
            data.update(pending_nav=candidate[0], pending_key=candidate[1], pending_run=candidate[2], pending_at=candidate[3])
            dirty = True
    if dirty or peak != before:
        record = {"peak_nav": str(peak), "at": data["at"], "confirmed_by": data["confirmed_by"],
                  "pending_nav": str(data["pending_nav"]) if data["pending_nav"] is not None else None,
                  "pending_run": data["pending_run"], "pending_key": data["pending_key"], "pending_at": data["pending_at"],
                  "written_by": "v2_guard.py"}
        try:
            _write_json(path, record)
            _write_json(backup, record)
        except OSError as exc:
            alert("PEAK_NOT_WRITTEN", f"total-peak.json not written: {exc}")
    return peak, before


def protect_floor(settings, peak):
    """The total-return protect floor for a peak NAV, or None when v2.protect_trigger_pct is 0 (off).

    Armed once the peak reaches initial x (1 + trigger); the floor is initial x (1 + floor), raised to
    peak - initial x giveback when that is higher (giveback 0: the fixed floor only).
    """
    trigger = settings["protect_trigger_pct"]
    if trigger <= ZERO:
        return None
    base = settings["initial_assets_usd"]
    floor = base * (ONE + settings["protect_floor_pct"])
    if settings["protect_giveback_pct"] > ZERO:
        floor = max(floor, peak - base * settings["protect_giveback_pct"])
    trigger_nav = base * (ONE + trigger)
    return {"armed": peak >= trigger_nav, "floor_nav": floor, "peak_nav": peak, "trigger_nav": trigger_nav}


def save_day(run, day, now_text, notes):
    try:
        write_day(run["state_dir"], run["trade_date"], day, now_text)
    except OSError as exc:
        notes.append(f"day file not written: {exc}")
    if run.get("mirror_state_dir"):
        try:
            write_day(run["mirror_state_dir"], run["trade_date"], day, now_text)
        except OSError as exc:
            notes.append(f"V1 day file mirror not written: {exc}")


def read_flags(run):
    data = _read_optional(run.state_path(f"flags-{run['trade_date']}.json"))
    flags = {"held": {}, "no_rebuy": {}, "pause": False}
    if isinstance(data, dict):
        for key in ("held", "no_rebuy"):
            if isinstance(data.get(key), dict):
                flags[key] = dict(data[key])
        flags["pause"] = data.get("pause") is True
    return flags


def write_flags(run, flags):
    _write_json(run.state_path(f"flags-{run['trade_date']}.json"), flags)


def read_stops(run):
    data = _read_optional(run.state_path(f"stops-{run['trade_date']}.json"))
    stops = {}
    if isinstance(data, dict):
        for symbol, value in data.items():
            number = _opt_dec(value)
            if number is not None and number > ZERO:
                stops[symbol] = number
    return stops


def write_stops(run, stops):
    _write_json(run.state_path(f"stops-{run['trade_date']}.json"), {symbol: str(value) for symbol, value in stops.items()})


def stop_ceiling(symbol, settings):
    """The widest hard stop the guard allows for the symbol: options, a per-stock override, else the stock ceiling."""
    if is_option(symbol):
        return settings["option_stop_pct"]
    return settings["stock_stop_overrides"].get(symbol, settings["stock_stop_pct"])


def weight_cap(symbol, settings):
    """(fraction, room name, rule, reject code) of the symbol's cap on a stock BUY or SHORT, of min(NAV, initial assets).

    An ETF listed in v2.etf_weight_overrides has its approved cap (the organiser: the 40% rule is not for ETFs);
    every other symbol keeps max_stock_weight_pct.
    """
    pct = settings["etf_weight_overrides"].get(symbol)
    if pct is not None:
        return pct, f"{_share(pct)} ETF", f"the {_share(pct)} ETF rule", "CAP_ETF"
    pct = settings["max_stock_weight_pct"]
    return pct, _share(pct), f"the {_share(pct)} per-stock rule", "CAP_40"


def stop_for(symbol, stops, settings):
    """The position's hard stop: the agent's own, never wider than the guard's maximum."""
    ceiling = stop_ceiling(symbol, settings)
    own = stops.get(symbol)
    return min(own, ceiling) if own is not None else ceiling


def daily_range(folder, symbol, trade_date, days):
    """Mean (high - low) / close of the last ``days`` completed daily bars, or (None, reason)."""
    ticker = symbol.split(".", 1)[-1]
    document = _read_optional(os.path.join(folder, f"kline_day_{ticker}.json"))
    rows = document.get("bars") if isinstance(document, dict) else None
    if not isinstance(rows, list):
        return None, f"no daily kline capture kline_day_{ticker}.json"
    values = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        stamp = order_stamp(row.get("time_key"))
        text = str(row.get("time_key", ""))
        day = stamp.date().isoformat() if stamp is not None else text[:10]
        high, low = _opt_dec(row.get("high", row.get("high_price"))), _opt_dec(row.get("low", row.get("low_price")))
        close = _opt_dec(row.get("close", row.get("close_price"))) or low
        if day >= trade_date or high is None or low is None or not close or close <= ZERO or high < low:
            continue
        values.append((day, (high - low) / close))
    values = [value for _day, value in sorted(values)[-days:]]
    if len(values) < min(5, days):
        return None, f"kline_day_{ticker}.json has {len(values)} completed daily bars, at least {min(5, days)} needed"
    return sum(values, ZERO) / len(values), None


def journal_path(run):
    return run.state_path(f"journal-{run['trade_date']}.md")


def journal_append(run, who, lines, now_et):
    lines = [" ".join(str(line).split())[:400] for line in lines if str(line).strip()]
    if not lines:
        return
    path = journal_path(run)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as handle:
        for line in lines:
            handle.write(f"{now_et:%H:%M} {who} {line}\n")


def journal_tail(run, count=60):
    try:
        with open(journal_path(run), "r", encoding="utf-8") as handle:
            return [line.rstrip("\n") for line in handle.readlines()[-count:]]
    except OSError:
        return []


# -- orders capture completeness ----------------------------------------------------


def _orders_seen_path(run):
    return run.state_path(f"orders-seen-{run['trade_date']}.json")


def read_orders_seen(run):
    """What earlier checks of the trade date saw in orders.json: the most distinct orders and the working ones."""
    data = _read_optional(_orders_seen_path(run))
    if not isinstance(data, dict) or data.get("trade_date") != run["trade_date"]:
        return {"count": 0, "count_run": None, "working": {}}
    count, working = data.get("count"), data.get("working")
    return {"count": count if isinstance(count, int) and not isinstance(count, bool) and count > 0 else 0,
            "count_run": data.get("count_run"),
            "working": {str(key): str(value) for key, value in working.items()} if isinstance(working, dict) else {}}


def orders_gaps(book, seen):
    """Why orders.json misses rows against what earlier checks of the date saw (empty: nothing missing).

    orders.json is the last 24 hours of the broker's order list and the guard keeps the trade date's orders; an
    order never leaves that list (a filled or cancelled one keeps its row), so a capture with fewer of the date's
    orders than an earlier one, or without a row for an order that was working then, is incomplete.
    """
    ids = {order["order_id"] for order in book.orders}
    gaps = []
    if len(ids) < seen["count"]:
        gaps.append(f"orders.json has {len(ids)} of the date's orders where an earlier check ({seen['count_run']}) saw {seen['count']}")
    missing = [f"{order_id} {text}" for order_id, text in sorted(seen["working"].items()) if not order_id.isdigit() or int(order_id) not in ids]
    if missing:
        gaps.append(f"no row for order(s) working at an earlier check: {', '.join(missing)}")
    return gaps


def write_orders_seen(run, book, seen, notes):
    """Raise the date's order count to this capture's and keep its working orders; never fatal."""
    count = len({order["order_id"] for order in book.orders})
    working = {str(o["order_id"]): f"{side_name(o['side'])} {o['symbol']} {o['qty'] - o['cum_qty']} @ {_fmt(o['price'])}" for o in book.working}
    higher = count > seen["count"]
    try:
        _write_json(_orders_seen_path(run), {
            "trade_date": run["trade_date"], "count": max(count, seen["count"]),
            "count_run": run["run_id"] if higher else seen["count_run"], "working": working,
            "run_id": run["run_id"], "written_by": "v2_guard.py"})
    except OSError as exc:
        notes.append(f"orders-seen file not written: {exc}")


def record_own_orders(run, book, rows, notes):
    """verify (v2.orders_recapture): add the orders this run placed to the date's record; never fatal.

    The record is written by check, before anything is placed, so the run's own resting TP or cover would be
    unknown to the next check. The after/ capture's working orders and this run's accepted submits (an order id,
    not yet in that list) are added; an order the after/ capture shows done leaves the list; a short after/
    capture never removes an order and never lowers the count.
    """
    seen = read_orders_seen(run)
    working = dict(seen["working"])
    open_ids = {order["order_id"] for order in book.working}
    for order in book.orders:
        if order["order_id"] not in open_ids:
            working.pop(str(order["order_id"]), None)
    for order in book.working:
        working[str(order["order_id"])] = f"{side_name(order['side'])} {order['symbol']} {order['qty'] - order['cum_qty']} @ {_fmt(order['price'])}"
    for row in rows:
        if row["state"] == "NOT_FOUND" and str(row["order_id"] or "").isdigit():
            working[str(int(row["order_id"]))] = f"{row['side']} {row['symbol']} {row['qty']} @ {row['limit']}"
    count = len({order["order_id"] for order in book.orders})
    if working == seen["working"] and count <= seen["count"]:
        return
    try:
        _write_json(_orders_seen_path(run), {
            "trade_date": run["trade_date"], "count": max(count, seen["count"]),
            "count_run": run["run_id"] if count > seen["count"] else seen["count_run"], "working": working,
            "run_id": run["run_id"], "written_by": "v2_guard.py"})
    except OSError as exc:
        notes.append(f"orders-seen file not written: {exc}")


def _would_breach(run, nav, settings):
    """Which backstop this NAV would trip now (the day's red line or the armed protect floor), or None; nothing is changed."""
    day = read_day(run["state_dir"], run["trade_date"])
    if day is None and run.get("mirror_state_dir"):
        day = read_day(run["mirror_state_dir"], run["trade_date"])  # as update_day adopts it
    if day is not None and day["day_stop"]:
        return None
    if day is not None and nav - day["nav_day_start"] <= -(settings["day_stop_pct"] * day["nav_day_start"]):
        return "under the day's red line"
    if settings["protect_trigger_pct"] > ZERO:
        path, backup = _peak_paths(run["state_dir"])
        data = _read_peak(path) or _read_peak(backup)
        protect = protect_floor(settings, data["peak_nav"] if data else settings["initial_assets_usd"])
        if protect["armed"] and nav <= protect["floor_nav"]:
            return "at or under the protect floor"
    return None


def check_cash_capture(run, book, settings, log, notes):
    """v2.cash_recapture: a suspect cash.json, or one that cannot be checked and would trip a backstop, is taken again
    once per run (Recapture, exit 4). The check after it goes on with what that capture shows: a capture still suspect
    moves and trips nothing (NAV_UNVERIFIED); one that still cannot be checked trips the backstop it is under.
    """
    asked = run.get("cash_recapture")
    if asked:
        if book.suspect:
            text = (f"NAV_UNVERIFIED cash.json was taken again after: {asked}; it still looks miscopied ({book.suspect}): no "
                    "backstop uses it and no position opens this fire - report this line to the Risk Manager")
            notes.append(text)
            log.add("check", "ALERT", "NAV_UNVERIFIED", detail=text)
        else:
            notes.append(f"cash.json was taken again after: {asked}; the new capture is used")
        return
    reason = book.suspect
    if reason is None and book.nav_ok is None:
        line = _would_breach(run, book.nav, settings)
        if line:
            reason = f"cash.json cannot be checked (a short held or no mv) and its total_asset {_fmt(book.nav)} is {line}"
    if reason is None or run["rehearsal"]:
        return
    run.meta["cash_recapture"] = reason
    run.save()  # no file-time gate: the next check uses what is there (a capture still suspect trips nothing)
    log.add("check", "STATE_CHANGE", "CASH_RECAPTURE", detail=reason)
    raise Recapture(f"{reason}: take cash.json (every number from one response), positions, orders and quotes again into the "
                    "same captures folder, then run check again; the guard asks once per run")


def check_orders_capture(run, book, log, notes):
    """v2.orders_recapture: when orders.json misses rows, ask for new captures (Recapture, exit 4) once per run.

    The check after that new capture goes on with what it shows and says so in a note. A rehearsal is never asked
    (its captures cannot be taken again). Every capture checked raises the date's record.
    """
    seen = read_orders_seen(run)
    gaps, first = orders_gaps(book, seen), run.get("orders_recapture")
    if gaps and not first and not run["rehearsal"]:
        run.meta["orders_recapture"] = "; ".join(gaps)
        _need_recapture(run)
        log.add("check", "STATE_CHANGE", "ORDERS_RECAPTURE", detail=run.meta["orders_recapture"])
        raise Recapture(f"orders.json looks incomplete ({run.meta['orders_recapture']}): take cash, positions, orders "
                        "(time_end from a fresh date -u +%s, every order returned) and quotes again into the same captures "
                        "folder, then run check again; the guard asks once per run")
    if first:
        notes.append(f"orders.json was captured again after: {first}; " + (
            "the new capture still misses rows (" + "; ".join(gaps) + "): checked as captured, and a working order the "
            "guard cannot see can make the broker refuse a cover or sell" if gaps else "the new capture is complete"))
    elif gaps:
        notes.append(f"orders.json looks incomplete ({'; '.join(gaps)}): a rehearsal is checked as captured")
    if gaps:
        log.add("check", "ALERT", "ORDERS_INCOMPLETE", detail="; ".join(gaps))
    write_orders_seen(run, book, seen, notes)


# -- placement lock -------------------------------------------------------------


def _seq_path(run):
    return run.state_path("placement-seq.json")


def read_seq(run):
    data = _read_optional(_seq_path(run))
    return int(data.get("seq", 0)) if isinstance(data, dict) and isinstance(data.get("seq"), int) else 0


def bump_seq(run, why):
    seq = read_seq(run) + 1
    _write_json(_seq_path(run), {"seq": seq, "by": run["run_key"], "why": why, "epoch": _wall()})
    return seq


def _lock_path(run):
    return run.state_path("placement.lock")


def read_lock(run):
    data = _read_optional(_lock_path(run))
    return data if isinstance(data, dict) else None


def release_lock(run):
    lock = read_lock(run)
    if lock is not None and lock.get("run_key") == run["run_key"]:
        try:
            os.remove(_lock_path(run))
        except OSError:
            pass
        return True
    return False


def acquire_lock(run, settings):
    """Take the placement lock or say who holds it.

    Returns ``(True, None)`` when this run holds it, ``(False, holder)`` when a
    live run of the other kind holds it. A HUMAN run waits ``lock_wait_sec``
    for a fire to finish placing; a fire never waits. A lock older than
    ``lock_stale_sec`` is broken, and breaking it counts as a placement by
    another run (the breaker must take new captures).
    """
    path = _lock_path(run)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    wait = int(settings["human"].get("lock_wait_sec", 0)) if run["source"] == SOURCE_HUMAN else 0
    waited = 0
    for _attempt in range(200):
        try:
            handle = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            lock = read_lock(run)
            if lock is None:  # unreadable or just removed
                try:
                    os.remove(path)
                except OSError:
                    pass
                lock = {}
            if lock.get("run_key") == run["run_key"]:
                return True, None
            age = _wall() - float(lock.get("epoch", 0) or 0)
            if lock and age <= settings["lock_stale_sec"]:
                if waited < wait:
                    _sleep(1)
                    waited += 1
                    continue
                return False, lock
            if lock:
                try:
                    os.remove(path)
                except OSError:
                    pass
                bump_seq(run, "stale lock broken")
            continue
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump({"run_key": run["run_key"], "source": run["source"], "epoch": _wall()}, stream)
        return True, None
    return False, {"source": "unknown", "run_key": "unreadable lock file"}


# -- the book: captures -----------------------------------------------------------


class Book:
    """Account, positions, today's orders and quotes of one capture folder."""

    def __init__(self, folder, trade_date, now_utc, settings, need_account=True):
        self.trade_date = trade_date
        self.now_utc = now_utc
        self.settings = settings
        self.notes = []
        account_path = os.path.join(folder, "account.json")
        if need_account or os.path.exists(account_path):
            account = _read_json(account_path, "account.json")
            if not isinstance(account, dict) or str(account.get("account_id", "")).strip() != ACCOUNT_ID:
                raise GuardError(f"account.json is not account {ACCOUNT_ID}")
            if str(account.get("trade_env", "SIMULATE")).strip().upper() != "SIMULATE":
                raise GuardError("account.json trade_env is not SIMULATE")
        cash = _read_json(os.path.join(folder, "cash.json"), "cash.json")
        if not isinstance(cash, dict):
            raise GuardError("cash.json must hold an object")
        self.cash = _dec(cash.get("balance"), "cash.balance")
        self.nav = _dec(cash.get("total_asset"), "cash.total_asset", positive=True)
        # optional: the broker's long buying power (cash_info max_power_long); margin is used only when it is readable
        self.power_long = _opt_dec(cash.get("max_power_long"))
        self.mv = _opt_dec(cash.get("mv"))  # optional: the market value of the positions (cash_info mv)
        self.hold = _opt_dec(cash.get("hold"))  # optional: cash the broker holds for working orders (cash_info hold)
        if self.mv is None and settings["nav_sum_check"]:
            self.notes.append("CASH_NO_MV cash.json has no readable mv: the balance + mv test is off for this capture and it "
                              "cannot move the total-return peak (copy mv from the same response)")

        document = _read_json(os.path.join(folder, "positions.json"), "positions.json")
        rows = document.get("positions") if isinstance(document, dict) else None
        if not isinstance(rows, list):
            raise GuardError("positions.json needs a positions list")
        self.positions, self.shorts = {}, {}
        short_seen = False
        for row in rows:
            if not isinstance(row, dict):
                raise GuardError("each position must be an object")
            code = symbol_key(row.get("code") or row.get("symbol"))
            if not code:
                raise GuardError("a position has no code")
            qty = int(_dec(row.get("qty", 0), f"position {code} qty"))
            short = qty < 0 or (qty > 0 and str(row.get("position_side", "")).strip().upper() == "SHORT")
            short_seen = short_seen or short
            if short and settings["short_enabled"] and not is_option(code):
                cost = abs(_dec(row.get("buy_avg_price", row.get("cost_price", 0)), f"position {code} cost"))
                self.shorts[code] = {"symbol": code, "qty": abs(qty), "cost": cost, "cur": _opt_dec(row.get("cur_price")), "option": None}
                if cost <= ZERO:
                    self.notes.append(f"SHORT {code} has no cost price: its hard stop cannot be computed; cover it or fix the capture")
                continue
            if short:
                self.notes.append(f"SHORT POSITION {code} {qty}: not opened by this desk, close it by hand")
            if short or qty <= 0:
                continue
            cost = _dec(row.get("buy_avg_price", row.get("cost_price", 0)), f"position {code} buy_avg_price", non_negative=True)
            self.positions[code] = {"symbol": code, "qty": qty, "cost": cost, "cur": _opt_dec(row.get("cur_price")),
                                    "option": parse_option_code(code)}
        self.short_seen = short_seen

        document = _read_json(os.path.join(folder, "orders.json"), "orders.json")
        rows = document.get("orders") if isinstance(document, dict) else None
        if not isinstance(rows, list):
            raise GuardError("orders.json needs an orders list")
        self.orders = []
        for row in rows:
            order = self._order(row)
            if order["create_time"] is None or order["create_time"].date().isoformat() == trade_date:
                self.orders.append(order)
        working = set(settings["working_statuses"])
        self.working = [o for o in self.orders if o["status"] in working and o["qty"] > o["cum_qty"]]
        for order in self.orders:
            if order["status"] not in working and order["status"] not in (STATUS_FILLED, STATUS_CANCELLED):
                self.notes.append(f"order {order['order_id']} {order['symbol']} has status {order['status']} (unknown code, not treated as working)")
        self._nav_test(settings)
        self.quotes = self._quotes(folder)

    def _nav_test(self, settings):
        """nav_ok, nav_sum, suspect, trip_nav and peak_ok of this capture (see capture_suspect).

        total_asset = balance + mv for a long-only or flat account (one broker response), or balance + hold + mv when
        the broker holds cash for working BUYs (hold above 0 and at most what those BUYs cost). Not tested with a
        short held, without mv, or with v2.nav_sum_check false.
        """
        self.held = bool(self.positions) or self.short_seen
        self.nav_tolerance = max(NAV_SUM_TOLERANCE_USD, self.nav * NAV_SUM_TOLERANCE_PCT)
        if self.mv is None or self.short_seen or not settings["nav_sum_check"]:
            self.nav_ok, self.nav_sum = None, None
        else:
            sums = [self.cash + self.mv]
            buys = sum((o["qty"] - o["cum_qty"]) * o["price"] * self.multiplier(o["symbol"]) for o in self.working if o["side"] == SIDE_BUY)
            if self.hold is not None and ZERO < self.hold <= buys + self.nav_tolerance:
                sums.append(self.cash + self.hold + self.mv)
            self.nav_ok = any(abs(self.nav - value) <= self.nav_tolerance for value in sums)
            self.nav_sum = sums[0]
        self.suspect = capture_suspect(self)
        self.trip_nav = None if self.suspect else self.nav  # a suspect capture moves nothing and trips nothing
        # only a capture that adds up raises the total-return peak (with the test switched off: any capture not suspect)
        self.peak_ok = self.nav_ok is True or (not settings["nav_sum_check"] and self.suspect is None)

    @staticmethod
    def _order(row):
        if not isinstance(row, dict):
            raise GuardError("each order must be an object")
        code = symbol_key(row.get("code") or row.get("symbol"))
        if not code:
            raise GuardError("an order has no code")
        try:
            order_id = int(str(row.get("order_id")))
        except (TypeError, ValueError) as exc:
            raise GuardError(f"order for {code} has no integer order_id") from exc
        side = row.get("order_side", row.get("side"))
        return {
            "order_id": order_id,
            "symbol": code,
            "side": int(_dec(side, f"order {order_id} order_side")),
            "qty": int(_dec(row.get("qty"), f"order {order_id} qty")),
            "price": _dec(row.get("price", 0) or 0, f"order {order_id} price", non_negative=True),
            "status": int(_dec(row.get("status"), f"order {order_id} status")),
            "cum_qty": int(_dec(row.get("cum_qty", 0) or 0, f"order {order_id} cum_qty")),
            "avg_fill_price": _dec(row.get("avg_fill_price", 0) or 0, f"order {order_id} avg_fill_price", non_negative=True),
            "text": str(row.get("text") or "").strip(),
            "create_time": order_stamp(row.get("create_time")),
        }

    def _quotes(self, folder):
        quotes = {}
        try:
            names = sorted(name for name in os.listdir(folder) if name.startswith("quotes") and name.endswith(".json"))
        except OSError:
            names = []
        for name in names:
            document = _read_optional(os.path.join(folder, name))
            rows = document.get("quotes") if isinstance(document, dict) else None
            if not isinstance(rows, list):
                self.notes.append(f"{name} is not a quotes capture and was ignored")
                continue
            for row in rows:
                if not isinstance(row, dict):
                    continue
                symbol = symbol_key(row.get("symbol") or row.get("code"))
                if not symbol:
                    continue
                quote = self._quote(row, symbol)
                old = quotes.get(symbol)
                if old is None or (quote["update_time"] or 0) >= (old["update_time"] or 0):
                    quotes[symbol] = quote
        return quotes

    @staticmethod
    def _quote(row, symbol):
        def field(*names):
            for name in names:
                if row.get(name) not in (None, ""):
                    return row.get(name)
            return None

        stamp = field("update_time")
        try:
            stamp = int(Decimal(str(stamp))) if stamp is not None else None
        except Exception:  # noqa: BLE001
            stamp = None
        return {
            "symbol": symbol,
            "bid": _opt_dec(field("bid", "bid_price")),
            "ask": _opt_dec(field("ask", "ask_price")),
            "last": _opt_dec(field("last", "last_price")),
            "open": _opt_dec(field("open", "open_price")),
            "prev_close": _opt_dec(field("prev_close", "prev_close_price")),
            "market_cap": _opt_dec(field("market_cap", "total_market_val")),
            "update_time": stamp,
            "sec_status": field("sec_status"),
            "suspension": field("suspension"),
        }

    # -- views --

    def quote_age(self, symbol):
        quote = self.quotes.get(symbol)
        if quote is None or quote["update_time"] is None:
            return None
        return self.now_utc.timestamp() - quote["update_time"] / 1000

    def fresh(self, symbol):
        """A usable two-sided quote no older (or newer) than quote_max_age_sec."""
        quote = self.quotes.get(symbol)
        age = self.quote_age(symbol)
        if quote is None or age is None or age > self.settings["quote_max_age_sec"] or age < -FUTURE_QUOTE_SEC:
            return None
        if not quote["bid"] or not quote["ask"] or quote["bid"] <= ZERO or quote["ask"] < quote["bid"]:
            return None
        return quote

    def last(self, symbol):
        quote = self.quotes.get(symbol)
        if quote is not None:
            for key in ("last", "bid"):
                if quote[key] is not None and quote[key] > ZERO:
                    return quote[key]
        position = self.positions.get(symbol) or self.shorts.get(symbol)
        return position["cur"] if position and position["cur"] and position["cur"] > ZERO else None

    def multiplier(self, symbol):
        return self.settings["option_multiplier"] if is_option(symbol) else 1

    def working_for(self, symbol, side=None):
        return [o for o in self.working if o["symbol"] == symbol and (side is None or o["side"] == side)]

    def held_since(self, symbol, now_et):
        """Minutes the position held now, long or short, has been open today, or None (not held, not opened today).

        Today's fills of the symbol are walked in create_time order with the net signed quantity (BUY and the
        short cover side add cum_qty, SELL and the short open side take it away), starting from the quantity
        carried in (the broker position less all of today's fills); the clock starts at the fill that took the
        net from flat, or from the other sign, to the sign held now. A cover is not a long entry, a partial exit
        or cover leaves the clock alone, and a position carried in that was never flat today has no clock. When
        a filled order has no create_time the walk cannot place it: the clock then starts at the first fill on
        the held side after the walk was last flat, and a note says so.
        """
        held, short = self.positions.get(symbol), self.shorts.get(symbol)
        want = held["qty"] if held else -short["qty"] if short else 0
        if not want:
            return None
        settings = self.settings  # BUY and SELL win over a short side that reuses their code
        sign = {settings["short_cover_side"]: 1, settings["short_open_side"]: -1, SIDE_BUY: 1, SIDE_SELL: -1}
        filled = [o for o in self.orders if o["symbol"] == symbol and o["cum_qty"] > 0 and o["side"] in sign]
        fills = sorted((o for o in filled if o["create_time"]), key=lambda o: (o["create_time"], o["order_id"]))
        timed = sum(sign[o["side"]] * o["cum_qty"] for o in fills)
        net = want - timed - sum(sign[o["side"]] * o["cum_qty"] for o in filled if not o["create_time"])  # carried in
        opened, since_flat = None, []
        for order in fills:
            before = net
            net += sign[order["side"]] * order["cum_qty"]
            if net == 0:
                opened, since_flat = None, []
                continue
            since_flat.append(order)
            if before * net <= 0:  # from flat or from the other sign
                opened = order["create_time"]
        if net != want:  # a filled order without create_time
            opened = min((o["create_time"] for o in since_flat if sign[o["side"]] * want > 0), default=None)
            note = (f"{symbol}: today's fills net {timed:+d} but the broker shows {want:+d}; minutes held are counted "
                    f"from the first {'BUY' if want > 0 else 'short'} fill after the last flat point")
            if opened is not None and note not in self.notes:
                self.notes.append(note)
        if opened is None:
            return None
        return max(0, int((now_et - opened).total_seconds() // 60))

    def stock_symbols(self):
        """Stocks held or with a working BUY."""
        held = {code for code, p in self.positions.items() if not p["option"]}
        return held | self.short_symbols() | {o["symbol"] for o in self.working if o["side"] == SIDE_BUY and not is_option(o["symbol"])}

    def short_opens(self, skip=()):
        """Working orders that open a short: the open side on a stock not held long."""
        side = self.settings["short_open_side"]
        return [o for o in self.working if self.settings["short_enabled"] and o["side"] == side and o["symbol"] not in self.positions
                and not is_option(o["symbol"]) and o["order_id"] not in skip]

    def short_symbols(self):
        return set(self.shorts) | {o["symbol"] for o in self.short_opens()}

    def short_exposure(self, symbol=None, skip=()):
        """USD short: held shorts at the last price plus working short opens at their limits."""
        held = sum((p["qty"] * (self.last(c) or p["cost"]) for c, p in self.shorts.items() if symbol in (None, c)), ZERO)
        return held + sum(((o["qty"] - o["cum_qty"]) * o["price"] for o in self.short_opens(skip) if symbol in (None, o["symbol"])), ZERO)

    def long_stock_exposure(self, skip=()):
        """USD long in stocks: held long stocks at the last price plus working stock BUYs that open or add longs.

        A working BUY of a symbol held short is a cover, not a long, and is left out.
        """
        held = sum((p["qty"] * (self.last(c) or p["cost"]) for c, p in self.positions.items() if not p["option"]), ZERO)
        working = sum(((o["qty"] - o["cum_qty"]) * o["price"] for o in self.working
                       if o["side"] == SIDE_BUY and not is_option(o["symbol"]) and o["symbol"] not in self.shorts
                       and o["order_id"] not in skip), ZERO)
        return held + working

    def working_option_buy_cost(self, skip=()):
        """USD premium of working option BUYs (already inside working_buy_cost once)."""
        return sum(((o["qty"] - o["cum_qty"]) * o["price"] * self.settings["option_multiplier"] for o in self.working
                    if o["side"] == SIDE_BUY and is_option(o["symbol"]) and o["order_id"] not in skip), ZERO)

    def working_buy_cost(self, skip=()):
        total = ZERO
        for order in self.working:
            if order["side"] == SIDE_BUY and order["order_id"] not in skip:
                total += (order["qty"] - order["cum_qty"]) * order["price"] * self.multiplier(order["symbol"])
        return total

    def option_premium(self, skip=()):
        """Premium at cost in held options plus working option BUYs."""
        total = ZERO
        for position in self.positions.values():
            if position["option"]:
                total += position["qty"] * position["cost"] * self.settings["option_multiplier"]
        for order in self.working:
            if order["side"] == SIDE_BUY and is_option(order["symbol"]) and order["order_id"] not in skip:
                total += (order["qty"] - order["cum_qty"]) * order["price"] * self.settings["option_multiplier"]
        return total

    def option_premium_of(self, symbol, skip=()):
        """Premium at cost in one contract: held plus working BUYs."""
        mult = self.settings["option_multiplier"]
        held = self.positions.get(symbol)
        total = held["qty"] * held["cost"] * mult if held else ZERO
        for order in self.working:
            if order["symbol"] == symbol and order["side"] == SIDE_BUY and order["order_id"] not in skip:
                total += (order["qty"] - order["cum_qty"]) * order["price"] * mult
        return total

    def gain(self, symbol):
        position = self.positions.get(symbol) or self.shorts.get(symbol)
        last = self.last(symbol)
        if position is None or last is None or position["cost"] <= ZERO:
            return None
        return last / position["cost"] - ONE if symbol in self.positions else ONE - last / position["cost"]


def update_peaks(run, book, now_text):
    path = run.state_path(f"peaks-{run['trade_date']}.json")
    data = _read_optional(path)
    peaks = data if isinstance(data, dict) else {}
    for symbol in list(peaks):
        if symbol not in book.positions and symbol not in book.shorts:
            peaks.pop(symbol)
    for symbol in [*book.positions, *book.shorts]:
        gain = book.gain(symbol)
        if gain is None:
            continue
        row = peaks.get(symbol) if isinstance(peaks.get(symbol), dict) else {}
        old = _opt_dec(row.get("peak_gain"))
        if "bench" not in row:  # the index prices when the desk first saw the position
            row["bench"] = {name: str(book.last(name)) for name in BENCHMARKS if book.last(name) is not None}
            row["first_seen"] = now_text
        if old is None or gain > old:
            row["peak_gain"], row["at"] = str(gain), now_text
        peaks[symbol] = row
    try:
        _write_json(path, peaks)
    except OSError:
        pass
    return peaks


BENCHMARKS = ("US.SPY", "US.QQQ")


# -- mode -------------------------------------------------------------------------


def resolve_mode(run, now_et, settings, day, nav, flags):
    status = run["calendar_status"]
    times = session_minutes(settings, status)
    mode, reason = clock_mode(now_et, status, times)
    if mode == MODE_CLOSED:
        return mode, reason, times
    halt = any(os.path.exists(os.path.join(folder, "HALT")) for folder in (run["state_dir"], run.get("mirror_state_dir")) if folder)
    if halt:
        return MODE_DAY_STOP, "HALT file present", times
    if day["day_stop"] and day.get("day_stop_reason") == "PROTECT_FLOOR":
        protect = day.get("protect")
        where = f" {_fmt(protect['floor_nav'])} (peak {_fmt(protect['peak_nav'])})" if protect else ""
        return MODE_DAY_STOP, f"NAV reached the total-return protect floor{where}: flat, no entries for the rest of the day", times
    if day["day_stop"]:
        return MODE_DAY_STOP, f"day P&L reached -{settings['day_stop_pct'] * 100:.1f}% of the day's opening NAV", times
    if mode == MODE_OPEN:
        if flags.get("pause"):
            return MODE_MANAGE, "paused by the Risk Manager's command", times
        gain = (nav - day["nav_day_start"]) / day["nav_day_start"]
        if settings["day_gain_lock_pct"] > ZERO and gain >= settings["day_gain_lock_pct"]:
            return MODE_MANAGE, f"day gain {gain * 100:+.2f}% is at or above the gain lock {settings['day_gain_lock_pct'] * 100:.1f}%", times
    return mode, reason, times


# -- order building -----------------------------------------------------------------


def tick(price, settings):
    return settings["option_tick_below_3"] if price < 3 else settings["option_tick_from_3"]


def tick_floor(price, settings):
    step = tick(price, settings)
    return (price / step).to_integral_value(rounding=ROUND_FLOOR) * step


def tick_ceil(price, settings):
    step = tick(price, settings)
    return (price / step).to_integral_value(rounding=ROUND_CEILING) * step


def order_params(symbol, side, qty, price, text):
    return {
        "acc_id": ACCOUNT_ID,
        "market": MARKET,
        "symbol": symbol,
        "order_type": LIMIT_ORDER,
        "order_side": side,
        "qty": str(int(qty)),
        "price": f"{price:.2f}",
        "order_trade_time_type": SESSION_REGULAR if is_option(symbol) else SESSION_EXTENDED,
        "text": text,
    }


def cancel_params(order_id):
    return {"acc_id": ACCOUNT_ID, "market": MARKET, "order_id": str(order_id)}


class Decision:
    """What one check approves, rejects and notes."""

    def __init__(self, run, book, settings, mode, mode_reason, times, now_et, flags, day, log):
        self.run, self.book, self.settings = run, book, settings
        self.mode, self.mode_reason, self.times, self.now_et = mode, mode_reason, times, now_et
        self.flags, self.day, self.log = flags, day, log
        self.human = run["source"] == SOURCE_HUMAN
        self.cancels = {}
        self.submits = []
        self.rejected = []
        self.notes = list(book.notes)
        self.overrides = []
        self.journal = []
        self.sold = {}  # symbol -> quantity of approved sells
        self.bought = {}  # symbol -> quantity of approved buys
        self.bought_value = {}  # symbol -> USD at the limits of approved stock buys
        self.flags_noted = set()  # one-time notes of this run
        self.shorted, self.covered, self.short_value = {}, {}, {}  # approved short opens / covers (qty), opens (USD)
        self.spent = ZERO
        self.option_spent = ZERO
        self.new_stocks = set()
        self.backstopped = set()
        self.counter = 0
        self.stops = read_stops(run)
        self.stops_changed = False

    # -- shared --

    def limit(self, name):
        if self.human and name in self.settings["human"]:
            return self.settings["human"][name]
        return self.settings[name]

    def _text(self, kind):
        self.counter += 1
        prefix = "V2H" if self.human else "V2"
        tag = f"{self.run['hhmm']}-{self.counter}"
        intent = f"{self.run['trade_date']}-{self.run['hhmm']}-{'H' if self.human else ''}{self.counter}"
        return f"{prefix} {kind} {tag}", intent

    def add_cancel(self, order, reason):
        if order["order_id"] in self.cancels:
            return
        self.cancels[order["order_id"]] = {
            "order_id": order["order_id"], "symbol": order["symbol"], "reason": reason,
            "tool": "sim_trade_cancel_order", "params": cancel_params(order["order_id"]),
        }
        self.log.add("check", "ENTRY_CANCELLED" if order["side"] == SIDE_BUY else "EXIT", "CANCEL", symbol=order["symbol"],
                     detail=f"cancel {order['order_id']}: {reason}")

    def add_submit(self, role, symbol, side, qty, price, reason, kind, mandatory=False, ledger=None):
        text, intent = self._text(kind)
        self.submits.append({
            "role": role, "symbol": symbol, "intent_id": intent, "text": text, "reason": reason,
            "mandatory": mandatory, "tool": "sim_trade_input_order",
            "params": order_params(symbol, side, qty, price, text),
        })
        book = ledger if ledger is not None else (self.sold if side == SIDE_SELL else self.bought)
        book[symbol] = book.get(symbol, 0) + int(qty)
        decision = "APPROVE" if role in ENTRY_ROLES else "EXIT"
        self.log.add("check", decision, role.replace("-", "_"), symbol=symbol, detail=f"{qty} @ {price:.2f}: {reason}")
        self.journal.append(f"approved {role} {symbol} {qty} @ {price:.2f} ({reason})")

    def reject(self, index, item, code, reason):
        symbol = symbol_key(item.get("symbol")) if isinstance(item, dict) and item.get("symbol") else None
        action = str(item.get("action", "?")).upper() if isinstance(item, dict) else "?"
        self.rejected.append({"index": index, "action": action, "symbol": symbol, "code": code, "reason": reason})
        self.log.add("check", "REJECT", code, symbol=symbol if symbol and len(symbol) < 40 else None, detail=f"{action}: {reason}")
        self.journal.append(f"rejected {action} {symbol or ''} {code}: {reason}")

    def override(self, text):
        if text not in self.overrides:
            self.overrides.append(text)

    def free_to_sell(self, symbol):
        position = self.book.positions.get(symbol)
        if position is None:
            return 0
        locked = sum(o["qty"] - o["cum_qty"] for o in self.book.working_for(symbol, SIDE_SELL) if o["order_id"] not in self.cancels)
        return position["qty"] - locked - self.sold.get(symbol, 0)

    def free_to_cover(self, symbol):
        locked = sum(o["qty"] - o["cum_qty"] for o in self.book.working_for(symbol, self.settings["short_cover_side"]) if o["order_id"] not in self.cancels)
        return self.book.shorts[symbol]["qty"] - locked - self.covered.get(symbol, 0)

    def orders_left(self, limit_name="max_orders_per_day"):
        return int(self.limit(limit_name)) - len(self.book.orders) - len(self.submits)

    # -- backstops --

    def _exit_price(self, symbol, retry):
        """The limit of a sell that must happen: bid less the offset, with fallbacks."""
        option = is_option(symbol)
        key = ("option" if option else "stock") + ("_exit_retry_offset_pct" if retry else "_exit_offset_pct")
        offset = self.settings[key]
        quote = self.book.quotes.get(symbol)
        base, note = None, None
        if quote is not None and quote["bid"] is not None and quote["bid"] > ZERO:
            base = quote["bid"]
            if self.book.fresh(symbol) is None:
                note = f"{symbol}: sell priced from a stale or one-sided quote"
        if base is None:
            base = self.book.last(symbol)
            note = f"{symbol}: no bid captured, sell priced from the last known price"
        if base is None or base <= ZERO:
            return None, f"{symbol}: no price at all, it cannot be sold by this run"
        raw = base * (ONE - offset)
        price = tick_floor(raw, self.settings) if option else floor_cent(raw)
        if price <= ZERO:
            price = self.settings["option_tick_below_3"] if option else CENT
        return price, note

    def force_sell(self, symbol, kind, reason):
        """Cancel every working order of the symbol and sell all of it."""
        position = self.book.positions.get(symbol)
        retry = self.mode in (MODE_FLATTEN, MODE_DAY_STOP) and (self.now_et.hour * 60 + self.now_et.minute) >= self.times["flatten_retry"]
        for order in self.book.working_for(symbol):
            if order["side"] == SIDE_SELL and " M-" in order["text"]:
                retry = True  # an earlier forced sell did not fill: go wider
            self.add_cancel(order, f"{kind}: {reason}")
        if position is None:
            return
        price, note = self._exit_price(symbol, retry)
        if note:
            self.notes.append(note)
        if price is None:
            self.log.add("check", "ALERT", "NO_PRICE", symbol=symbol, detail=note or "")
            return
        qty = position["qty"] - self.sold.get(symbol, 0)
        if qty <= 0:
            return
        self.backstopped.add(symbol)
        self.add_submit(f"M-{kind}", symbol, SIDE_SELL, qty, price, reason, f"M-{kind}", mandatory=True)

    def force_cover(self, symbol, kind, reason):
        """Cancel every working order of a short and buy all of it back at the ask plus the exit offset."""
        retry = self.mode in (MODE_FLATTEN, MODE_DAY_STOP) and (self.now_et.hour * 60 + self.now_et.minute) >= self.times["flatten_retry"]
        for order in self.book.working_for(symbol):
            retry = retry or (order["side"] == self.settings["short_cover_side"] and " M-" in order["text"])
            self.add_cancel(order, f"{kind}: {reason}")
        quote = self.book.quotes.get(symbol) or {}
        base = quote["ask"] if quote.get("ask") and quote["ask"] > ZERO else self.book.last(symbol)
        qty = self.book.shorts[symbol]["qty"] - self.covered.get(symbol, 0)
        if base is None:
            self.notes.append(f"{symbol}: no price at all, the short cannot be covered by this run")
        if base is None or qty <= 0:
            return
        if self.book.fresh(symbol) is None:
            self.notes.append(f"{symbol}: cover priced from a stale, one-sided or missing quote")
        price = ceil_cent(base * (ONE + self.settings["stock_exit_retry_offset_pct" if retry else "stock_exit_offset_pct"]))
        self.backstopped.add(symbol)
        self.add_submit(f"M-{kind}", symbol, self.settings["short_cover_side"], qty, price, reason, f"M-{kind}", mandatory=True, ledger=self.covered)

    def backstops(self):
        book, settings = self.book, self.settings
        if self.mode in (MODE_DAY_STOP, MODE_FLATTEN):
            kind = "DSTOP" if self.mode == MODE_DAY_STOP else "FLAT"
            for order in book.working:
                if order["symbol"] not in book.positions:
                    self.add_cancel(order, f"{self.mode}: {self.mode_reason}")
            for symbol in sorted(book.positions):
                self.force_sell(symbol, kind, f"{self.mode}: {self.mode_reason}")
            for symbol in sorted(book.shorts):
                self.force_cover(symbol, kind, f"{self.mode}: {self.mode_reason}")
            return
        for symbol in sorted(book.shorts):
            gain = book.gain(symbol)
            if gain is not None and gain <= -stop_for(symbol, self.stops, settings):
                self.force_cover(symbol, "STOP", f"short at {_pct(gain)} (price up from cost), hard stop -{stop_for(symbol, self.stops, settings) * 100:.2f}%")
        minute = self.now_et.hour * 60 + self.now_et.minute
        for symbol in sorted(book.positions):
            position = book.positions[symbol]
            gain = book.gain(symbol)
            if position["option"]:
                expiry = position["option"][1]
                if expiry <= self.run["trade_date"] and minute >= self.times["zero_dte_flatten"]:
                    self.force_sell(symbol, "EXP", f"expires {expiry}: sold from {_clock(self.times['zero_dte_flatten'])} ET")
                    continue
                if gain is not None and gain <= -stop_for(symbol, self.stops, settings):
                    self.force_sell(symbol, "STOP", f"option at {_pct(gain)} from its premium, hard stop -{stop_for(symbol, self.stops, settings) * 100:.0f}%")
            elif gain is not None and gain <= -stop_for(symbol, self.stops, settings):
                self.force_sell(symbol, "STOP", f"stock at {_pct(gain)} from cost, hard stop -{stop_for(symbol, self.stops, settings) * 100:.2f}%")

    # -- plan items --

    def _quote_for(self, index, item, symbol):
        quote = self.book.fresh(symbol)
        if quote is None:
            age = self.book.quote_age(symbol)
            why = "no quote captured for it" if symbol not in self.book.quotes else (
                f"quote is {age:.0f} s from the check time (limit {self.settings['quote_max_age_sec']})" if age is not None and (age > self.settings["quote_max_age_sec"] or age < -FUTURE_QUOTE_SEC)
                else "quote has no usable bid and ask")
            self.reject(index, item, "NO_FRESH_QUOTE", f"{symbol}: {why}")
        return quote

    def _limit_value(self, item):
        raw = item.get("limit", "MKT")
        if isinstance(raw, str) and raw.strip().upper() in ("MKT", "MARKET"):
            return None
        return _dec(raw, "limit", positive=True)

    def buy(self, index, item):
        symbol = symbol_key(item.get("symbol"))
        option = parse_option_code(symbol)
        if option is None and not _SYMBOL.fullmatch(symbol):
            return self.reject(index, item, "NOT_US_SYMBOL", f"{symbol or '(none)'} is not a US stock or US option code")
        if self.mode == MODE_CLOSED:
            return self.reject(index, item, "MARKET_CLOSED", self.mode_reason)
        if self.mode != MODE_OPEN:
            if not self.human:
                return self.reject(index, item, "NO_ENTRIES", f"mode {self.mode}: {self.mode_reason}")
            self.override(f"entry outside OPEN mode ({self.mode}: {self.mode_reason})")
            if self.mode in (MODE_DAY_STOP, MODE_FLATTEN):
                self.notes.append(f"{symbol}: bought in {self.mode}; the next scheduled fire sells it")
        if not self.human and self.book.suspect:
            return self.reject(index, item, "SUSPECT_CAPTURE", f"{self.book.suspect}: no new position on this capture")
        if not self.human and self.settings.get("config_problem"):
            return self.reject(index, item, "CONFIG_UNREADABLE", "config.json cannot be read: no new position until it is fixed")
        if not self.human:
            if symbol in self.flags["no_rebuy"]:
                return self.reject(index, item, "HUMAN_SOLD", f"{symbol} was sold by the Risk Manager's command today; not bought back unless he says so")
            if symbol in self.flags["held"]:
                return self.reject(index, item, "HUMAN_HELD", f"{symbol} is held on the Risk Manager's command; the desk does not add to it")
        if symbol in self.backstopped:
            return self.reject(index, item, "SUPERSEDED_BY_BACKSTOP", f"{symbol} is being sold by a backstop in this run")
        quote = self._quote_for(index, item, symbol)
        if quote is None:
            return None
        absent = option is not None and quote["sec_status"] in (None, "") and quote["suspension"] is None  # a 5-field option row, as the desk prompt lists it
        if not absent and (str(quote["sec_status"] or "").upper() != "NORMAL" or quote["suspension"] is not False):
            return self.reject(index, item, "NOT_TRADABLE", f"{symbol}: sec_status {quote['sec_status']!r}, suspension {quote['suspension']!r} (needs NORMAL and false)")
        try:
            limit = self._limit_value(item)
        except GuardError as exc:
            return self.reject(index, item, "MALFORMED", str(exc))
        if option is not None:
            return self._buy_option(index, item, symbol, option, quote, limit)
        return self._buy_stock(index, item, symbol, quote, limit)

    def _size(self, index, item, unit_cost):
        """Requested quantity from qty, pct or usd; None after a rejection."""
        given = [key for key in ("qty", "pct", "usd") if item.get(key) not in (None, "")]
        if len(given) != 1:
            self.reject(index, item, "MALFORMED", "a BUY needs exactly one of qty, pct, usd")
            return None
        try:
            if given[0] == "qty":
                qty = _dec(item["qty"], "qty", positive=True)
                if qty != qty.to_integral_value():
                    raise GuardError("qty must be a whole number")
                return int(qty)
            if given[0] == "pct":
                pct = _dec(item["pct"], "pct", positive=True)
                if pct > ONE:
                    raise GuardError("pct is a fraction of NAV, at most 1 (0.20 = 20%)")
                amount = self.book.nav * pct
            else:
                amount = _dec(item["usd"], "usd", positive=True)
        except GuardError as exc:
            self.reject(index, item, "MALFORMED", str(exc))
            return None
        return int((amount / unit_cost).to_integral_value(rounding=ROUND_FLOOR))

    def _cash_room(self):
        return self.book.cash - self.book.working_buy_cost(skip=self.cancels) - self.spent - self.settings["fee_reserve_usd"]

    def _margin_rooms(self):
        """(long_room, power_room) in USD for stock BUYs with v2.margin_enabled and a captured max_power_long.

        long_room: the desk's own cap on stock longs (held at last + working stock BUYs + this plan's stock buys).
        power_room: the broker's long buying power minus everything this desk has working or is adding; option
        premium is subtracted twice because the broker takes options at twice their value from buying power.
        """
        settings, book = self.settings, self.book
        long_room = (settings["max_long_exposure_pct"] * book.nav - book.long_stock_exposure(skip=self.cancels)
                     - sum(self.bought_value.values(), ZERO))
        power_room = (book.power_long - book.working_buy_cost(skip=self.cancels) - book.working_option_buy_cost(skip=self.cancels)
                      - self.spent - self.option_spent - settings["fee_reserve_usd"])
        return long_room, power_room

    def _clip(self, symbol, qty, room_qty, label):
        if room_qty < qty:
            self.notes.append(f"{symbol}: quantity {qty} cut to {max(room_qty, 0)} by {label}")
            return max(room_qty, 0)
        return qty

    def _market_cap_problem(self, symbol, quote):
        """(code, reason) when the market-cap rule blocks the symbol, else None.

        A symbol in v2.known_large_caps (a just-listed large company whose first
        quotes may carry no or a zero total_market_val) passes when the field is
        missing or zero; a positive value is always checked against the floor.
        """
        floor, cap = self.settings["min_market_cap_usd"], quote["market_cap"]
        known = symbol in self.settings["known_large_caps"]
        if cap is None or cap == ZERO:
            if known:
                self.notes.append(f"{symbol}: market cap {'missing' if cap is None else 'zero'} in the quote; accepted as a listed large cap (v2.known_large_caps)")
                return None
            if cap is None:
                return "NO_MARKET_CAP", f"{symbol}: the quote capture has no market_cap (total_market_val)"
        if cap < floor:
            return "MARKET_CAP", f"{symbol} market cap {cap:.0f} is under {floor:.0f} (competition rule)"
        return None

    def _buy_stock(self, index, item, symbol, quote, limit):
        settings, book = self.settings, self.book
        if symbol in book.short_symbols() or symbol in self.shorted:
            return self.reject(index, item, "LONG_SHORT_CONFLICT", f"{symbol} is held or being opened short: no long and short of one stock (COVER first)")
        last = quote["last"] if quote["last"] and quote["last"] > ZERO else quote["ask"]
        if last < settings["price_floor"]:
            return self.reject(index, item, "PRICE_FLOOR", f"{symbol} last {last} is under {settings['price_floor']} (competition rule)")
        cap_problem = self._market_cap_problem(symbol, quote)
        if cap_problem:
            return self.reject(index, item, *cap_problem)
        if limit is None:
            limit = ceil_cent(quote["ask"] * (ONE + settings["market_buy_buffer_pct"]))
        else:
            limit = floor_cent(limit)
            top = quote["ask"] * (ONE + self.limit("stock_buy_ask_buffer_pct"))
            band = self.limit("stock_buy_last_band_pct")
            if limit > top:
                return self.reject(index, item, "PRICE_BAND", f"{symbol} BUY limit {limit} is above ask {quote['ask']} +{self.limit('stock_buy_ask_buffer_pct') * 100:.1f}%")
            if abs(limit - last) > last * band:
                return self.reject(index, item, "PRICE_BAND", f"{symbol} BUY limit {limit} is more than {band * 100:.0f}% from last {last}")
        qty = self._size(index, item, limit)
        if qty is None:
            return None
        requested = qty
        if symbol not in book.stock_symbols() and symbol not in self.new_stocks:
            leaving = {code for code, p in book.positions.items()
                       if self.sold.get(code, 0) >= p["qty"] and not [o for o in book.working_for(code, SIDE_BUY) if o["order_id"] not in self.cancels]}
            slots = settings["max_stock_positions"] - len((book.stock_symbols() - leaving) | self.new_stocks)
            if slots <= 0:
                if not self.human:
                    return self.reject(index, item, "MAX_POSITIONS", f"{settings['max_stock_positions']} stock positions are held or working")
                self.override(f"position count above {settings['max_stock_positions']}")
        held = book.positions.get(symbol)
        value = (held["qty"] * last if held else ZERO)
        value += sum((o["qty"] - o["cum_qty"]) * o["price"] for o in book.working_for(symbol, SIDE_BUY) if o["order_id"] not in self.cancels)
        value += self.bought_value.get(symbol, ZERO)
        cap_pct, cap_name, cap_rule, cap_code = weight_cap(symbol, settings)
        cap_room = cap_pct * min(book.nav, settings["initial_assets_usd"]) - value
        qty = self._clip(symbol, qty, int((cap_room / limit).to_integral_value(rounding=ROUND_FLOOR)), cap_rule)
        if requested < 1:
            return self.reject(index, item, "SIZE_UNDER_ONE", f"{symbol}: the requested size is under one share at {limit}")
        margin = settings["margin_enabled"] and book.power_long is not None
        if settings["margin_enabled"] and not margin and "margin-no-power" not in self.flags_noted:
            self.flags_noted.add("margin-no-power")
            self.notes.append("MARGIN ON but cash.json has no readable max_power_long: stock BUYs are limited to free cash in this run (capture it in step 2)")
        if margin:
            long_room, power_room = self._margin_rooms()
            qty = self._clip(symbol, qty, int((long_room / limit).to_integral_value(rounding=ROUND_FLOOR)),
                             f"the margin long-exposure limit {settings['max_long_exposure_pct']}x NAV")
            qty = self._clip(symbol, qty, int((power_room / limit).to_integral_value(rounding=ROUND_FLOOR)), "the broker's buying power")
            if qty < 1:
                code = cap_code if cap_room < limit else ("LONG_EXPOSURE" if long_room < limit else "NO_BUYING_POWER")
                return self.reject(index, item, code, f"{symbol}: nothing of the requested {requested} fits ({cap_name} room {max(cap_room, ZERO):.0f} USD, "
                                   f"long-exposure room {max(long_room, ZERO):.0f} USD, buying power room {max(power_room, ZERO):.0f} USD)")
        else:
            qty = self._clip(symbol, qty, int((self._cash_room() / limit).to_integral_value(rounding=ROUND_FLOOR)), "free cash (no margin)")
            if qty < 1:
                code = cap_code if cap_room < limit else "NO_CASH"
                return self.reject(index, item, code, f"{symbol}: nothing of the requested {requested} fits ({cap_name} room {max(cap_room, ZERO):.0f} USD, free cash {max(self._cash_room(), ZERO):.0f} USD)")
        if not self._order_slot(index, item):
            return None
        self.spent += qty * limit
        self.bought_value[symbol] = self.bought_value.get(symbol, ZERO) + qty * limit
        self.new_stocks.add(symbol)
        self.add_submit("BUY", symbol, SIDE_BUY, qty, limit, str(item.get("reason", ""))[:160], "BUY")
        self._entry_stop(index, item, symbol)
        self._human_bought(symbol)
        return None

    def _buy_option(self, index, item, symbol, option, quote, limit):
        settings, book = self.settings, self.book
        underlying, expiry, _right, _strike = option
        allowed = settings["option_underlyings"]
        if "*" not in allowed and underlying not in allowed:
            return self.reject(index, item, "OPTION_UNDERLYING", f"{underlying} is not an allowed option underlying")
        if expiry < self.run["trade_date"]:
            return self.reject(index, item, "OPTION_EXPIRED", f"{symbol} expired {expiry}")
        minute = self.now_et.hour * 60 + self.now_et.minute
        if expiry == self.run["trade_date"] and minute >= self.times["zero_dte_flatten"]:
            return self.reject(index, item, "OPTION_EXPIRY_TODAY", f"{symbol} expires today and same-day contracts are sold from {_clock(self.times['zero_dte_flatten'])} ET")
        spread = (quote["ask"] - quote["bid"]) / quote["ask"]
        if spread > settings["option_max_spread_pct"]:
            if not self.human:
                return self.reject(index, item, "OPTION_SPREAD", f"{symbol} spread {spread * 100:.0f}% of the ask is above {settings['option_max_spread_pct'] * 100:.0f}%")
            self.override(f"option spread {spread * 100:.0f}% above {settings['option_max_spread_pct'] * 100:.0f}%")
        if limit is None:
            limit = tick_ceil(quote["ask"], settings)
        else:
            top = quote["ask"] * (ONE + self.limit("option_buy_ask_buffer_pct"))
            if limit > top:
                return self.reject(index, item, "PRICE_BAND", f"{symbol} BUY limit {limit} is above ask {quote['ask']} +{self.limit('option_buy_ask_buffer_pct') * 100:.0f}%")
            limit = tick_floor(limit, settings)
            if limit <= ZERO:
                return self.reject(index, item, "PRICE_BAND", f"{symbol} BUY limit rounds to zero")
        unit = limit * settings["option_multiplier"]
        qty = self._size(index, item, unit)
        if qty is None:
            return None
        requested = qty
        same = book.option_premium_of(symbol, skip=self.cancels) + self.bought.get(symbol, 0) * unit
        per_trade = int(((settings["option_premium_per_trade_pct"] * book.nav - same) / unit).to_integral_value(rounding=ROUND_FLOOR))
        total_room = settings["option_premium_total_pct"] * book.nav - book.option_premium(skip=self.cancels) - self.option_spent
        total = int((total_room / unit).to_integral_value(rounding=ROUND_FLOOR))
        for room, label in ((per_trade, f"premium per trade {settings['option_premium_per_trade_pct'] * 100:.0f}% of NAV"),
                            (total, f"total option premium {settings['option_premium_total_pct'] * 100:.0f}% of NAV"),
                            (settings["option_max_contracts"], f"the {settings['option_max_contracts']}-contract cap")):
            if qty > room:
                if self.human:
                    self.override(f"{label} (would allow {max(room, 0)}, command asks {qty})")
                else:
                    qty = self._clip(symbol, qty, room, label)
        qty = self._clip(symbol, qty, int((self._cash_room() / unit).to_integral_value(rounding=ROUND_FLOOR)), "free cash (no margin)")
        if qty < 1:
            return self.reject(index, item, "OPTION_PREMIUM" if not self.human else "NO_CASH", f"{symbol}: nothing of the requested {requested} contracts fits the premium limits and free cash")
        if not self._order_slot(index, item):
            return None
        self.spent += qty * unit
        self.option_spent += qty * unit
        self.add_submit("BUY-OPT", symbol, SIDE_BUY, qty, limit, str(item.get("reason", ""))[:160], "BUY")
        self._entry_stop(index, item, symbol)
        self._human_bought(symbol)
        return None

    def _order_slot(self, index, item):
        if self.orders_left() < 1:
            self.reject(index, item, "ORDER_COUNT", f"{len(self.book.orders)} orders today plus this run reach the limit {self.limit('max_orders_per_day')} (competition: 200)")
            return False
        return True

    def _entry_stop(self, index, item, symbol):
        rejected = len(self.rejected)
        if item.get("stop_pct") not in (None, ""):
            self.set_stop(index, item, symbol, item.get("stop_pct"))
            if len(self.rejected) == rejected:
                return
        if symbol not in self.book.positions and symbol not in self.book.shorts and symbol in self.stops:
            self.stops.pop(symbol)  # a new position starts from the guard's maximum (also when its own stop was rejected)
            self.stops_changed = True

    def _human_bought(self, symbol):
        if self.human:
            self.flags["held"][symbol] = {"at": self.run["now"], "why": "opened by command"}
            self.flags["no_rebuy"].pop(symbol, None)

    def sell(self, index, item, resting):
        symbol = symbol_key(item.get("symbol"))
        position = self.book.positions.get(symbol)
        if self.mode == MODE_CLOSED:
            return self.reject(index, item, "MARKET_CLOSED", self.mode_reason)
        if position is None:
            return self.reject(index, item, "NOT_HELD", f"{symbol or '(none)'} is not held (long only: nothing to sell)")
        if symbol in self.backstopped:
            return self.reject(index, item, "SUPERSEDED_BY_BACKSTOP", f"{symbol} is already being sold by a backstop in this run")
        if not self.human and self.mode in (MODE_DAY_STOP, MODE_FLATTEN):
            return self.reject(index, item, "GUARD_IS_SELLING", f"mode {self.mode}: the guard sells everything itself")
        if not self.human and symbol in self.flags["held"]:
            return self.reject(index, item, "HUMAN_HELD", f"{symbol} is held on the Risk Manager's command until he says release or manage; only the hard stop, DAY_STOP and the flatten sell it")
        raw_qty = item.get("qty", "ALL")
        try:
            if isinstance(raw_qty, str) and raw_qty.strip().upper() == "ALL":
                qty = None
            else:
                number = _dec(raw_qty, "qty", positive=True)
                if number != number.to_integral_value():
                    raise GuardError("qty must be a whole number or ALL")
                qty = int(number)
            auto = resting and str(item.get("limit", "AUTO")).strip().upper() == "AUTO"
            limit = None if auto else self._limit_value(item)
        except GuardError as exc:
            return self.reject(index, item, "MALFORMED", str(exc))
        if auto:
            if position["option"] is not None:
                return self.reject(index, item, "MALFORMED", "an option TP needs a limit price (AUTO is for stocks)")
            mean, why = daily_range(self.run.path("captures"), symbol, self.run["trade_date"], self.settings["take_profit_range_days"])
            if mean is None:
                return self.reject(index, item, "NO_DAILY_RANGE", f"{symbol}: {why}; capture it or give a limit")
            limit = position["cost"] * (ONE + self.settings["take_profit_range_k"] * mean)
            self.notes.append(f"{symbol}: AUTO take-profit = cost {position['cost']} x (1 + {self.settings['take_profit_range_k']} x mean daily range {mean * 100:.2f}%) = {ceil_cent(limit)}")
        if qty is not None and qty > position["qty"]:
            return self.reject(index, item, "LONG_ONLY", f"{symbol}: SELL {qty} exceeds the {position['qty']} held")
        quote = self._quote_for(index, item, symbol)
        if quote is None:
            return None
        option = position["option"] is not None
        if limit is None:
            if resting:
                return self.reject(index, item, "MALFORMED", "a TP needs a limit price")
            raw = quote["bid"] * (ONE - self.settings["option_exit_offset_pct" if option else "stock_exit_offset_pct"])
            limit = tick_floor(raw, self.settings) if option else floor_cent(raw)
        else:
            limit = tick_ceil(limit, self.settings) if option else ceil_cent(limit)
            floor = quote["bid"] * (ONE - self.limit("option_sell_bid_floor_pct" if option else "stock_sell_bid_floor_pct"))
            if limit < floor:
                return self.reject(index, item, "PRICE_BAND", f"{symbol} SELL limit {limit} is below bid {quote['bid']} -{self.limit('option_sell_bid_floor_pct' if option else 'stock_sell_bid_floor_pct') * 100:.0f}%")
            if resting and limit <= quote["bid"]:
                return self.reject(index, item, "TP_NOT_ABOVE_BID", f"{symbol} TP limit {limit} is not above bid {quote['bid']}: use SELL to sell now")
        if limit <= ZERO:
            return self.reject(index, item, "PRICE_BAND", f"{symbol} SELL limit rounds to zero")
        free = self.free_to_sell(symbol)
        want = qty if qty is not None else (free if resting and free > 0 else position["qty"] - self.sold.get(symbol, 0))
        if want > free:
            if resting:
                ids = ", ".join(str(o["order_id"]) for o in self.book.working_for(symbol, SIDE_SELL) if o["order_id"] not in self.cancels)
                return self.reject(index, item, "QTY_LOCKED", f"{symbol}: {want} asked, {max(free, 0)} free; working SELL orders hold the rest ({ids or 'none'}): put their CANCEL in the same plan")
            for order in self.book.working_for(symbol, SIDE_SELL):  # cancel-before-sell
                self.add_cancel(order, f"frees the quantity for the SELL of {symbol}")
            free = self.free_to_sell(symbol)
        if want < 1 or want > free:
            return self.reject(index, item, "LONG_ONLY", f"{symbol}: {want} asked but only {max(free, 0)} can be sold")
        if not resting and want == position["qty"]:
            for order in self.book.working_for(symbol, SIDE_BUY):
                self.add_cancel(order, f"{symbol} is being sold in full")
        if not self._order_slot(index, item):
            return None
        role = ("TP" if resting else "SELL") + ("-OPT" if option else "")
        self.add_submit(role, symbol, SIDE_SELL, want, limit, str(item.get("reason", ""))[:160], "TP" if resting else "SELL")
        if self.human and not resting:
            self.flags["held"].pop(symbol, None)
            if want == position["qty"]:
                self.flags["no_rebuy"][symbol] = {"at": self.run["now"], "why": "sold by command"}
        return None

    def set_stop(self, index, item, symbol=None, raw=None):
        """STOP action, or stop_pct on a BUY: the position's own hard stop within the maximum."""
        symbol = symbol or symbol_key(item.get("symbol"))
        ceiling = stop_ceiling(symbol, self.settings)
        try:
            pct = _dec(raw if raw is not None else item.get("pct"), "stop pct", positive=True)
        except GuardError as exc:
            return self.reject(index, item, "MALFORMED", str(exc))
        if pct > ceiling:
            return self.reject(index, item, "STOP_TOO_WIDE", f"{symbol}: stop {pct * 100:.2f}% is wider than the guard's maximum {ceiling * 100:.2f}% (a fraction: 0.01 = 1%)")
        if raw is None:
            if symbol not in self.book.positions and symbol not in self.book.shorts and not self.book.working_for(symbol, SIDE_BUY):
                return self.reject(index, item, "NOT_HELD", f"{symbol or '(none)'} is not held and has no working BUY")
            if not self.human and symbol in self.flags["held"]:
                return self.reject(index, item, "HUMAN_HELD", f"{symbol} is held on the Risk Manager's command")
        self.stops[symbol] = pct
        self.stops_changed = True
        self.journal.append(f"hard stop of {symbol} set to -{pct * 100:.2f}% from cost")
        return None

    def short(self, index, item):
        """SHORT: open or add to a short stock position (only with v2.short_enabled)."""
        settings, book = self.settings, self.book
        symbol = symbol_key(item.get("symbol"))
        if not settings["short_enabled"]:
            return self.reject(index, item, "SHORT_OFF", "short selling is switched off (v2.short_enabled false; state prints SHORTS OFF)")
        if not _SYMBOL.fullmatch(symbol):
            return self.reject(index, item, "NOT_US_SYMBOL", f"{symbol or '(none)'} is not a US stock (only stocks are shorted)")
        if self.mode != MODE_OPEN:
            return self.reject(index, item, "MARKET_CLOSED" if self.mode == MODE_CLOSED else "NO_ENTRIES", f"mode {self.mode}: {self.mode_reason}")
        if not self.human and book.suspect:
            return self.reject(index, item, "SUSPECT_CAPTURE", f"{book.suspect}: no new position on this capture")
        if not self.human and settings.get("config_problem"):
            return self.reject(index, item, "CONFIG_UNREADABLE", "config.json cannot be read: no new position until it is fixed")
        if symbol in book.positions or symbol in self.bought or symbol in self.sold or (symbol not in book.shorts and book.working_for(symbol, SIDE_BUY)):
            return self.reject(index, item, "LONG_SHORT_CONFLICT", f"{symbol} is held long, traded long in this plan or has a working BUY: no long and short of one stock")
        if symbol in self.backstopped:
            return self.reject(index, item, "SUPERSEDED_BY_BACKSTOP", f"{symbol} is being covered by a backstop in this run")
        quote = self._quote_for(index, item, symbol)
        if quote is None:
            return None
        if str(quote["sec_status"] or "").upper() != "NORMAL" or quote["suspension"] is not False:
            return self.reject(index, item, "NOT_TRADABLE", f"{symbol}: sec_status {quote['sec_status']!r}, suspension {quote['suspension']!r} (needs NORMAL and false)")
        last = quote["last"] if quote["last"] and quote["last"] > ZERO else quote["bid"]
        if last < settings["price_floor"]:
            return self.reject(index, item, "PRICE_FLOOR", f"{symbol} last {last} is under {settings['price_floor']} (competition rule)")
        cap_problem = self._market_cap_problem(symbol, quote)
        if cap_problem:
            return self.reject(index, item, *cap_problem)
        try:
            limit = self._limit_value(item)
        except GuardError as exc:
            return self.reject(index, item, "MALFORMED", str(exc))
        if limit is None:
            limit = floor_cent(quote["bid"] * (ONE - settings["market_buy_buffer_pct"]))
        else:
            limit, band = ceil_cent(limit), self.limit("stock_buy_last_band_pct")
            if limit < quote["bid"] * (ONE - settings["short_bid_floor_pct"]) or abs(limit - last) > last * band:
                return self.reject(index, item, "PRICE_BAND", f"{symbol} SHORT limit {limit} is under bid {quote['bid']} -{settings['short_bid_floor_pct'] * 100:.1f}% or more than {band * 100:.0f}% from last {last}")
        qty = self._size(index, item, limit)
        if qty is None:
            return None
        requested, symbols = qty, book.stock_symbols() | self.new_stocks
        if symbol not in symbols and len(symbols) >= settings["max_stock_positions"]:
            return self.reject(index, item, "MAX_POSITIONS", f"{settings['max_stock_positions']} stock positions (long and short) are held or working")
        cap_pct, cap_name, cap_rule, cap_code = weight_cap(symbol, settings)
        cap_room = cap_pct * min(book.nav, settings["initial_assets_usd"]) - book.short_exposure(symbol, self.cancels) - self.short_value.get(symbol, ZERO)
        total_room = settings["max_short_exposure_pct"] * book.nav - book.short_exposure(None, self.cancels) - sum(self.short_value.values(), ZERO)
        buffer = settings["short_cash_buffer_pct"]
        qty = self._clip(symbol, qty, int((cap_room / limit).to_integral_value(rounding=ROUND_FLOOR)), cap_rule)
        qty = self._clip(symbol, qty, int((total_room / limit).to_integral_value(rounding=ROUND_FLOOR)), f"total short exposure {settings['max_short_exposure_pct'] * 100:.0f}% of NAV")
        if buffer > ZERO:
            qty = self._clip(symbol, qty, int((self._cash_room() / (limit * buffer)).to_integral_value(rounding=ROUND_FLOOR)), f"free cash {buffer * 100:.0f}% of the short (initial margin)")
        if qty < 1:
            code = cap_code if cap_room < limit else ("SHORT_EXPOSURE" if total_room < limit else "NO_CASH")
            return self.reject(index, item, code, f"{symbol}: nothing of the requested {requested} fits ({cap_name} room {max(cap_room, ZERO):.0f} USD, short room {max(total_room, ZERO):.0f} USD, free cash {max(self._cash_room(), ZERO):.0f} USD)")
        if not self._order_slot(index, item):
            return None
        self.spent += qty * limit * buffer
        self.short_value[symbol] = self.short_value.get(symbol, ZERO) + qty * limit
        self.new_stocks.add(symbol)
        self.add_submit("SHORT", symbol, settings["short_open_side"], qty, limit, str(item.get("reason", ""))[:160], "SHORT", ledger=self.shorted)
        self._entry_stop(index, item, symbol)
        return None

    def cover(self, index, item, resting=False):
        """COVER (buy a short back now) or TP on a short (a resting cover below the price)."""
        settings, book = self.settings, self.book
        symbol = symbol_key(item.get("symbol"))
        position = book.shorts.get(symbol)
        if not settings["short_enabled"]:
            return self.reject(index, item, "SHORT_OFF", "short selling is switched off (v2.short_enabled false; state prints SHORTS OFF)")
        if self.mode == MODE_CLOSED:
            return self.reject(index, item, "MARKET_CLOSED", self.mode_reason)
        if position is None:
            return self.reject(index, item, "NOT_SHORT", f"{symbol or '(none)'} is not held short")
        if symbol in self.backstopped:
            return self.reject(index, item, "SUPERSEDED_BY_BACKSTOP", f"{symbol} is already being covered by a backstop in this run")
        if not self.human and self.mode in (MODE_DAY_STOP, MODE_FLATTEN):
            return self.reject(index, item, "GUARD_IS_SELLING", f"mode {self.mode}: the guard covers every short itself")
        raw_qty = item.get("qty", "ALL")
        try:
            qty = None if isinstance(raw_qty, str) and raw_qty.strip().upper() == "ALL" else _dec(raw_qty, "qty", positive=True)
            if qty is not None and qty != qty.to_integral_value():
                raise GuardError("qty must be a whole number or ALL")
            auto = resting and str(item.get("limit", "AUTO")).strip().upper() == "AUTO"
            limit = None if auto else self._limit_value(item)
        except GuardError as exc:
            return self.reject(index, item, "MALFORMED", str(exc))
        if auto:
            mean, why = daily_range(self.run.path("captures"), symbol, self.run["trade_date"], settings["take_profit_range_days"])
            if mean is None:
                return self.reject(index, item, "NO_DAILY_RANGE", f"{symbol}: {why}; capture it or give a limit")
            limit = position["cost"] * (ONE - settings["take_profit_range_k"] * mean)
            self.notes.append(f"{symbol}: AUTO take-profit of the short = cost {position['cost']} x (1 - {settings['take_profit_range_k']} x mean daily range {mean * 100:.2f}%) = {floor_cent(limit)}")
        quote = self._quote_for(index, item, symbol)
        if quote is None:
            return None
        if limit is None:
            if resting:
                return self.reject(index, item, "MALFORMED", "a TP needs a limit price")
            limit = ceil_cent(quote["ask"] * (ONE + settings["market_buy_buffer_pct"]))
        else:
            limit = floor_cent(limit)
            if limit > quote["ask"] * (ONE + settings["cover_ask_buffer_pct"]):
                return self.reject(index, item, "PRICE_BAND", f"{symbol} COVER limit {limit} is above ask {quote['ask']} +{settings['cover_ask_buffer_pct'] * 100:.0f}%")
            if resting and limit >= quote["ask"]:
                return self.reject(index, item, "TP_NOT_BELOW_ASK", f"{symbol} TP limit {limit} on a short is not below ask {quote['ask']}: use COVER to cover now")
        if limit <= ZERO:
            return self.reject(index, item, "PRICE_BAND", f"{symbol} COVER limit rounds to zero")
        side, free = settings["short_cover_side"], self.free_to_cover(symbol)
        want = int(qty) if qty is not None else (free if resting and free > 0 else position["qty"] - self.covered.get(symbol, 0))
        if want > free:
            if resting:
                return self.reject(index, item, "QTY_LOCKED", f"{symbol}: {want} asked, {max(free, 0)} free; working covers hold the rest: put their CANCEL in the same plan")
            for order in book.working_for(symbol, side):  # cancel-before-cover
                self.add_cancel(order, f"frees the quantity for the COVER of {symbol}")
            free = self.free_to_cover(symbol)
        if want < 1 or want > free:
            return self.reject(index, item, "NOT_SHORT", f"{symbol}: {want} asked but only {max(free, 0)} can be covered")
        if not resting and want == position["qty"]:
            for order in book.working_for(symbol, settings["short_open_side"]):
                self.add_cancel(order, f"{symbol} is being covered in full")
        if not self._order_slot(index, item):
            return None
        self.add_submit("TP-COVER" if resting else "COVER", symbol, side, want, limit, str(item.get("reason", ""))[:160], "TP" if resting else "COVER", ledger=self.covered)
        return None

    def cancel(self, index, item):
        try:
            order_id = int(str(item.get("order_id")))
        except (TypeError, ValueError):
            return self.reject(index, item, "MALFORMED", "CANCEL needs an integer order_id")
        order = next((o for o in self.book.working if o["order_id"] == order_id), None)
        if order is None:
            return self.reject(index, item, "NOT_WORKING", f"order {order_id} is not a working order of today")
        if not self.human and order["symbol"] in self.flags["held"]:
            return self.reject(index, item, "HUMAN_HELD", f"order {order_id} belongs to {order['symbol']}, held on the Risk Manager's command")
        self.add_cancel(order, str(item.get("reason", ""))[:160] or "plan")
        return None

    def human_special(self, index, item, action):
        symbol = symbol_key(item.get("symbol")) if item.get("symbol") else None
        if action == "CANCEL_ALL":
            for order in self.book.working:
                self.add_cancel(order, "command: cancel all orders")
        elif action == "FLATTEN_ALL":
            if self.mode == MODE_CLOSED:
                return self.reject(index, item, "MARKET_CLOSED", self.mode_reason)
            for order in self.book.working:
                self.add_cancel(order, "command: flatten everything")
            for code in sorted(self.book.positions):
                self.force_sell(code, "HFLAT", "command: flatten everything")
                self.flags["held"].pop(code, None)
                self.flags["no_rebuy"][code] = {"at": self.run["now"], "why": "flattened by command"}
            for code in sorted(self.book.shorts):
                self.force_cover(code, "HFLAT", "command: flatten everything")
        elif action == "PAUSE":
            self.flags["pause"] = True
            self.journal.append("desk paused by command: no new entries until RESUME")
        elif action == "RESUME":
            self.flags["pause"] = False
            self.journal.append("desk resumed by command")
        elif action == "HOLD":
            if symbol not in self.book.positions and not self.book.working_for(symbol, SIDE_BUY):
                return self.reject(index, item, "NOT_HELD", f"{symbol or '(none)'} is not held and has no working BUY")
            self.flags["held"][symbol] = {"at": self.run["now"], "why": str(item.get("reason", "hold by command"))[:120]}
            self.journal.append(f"{symbol} flagged human-held")
        elif action == "RELEASE":
            targets = sorted(set(self.flags["held"]) | set(self.flags["no_rebuy"])) if symbol in (None, "US.ALL") else [symbol]
            for code in targets:
                self.flags["held"].pop(code, None)
                self.flags["no_rebuy"].pop(code, None)
            self.journal.append(f"released to the desk: {', '.join(targets) or 'nothing was flagged'}")
        return None

    def apply_plan(self, plan):
        if plan is None:
            return
        actions = plan.get("actions") if isinstance(plan, dict) else None
        if not isinstance(actions, list):
            self.reject(None, {"action": "PLAN"}, "MALFORMED_PLAN", "plan.json needs an object with an actions list")
            return
        items = []
        for index, item in enumerate(actions):
            if not isinstance(item, dict) or not isinstance(item.get("action"), str):
                self.reject(index, item if isinstance(item, dict) else {}, "MALFORMED", "each action is an object with an action name")
                continue
            action = item["action"].strip().upper()
            if action == "MANAGE":
                action = "RELEASE"
            if action in ("KEEP", "WAIT", "NONE") or (action == "HOLD" and not self.human):
                self.journal.append(f"keep {symbol_key(item.get('symbol')) if item.get('symbol') else ''}: {str(item.get('reason', ''))[:160]}")
                continue
            if action in HUMAN_ACTIONS and not self.human:
                self.reject(index, item, "HUMAN_ONLY", f"{action} is a Risk Manager command")
                continue
            if action not in PLAN_ACTIONS + HUMAN_ACTIONS:
                self.reject(index, item, "MALFORMED", f"unknown action {action}")
                continue
            items.append((index, item, action))
        order = {"CANCEL": 0, "CANCEL_ALL": 0, "RELEASE": 1, "HOLD": 1, "PAUSE": 1, "RESUME": 1, "STOP": 1, "FLATTEN_ALL": 2, "SELL": 3, "COVER": 3, "TP": 4, "BUY": 5, "SHORT": 6}
        for index, item, action in sorted(items, key=lambda entry: (order[entry[2]], entry[0])):
            try:
                if action == "CANCEL":
                    self.cancel(index, item)
                elif action == "SELL":
                    self.sell(index, item, resting=False)
                elif action == "TP":
                    (self.cover if symbol_key(item.get("symbol")) in self.book.shorts else self.sell)(index, item, resting=True)
                elif action == "BUY":
                    self.buy(index, item)
                elif action == "SHORT":
                    self.short(index, item)
                elif action == "COVER":
                    self.cover(index, item)
                elif action == "STOP":
                    self.set_stop(index, item)
                else:
                    self.human_special(index, item, action)
            except GuardError as exc:
                self.reject(index, item, "MALFORMED", str(exc))
            except Exception as exc:  # noqa: BLE001 - one bad item never stops the backstops
                self.reject(index, item, "GUARD_ERROR", f"{type(exc).__name__}: {exc}")

    def document(self, dry_run):
        exits = [s for s in self.submits if s["role"] not in ENTRY_ROLES]
        entries = [s for s in self.submits if s["role"] in ENTRY_ROLES]
        notes = list(self.notes)
        if self.overrides:
            notes.append("HUMAN command overrode desk limits: " + "; ".join(self.overrides))
        if self.rejected:
            notes.append(f"{len(self.rejected)} plan item(s) rejected: " + ", ".join(f"{r['action']} {r['symbol'] or ''} {r['code']}".strip() for r in self.rejected))
        return {
            "schema": "v2-approved-1",
            "run_id": self.run["run_id"],
            "now": self.run["now"],
            "account_id": ACCOUNT_ID,
            "source": self.run["source"],
            "mode": self.mode,
            "mode_reason": self.mode_reason,
            "job": f"V2{'H' if self.human else ''}-{self.mode}",
            "dry_run": bool(dry_run),
            "cancel": [self.cancels[key] for key in self.cancels],
            "submit": exits + entries,
            "rejected": self.rejected,
            "overrides": self.overrides,
            "notes": notes,
        }


# -- commands -----------------------------------------------------------------------


def _context(args, need_account=True):
    run = Run(args.run)
    now_text = args.now
    now_utc = parse_now(now_text)
    now_et = et_time(now_utc)
    if now_et.date().isoformat() != run["trade_date"]:
        raise GuardError("this run folder belongs to another trade date: run `begin` again")
    settings = load_settings(run.get("config"))
    run.meta["now"] = now_text
    return run, now_text, now_utc, now_et, settings


def cmd_begin(args):
    now_utc = parse_now(args.now)
    now_et = et_time(now_utc)
    trade_date = now_et.date().isoformat()
    hhmm = now_et.strftime("%H%M")
    app = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    config = args.config or os.path.join(app, "data", "config.json")
    calendar = args.calendar or os.path.join(app, "data", "calendar.json")
    settings = load_settings(config)
    human = args.source == SOURCE_HUMAN
    root = os.path.join(args.root, "rehearsal") if args.rehearsal else args.root
    base = os.path.join(root, "runs-human" if human else "runs", trade_date)
    name = now_et.strftime("%H%M%S") if human else hhmm
    folder, suffix = os.path.join(base, name), 1
    while os.path.exists(os.path.join(folder, "run.json")):
        suffix += 1
        folder = os.path.join(base, f"{name}-{suffix}")
    os.makedirs(os.path.join(folder, "captures"), exist_ok=True)
    os.makedirs(os.path.join(folder, "after"), exist_ok=True)
    status = calendar_status(calendar, trade_date)
    times = session_minutes(settings, status)
    mode, reason = clock_mode(now_et, status, times)
    meta = {
        "run_id": f"{trade_date}/{hhmm}", "run_key": os.path.abspath(folder), "now": args.now, "began": args.now,
        "trade_date": trade_date, "hhmm": hhmm, "source": args.source, "rehearsal": bool(args.rehearsal),
        "root": root, "state_dir": os.path.join(root, "state-v2"),
        "log": os.path.join(root, "logs", "decisions.jsonl"),
        "mirror_state_dir": None if args.rehearsal else os.path.join(root, "state-comp"),
        "config": config, "calendar": calendar, "calendar_status": status, "checks": 0, "placed": False,
    }
    _write_json(os.path.join(folder, "run.json"), meta)
    run = Run(folder)
    run.meta["seen_seq"] = read_seq(run)
    run.save()
    job = f"V2{'H' if human else ''}"
    write_status(folder, status_line("STOP-unfinished", meta["run_id"], 0, 0, [], "NA", "the run began and has not finished"))
    print(f"RUN {folder}")
    print(f"NOW_UTC {args.now} EPOCH {int(now_utc.timestamp())}")
    print(f"RUN_ID {meta['run_id']}  NOW_ET {now_et:%H:%M}  CALENDAR {status}  SOURCE {args.source}{'  REHEARSAL (dry run: place nothing)' if args.rehearsal else ''}")
    skip = None
    if mode == MODE_CLOSED:
        skip = f"CLOSED: {reason}"
    elif not human:
        day = read_day(meta["state_dir"], trade_date)
        if day and day["flat_at"] and (day["day_stop"] or mode == MODE_FLATTEN):
            skip = f"the date is complete: flat at {day['flat_at']} ({day['flat_reason']})"
    if skip:
        document = {"schema": "v2-approved-1", "run_id": meta["run_id"], "now": args.now, "account_id": ACCOUNT_ID,
                    "source": args.source, "mode": mode, "job": f"{job}-SKIP", "dry_run": bool(args.rehearsal),
                    "cancel": [], "submit": [], "rejected": [], "overrides": [], "notes": [skip]}
        _write_json(os.path.join(folder, "actions.json"), document)
        _write_json(os.path.join(folder, "approved.json"), document)
        line = status_line(f"{job}-SKIP", meta["run_id"], 0, 0, [], "NA", skip)
        write_status(folder, line)
        print(f"V2 SKIP {skip}")
        print(line)
        return 0
    print(f"V2 CAPTURES mode-by-clock {mode}{' (' + reason + ')' if reason else ''}")
    return 0


def _load_book(run, folder, now_utc, settings):
    return Book(folder, run["trade_date"], now_utc, settings, need_account=run["source"] != SOURCE_HUMAN)


def briefing(run, book, settings, mode, reason, times, now_et, day, flags, peaks):
    nav = book.nav
    stops = read_stops(run)
    pnl = nav - day["nav_day_start"]
    minute = now_et.hour * 60 + now_et.minute
    protect = day.get("protect")
    if protect is None:
        protect_text = "protect off"
    elif protect["armed"]:
        protect_text = (f"protect floor {(protect['floor_nav'] / settings['initial_assets_usd'] - ONE) * 100:+.1f}% "
                        f"({protect['floor_nav']:,.2f}) armed, peak {protect['peak_nav']:,.2f}")
    else:
        protect_text = f"protect not armed (trigger {settings['protect_trigger_pct'] * 100:+.1f}%, peak {protect['peak_nav']:,.2f})"
    if protect is not None and nav > protect["peak_nav"] and not day.get("suspect"):
        protect_text += (" (a new high counts once a capture of the next run confirms it)" if day.get("peak_ok", True) else
                         " (a new high counts only from captures that add up: no short held, mv copied)")
    lines = [
        f"MODE {mode}{' - ' + reason if reason else ''}",
        f"NOW {now_et:%H:%M} ET  trade date {run['trade_date']} ({run['calendar_status']})  minutes to flatten {max(times['flatten'] - minute, 0)}  to close {max(times['close'] - minute, 0)}",
        (f"NAV {_fmt(nav)}  day start not recorded (suspect capture)  cash {_fmt(book.cash)}" if day.get("unrecorded") else
         f"NAV {_fmt(nav)}  day start {_fmt(day['nav_day_start'])}  day P&L {pnl:+.2f} ({pnl / day['nav_day_start'] * 100:+.2f}%)  cash {_fmt(book.cash)}"),
        f"BACKSTOPS day stop at {-settings['day_stop_pct'] * 100:.1f}% ({'day start not recorded' if day.get('unrecorded') else _fmt(day['nav_day_start'] * (ONE - settings['day_stop_pct']))})  {protect_text}  gain lock at +{settings['day_gain_lock_pct'] * 100:.1f}%  stock stop at most -{settings['stock_stop_pct'] * 100:.1f}%  option stop at most -{settings['option_stop_pct'] * 100:.0f}%"
        + ("".join(f"  {sym} stop at most -{pct * 100:.1f}% (approved override)" for sym, pct in sorted(settings["stock_stop_overrides"].items()))),
    ]
    market = []
    for name in BENCHMARKS:
        row = book.quotes.get(name)
        if row and row["last"]:
            from_open = _pct(row["last"] / row["open"] - ONE) if row["open"] else "n/a"
            from_close = _pct(row["last"] / row["prev_close"] - ONE) if row["prev_close"] else "n/a"
            market.append(f"{name} {_fmt(row['last'])} from open {from_open} from prev close {from_close}")
    lines.append("MARKET " + ("  ".join(market) if market else "no US.SPY / US.QQQ quote captured"))
    lines.append(f"POSITIONS {len(book.positions)}")
    for symbol in sorted(book.positions):
        position = book.positions[symbol]
        last, gain = book.last(symbol), book.gain(symbol)
        mult = book.multiplier(symbol)
        value = position["qty"] * last * mult if last is not None else None
        held = book.held_since(symbol, now_et)
        tags = []
        if symbol in flags["held"]:
            tags.append("HUMAN-HELD (do not sell or add)")
        age = book.quote_age(symbol)
        if book.fresh(symbol) is None:
            tags.append("no fresh quote" if age is None else f"quote {age:.0f}s old")
        quote = book.quotes.get(symbol) or {}
        row = peaks.get(symbol) if isinstance(peaks.get(symbol), dict) else {}
        peak = _opt_dec(row.get("peak_gain"))
        back = peak - gain if peak is not None and gain is not None else None
        bench = []
        for name, then in (row.get("bench") or {}).items():
            then, current = _opt_dec(then), book.last(name)
            if then and current:
                bench.append(f"{name.split('.')[-1]} {_pct(current / then - ONE)}")
        lines.append(
            f"  {symbol} qty {position['qty']} cost {_fmt(position['cost'], 3)} last {_fmt(last, 3)} bid {_fmt(quote.get('bid'), 2)} ask {_fmt(quote.get('ask'), 2)} "
            f"gain {_pct(gain)} ({_fmt((last - position['cost']) * position['qty'] * mult if last is not None else None, 0)} USD) peak today {_pct(peak)} give-back {_pct(back).replace('+', '') if back is not None else 'n/a'} value {_fmt(value, 0)} ({_fmt(value / nav * 100 if value is not None else None, 1)}% NAV) "
            f"stop -{stop_for(symbol, stops, settings) * 100:.2f}% held {str(held) + ' min' if held is not None else 'n/a (not opened today)'}{' | ' + '; '.join(tags) if tags else ''}"
            f" | since first seen: {', '.join(bench) if bench else 'no index quote then'}"
        )
    on = settings["short_enabled"]
    lines.append(f"SHORTS {'ON' if on else 'OFF'} " + (f"({len(book.shorts)} held; exposure {_fmt(book.short_exposure(), 0)} of {_fmt(settings['max_short_exposure_pct'] * nav, 0)} USD; free cash >= {settings['short_cash_buffer_pct'] * 100:.0f}% of a new short; order sides open {settings['short_open_side']} cover {settings['short_cover_side']})" if on else "(SHORT and COVER are rejected)"))
    for symbol in sorted(book.shorts):
        short, last, gain = book.shorts[symbol], book.last(symbol), book.gain(symbol)
        quote, row = book.quotes.get(symbol) or {}, peaks.get(symbol) if isinstance(peaks.get(symbol), dict) else {}
        peak, stop = _opt_dec(row.get("peak_gain")), stop_for(symbol, stops, settings)
        value = short["qty"] * last if last is not None else None
        held = book.held_since(symbol, now_et)
        lines.append(
            f"  SHORT {symbol} qty -{short['qty']} cost {_fmt(short['cost'], 3)} last {_fmt(last, 3)} bid {_fmt(quote.get('bid'))} ask {_fmt(quote.get('ask'))} "
            f"gain {_pct(gain)} ({_fmt((short['cost'] - last) * short['qty'] if last is not None else None, 0)} USD; a falling price is a gain) peak today {_pct(peak)} "
            f"give-back {_pct(peak - gain).replace('+', '') if peak is not None and gain is not None else 'n/a'} value {_fmt(value, 0)} ({_fmt(value / nav * 100 if value is not None else None, 1)}% NAV) "
            f"hard stop at {_fmt(short['cost'] * (ONE + stop))} (+{stop * 100:.2f}% from cost) held {str(held) + ' min' if held is not None else 'n/a (not opened today)'}"
            f"{' | no fresh quote' if book.fresh(symbol) is None else ''}")
    if settings["margin_enabled"]:
        power = f"{_fmt(book.power_long, 0)} USD" if book.power_long is not None else "not captured"
        lines.append(f"MARGIN ON (stock longs {_fmt(book.long_stock_exposure(), 0)} of {_fmt(settings['max_long_exposure_pct'] * nav, 0)} USD = "
                     f"{settings['max_long_exposure_pct']}x NAV; broker buying power {power}; options and new shorts still need free cash)")
    else:
        lines.append("MARGIN OFF (a stock BUY needs free cash)")
    lines.append(f"WORKING ORDERS {len(book.working)}")
    for order in book.working:
        side = side_name(order["side"])
        lines.append(f"  id {order['order_id']} {side} {order['symbol']} {order['qty'] - order['cum_qty']} of {order['qty']} @ {_fmt(order['price'])} text '{order['text']}'")
    stocks = book.stock_symbols()
    premium = book.option_premium()
    base = min(nav, settings["initial_assets_usd"])
    etf_caps = ", ".join(f"{sym} {_share(pct)} ({_fmt(pct * base, 0)} USD)" for sym, pct in sorted(settings["etf_weight_overrides"].items()))
    lines.append(
        f"LIMITS orders today {len(book.orders)} of {settings['max_orders_per_day']} (left {max(settings['max_orders_per_day'] - len(book.orders), 0)})  "
        f"stock positions {len(stocks)} of {settings['max_stock_positions']}  per stock max {_fmt(settings['max_stock_weight_pct'] * base, 0)} USD  "
        + (f"ETF caps {etf_caps}  " if etf_caps else "")
        + f"free cash {_fmt(book.cash - book.working_buy_cost() - settings['fee_reserve_usd'], 0)}  "
        f"option premium {_fmt(premium, 0)} of {_fmt(settings['option_premium_total_pct'] * nav, 0)} (per trade max {_fmt(settings['option_premium_per_trade_pct'] * nav, 0)})"
    )
    if flags["held"] or flags["no_rebuy"] or flags["pause"]:
        lines.append(f"HUMAN FLAGS held: {', '.join(sorted(flags['held'])) or 'none'}  sold by command (no re-buy): {', '.join(sorted(flags['no_rebuy'])) or 'none'}  paused: {'yes' if flags['pause'] else 'no'}")
    need = sorted(symbol for symbol in set(book.positions) | set(book.shorts) | {o["symbol"] for o in book.working} if book.fresh(symbol) is None)
    lines.append(f"QUOTES_NEEDED {','.join(need) if need else 'none'}")
    for note in book.notes:
        lines.append(f"NOTE {note}")
    return lines


def _config_notes(settings, log, stage):
    """The notes list of a state or check, opened with a CONFIG_UNREADABLE alert when config.json could not be read."""
    if not settings.get("config_problem"):
        return []
    log.add(stage, "ALERT", "CONFIG_UNREADABLE", detail=settings["config_problem"])
    return [settings["config_problem"]]


def cmd_state(args):
    run, now_text, now_utc, now_et, settings = _context(args)
    book = _load_book(run, run.path("captures"), now_utc, settings)
    log = Log(run["log"], now_text, run["run_id"], "V2-STATE", run["rehearsal"])
    notes = _config_notes(settings, log, "state")
    # before check may ask for a new capture, a cash.json that cannot be checked trips nothing in state
    defer = settings["cash_recapture"] and not run["rehearsal"] and not run.get("cash_recapture") and book.nav_ok is None
    day = update_day(run, book.nav, settings, now_text, log, notes, book.suspect, book.trip_nav, book.peak_ok, not defer)
    flags = read_flags(run)
    mode, reason, times = resolve_mode(run, now_et, settings, day, book.nav, flags)
    peaks = update_peaks(run, book, now_text)
    lines = briefing(run, book, settings, mode, reason, times, now_et, day, flags, peaks)
    lines += [f"NOTE {note}" for note in notes]
    if settings["orders_recapture"]:
        lines += [f"NOTE ORDERS INCOMPLETE {gap}: take orders.json again before planning" for gap in orders_gaps(book, read_orders_seen(run))]
    tail = journal_tail(run)
    lines.append(f"JOURNAL {run['trade_date']} ({len(tail)} lines)")
    lines += [f"  {line}" for line in tail] or ["  (empty: this is the first fire of the date)"]
    if run["rehearsal"]:
        lines.append("REHEARSAL: every approval is a dry run; place no order.")
    print("\n".join(lines))
    _write_text(run.path("state.txt"), "\n".join(lines) + "\n")
    run.save()
    return 0


def cmd_check(args):
    run, now_text, now_utc, now_et, settings = _context(args)
    if run["placed"] or os.path.exists(run.path("executed.json")):
        raise GuardError("orders of this run were already placed: no second check")
    if run["checks"] >= settings["max_checks_per_run"]:
        raise GuardError(f"check was already run {run['checks']} times for this run (limit {settings['max_checks_per_run']}): place what approved.json holds or nothing")
    stale = run.get("recapture") or {}
    if stale and any(_mtime(run.path("captures", name)) == stamp for name, stamp in stale.items()):
        raise Recapture("positions.json and orders.json were not captured again after the other run placed orders")
    run.meta["recapture"] = None
    book = _load_book(run, run.path("captures"), now_utc, settings)
    human = run["source"] == SOURCE_HUMAN
    log = Log(run["log"], now_text, run["run_id"], "V2H-CHECK" if human else "V2-CHECK", run["rehearsal"])
    notes = _config_notes(settings, log, "check")
    if settings["cash_recapture"]:
        check_cash_capture(run, book, settings, log, notes)
    if settings["orders_recapture"]:
        check_orders_capture(run, book, log, notes)
    day = update_day(run, book.nav, settings, now_text, log, notes, book.suspect, book.trip_nav, book.peak_ok)
    flags = read_flags(run)
    mode, reason, times = resolve_mode(run, now_et, settings, day, book.nav, flags)
    update_peaks(run, book, now_text)

    plan_path = args.plan or run.path("plan.json")
    plan, plan_error = None, None
    if os.path.exists(plan_path):
        try:
            plan = _read_json(plan_path, "plan.json")
        except GuardError as exc:
            plan_error = str(exc)
    elif human:
        raise GuardError("a HUMAN run needs plan.json")
    else:
        notes.append("no plan.json: backstops only")
    if isinstance(plan, dict) and str(plan.get("source", run["source"])).upper() != run["source"]:
        plan_error = f"plan source {plan.get('source')!r} does not match the run's source {run['source']} (set by `begin --source`)"
        plan = None

    decision = Decision(run, book, settings, mode, reason, times, now_et, flags, day, log)
    decision.notes += notes
    if not human:
        decision.backstops()
    if plan_error:
        decision.reject(None, {"action": "PLAN"}, "MALFORMED_PLAN", plan_error)
    decision.apply_plan(plan)

    held_lock, skipped = False, None
    if decision.cancels or decision.submits:
        ok, holder = acquire_lock(run, settings)
        if not ok:
            skipped = f"a {holder.get('source', 'other')} run is placing orders right now: this run places nothing"
        else:
            held_lock = True
            if read_seq(run) != run["seen_seq"]:
                release_lock(run)
                _need_recapture(run)
                raise Recapture("another run placed orders after this run began: take cash, positions, orders (time_end from a fresh date -u +%s) and quotes again into the same captures folder, then run check again")
    elif run.get("lock_held"):
        release_lock(run)
    if skipped:
        if human:
            _need_recapture(run)
            raise Recapture(skipped + ": wait 10 seconds, take cash, positions, orders and quotes again into the same captures folder, then run check again")
        for entry in decision.submits:
            decision.rejected.append({"index": None, "action": entry["role"], "symbol": entry["symbol"], "code": "OTHER_RUN_PLACING", "reason": skipped})
        decision.cancels, decision.submits = {}, []
        decision.notes.append(skipped)
        log.add("check", "SKIP", "OTHER_RUN_PLACING", detail=skipped)

    document = decision.document(run["rehearsal"])
    _write_json(run.path("approved.json"), document)
    _write_json(run.path("actions.json"), document)
    if human and not skipped:
        write_flags(run, decision.flags)
    if not skipped and day.get("flat_at") and any(entry["role"] in ENTRY_ROLES or (human and entry["params"]["order_side"] == SIDE_BUY)
                                                  for entry in decision.submits):
        # an approved entry (a released date, a HALT lifted, a command) opens the date again: the flatten fires must run
        day["flat_at"], day["flat_reason"] = None, None
        save_day(run, day, now_text, decision.notes)
    if decision.stops_changed and not skipped:
        write_stops(run, decision.stops)
    who = "HUMAN" if human else "AGENT"
    lines = []
    if isinstance(plan, dict):
        if plan.get("command"):
            lines.append(f"command: {plan['command']}")
        if plan.get("view"):
            lines.append(f"view: {plan['view']}")
        if isinstance(plan.get("journal"), list):
            lines += [str(line) for line in plan["journal"][:8]]
    journal_append(run, who, lines, now_et)
    journal_append(run, "GUARD", decision.journal + ([skipped] if skipped else []), now_et)
    run.meta["checks"] += 1
    run.meta["lock_held"] = held_lock
    run.save()

    out = [f"CHECK {document['job']} run {run['run_id']} source {run['source']}{'  DRY RUN - PLACE NOTHING' if document['dry_run'] else ''}"]
    out.append(f"APPROVED cancels {len(document['cancel'])} submits {len(document['submit'])}  (file: {run.path('approved.json')})")
    for entry in document["cancel"]:
        out.append(f"  CANCEL order {entry['order_id']} {entry['symbol']} - {entry['reason']}")
    for entry in document["submit"]:
        params = entry["params"]
        side = side_name(params["order_side"])
        out.append(f"  {entry['role']} {side} {entry['symbol']} qty {params['qty']} limit {params['price']} intent {entry['intent_id']}{' MANDATORY' if entry['mandatory'] else ''} - {entry['reason']}")
    out.append(f"REJECTED {len(document['rejected'])}")
    for entry in document["rejected"]:
        out.append(f"  {entry['action']} {entry['symbol'] or ''} {entry['code']}: {entry['reason']}")
    for text in document["overrides"]:
        out.append(f"OVERRIDE {text}")
    for note in decision.notes:
        out.append(f"NOTE {note}")
    left = settings["max_checks_per_run"] - run["checks"]
    out.append(f"NEXT {'place nothing (dry run); run verify' if document['dry_run'] else 'execute approved.json exactly: every cancel[], then every submit[] in order, params unchanged'}; a changed plan may be checked {left} more time(s) before anything is placed")
    print("\n".join(out))
    return 0


def _mtime(path):
    try:
        return os.stat(path).st_mtime_ns
    except OSError:
        return None


def _need_recapture(run, names=("positions.json", "orders.json")):
    run.meta["recapture"] = {name: _mtime(run.path("captures", name)) for name in names}
    run.meta["seen_seq"] = read_seq(run)
    run.save()


def cmd_placed(args):
    run = Run(args.run)
    run.meta["placed"] = True
    run.save()
    if run.get("lock_held"):
        bump_seq(run, "orders placed")
        release_lock(run)
    print("PLACED lock released")
    return 0


def _find_order(orders, result, entry):
    order_id = result.get("order_id") if isinstance(result, dict) else None
    try:
        wanted = int(str(order_id)) if order_id not in (None, "") else None
    except ValueError:
        wanted = None
    for order in orders:
        if wanted is not None and order["order_id"] == wanted:
            return order
    text = entry["params"]["text"]
    matches = [o for o in orders if o["text"] == text and o["symbol"] == entry["symbol"]]
    return matches[-1] if matches else None


def cmd_verify(args):
    run, now_text, now_utc, now_et, settings = _context(args)
    approved = _read_optional(run.path("approved.json"))
    human = run["source"] == SOURCE_HUMAN
    job_fallback = f"V2{'H' if human else ''}-NOCHECK"
    if not isinstance(approved, dict):
        line = status_line("STOP-nocheck", run["run_id"], 0, 0, [], "STOP", "verify found no approved.json: check did not finish")
        write_status(run.folder, line)
        print(line)
        return 2
    job = approved.get("job", job_fallback)
    cancels, submits = approved.get("cancel", []), approved.get("submit", [])
    log = Log(run["log"], now_text, run["run_id"], "V2H-VERIFY" if human else "V2-VERIFY", run["rehearsal"])
    notes = [str(note) for note in approved.get("notes", [])]
    if approved.get("dry_run"):
        release_lock(run)
        line = status_line(job, run["run_id"], len(cancels), len(submits), [], "NA", ["dry run: nothing placed"] + notes)
        _write_json(run.path("verify.json"), {"status": "NA", "dry_run": True, "problems": [], "orders": []})
        write_status(run.folder, line)
        print(line)
        return 0

    if run.get("lock_held") and not run["placed"]:
        bump_seq(run, "verify without placed")
        release_lock(run)
        run.meta["placed"] = True

    nothing = not cancels and not submits
    folder = run.path("after")
    if nothing and not os.path.exists(os.path.join(folder, "cash.json")):
        folder = run.path("captures")
    book = Book(folder, run["trade_date"], now_utc, settings, need_account=False)
    executed = _read_optional(run.path("executed.json"))
    results = {}
    unknown = []
    intents = {entry["intent_id"] for entry in submits}
    for item in (executed or {}).get("results", []) if isinstance(executed, dict) else []:
        if not isinstance(item, dict):
            continue
        if item.get("intent_id") in intents:
            results[item["intent_id"]] = item
        elif item.get("role") not in ("CANCEL", "cancel") and item.get("intent_id") not in (None, ""):
            unknown.append(item)

    problems, hard, rows, order_ids = [], [], [], []
    for entry in submits:
        result = results.get(entry["intent_id"])
        params = entry["params"]
        side, exit_ = side_name(params["order_side"]), entry["role"] not in ENTRY_ROLES
        label = f"{entry['role']} {side} {entry['symbol']} {params['qty']} @ {params['price']}"
        order = _find_order(book.orders, result or {}, entry)
        ret = result.get("ret_code") if result else None
        row = {"intent_id": entry["intent_id"], "symbol": entry["symbol"], "role": entry["role"], "side": side,
               "qty": params["qty"], "limit": params["price"], "order_id": order["order_id"] if order else (result or {}).get("order_id"),
               "state": None, "filled_qty": order["cum_qty"] if order else 0,
               "avg_fill_price": str(order["avg_fill_price"]) if order else None}
        if order is not None:
            order_ids.append(order["order_id"])
            row["state"] = {STATUS_FILLED: "FILLED", STATUS_CANCELLED: "CANCELLED"}.get(order["status"], "WORKING" if order["status"] in settings["working_statuses"] else f"STATUS_{order['status']}")
            if order["cum_qty"] and order["status"] != STATUS_FILLED:
                row["state"] = "PARTLY_FILLED"
            if order["status"] == STATUS_CANCELLED and not order["cum_qty"]:
                problems.append(f"{label}: the order is cancelled without a fill")
        elif result is None:
            row["state"] = "NOT_PLACED"
            text = f"{label}: not placed (no entry in executed.json and no such order at the broker)"
            problems.append(text)
            if exit_:
                hard.append(text)
        else:
            row["state"] = "REJECTED" if ret not in (0, "0", None) else "NOT_FOUND"
            text = f"{side}_REJECTED {label}: ret_code {ret} {str(result.get('message', ''))[:120]}" if row["state"] == "REJECTED" else f"{label}: accepted (order_id {result.get('order_id')}) but not in the order list yet"
            problems.append(text)
            if exit_ and row["state"] == "REJECTED":
                hard.append(text + " - the next fire retries it")
        rows.append(row)
    for entry in cancels:
        order = next((o for o in book.orders if o["order_id"] == int(entry["order_id"])), None)
        if order is not None and order["status"] in settings["working_statuses"]:
            text = f"cancel {entry['order_id']} {entry['symbol']} left working"
            problems.append(text)
            hard.append(text)
    for item in unknown:
        text = f"UNAPPROVED order in executed.json: {item.get('symbol')} intent {item.get('intent_id')} order_id {item.get('order_id')}"
        problems.append(text)
        hard.append(text)

    day = read_day(run["state_dir"], run["trade_date"])
    flat = not book.positions and not book.shorts and not book.working
    held = sorted([*book.positions, *book.shorts])
    mode = approved.get("mode")
    if book.suspect:
        notes.append(f"PEAK_SUSPECT {book.suspect} (after/): the day's last NAV is left as it was")
        log.add("verify", "ALERT", "PEAK_SUSPECT", detail=book.suspect)
    if day is not None:
        if not book.suspect:
            day["nav_last"] = book.nav
        if flat and not day["flat_at"] and mode in (MODE_FLATTEN, MODE_DAY_STOP):
            day["flat_at"] = now_text
            day["flat_reason"] = mode
            log.add("verify", "STATE_CHANGE", "FLAT_RECORDED", detail=f"{mode}: no position and no working order")
        save_day(run, day, now_text, notes)
    if settings["orders_recapture"]:
        record_own_orders(run, book, rows, notes)
    try:  # the fire's own slot (begin): a slow fire that verifies after the retry time is not the date's last fire
        start = et_time(parse_now(run.get("began") or now_text))
    except GuardError:
        start = now_et
    minute = start.hour * 60 + start.minute
    times = session_minutes(settings, run["calendar_status"])
    if not human and not flat and mode in (MODE_FLATTEN, MODE_DAY_STOP) and (mode == MODE_DAY_STOP or minute >= times["flatten_retry"]) and not submits:
        text = f"NOT FLAT in {mode} and this run sent no sell: {', '.join(held) or 'working orders only'}"
        problems.append(text)
        hard.append(text)
    if not human and mode in (MODE_FLATTEN, MODE_DAY_STOP) and minute >= times["flatten_retry"] and held:  # the last fire of the date
        text = "positions still held after the second flatten fire: " + ", ".join(held) + " - Risk Manager: close by hand"
        problems.append(text)
        hard.append(text)

    status = "OK" if not problems else ("MISMATCH" if hard else "PARTIAL")
    for text in problems:
        log.add("verify", "ALERT" if text in hard or status == "MISMATCH" else "KEEP", "VERIFY_PROBLEM", detail=text)
    _write_json(run.path("verify.json"), {"status": status, "problems": problems, "orders": rows, "flat": flat,
                                          "nav": str(book.nav), "positions": {**{s: p["qty"] for s, p in book.positions.items()}, **{s: -p["qty"] for s, p in book.shorts.items()}}})
    journal_lines = [f"{row['role']} {row['symbol']} {row['qty']} @ {row['limit']}: {row['state']}" + (f" {row['filled_qty']} @ {row['avg_fill_price']}" if row["filled_qty"] else "") for row in rows]
    journal_append(run, "GUARD", [f"verify {status}"] + journal_lines + problems, now_et)
    line = status_line(job, run["run_id"], len(cancels), len(submits), order_ids, status, problems + notes)
    write_status(run.folder, line)
    run.save()
    held_text = ", ".join([f"{s} {p['qty']}" for s, p in sorted(book.positions.items())] + [f"{s} -{p['qty']}" for s, p in sorted(book.shorts.items())]) or "none"
    out = [f"VERIFY {status}  NAV {_fmt(book.nav)}  positions {held_text}  working orders {len(book.working)}"]
    for row in rows:
        out.append(f"  {row['role']} {row['side']} {row['symbol']} qty {row['qty']} limit {row['limit']} -> {row['state']}" + (f" filled {row['filled_qty']} @ {row['avg_fill_price']}" if row["filled_qty"] else "") + (f" order_id {row['order_id']}" if row["order_id"] else ""))
    out += [f"PROBLEM {text}" for text in problems]
    out.append(line)
    print("\n".join(out))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Desk v2 guard: limits, backstops and records.")
    sub = parser.add_subparsers(dest="command", required=True)
    begin = sub.add_parser("begin")
    begin.add_argument("--source", choices=(SOURCE_AGENT, SOURCE_HUMAN), default=SOURCE_AGENT)
    begin.add_argument("--rehearsal", action="store_true")
    begin.add_argument("--root", default="/data/drive/v1")
    begin.add_argument("--config", default=None)
    begin.add_argument("--calendar", default=None)
    for name in ("state", "check", "placed", "verify"):
        command = sub.add_parser(name)
        command.add_argument("--run", required=True)
        if name == "check":
            command.add_argument("--plan", default=None)
    for command in sub.choices.values():
        command.add_argument("--now", required=command.prog.split()[-1] != "placed", default=None)
    args = parser.parse_args(argv)
    handler = {"begin": cmd_begin, "state": cmd_state, "check": cmd_check, "placed": cmd_placed, "verify": cmd_verify}[args.command]
    folder = getattr(args, "run", None)

    def stop(reason, text, code, job=None, verify="STOP"):
        print(f"v2_guard: {text}", file=sys.stderr)
        if folder and os.path.isdir(folder):
            run_id = "unknown"
            meta = _read_optional(os.path.join(folder, "run.json"))
            if isinstance(meta, dict):
                run_id = meta.get("run_id", run_id)
            try:
                line = status_line(job or f"STOP-{reason}", run_id, 0, 0, [], verify, f"{args.command}: {text}")
                write_status(folder, line)
                print(line)
            except OSError:
                pass
        return code

    try:
        return handler(args)
    except Recapture as exc:
        print(f"V2 RECAPTURE {exc}")
        return stop("recapture", str(exc), 4, job="V2-RECAPTURE", verify="NA")
    except GuardError as exc:
        return stop("input", str(exc), 2)
    except Exception as exc:  # noqa: BLE001 - a traceback never leaves a run without status.txt
        traceback.print_exc()
        return stop("guard-error", f"{type(exc).__name__}: {exc}", 2)


if __name__ == "__main__":
    sys.exit(main())
