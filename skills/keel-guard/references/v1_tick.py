"""Stateless V1 tick for the 2026-11-17 unattended session.

PRD v0.6 stays frozen; this file implements only the V1 subset authorised by
the Risk Manager directive of 2026-11-17 (docs/CHANGELOG.md, "Findings").
Standard library only, ``--now`` injected, no clock reads and no network
(PRD INV-14, NFR-01). Every run rebuilds its state from the broker captures
supplied in ``--captures``; nothing is carried between runs except the
opening-range cache the Risk Manager approved.

Captures (one file per tool call, written by the model; only fields this
script reads):

    account.json    {"account_id", "trade_env"}          sim_trade_account_list
    cash.json       {"balance", "mv", "total_asset"}      sim_trade_cash_info
    positions.json  {"positions": [{"code", "qty",
                                    "buy_avg_price"}]}    sim_trade_position_list
    orders.json     {"orders": [{...}]}                   sim_trade_history_order_list
    quotes.json     {"quotes": [{...}]}                   quote_market_snapshot
                    (bid, ask, last, open, prev_close, update_time,
                     sec_status, suspension)
    kline_<T>.json  {"bars": [{"time_key", "high",
                               "low"}]}                   quote_cur_kline US.<T>

One ``kline_<T>.json`` is captured per watchlist symbol (``kline_SPY.json``,
``kline_NVDA.json``, ...); ``kline.json`` is still accepted as the SPY series.
Bars are END-labelled, so the 09:30-10:00 opening range is the bar labelled
10:00 ET. Extended-hours bars are ignored.

The broker returns bare tickers (``SPY``) and a ``side`` key in the order
list, and dates orders with a microsecond epoch in ``create_time``. Captures
may carry either form; symbols are normalised to ``US.<ticker>``, ``side`` is
accepted as ``order_side``, and an epoch ``create_time`` is converted to
America/New_York wall time before it is compared with the trade date.

Each file may carry ``_capture`` metadata; ``as_of`` is used as the capture
time when a quote has no ``update_time``.

Order text is the state carrier: ``V1 ENTRY <intent_id> stop=<price>`` and
``V1 EXIT <intent_id>``. Neither contains a comma or exceeds 100 bytes.

Usage::

    python scripts/v1_tick.py --now 2026-11-20T15:02:07Z \\
        --captures runs/2026-11-20/1502/captures \\
        --out runs/2026-11-20/1502/actions.json \\
        --log logs/decisions.jsonl \\
        [--cache-dir /data/drive/v1/opening_range] \\
        [--state-dir /data/drive/v1/state] [--dry-run]

    python scripts/v1_tick.py --verify --actions runs/2026-11-20/1502/actions.json \\
        --captures runs/2026-11-20/1502/after --out runs/2026-11-20/1502/verify.json

    python scripts/v1_tick.py --precheck --now 2026-11-20T14:02:07Z \\
        --out runs/2026-11-20/0902/actions.json \\
        [--cache-dir /data/drive/v1/opening_range] [--state-dir /data/drive/v1/state]

``--precheck`` reads no captures: outside the job windows it writes the SKIP
actions immediately and prints ``PRECHECK SKIP``; inside a window it writes
nothing and prints ``PRECHECK CAPTURES <job>``, then ``QUOTES <symbols>`` (the
whole watchlist from universe.json) and ``KLINES <symbols|none>`` (the
watchlist when an ENTRY tick at or after ``or_capture_not_before`` finds no
valid cache under ``--cache-dir``). The prompt takes its capture lists only
from these two lines.
A date the day file marks complete (flat with no working orders after
``entry_end``, or flat under ``DAY_STOP``/``HALT``) prints SKIP for the rest
of that trade date.
``--verify`` needs account.json, cash.json, positions.json and orders.json in
``--captures`` (quotes.json as well when a mismatch has to close positions).

Exit codes: 0 wrote actions (possibly empty), 2 invalid input, 3 verify found a
mismatch and wrote cancel-and-close actions.

Readings taken where V1 left the PRD open (recorded in docs/CHANGELOG.md):

1. A working ENTRY order older than ``entry_check_delay_sec`` is cancelled on
   the next tick, which is STR-15/16's remainder cancel spread over ticks.
2. A position whose entry order text carries no stop is exited at once and no
   new entry is attempted that run.
3. ``nav_day_start`` is the recorded value in the day file under
   ``--state-dir``; the first tick of a trade date, including a SKIP tick,
   records it from the captured NAV and later ticks never overwrite it. Without
   ``--state-dir`` an ENTRY tick is refused (exit 2) and other jobs run
   stateless; the daily-loss limit is then not evaluated. (Risk Manager
   directive, 2026-11-18.)
4. A quote is rejected as inconsistent when ``last`` lies outside
   [bid x 0.99, ask x 1.01].
5. Orders are dated by ``create_time`` read as America/New_York. The broker
   sends a microsecond epoch, which is converted first; an ISO wall-time string
   is accepted unchanged.
6. The flatten limit uses ``exit_limit_retry_offset_pct`` from 15 minutes
   after the flatten time, mirroring STR-22's second attempt (Q13 = NO).
7. Each symbol is compared with its own 09:30-10:00 ET range and sized from its
   own range high and midpoint. A symbol with no range, or one whose high is
   not above its low, is ineligible for the date.
8. The day file records ``DAY_STOP`` once captured NAV minus ``nav_day_start``
   reaches minus ``daily_loss_limit_pct`` times ``capital_base_usd``; the rest
   of that date cancels working entries, sells every position and plans no
   entry. A ``HALT`` file is written once captured NAV is ``dd_halt_pct`` times
   the base below the peak closing NAV (the highest ``nav_last`` of an earlier
   trade date). The script never removes ``HALT``.
9. State reads and writes are refused (exit 2) on an ENTRY tick, which needs
   the day file, and never block an exit tick; ``--dry-run`` writes no state.
10. A tick whose captures show the account flat with no working orders records
    ``flat_at`` and ``flat_reason`` in the day file once ``entry_end`` has
    passed, or at any time under ``DAY_STOP``/``HALT``. The flag is written
    only from a capture that shows no position and no working order, is never
    overwritten, and makes ``--precheck`` return SKIP for the rest of that
    trade date.
11. The watchlist is universe.json (operator-maintained, at most
    ``max_watchlist_symbols``). Each symbol carries ``type`` ETF or STOCK,
    ``leveraged_or_inverse: false`` and a dated market-cap attestation; a
    structural error refuses an ENTRY tick (exit 2) and never blocks exits.
    A symbol is not entered when its attested cap is below
    ``min_market_cap_usd`` or older than
    ``market_cap_attestation_max_age_days`` (ETFs attest fund net assets).
12. A STOCK is not entered on its earnings report date, on the next session,
    or on any date past calendar ``earnings_known_through`` or without an
    earnings record.
13. A quote row whose ``sec_status`` is not NORMAL or whose ``suspension`` is
    true is not entered; a STOCK row without either field is not entered.
14. ``--watchlist-dir`` (CHG-12): when ``<dir>/<trade_date>.json`` exists (the
    screened watchlist ``scripts/v1_screen.py`` writes once per date: the
    static list plus the day's movers) it replaces ``--universe`` for that
    date. The file must be for the date, pass the universe checks, keep the
    regime symbol and carry every static symbol; otherwise the static list is
    used and the reason is logged (``WATCHLIST_FALLBACK``) and noted. With
    the flag ``--precheck`` prints a fourth line, ``SCREEN <trade_date>`` when
    config ``screener.enabled`` is true, the date has no file yet and the
    clock is between ``screener.not_before`` and ``entry_end``, else
    ``SCREEN none``. CHG-16: with ``screener.refresh_minutes`` above zero the
    line is also ``SCREEN <trade_date>`` when the date's file exists, is
    valid, has room for another screened name and its last screen is at
    least that many minutes old, until ``screener.refresh_until`` (default
    ``entry_end``); ``v1_screen.py build`` then only appends names.
15. Each tick with ``--watchlist-dir`` records the symbols held or working in
    ``<dir>/held.json``; ``QUOTES`` adds any of them that is not on the
    current list, so a screened name carried past its date is still quoted,
    stopped out and flattened.
17. Config ``fallback`` (CHG-18), off unless ``enabled`` is true. From
    ``not_before`` ET an ENTRY tick also takes a watchlist symbol that is not
    a breakout (last not above its opening-range high, or ask beyond
    ``max_chase_pct``) when its last is at least ``min_gain_pct`` above its
    open and at or above its opening-range mid. Every other gate applies.
    Breakouts are always ranked first, so a fallback name only takes a slot
    the breakout rule left free. The entry limit is the ask plus
    ``entry_buffer_pct`` (the ask stands in for the range high in the size
    call, so the limit is never below the ask); the stop is the range mid
    with the usual clamp. The intent id ends in ``-FB``, the decision log
    carries ``FALLBACK_ENTRY`` and the submit entry ``"kind": "FALLBACK"``.
    A bad block is logged (``FALLBACK_CONFIG``) and treated as off.
18. Config ``agent_picks`` (CHG-19), off unless ``enabled`` is true. On an
    ENTRY tick at or after ``or_capture_not_before`` ``--precheck`` prints a
    line ``PICKS <max_per_fire>`` (``PICKS none`` otherwise; no line when the
    block is off). The Desk Chief may then write ``picks.json`` into the
    captures folder: ``{"picks": [{"symbol": "US.X", "reason": "one line"}]}``,
    at most ``max_per_fire`` distinct symbols of the tick's watchlist. A valid
    pick is a candidate that skips the range-high, chase and fallback
    thresholds and passes every other gate and the same sizing as a fallback
    name; picks rank after breakouts, in file order, and before fallback
    names. At most ``max_per_date`` pick entries are sent per date (counted
    from the date's orders; ``AGENT_PICK_LIMIT``). A file that cannot be read
    or breaks any rule is ignored as a whole (``AGENT_PICK_INVALID``), never a
    stop. Each accepted pick is logged ``AGENT_PICK`` with its reason; a pick
    entry has an intent id ending ``-AP``, ``AGENT_PICK_ENTRY`` in the log and
    ``"kind": "AGENT_PICK"``. A pick that is a breakout anyway is entered as a
    breakout. A bad block is logged (``AGENT_PICK_CONFIG``) and treated as off.
16. Config ``opening_range_incremental`` true (CHG-12) lets the date's range
    cache grow: a watchlist symbol absent from it (kline not captured, no
    10:00 bar yet, or screened after the first capture) is listed on
    ``KLINES`` again, at most ``kline_batch_max`` symbols per tick, and added
    without changing any cached entry. A range whose high is not above its
    low stays ineligible for the date. Default false: the cache is written
    once, as before.
19. Config ``rotation`` (CHG-14), off unless ``rotation.enabled`` is true.
    Each ENTRY or MONITOR tick records, per held symbol, the highest last
    price seen since its entry (``<state-dir>/marks-<date>.json``).
    ``take_profit_pct`` sells a position whose last is at or above its
    average cost by that fraction (``TARGET_HIT``). ``trail_arm_pct`` with
    ``trail_pct`` sells one whose peak reached the arm above cost and whose
    last has since fallen ``trail_pct`` below the peak (``TRAIL_HIT``). The
    stop has priority. ``same_fire`` true lets the same ENTRY tick offer the
    slot, group place and exposure of every position it is selling (stop
    included) to new entries. ``max_trades_per_symbol`` (default 1) allows a
    symbol to be bought again that date, with ``reentry_above_peak`` (default
    true) only above the highest price seen while it was held. With rotation
    on, an exit's text ends in the tick's ``-HHMM`` and a working SELL of a
    symbol being sold again is cancelled first.
20. Config ``options.enabled`` true (CHG-13, CHG-21) makes the tick aware of the long
    calls ``scripts/v1_options.py`` trades; this file never prices or places
    an option order. Rows whose code is an option contract
    (``US.<ROOT><YYMMDD><C|P><strike x 1000>``) are kept apart from the share
    rows. ``positions.json`` and ``orders.json`` are each one list for the
    account's market (``market: 100``, which both tools require) and carry
    shares and contracts together, as the probes of 2026-11-17 and 2026-11-18
    returned them. A held or working call counts
    in the position, entry, order, gross-exposure and day-loss arithmetic:
    its whole premium plus the exit fee is open risk. An underlying with a
    call held, working or bought today is not entered again, and a date is
    never complete while a call is held or an option order is working.
    The position rows are checked against today's fills: a contract the
    fills leave open but the position list does not show is still treated as
    held while the account's market value is above zero, and is reported as
    ``OPT_BOOK_MISMATCH``; a contract row with a negative quantity is
    reported as ``OPT_SHORT_POSITION``. Either blocks new option entries and
    keeps the date open.
    ``--precheck`` then prints one more line, ``OPTIONS <trade_date>``.
    ``--verify`` reports an option order that did not arrive as
    ``option_problems`` without closing the share book. Default (block absent
    or ``enabled`` false): nothing changes.
"""

import argparse
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import decision_log  # noqa: E402
import sizing  # noqa: E402

ZERO = Decimal(0)
ONE = Decimal(1)
CENT = Decimal("0.01")
MARKET = 100
LIMIT_ORDER = 1
SIDE_BUY = 1
SIDE_SELL = 2
EXTENDED_HOURS = 2
STATUS_WORKING = 2
STATUS_FILLED = 4
STATUS_CANCELLED = 5
JOB_SKIP = "SKIP"
JOB_ENTRY = "ENTRY"
JOB_MONITOR = "MONITOR"
JOB_FLATTEN = "FLATTEN"
CACHE_FORMAT = "per-symbol-v1"
WATCHLIST_FORMAT = "watchlist-v1"
HELD_FILE = "held.json"
SCREEN_RANKS = ("turnover", "volume", "gainers", "losers", "amplitude")
STATE_DAY = "day-{date}.json"
STATE_HALT = "HALT"
STATE_MARKS = "marks-{date}.json"
INSTRUMENT_TYPES = ("ETF", "STOCK")

_SYMBOL = re.compile(r"^US\.[A-Z][A-Z0-9.]{0,9}$")
_TS = re.compile(r"^(?P<day>\d{4}-\d{2}-\d{2})T(?P<clock>\d{2}:\d{2}:\d{2})Z$")
_ENTRY_TEXT = re.compile(r"^V1 ENTRY (?P<intent>\S+) stop=(?P<stop>\d+(?:\.\d+)?)$")
_DAY_FILE = re.compile(r"^day-(\d{4}-\d{2}-\d{2})\.json$")
_OPTION_CODE = re.compile(r"^US\.(?P<root>[A-Z]{1,6})(?P<ymd>\d{6})(?P<right>[CP])(?P<strike>\d{1,8})$")
OPTION_MODES = ("REPLACE", "ALONGSIDE")
OPTION_STRIKE_RULES = ("OTM", "ATM")
# Defaults of the config ``options`` block (CHG-13). The fee is the line through
# the two charges the practice account made on 2026-11-18: USD 2.315 a side for
# one contract and USD 2.945 a side for three, i.e. 2.00 an order plus 0.315 a
# contract. Above three contracts it is an extrapolation.
OPTION_DEFAULTS = {
    "enabled": False,
    "mode": "REPLACE",
    "fallback_shares": True,
    "max_new_per_tick": 2,
    "min_sessions_to_expiry": 2,
    "last_expiry": "2026-11-27",
    "strike_rule": "OTM",
    "strike_band_pct": "0.05",
    "strike_steps": ["0.5", "1", "2.5", "5", "10"],
    "strike_step_min_pct": "0.001",
    "strikes_per_step": 3,
    "candidate_codes_max": 12,
    "contracts_per_underlying": 3,
    "multiplier": 100,
    "fee_per_order_usd": "2.00",
    "fee_per_contract_usd": "0.315",
    "risk_pct": "0.01",
    "max_contracts": 20,
    "min_premium_usd": "0.50",
    "max_fee_pct_of_premium": "0.05",
    "max_spread_pct": "0.10",
    "max_spread_abs_usd": "0.05",
    "min_open_interest": 100,
    "quote_max_age_sec": 120,
    "entry_buffer_pct": "0",
    "stop_loss_pct": "0.5",
    "take_profit_pct": "1.0",
    "exit_limit_offset_pct": "0.05",
    "exit_limit_retry_offset_pct": "0.15",
    "tick_below_3": "0.05",
    "tick_from_3": "0.10",
    # CHG-21. Each default keeps the CHG-13 behaviour.
    "premium_pct": "0",  # > 0: a call is sized by premium (that share of NAV), not by the day-loss budget
    "max_positions": 0,  # > 0: the calls have their own position count and take no share slot
    "underlyings": [],  # non-empty: only these underlyings, and a signal alone (no share entry) opens a call
    "max_total_exposure_pct": "0",  # > 0: shares + premium may reach this share of NAV (0: max_gross_exposure_pct)
}
_OPTION_INTS = {
    "max_new_per_tick": 1,
    "min_sessions_to_expiry": 1,
    "strikes_per_step": 1,
    "candidate_codes_max": 1,
    "contracts_per_underlying": 1,
    "multiplier": 1,
    "max_contracts": 1,
    "max_positions": 0,
    "min_open_interest": 0,
    "quote_max_age_sec": 1,
}
_OPTION_DECIMALS = (
    "strike_band_pct",
    "strike_step_min_pct",
    "fee_per_order_usd",
    "fee_per_contract_usd",
    "risk_pct",
    "min_premium_usd",
    "max_fee_pct_of_premium",
    "max_spread_pct",
    "max_spread_abs_usd",
    "entry_buffer_pct",
    "stop_loss_pct",
    "take_profit_pct",
    "exit_limit_offset_pct",
    "exit_limit_retry_offset_pct",
    "tick_below_3",
    "tick_from_3",
    "premium_pct",
    "max_total_exposure_pct",
)


class TickError(ValueError):
    """The captures or data files are unusable, so nothing was written."""


class StateError(TickError):
    """The durable state directory cannot be read or written."""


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


def is_option_code(value):
    return parse_option_code(value) is not None


def option_code(underlying, expiry, right, strike):
    """``US.NVDA261120C155000`` from its parts; None when the parts make no code.

    The strike is written as strike x 1000 with no padding: 155 is ``155000``
    and 2.50 is ``2500`` (the chain of 2026-11-18 lists ``US.NVDA261120C2500``).
    """
    try:
        thousandths = Decimal(str(strike)) * 1000
        day = date.fromisoformat(str(expiry))
    except (ArithmeticError, ValueError):
        return None
    if thousandths <= 0 or thousandths != thousandths.to_integral_value():
        return None
    code = f"{underlying}{day:%y%m%d}{right}{int(thousandths)}"
    return code if is_option_code(code) else None


def option_fee(contracts, settings):
    """The broker's charge for one side of an option order of that many contracts."""
    return settings["fee_per_order_usd"] + contracts * settings["fee_per_contract_usd"]


def options_settings(config, lenient=False):
    """The config ``options`` block with defaults, or None when options are off.

    An enabled block that fails a check raises TickError. With ``lenient`` it
    returns the defaults instead, with the reason under ``invalid``: the caller
    keeps managing the calls already held and opens no new one.
    """
    block = config.get("options")
    if block is None:
        return None
    if not isinstance(block, dict) or not isinstance(block.get("enabled"), bool):
        if lenient:
            return None
        raise TickError("config options.enabled must be true or false")
    if not block["enabled"]:
        return None
    try:
        return _option_values(block, config)
    except TickError as exc:
        if not lenient:
            raise
        settings = _option_values({"enabled": True}, None)
        settings["invalid"] = str(exc)
        return settings


def _option_values(block, config):
    unknown = sorted(set(block) - set(OPTION_DEFAULTS))
    if unknown:
        raise TickError("config options has unknown keys: " + ", ".join(unknown))
    settings = dict(OPTION_DEFAULTS)
    settings.update(block)
    if settings["mode"] not in OPTION_MODES:
        raise TickError("config options.mode must be one of: " + ", ".join(OPTION_MODES))
    if settings["strike_rule"] not in OPTION_STRIKE_RULES:
        raise TickError("config options.strike_rule must be one of: " + ", ".join(OPTION_STRIKE_RULES))
    if not isinstance(settings["fallback_shares"], bool):
        raise TickError("config options.fallback_shares must be true or false")
    for key, minimum in _OPTION_INTS.items():
        value = settings[key]
        if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
            raise TickError(f"config options.{key} must be an integer of at least {minimum}")
    try:
        date.fromisoformat(str(settings["last_expiry"]))
    except ValueError as exc:
        raise TickError("config options.last_expiry must be YYYY-MM-DD") from exc
    for key in _OPTION_DECIMALS:
        settings[key] = _dec(settings[key], f"config options.{key}", non_negative=True)
    steps = settings["strike_steps"]
    if not isinstance(steps, list) or not steps:
        raise TickError("config options.strike_steps must be a list of strike intervals")
    settings["strike_steps"] = sorted({_dec(step, "config options.strike_steps", positive=True) for step in steps})
    for key in ("strike_band_pct", "risk_pct", "min_premium_usd", "max_fee_pct_of_premium",
                "stop_loss_pct", "take_profit_pct", "tick_below_3", "tick_from_3"):
        if settings[key] <= ZERO:
            raise TickError(f"config options.{key} must be greater than zero")
    for key in ("stop_loss_pct", "exit_limit_offset_pct", "exit_limit_retry_offset_pct"):
        if settings[key] >= ONE:
            raise TickError(f"config options.{key} must be below 1")
    for key in ("premium_pct", "max_total_exposure_pct"):
        if settings[key] > ONE:
            raise TickError(f"config options.{key} must not exceed 1")
    names = settings["underlyings"]
    if not isinstance(names, list) or any(
        not isinstance(name, str) or not re.fullmatch(r"US\.[A-Z][A-Z.]*", name) for name in names
    ):
        raise TickError("config options.underlyings must be a list of US.<TICKER> symbols")
    settings["underlyings"] = list(dict.fromkeys(names))
    if config is not None:
        day_limit = _dec(config["daily_loss_limit_pct"], "daily_loss_limit_pct", positive=True)
        if settings["risk_pct"] > day_limit and not settings["premium_pct"] > ZERO:
            raise TickError("config options.risk_pct must not exceed daily_loss_limit_pct")
    return settings


def _json(path):
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except OSError as exc:
        raise TickError(f"cannot read {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise TickError(f"invalid JSON in {path}: {exc}") from exc


def _dec(value, name, *, positive=False, non_negative=False):
    if isinstance(value, bool) or value is None:
        raise TickError(f"{name} must be a number")
    try:
        number = Decimal(str(value))
    except Exception as exc:  # noqa: BLE001 - Decimal raises several types
        raise TickError(f"{name} is not a number") from exc
    if not number.is_finite():
        raise TickError(f"{name} must be finite")
    if positive and number <= ZERO:
        raise TickError(f"{name} must be greater than zero")
    if non_negative and number < ZERO:
        raise TickError(f"{name} must not be negative")
    return number


def parse_now(text):
    match = _TS.fullmatch(text or "")
    if match is None:
        raise TickError("now must be a UTC ISO 8601 timestamp ending in Z")
    try:
        naive = datetime.fromisoformat(f"{match['day']}T{match['clock']}")
    except ValueError as exc:
        raise TickError("now is not a valid timestamp") from exc
    return naive.replace(tzinfo=timezone.utc)


def _nth_sunday(year, month, index):
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (index - 1))


def et_offset(dt_utc):
    """UTC-4 during US daylight saving, otherwise UTC-5 (no tzdata needed)."""
    year = dt_utc.year
    dst_start = datetime.combine(_nth_sunday(year, 3, 2), datetime.min.time()).replace(
        hour=7, tzinfo=timezone.utc
    )
    dst_end = datetime.combine(_nth_sunday(year, 11, 1), datetime.min.time()).replace(
        hour=6, tzinfo=timezone.utc
    )
    return -4 if dst_start <= dt_utc < dst_end else -5


def et_time(dt_utc):
    """Naive America/New_York wall time for an aware UTC datetime."""
    return (dt_utc + timedelta(hours=et_offset(dt_utc))).replace(tzinfo=None)


def epoch_to_et(ms):
    return et_time(datetime.fromtimestamp(float(Decimal(str(ms))) / 1000, tz=timezone.utc))


def symbol_key(value):
    """Broker symbols arrive as ``SPY`` or ``US.SPY``; normalise to the latter."""
    text = str(value or "").strip().upper()
    if not text:
        return ""
    return text if "." in text else f"US.{text}"


def order_stamp(value):
    """``create_time`` as naive ET wall time from an ISO string or an epoch."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if text.isdigit():
        if len(text) >= 16:
            seconds = Decimal(text) / Decimal(1_000_000)
        elif len(text) >= 13:
            seconds = Decimal(text) / Decimal(1_000)
        else:
            seconds = Decimal(text)
        return et_time(datetime.fromtimestamp(float(seconds), tz=timezone.utc))
    if len(text) >= 16:
        try:
            return datetime.fromisoformat(text.replace("T", " ")[:19])
        except ValueError:
            return None
    return None


def calendar_status(calendar, trade_date):
    for day in calendar.get("days", []):
        if day.get("date") == trade_date:
            return day.get("status", "CLOSED")
    return calendar.get("default_status", "CLOSED")


def select_job(now_et, status, session):
    if status not in ("FULL", "HALF"):
        return JOB_SKIP
    clock = now_et.strftime("%H:%M")
    if clock < max(session["entry_start"], session["or_capture_not_before"]):
        return JOB_SKIP
    if clock < session["entry_end"]:
        return JOB_ENTRY
    if clock < session["flatten"]:
        return JOB_MONITOR
    if clock < session["close"]:
        return JOB_FLATTEN
    return JOB_SKIP


def _minutes(text):
    hour, minute = text.split(":")[:2]
    return int(hour) * 60 + int(minute)


def flatten_offset(now_et, session, config):
    if now_et.hour * 60 + now_et.minute - _minutes(session["flatten"]) >= 15:
        return _dec(config["exit_limit_retry_offset_pct"], "exit_limit_retry_offset_pct")
    return _dec(config["exit_limit_offset_pct"], "exit_limit_offset_pct")


def exit_limit(bid, offset):
    price = sizing.floor_cent(bid * (ONE - offset))
    return price if price > ZERO else sizing.floor_cent(bid)


class Capture:
    """One validated capture file."""

    def __init__(self, folder, name, tool):
        self.raw = _json(os.path.join(folder, name))
        if not isinstance(self.raw, dict):
            raise TickError(f"{name} must hold an object")
        meta = self.raw.get("_capture", {})
        allowed = (tool,) if isinstance(tool, str) else tuple(tool)
        if isinstance(meta, dict) and meta.get("tool") not in (None,) + allowed:
            raise TickError(f"{name} was not captured by {' or '.join(allowed)}")


class State:
    """Everything a tick needs, rebuilt from captures.

    ``split_options`` (config ``options.enabled``) keeps option-contract rows
    out of the share lists: they go to ``option_positions`` and
    ``option_orders``. Both captures are one list per account market, shares
    and contracts together; there is no second position file.
    """

    def __init__(self, folder, split_options=False):
        account = Capture(folder, "account.json", "sim_trade_account_list").raw
        cash = Capture(folder, "cash.json", "sim_trade_cash_info").raw
        positions = Capture(folder, "positions.json", "sim_trade_position_list").raw
        orders = Capture(folder, "orders.json", "sim_trade_history_order_list").raw

        self.account_id = str(account.get("account_id", "")).strip()
        self.trade_env = str(account.get("trade_env", "")).strip()
        if not self.account_id or not self.trade_env:
            raise TickError("account.json needs account_id and trade_env")

        self.cash_balance = _dec(cash.get("balance"), "cash.balance", non_negative=True)
        self.cash_mv = _dec(cash.get("mv"), "cash.mv", non_negative=True)
        self.nav = _dec(cash.get("total_asset"), "cash.total_asset", positive=True)

        rows = positions.get("positions", [])
        if not isinstance(rows, list):
            raise TickError("positions must be a list")
        self.positions = []
        self.option_positions = []
        self.option_shorts = []
        self.option_orders = []
        option_rows = {}
        for row in rows:
            if not isinstance(row, dict):
                raise TickError("each position must be an object")
            code = symbol_key(row.get("code") or row.get("symbol"))
            if not code:
                raise TickError("a position has no code")
            qty = int(_dec(row.get("qty", 0), f"position {code} qty"))
            if qty <= 0:
                if qty < 0 and split_options and is_option_code(code) and code not in self.option_shorts:
                    self.option_shorts.append(code)  # never opened by this desk: reported, not traded
                continue
            if split_options and is_option_code(code):
                option_rows[code] = self._option_position(row, code, qty)
                continue
            self.positions.append(
                {
                    "symbol": code,
                    "qty": qty,
                    "buy_avg_price": _dec(
                        row.get("buy_avg_price", 0), f"position {code} buy_avg_price"
                    ),
                }
            )
        self.held = {item["symbol"] for item in self.positions}
        self.option_positions = [option_rows[code] for code in sorted(option_rows)]

        rows = orders.get("orders", [])
        if not isinstance(rows, list):
            raise TickError("orders must be a list")
        self.orders = [self._order(row) for row in rows]
        if split_options:
            self.option_orders = [o for o in self.orders if is_option_code(o["symbol"])]
            self.orders = [o for o in self.orders if not is_option_code(o["symbol"])]

    @staticmethod
    def _option_position(row, code, qty):
        mark = row.get("cur_price")
        try:
            mark = _dec(mark, f"position {code} cur_price", positive=True)
        except TickError:
            mark = None
        return {
            "symbol": code,
            "qty": qty,
            "buy_avg_price": _dec(
                row.get("buy_avg_price", 0), f"position {code} buy_avg_price", non_negative=True
            ),
            "cur_price": mark,
        }

    @staticmethod
    def _order(row):
        if not isinstance(row, dict):
            raise TickError("each order must be an object")
        code = symbol_key(row.get("code") or row.get("symbol"))
        if not code:
            raise TickError("an order has no code")
        try:
            order_id = int(str(row.get("order_id")))
        except (TypeError, ValueError) as exc:
            raise TickError(f"order for {code} has no integer order_id") from exc
        text = str(row.get("text") or "").strip()
        stamp = order_stamp(row.get("create_time"))
        side = row.get("order_side", row.get("side"))
        return {
            "order_id": order_id,
            "symbol": code,
            "side": int(_dec(side, f"order {order_id} order_side")),
            "qty": int(_dec(row.get("qty"), f"order {order_id} qty")),
            "price": _dec(row.get("price", 0), f"order {order_id} price", non_negative=True),
            "status": int(_dec(row.get("status"), f"order {order_id} status")),
            "cum_qty": int(_dec(row.get("cum_qty", 0), f"order {order_id} cum_qty")),
            "avg_fill_price": _dec(
                row.get("avg_fill_price", 0), f"order {order_id} avg_fill_price", non_negative=True
            ),
            "text": text,
            "create_time": stamp,
        }

    # -- derived views -----------------------------------------------------

    def today_orders(self, trade_date):
        return [
            o
            for o in self.orders
            if o["create_time"] is None or o["create_time"].date().isoformat() == trade_date
        ]

    def working(self, trade_date):
        return [o for o in self.today_orders(trade_date) if o["status"] == STATUS_WORKING]

    def entry_order_for(self, symbol, trade_date):
        found = [
            o
            for o in self.today_orders(trade_date)
            if o["symbol"] == symbol and o["side"] == SIDE_BUY and _ENTRY_TEXT.match(o["text"])
        ]
        if not found:
            return None
        found.sort(key=lambda o: (o["create_time"] or datetime.min, o["order_id"]))
        return found[-1]

    def stop_for(self, symbol, trade_date):
        order = self.entry_order_for(symbol, trade_date)
        if order is None:
            return None, None
        match = _ENTRY_TEXT.match(order["text"])
        return _dec(match["stop"], "stop from order text", positive=True), match["intent"]

    def entries_today(self, trade_date):
        return [
            o
            for o in self.today_orders(trade_date)
            if o["side"] == SIDE_BUY and o["status"] in (STATUS_WORKING, STATUS_FILLED)
        ]

    def symbols_traded_today(self, trade_date):
        return {
            o["symbol"]
            for o in self.today_orders(trade_date)
            if o["side"] == SIDE_BUY and o["status"] == STATUS_FILLED and o["cum_qty"] > 0
        }

    def buys_filled_today(self, trade_date):
        """Filled BUY orders of the date, counted per symbol."""
        counts = {}
        for o in self.today_orders(trade_date):
            if o["side"] == SIDE_BUY and o["status"] == STATUS_FILLED and o["cum_qty"] > 0:
                counts[o["symbol"]] = counts.get(o["symbol"], 0) + 1
        return counts

    def open_risk_usd(self, trade_date):
        total = ZERO
        for position in self.positions:
            stop, _ = self.stop_for(position["symbol"], trade_date)
            if stop is not None:
                total += position["qty"] * max(position["buy_avg_price"] - stop, ZERO)
        return total

    def positions_without_stop(self, trade_date):
        return [p["symbol"] for p in self.positions if self.stop_for(p["symbol"], trade_date)[0] is None]

    # -- option views (empty unless split_options) ---------------------------

    def option_today_orders(self, trade_date):
        return [
            o
            for o in self.option_orders
            if o["create_time"] is None or o["create_time"].date().isoformat() == trade_date
        ]

    def option_working(self, trade_date):
        return [o for o in self.option_today_orders(trade_date) if o["status"] == STATUS_WORKING]

    def option_fills(self, trade_date):
        """{contract: (contracts today's fills leave open, average buy price)}."""
        net = {}
        for order in self.option_today_orders(trade_date):
            if order["cum_qty"] <= 0:
                continue
            row = net.setdefault(order["symbol"], {"bought": 0, "sold": 0, "cost": ZERO})
            if order["side"] == SIDE_BUY:
                row["bought"] += order["cum_qty"]
                row["cost"] += order["cum_qty"] * order["avg_fill_price"]
            else:
                row["sold"] += order["cum_qty"]
        return {
            code: (row["bought"] - row["sold"], row["cost"] / row["bought"])
            for code, row in net.items()
            if row["bought"] > row["sold"]
        }

    def option_book_gaps(self, trade_date):
        """Contracts the position list shows short of today's fills: [(code, rows, fills)].

        Calls are never carried overnight, so today's fills say what must be
        held. A gap means the position list came back without a contract (or
        with fewer) or an order row is missing; it is never read as flat.
        """
        rows = {position["symbol"]: position["qty"] for position in self.option_positions}
        return [
            (code, rows.get(code, 0), net)
            for code, (net, _) in sorted(self.option_fills(trade_date).items())
            if net > rows.get(code, 0)
        ]

    def option_holdings(self, trade_date):
        """Calls held: the position rows, plus contracts only today's fills show.

        A contract with fills left open and no position row is taken as held
        (marked ``derived``) while the account's market value is above zero:
        the order list is the broker's own record, and a call left unmanaged
        can be exercised into shares at expiry. With a market value of zero
        nothing is held, so the fills are not trusted and nothing is sold.
        """
        held = {position["symbol"]: position for position in self.option_positions}
        if self.cash_mv > ZERO:
            for code, (net, average) in self.option_fills(trade_date).items():
                if code not in held:
                    held[code] = {
                        "symbol": code,
                        "qty": net,
                        "buy_avg_price": average,
                        "cur_price": None,
                        "derived": True,
                    }
        return [held[code] for code in sorted(held)]

    def option_exposure(self, trade_date):
        """Contracts held or with a working order: the date is not flat while any exists."""
        return {p["symbol"] for p in self.option_holdings(trade_date)} | {
            o["symbol"] for o in self.option_working(trade_date)
        }

    def option_underlyings(self, trade_date):
        """Underlyings with a call held or a working option BUY."""
        codes = {p["symbol"] for p in self.option_holdings(trade_date)} | {
            o["symbol"] for o in self.option_working(trade_date) if o["side"] == SIDE_BUY
        }
        return {parse_option_code(code)[0] for code in codes}

    def option_underlyings_bought(self, trade_date):
        """Underlyings with an option BUY working or filled today (one entry each)."""
        return {
            parse_option_code(o["symbol"])[0]
            for o in self.option_today_orders(trade_date)
            if o["side"] == SIDE_BUY
            and (o["status"] == STATUS_WORKING or (o["status"] == STATUS_FILLED and o["cum_qty"] > 0))
        }

    def option_open_risk_usd(self, trade_date, settings):
        """Premium at risk in held calls: the whole cost plus the fee of the sale."""
        total = ZERO
        for position in self.option_holdings(trade_date):
            total += position["qty"] * position["buy_avg_price"] * settings["multiplier"]
            total += option_fee(position["qty"], settings)
        return total

    def option_working_premium(self, trade_date, settings):
        return sum(
            (
                o["qty"] * o["price"] * settings["multiplier"]
                for o in self.option_working(trade_date)
                if o["side"] == SIDE_BUY
            ),
            ZERO,
        )


def load_quotes(folder):
    capture = Capture(folder, "quotes.json", ("quote_stock_quote", "quote_market_snapshot"))
    rows = capture.raw.get("quotes", [])
    if not isinstance(rows, list) or not rows:
        raise TickError("quotes.json needs a non-empty quotes list")
    quotes = {}
    for row in rows:
        if not isinstance(row, dict):
            raise TickError("each quote must be an object")
        symbol = symbol_key(row.get("symbol") or row.get("code"))
        if not symbol:
            raise TickError("a quote has no symbol")
        quotes[symbol] = row
    return quotes


def quote_fields(quotes, symbol):
    row = quotes.get(symbol)
    if row is None:
        raise TickError(f"no quote for {symbol}")

    def field(compact, raw):
        value = row.get(compact)
        return value if value not in (None, "") else row.get(raw)

    values = {
        "bid": _dec(field("bid", "bid_price"), f"{symbol} bid", positive=True),
        "ask": _dec(field("ask", "ask_price"), f"{symbol} ask", positive=True),
        "last": _dec(field("last", "last_price"), f"{symbol} last", positive=True),
        "open": _dec(field("open", "open_price"), f"{symbol} open", positive=True),
        "prev_close": _dec(field("prev_close", "prev_close_price"), f"{symbol} prev_close", positive=True),
        "update_time": row.get("update_time"),
    }
    if values["bid"] >= values["ask"]:
        raise TickError(f"{symbol} bid is not below ask")
    if not (values["bid"] * Decimal("0.99") <= values["last"] <= values["ask"] * Decimal("1.01")):
        raise TickError(f"{symbol} last is not near the bid/ask")
    return values


def quote_age_ok(values, now_utc, max_age):
    stamp = values.get("update_time")
    if stamp is None:
        return True
    try:
        moment = datetime.fromtimestamp(float(Decimal(str(stamp))) / 1000, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return False
    age = (now_utc - moment).total_seconds()
    return -max_age <= age <= max_age


def _kline_path(folder, symbol):
    ticker = symbol.split(".", 1)[-1]
    for name in (f"kline_{ticker}.json", f"kline_{symbol}.json"):
        path = os.path.join(folder, name)
        if os.path.exists(path):
            return path
    if symbol == "US.SPY":
        legacy = os.path.join(folder, "kline.json")
        if os.path.exists(legacy):
            return legacy
    return None


def _bar_range(bars, trade_date, symbol):
    """(status, (high, low, mid)) for the END-labelled 10:00 ET bar."""
    if not isinstance(bars, list):
        raise TickError(f"{symbol} kline bars must be a list")
    target = datetime.fromisoformat(f"{trade_date}T10:00:00")
    session_start = datetime.fromisoformat(f"{trade_date}T09:30:00")
    for bar in bars:
        if not isinstance(bar, dict) or "time_key" not in bar:
            raise TickError("each bar needs time_key")
        stamp = epoch_to_et(bar["time_key"])
        if stamp != target or not session_start < stamp <= target:
            continue  # extended-hours bars and other checkpoints are ignored
        high = _dec(bar.get("high"), f"{symbol} bar high", positive=True)
        low = _dec(bar.get("low"), f"{symbol} bar low", positive=True)
        if high <= low:
            return "INVALID", None
        return "OK", (high, low, (high + low) / 2)
    return "MISSING", None


def _cache_path(cache_dir, trade_date):
    return os.path.join(cache_dir, f"{trade_date}.json")


def _cached_ranges(cache_dir, trade_date):
    """Per-symbol ranges for the date, or None for a missing/old-format cache."""
    path = _cache_path(cache_dir, trade_date)
    if not os.path.exists(path):
        return None
    data = _json(path)
    if (
        not isinstance(data, dict)
        or data.get("trade_date") != trade_date
        or data.get("format") != CACHE_FORMAT
        or not isinstance(data.get("ranges"), dict)
    ):
        return None  # the old single-range format is treated as missing
    ranges = {}
    for symbol, row in data["ranges"].items():
        if not isinstance(row, dict):
            ranges[symbol] = None
            continue
        try:
            high = _dec(row.get("or_high"), f"cached {symbol} or_high", positive=True)
            low = _dec(row.get("or_low"), f"cached {symbol} or_low", positive=True)
            mid = _dec(row.get("or_mid"), f"cached {symbol} or_mid", positive=True)
        except TickError:
            ranges[symbol] = None
            continue
        ranges[symbol] = (high, low, mid) if high > low else None
    return ranges


def load_opening_ranges(folder, trade_date, cache_dir, universe, log, now_text, incremental=False):
    """Return (ranges, source, wrote_cache); ranges maps symbol -> tuple or None.

    ``incremental`` (config ``opening_range_incremental``) lets a later tick add
    symbols the date's cache does not hold yet: a symbol whose kline was not
    captured, or came back without the 10:00 bar, is left out of the cache and
    asked for again, and an entry already cached is never changed.
    """
    cached = _cached_ranges(cache_dir, trade_date) if cache_dir else None
    if cached is not None and not incremental:
        return cached, "cache", False
    ranges = dict(cached or {})
    captured = False
    for item in universe["symbols"]:
        symbol = item["symbol"]
        if symbol in ranges:
            continue
        path = _kline_path(folder, symbol)
        if path is None:
            if not incremental:
                ranges[symbol] = None
            continue
        status, value = _bar_range(_json(path).get("bars"), trade_date, symbol)
        if status == "MISSING" and incremental:
            continue
        captured = True
        if status == "INVALID":
            log.add(
                "opening_range",
                "NO_ENTRY",
                "OR_UNAVAILABLE",
                symbol=symbol,
                detail="opening-range high is not above its low",
            )
        ranges[symbol] = value
    if cached is not None:
        if not captured:
            return cached, "cache", False
        wrote = write_cache(cache_dir, trade_date, ranges, now_text, merge=True)
        return ranges, "merge", wrote
    if not captured:
        return ranges, "missing", False
    wrote = write_cache(cache_dir, trade_date, ranges, now_text)
    return ranges, "capture", wrote


def _range_row(value):
    if value is None:
        return None
    return {"or_high": str(value[0]), "or_low": str(value[1]), "or_mid": str(value[2])}


def write_cache(cache_dir, trade_date, ranges, now_text, merge=False):
    """Write the date's cache once; ``merge`` only adds symbols it lacks."""
    if not cache_dir:
        return False
    path = _cache_path(cache_dir, trade_date)
    existing = None
    if os.path.exists(path):
        try:
            existing = _json(path)
        except TickError:
            existing = None
        if not (
            isinstance(existing, dict)
            and existing.get("format") == CACHE_FORMAT
            and existing.get("trade_date") == trade_date
        ):
            existing = None
    if existing is not None and not merge:
        return False
    os.makedirs(cache_dir, exist_ok=True)
    if existing is not None and isinstance(existing.get("ranges"), dict):
        rows = dict(existing["ranges"])
        added = [symbol for symbol in ranges if symbol not in rows]
        if not added:
            return False
        for symbol in added:
            rows[symbol] = _range_row(ranges[symbol])
        payload = dict(existing)
        payload["ranges"] = rows
        payload["updated_ts"] = now_text
    else:
        payload = {
            "trade_date": trade_date,
            "format": CACHE_FORMAT,
            "ranges": {symbol: _range_row(value) for symbol, value in ranges.items()},
            "written_ts": now_text,
        }
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=True, indent=2, sort_keys=True)
        handle.write("\n")
    os.replace(temp, path)
    return True


def _state_day_path(state_dir, trade_date):
    return os.path.join(state_dir, STATE_DAY.format(date=trade_date))


def _state_halt_path(state_dir):
    return os.path.join(state_dir, STATE_HALT)


def _read_day(state_dir, trade_date):
    path = _state_day_path(state_dir, trade_date)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise StateError(f"cannot read {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise StateError(f"invalid state file {path}: {exc}") from exc
    if not isinstance(data, dict) or data.get("trade_date") != trade_date:
        raise StateError(f"{path} is not a day file for {trade_date}")
    try:
        start = _dec(data.get("nav_day_start"), "nav_day_start", positive=True)
        last = _dec(data.get("nav_last"), "nav_last", positive=True)
    except TickError as exc:
        raise StateError(str(exc)) from exc
    return {
        "nav_day_start": start,
        "nav_last": last,
        "day_stop": data.get("day_stop") is True,
        "day_stop_reason": data.get("day_stop_reason"),
        "day_stop_since": data.get("day_stop_since"),
        "flat_at": data.get("flat_at"),
        "flat_reason": data.get("flat_reason"),
    }


def _write_state(path, payload):
    folder = os.path.dirname(os.path.abspath(path))
    try:
        os.makedirs(folder, exist_ok=True)
        temp = path + ".tmp"
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=True, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(temp, path)
    except OSError as exc:
        raise StateError(f"cannot write {path}: {exc}") from exc


def update_day(state_dir, trade_date, nav, base, daily_loss_pct, now_text, log, write=True):
    """Record or update the day file; return its values. Never resets the start."""
    existing = _read_day(state_dir, trade_date)
    if existing is None:
        day_start = nav
        day_stop = False
        reason = None
        since = None
        flat_at = None
        flat_reason = None
        first = True
    else:
        day_start = existing["nav_day_start"]
        day_stop = existing["day_stop"]
        reason = existing["day_stop_reason"]
        since = existing["day_stop_since"]
        flat_at = existing["flat_at"]
        flat_reason = existing["flat_reason"]
        first = False
    loss_limit = daily_loss_pct * base
    loss = nav - day_start
    if not day_stop and loss <= -loss_limit:
        day_stop = True
        reason = "DAILY_LOSS_LIMIT"
        since = now_text
        log.add(
            "state",
            "STATE_CHANGE",
            "DAILY_LOSS_LIMIT",
            detail=f"nav {nav} nav_day_start {day_start} loss {loss} limit -{loss_limit}",
        )
    elif first:
        log.add("state", "STATE_CHANGE", "DAY_START_RECORDED", detail=f"nav_day_start {day_start}")
    if write:
        _write_state(
            _state_day_path(state_dir, trade_date),
            {
                "trade_date": trade_date,
                "nav_day_start": str(day_start),
                "nav_last": str(nav),
                "day_stop": day_stop,
                "day_stop_reason": reason,
                "day_stop_since": since,
                "flat_at": flat_at,
                "flat_reason": flat_reason,
                "updated_ts": now_text,
            },
        )
    return {
        "nav_day_start": day_start,
        "nav_last": nav,
        "day_stop": day_stop,
        "reason": reason,
        "flat_at": flat_at,
        "flat_reason": flat_reason,
    }


def mark_flat(state_dir, trade_date, reason, now_text, log, write=True):
    """Record a flat capture in the day file; the first record is kept."""
    existing = _read_day(state_dir, trade_date)
    if existing is None:
        return None
    if existing["flat_at"]:
        return existing["flat_at"]
    if write:
        _write_state(
            _state_day_path(state_dir, trade_date),
            {
                "trade_date": trade_date,
                "nav_day_start": str(existing["nav_day_start"]),
                "nav_last": str(existing["nav_last"]),
                "day_stop": existing["day_stop"],
                "day_stop_reason": existing["day_stop_reason"],
                "day_stop_since": existing["day_stop_since"],
                "flat_at": now_text,
                "flat_reason": reason,
                "updated_ts": now_text,
            },
        )
    log.add(
        "state",
        "STATE_CHANGE",
        "FLAT_RECORDED",
        detail=f"{reason} flat at {now_text}, no position and no working order",
    )
    return now_text


def rotation_settings(config):
    """The ``rotation`` block with defaults, or None when rotation is off."""
    block = config.get("rotation")
    if block is None:
        return None
    if not isinstance(block, dict) or not isinstance(block.get("enabled"), bool):
        raise TickError("config rotation.enabled must be true or false")
    if not block["enabled"]:
        return None
    settings = {
        "take_profit_pct": None,
        "trail_arm_pct": None,
        "trail_pct": None,
        "same_fire": False,
        "max_trades_per_symbol": 1,
        "reentry_above_peak": True,
    }
    settings.update({key: value for key, value in block.items() if key in settings})
    for key in ("take_profit_pct", "trail_arm_pct", "trail_pct"):
        value = settings[key]
        if value is None:
            continue
        if isinstance(value, bool):
            raise TickError(f"config rotation.{key} must be a positive number or null")
        settings[key] = _dec(value, f"config rotation.{key}", positive=True)
    if (settings["trail_arm_pct"] is None) != (settings["trail_pct"] is None):
        raise TickError("config rotation.trail_arm_pct and trail_pct are set together or not at all")
    if settings["trail_pct"] is not None and settings["trail_pct"] >= ONE:
        raise TickError("config rotation.trail_pct must be below 1")
    for key in ("same_fire", "reentry_above_peak"):
        if not isinstance(settings[key], bool):
            raise TickError(f"config rotation.{key} must be true or false")
    count = settings["max_trades_per_symbol"]
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        raise TickError("config rotation.max_trades_per_symbol must be a positive integer")
    return settings


KIND_BREAKOUT = "BREAKOUT"
KIND_PICK = "AGENT_PICK"
KIND_FALLBACK = "FALLBACK"
_KIND_RANK = {KIND_BREAKOUT: 0, KIND_PICK: 1, KIND_FALLBACK: 2}
_KIND_SUFFIX = {KIND_BREAKOUT: "", KIND_PICK: "-AP", KIND_FALLBACK: "-FB"}
PICKS_FILE = "picks.json"
PICK_REASON_MAX = 200


def agent_pick_settings(config):
    """The ``agent_picks`` block with defaults, or None when it is off."""
    block = config.get("agent_picks")
    if block is None:
        return None
    if not isinstance(block, dict) or not isinstance(block.get("enabled"), bool):
        raise TickError("config agent_picks.enabled must be true or false")
    if not block["enabled"]:
        return None
    settings = {"max_per_fire": 3, "max_per_date": 6}
    settings.update({key: value for key, value in block.items() if key in settings})
    for key, value in settings.items():
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise TickError(f"config agent_picks.{key} must be a positive integer")
    return settings


def load_picks(captures_dir, settings, listed, log):
    """``{symbol: (position, reason)}`` from the tick's ``picks.json``.

    The file is the Desk Chief's nomination, not an order. Anything wrong
    with it (unreadable, wrong shape, too many, a symbol off the watchlist,
    a repeat, no reason) makes the whole file void: logged, never a stop.
    """
    path = os.path.join(captures_dir, PICKS_FILE)
    if not os.path.exists(path):
        return {}

    def void(detail):
        log.add("gate", "ALERT", "AGENT_PICK_INVALID", detail=detail[:480])
        return {}

    try:
        data = _json(path)
    except TickError as exc:
        return void(str(exc))
    rows = data.get("picks") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return void("picks.json needs a picks list")
    if len(rows) > settings["max_per_fire"]:
        return void(f"{len(rows)} picks, at most {settings['max_per_fire']} per fire")
    picks = {}
    for row in rows:
        symbol = row.get("symbol") if isinstance(row, dict) else None
        reason = row.get("reason") if isinstance(row, dict) else None
        if not isinstance(symbol, str) or symbol not in listed:
            return void(f"pick {symbol!r} is not on this tick's watchlist")
        if symbol in picks:
            return void(f"{symbol} picked twice")
        if not isinstance(reason, str) or not reason.strip() or len(reason) > PICK_REASON_MAX or "\n" in reason:
            return void(f"{symbol} needs a one-line reason of at most {PICK_REASON_MAX} characters")
        picks[symbol] = (len(picks), reason.strip())
    for symbol, (_, reason) in picks.items():
        log.add("gate", "CANDIDATE", "AGENT_PICK", symbol=symbol, detail=reason)
    return picks


def fallback_settings(config):
    """The ``fallback`` block with defaults, or None when it is off."""
    block = config.get("fallback")
    if block is None:
        return None
    if not isinstance(block, dict) or not isinstance(block.get("enabled"), bool):
        raise TickError("config fallback.enabled must be true or false")
    if not block["enabled"]:
        return None
    settings = {"not_before": "10:30", "min_gain_pct": "0.01"}
    settings.update({key: value for key, value in block.items() if key in settings})
    if not re.fullmatch(r"\d{2}:\d{2}", str(settings["not_before"])):
        raise TickError("config fallback.not_before must be HH:MM")
    if isinstance(settings["min_gain_pct"], bool):
        raise TickError("config fallback.min_gain_pct must be a positive number")
    settings["min_gain_pct"] = _dec(settings["min_gain_pct"], "config fallback.min_gain_pct", positive=True)
    return settings


def _state_marks_path(state_dir, trade_date):
    return os.path.join(state_dir, STATE_MARKS.format(date=trade_date))


def read_marks(state_dir, trade_date):
    """``{symbol: {"intent", "peak", "day_peak"}}`` of the date; {} when absent."""
    path = _state_marks_path(state_dir, trade_date)
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise StateError(f"cannot read {path}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise StateError(f"invalid state file {path}: {exc}") from exc
    rows = data.get("symbols") if isinstance(data, dict) else None
    if not isinstance(rows, dict) or data.get("trade_date") != trade_date:
        raise StateError(f"{path} is not a marks file for {trade_date}")
    marks = {}
    try:
        for symbol, row in rows.items():
            marks[symbol] = {
                "intent": str(row.get("intent") or ""),
                "peak": _dec(row.get("peak"), f"marks {symbol} peak", positive=True),
                "day_peak": _dec(row.get("day_peak"), f"marks {symbol} day_peak", positive=True),
            }
    except (TickError, AttributeError) as exc:
        raise StateError(f"invalid state file {path}: {exc}") from exc
    return marks


def write_marks(state_dir, trade_date, marks, now_text):
    _write_state(
        _state_marks_path(state_dir, trade_date),
        {
            "trade_date": trade_date,
            "symbols": {
                symbol: {"intent": row["intent"], "peak": str(row["peak"]), "day_peak": str(row["day_peak"])}
                for symbol, row in sorted(marks.items())
            },
            "updated_ts": now_text,
        },
    )


def update_marks(marks, state, quotes, trade_date):
    """Raise each held symbol's peaks to its last price; True when one moved.

    ``peak`` belongs to the current entry (it restarts from the average cost
    when the entry intent changes); ``day_peak`` is the highest price seen
    while the symbol was held at any time of the date.
    """
    changed = False
    for position in state.positions:
        symbol = position["symbol"]
        if symbol not in quotes:
            continue
        try:
            last = quote_fields(quotes, symbol)["last"]
        except TickError:
            continue
        intent = state.stop_for(symbol, trade_date)[1] or ""
        row = marks.get(symbol)
        if row is None or row["intent"] != intent:
            peak = max(position["buy_avg_price"], last)
            day_peak = max(row["day_peak"], peak) if row is not None else peak
        else:
            peak = max(row["peak"], last)
            day_peak = max(row["day_peak"], peak)
        fresh = {"intent": intent, "peak": peak, "day_peak": day_peak}
        if fresh != row:
            marks[symbol] = fresh
            changed = True
    return changed


def profit_exits(state, quotes, marks, rotation, skip, log):
    """``{symbol: reason}`` for held symbols at the take-profit or the trail."""
    hits = {}
    target = rotation["take_profit_pct"]
    arm, trail = rotation["trail_arm_pct"], rotation["trail_pct"]
    for position in state.positions:
        symbol = position["symbol"]
        cost = position["buy_avg_price"]
        row = marks.get(symbol)
        if symbol in skip or row is None or symbol not in quotes:
            continue
        if cost <= ZERO:
            log.add("exit", "ALERT", "ROTATION_NO_COST", symbol=symbol, detail="position has no average cost")
            continue
        try:
            last = quote_fields(quotes, symbol)["last"]
        except TickError:
            continue
        if target is not None and last >= cost * (ONE + target):
            hits[symbol] = "TARGET_HIT"
            log.add("exit", "EXIT", "TARGET_HIT", symbol=symbol, detail=f"last {last} cost {cost} target {target}")
        elif trail is not None and row["peak"] >= cost * (ONE + arm) and last <= row["peak"] * (ONE - trail):
            hits[symbol] = "TRAIL_HIT"
            log.add(
                "exit",
                "EXIT",
                "TRAIL_HIT",
                symbol=symbol,
                detail=f"last {last} peak {row['peak']} cost {cost} arm {arm} trail {trail}",
            )
    return hits


def peak_closing_nav(state_dir, trade_date, first_day_start):
    """Highest nav_last of an earlier trade date, else the first day start."""
    try:
        names = os.listdir(state_dir)
    except FileNotFoundError:
        return first_day_start
    except OSError as exc:
        raise StateError(f"cannot read {state_dir}: {exc}") from exc
    earlier = []
    for name in names:
        match = _DAY_FILE.fullmatch(name)
        if match is None or match.group(1) >= trade_date:
            continue
        day = _read_day(state_dir, match.group(1))
        if day is not None:
            earlier.append(day["nav_last"])
    return max(earlier) if earlier else first_day_start


def halt_status(state_dir, trade_date, day_start, nav, base, dd_halt_pct, now_text, log, write=True):
    """True when HALT exists or the drawdown just wrote it; the file is never removed."""
    path = _state_halt_path(state_dir)
    try:
        halted = os.path.exists(path)
    except OSError as exc:
        raise StateError(f"cannot read {path}: {exc}") from exc
    if halted:
        return True
    peak = peak_closing_nav(state_dir, trade_date, day_start)
    drawdown = peak - nav
    limit = dd_halt_pct * base
    if drawdown < limit:
        return False
    if write:
        _write_state(
            path,
            {
                "reason": "DRAWDOWN_HALT",
                "trade_date": trade_date,
                "nav": str(nav),
                "peak_closing_nav": str(peak),
                "drawdown": str(drawdown),
                "limit": str(limit),
                "wrote_ts": now_text,
            },
        )
    log.add(
        "state",
        "STATE_CHANGE",
        "DRAWDOWN_HALT",
        detail=f"nav {nav} peak {peak} drawdown {drawdown} limit {limit}",
    )
    return True


class Log:
    def __init__(self, path, now_text, run_id, job, dry_run):
        self.path = path
        self.now = now_text
        self.run_id = run_id
        self.job = job
        self.dry_run = dry_run

    def add(self, stage, decision, reason, *, symbol=None, candidate_id=None, detail=""):
        if self.dry_run:
            detail = ("dry-run: " + detail).strip()
        decision_log.append(
            self.path,
            now=self.now,
            run_id=self.run_id,
            job=self.job,
            stage=stage,
            actor="v1_tick.py",
            decision=decision,
            reason_code=reason,
            symbol=symbol,
            candidate_id=candidate_id,
            detail=detail,
        )


def _entry_params(account_id, symbol, qty, price, text):
    return {
        "acc_id": account_id,
        "market": MARKET,
        "symbol": symbol,
        "order_type": LIMIT_ORDER,
        "order_side": SIDE_BUY,
        "qty": str(qty),
        "price": f"{price:.2f}",
        "order_trade_time_type": EXTENDED_HOURS,
        "text": text,
    }


def _exit_params(account_id, symbol, qty, price, text):
    params = _entry_params(account_id, symbol, qty, price, text)
    params["order_side"] = SIDE_SELL
    return params


def _submit(params, role, symbol, intent_id, text):
    return {
        "role": role,
        "symbol": symbol,
        "intent_id": intent_id,
        "text": text,
        "tool": "sim_trade_input_order",
        "params": params,
    }


def _cancel_action(account_id, order, reason):
    params = {"acc_id": account_id, "order_id": f"{order['order_id']}"}
    if is_option_code(order["symbol"]):
        # The shape the 2026-11-18 probe cancelled an option order with.
        params = {"acc_id": account_id, "market": MARKET, "order_id": f"{order['order_id']}"}
    return {
        "order_id": order["order_id"],
        "symbol": order["symbol"],
        "reason": reason,
        "tool": "sim_trade_cancel_order",
        "params": params,
    }


def _plan_exits(
    state,
    quotes,
    trade_date,
    account_id,
    now_utc,
    now_et,
    session,
    config,
    log,
    reason,
    symbols=None,
    strict=True,
):
    submits = []
    offset = flatten_offset(now_et, session, config)
    for position in state.positions:
        symbol = position["symbol"]
        if symbols is not None and symbol not in symbols:
            continue
        try:
            values = quote_fields(quotes, symbol)
            if not quote_age_ok(values, now_utc, int(config["quote_max_age_sec"])):
                raise TickError(f"{symbol} quote is stale")
        except TickError as exc:
            if strict:
                raise
            log.add("exit", "ALERT", "EXIT_UNPRICED", symbol=symbol, detail=str(exc))
            continue
        limit = exit_limit(values["bid"], offset)
        # With rotation a symbol can be sold more than once a date, so the
        # exit carries the tick's time; without it the text is as before.
        intent_id = f"{trade_date}-{symbol}" + (f"-{now_et.strftime('%H%M')}" if _rotation_on(config) else "")
        text = f"V1 EXIT {intent_id}"
        submits.append(
            _submit(
                _exit_params(account_id, symbol, position["qty"], limit, text),
                "EXIT",
                symbol,
                intent_id,
                text,
            )
        )
        log.add(
            "exit",
            "EXIT",
            reason,
            symbol=symbol,
            detail=f"qty {position['qty']} limit {limit} bid {values['bid']}",
        )
    return submits


def _rotation_on(config):
    block = config.get("rotation")
    return isinstance(block, dict) and block.get("enabled") is True


def _cancel_working_exits(state, trade_date, account_id, symbols, log, cancels):
    """Cancel a working SELL of a symbol that is about to be sold again."""
    seen = {c["order_id"] for c in cancels}
    for order in state.working(trade_date):
        if order["order_id"] in seen or order["side"] != SIDE_SELL or order["symbol"] not in symbols:
            continue
        cancels.append(_cancel_action(account_id, order, "EXIT_REPLACED"))
        log.add(
            "exit",
            "ENTRY_CANCELLED",  # the log's one word for a cancelled order, as FLATTEN uses it
            "EXIT_REPLACED",
            symbol=order["symbol"],
            detail=f"cancel {order['order_id']}",
        )


def _cancel_expired_entries(state, trade_date, account_id, now_utc, now_et, config, log, cancels):
    delay = int(config["entry_check_delay_sec"])
    seen = {c["order_id"] for c in cancels}
    for order in state.working(trade_date):
        if order["order_id"] in seen or order["side"] != SIDE_BUY:
            continue
        if not _ENTRY_TEXT.match(order["text"]) or order["create_time"] is None:
            continue
        created_utc = order["create_time"] + timedelta(hours=-et_offset(now_utc))
        if (now_utc.replace(tzinfo=None) - created_utc).total_seconds() < delay:
            continue
        cancels.append(_cancel_action(account_id, order, "REMAINDER"))
        log.add("exit", "ENTRY_CANCELLED", "REMAINDER", symbol=order["symbol"])


def _cancel_working_entries(state, trade_date, account_id, log, cancels):
    seen = {c["order_id"] for c in cancels}
    for order in state.working(trade_date):
        if order["order_id"] in seen or order["side"] != SIDE_BUY:
            continue
        if not _ENTRY_TEXT.match(order["text"]):
            continue
        cancels.append(_cancel_action(account_id, order, "G02_UNAUTHORISED"))
        log.add(
            "exit",
            "ENTRY_CANCELLED",
            "G02_UNAUTHORISED",
            symbol=order["symbol"],
            detail=f"cancel {order['order_id']}",
        )


def competition_entry_block(operator, now_utc):
    """Reason a COMPETITION ENTRY may not open new positions, or None.

    Applies whatever the rollout stage. Callers use it only on entry ticks,
    and must keep running exits, cancels and stop checks when it returns a
    reason: existing orders and positions are never left unmanaged.
    """
    if operator.get("account_profile") != "COMPETITION":
        return None
    stamp = operator.get("competition_authorised_utc")
    if not isinstance(stamp, str) or not stamp.strip():
        return "competition_authorised_utc is missing"
    try:
        authorised = parse_now(stamp)
    except TickError:
        return "competition_authorised_utc is not a UTC ISO 8601 timestamp"
    if authorised > now_utc:
        return "competition_authorised_utc is in the future"
    return None


def run_tick(
    *,
    now_text,
    captures_dir,
    config,
    operator,
    universe,
    calendar,
    log_path,
    cache_dir=None,
    state_dir=None,
    dry_run=False,
    watchlist_dir=None,
):
    now_utc = parse_now(now_text)
    now_et = et_time(now_utc)
    trade_date = now_et.date().isoformat()
    static_count = len(watchlist(universe))
    universe, watchlist_note = day_universe(universe, watchlist_dir, trade_date, config)
    status = calendar_status(calendar, trade_date)
    session = config["session"].get(status) if status in ("FULL", "HALF") else None
    job = JOB_SKIP if session is None else select_job(now_et, status, session)
    run_id = f"{trade_date}/{now_et.strftime('%H%M')}"
    log = Log(log_path, now_text, run_id, job, dry_run)
    result = {
        "run_id": run_id,
        "now": now_text,
        "trade_date": trade_date,
        "et_time": now_et.strftime("%H:%M:%S"),
        "calendar_status": status,
        "job": job,
        "account_id": None,
        "mode": "tick",
        "dry_run": dry_run,
        "day_stop": False,
        "halt": False,
        "date_complete": False,
        "state": None,
        "cancel": [],
        "submit": [],
        "notes": [],
    }
    if session is None:
        result["notes"].append("outside V1 job windows")
        return result
    if watchlist_dir:
        result["watchlist"] = {
            "symbols": len(watchlist(universe)),
            "screened": len(watchlist(universe)) - static_count,
        }
    if watchlist_note:
        log.add("watchlist", "ALERT", "WATCHLIST_FALLBACK", detail=watchlist_note)
        result["notes"].append(watchlist_note)

    entry_block = competition_entry_block(operator, now_utc) if job == JOB_ENTRY else None
    if entry_block:
        log.add("account", "ALERT", "G02_COMPETITION_UNAUTHORISED", detail=entry_block)
        result["notes"].append(
            "G02_COMPETITION_UNAUTHORISED: " + entry_block + "; entries skipped, exits only"
        )

    options = options_settings(config, lenient=True)
    if options is not None and options.get("invalid"):
        log.add("options", "ALERT", "OPT_CONFIG_INVALID", detail=options["invalid"][:480])
        result["notes"].append("options config invalid, no new option entry")

    state = State(captures_dir, split_options=options is not None)
    result["account_id"] = state.account_id
    expected = str(config["accounts"].get(operator["account_profile"], ""))
    if state.account_id != expected or state.trade_env != config["trade_env"]:
        log.add(
            "account",
            "ALERT",
            "G01_ACCOUNT_MISMATCH",
            detail=f"captured {state.account_id}/{state.trade_env} expected {expected}/{config['trade_env']}",
        )
        raise TickError("G01: the captured account is not the configured one")
    if watchlist_dir and not dry_run:
        exposed = set(state.held) | {o["symbol"] for o in state.working(trade_date) if o["side"] == SIDE_BUY}
        try:
            write_held(watchlist_dir, exposed, now_text)
        except OSError as exc:
            log.add("watchlist", "ALERT", "HELD_FILE_UNWRITTEN", detail=str(exc)[:480])

    universe_problems = validate_universe(universe, config)
    if universe_problems:
        log.add("universe", "ALERT", "G04_UNIVERSE_INVALID", detail="; ".join(universe_problems)[:480])
        if job == JOB_ENTRY:
            raise TickError("universe.json: " + "; ".join(universe_problems))
        result["notes"].append("universe.json invalid, exits only")

    base = _dec(config["capital_base_usd"], "config.capital_base_usd", positive=True)
    daily_loss_pct = _dec(config["daily_loss_limit_pct"], "daily_loss_limit_pct", positive=True)
    dd_halt_pct = _dec(config["dd_halt_pct"], "dd_halt_pct", positive=True)
    day = None
    halt = False
    if state_dir:
        try:
            if job == JOB_ENTRY and not os.path.isdir(state_dir):
                raise StateError(f"state directory {state_dir} does not exist")
            day = update_day(
                state_dir, trade_date, state.nav, base, daily_loss_pct, now_text, log, write=not dry_run
            )
            halt = halt_status(
                state_dir,
                trade_date,
                day["nav_day_start"],
                state.nav,
                base,
                dd_halt_pct,
                now_text,
                log,
                write=not dry_run,
            )
        except StateError as exc:
            if job == JOB_ENTRY:
                raise
            log.add("state", "ALERT", "STATE_CORRUPT", detail=str(exc))
            day = None
    elif job == JOB_ENTRY:
        raise TickError("--state-dir is required on an ENTRY tick")

    day_stop = bool(day and day["day_stop"])
    result["day_stop"] = day_stop
    result["halt"] = halt
    if day is not None:
        result["state"] = {
            "nav_day_start": str(day["nav_day_start"]),
            "nav_last": str(day["nav_last"]),
            "day_stop": day_stop,
        }
    if halt:
        result["mode"] = "HALT"
    elif day_stop:
        result["mode"] = "DAY_STOP"

    if job == JOB_SKIP and not halt and not day_stop:
        result["notes"].append("outside V1 job windows")
        return result

    # The completion flag comes only from a capture that shows the account flat
    # with no working order; no later tick may open a position on this date.
    after_entry_end = _minutes(now_et.strftime("%H:%M")) >= _minutes(session["entry_end"])
    flat_now = day is not None and not state.positions and not state.working(trade_date)
    if options is not None:
        gaps = state.option_book_gaps(trade_date)
        if gaps:
            detail = "; ".join(f"{code} position list {rows} fills {fills}" for code, rows, fills in gaps)
            log.add("options", "ALERT", "OPT_BOOK_MISMATCH", detail=detail[:480])
            result["notes"].append("OPT_BOOK_MISMATCH: " + detail[:200])
        if state.option_shorts:
            detail = ", ".join(state.option_shorts)
            log.add("options", "ALERT", "OPT_SHORT_POSITION", detail=detail[:480])
            result["notes"].append("OPT_SHORT_POSITION: " + detail[:200])
        if state.option_exposure(trade_date) or state.option_shorts or (gaps and state.cash_mv > ZERO):
            flat_now = False  # a call is held, an option order is working, or the book is unclear
    if flat_now and (halt or day_stop or after_entry_end):
        reason = "HALT" if halt else ("DAY_STOP" if day_stop else "AFTER_ENTRY")
        mark_flat(state_dir, trade_date, reason, now_text, log, write=not dry_run)
        result["date_complete"] = True
        if not halt and not day_stop:
            result["mode"] = "DONE"
            result["notes"].append(f"flat after {session['entry_end']} ET, no position or working order")
            result["notes"].append("date complete, later ticks skip")
            return result

    quotes = load_quotes(captures_dir) if os.path.exists(os.path.join(captures_dir, "quotes.json")) else {}
    cancels = []

    if halt or day_stop:
        reason = "HALT_EXIT" if halt else "DAY_STOP_EXIT"
        for order in state.working(trade_date):
            cancels.append(_cancel_action(state.account_id, order, "HALT" if halt else "DAY_STOP"))
            log.add(
                "exit",
                "ENTRY_CANCELLED",
                reason,
                symbol=order["symbol"],
                detail=f"cancel {order['order_id']}",
            )
        if state.positions:
            result["submit"].extend(
                _plan_exits(
                    state,
                    quotes,
                    trade_date,
                    state.account_id,
                    now_utc,
                    now_et,
                    session,
                    config,
                    log,
                    reason,
                    strict=False,
                )
            )
        result["cancel"] = cancels
        result["notes"].append("HALT active, exits only" if halt else "DAY_STOP active, exits only")
        if not result["submit"] and not cancels:
            result["notes"].append("nothing to do")
        return result

    if job != JOB_FLATTEN:
        _cancel_expired_entries(state, trade_date, state.account_id, now_utc, now_et, config, log, cancels)
    if entry_block:
        _cancel_working_entries(state, trade_date, state.account_id, log, cancels)

    unknown = state.positions_without_stop(trade_date)
    for symbol in unknown:
        log.add("exit", "ALERT", "STOP_UNKNOWN", symbol=symbol, detail="entry order text carries no stop")

    stop_hits = set()
    if job != JOB_FLATTEN:
        for position in state.positions:
            symbol = position["symbol"]
            stop, _ = state.stop_for(symbol, trade_date)
            if stop is None or symbol not in quotes:
                continue
            values = quote_fields(quotes, symbol)
            if values["last"] <= stop:
                stop_hits.add(symbol)
                log.add("exit", "EXIT", "STOP_HIT", symbol=symbol, detail=f"last {values['last']} stop {stop}")

    # CHG-14 rotation: take-profit and trailing exits, off unless config
    # ``rotation.enabled`` is true. A bad block refuses an ENTRY tick and
    # never blocks the exits of a later one.
    try:
        rotation = rotation_settings(config)
    except TickError as exc:
        if job == JOB_ENTRY:
            raise
        log.add("exit", "ALERT", "ROTATION_CONFIG", detail=str(exc)[:480])
        rotation = None
    marks = {}
    profit_hits = {}
    if rotation and job != JOB_FLATTEN and state_dir:
        try:
            marks = read_marks(state_dir, trade_date)
        except StateError as exc:
            log.add("state", "ALERT", "MARKS_UNREADABLE", detail=str(exc)[:480])
            marks = {}
        if state.positions and quotes:
            moved = update_marks(marks, state, quotes, trade_date)
            profit_hits = profit_exits(state, quotes, marks, rotation, set(stop_hits) | set(unknown), log)
            if moved and not dry_run:
                try:
                    write_marks(state_dir, trade_date, marks, now_text)
                except StateError as exc:
                    log.add("state", "ALERT", "MARKS_UNWRITTEN", detail=str(exc)[:480])

    if job == JOB_FLATTEN:
        for order in state.working(trade_date):
            cancels.append(_cancel_action(state.account_id, order, "FLATTEN"))
            log.add("exit", "ENTRY_CANCELLED", "FLATTEN", symbol=order["symbol"], detail=f"cancel {order['order_id']}")
        if state.positions:
            if not quotes:
                raise TickError("FLATTEN needs quotes.json")
            result["submit"].extend(
                _plan_exits(state, quotes, trade_date, state.account_id, now_utc, now_et, session, config, log, "TIME_EXIT")
            )
    elif stop_hits or unknown or profit_hits:
        exits = set(stop_hits) | set(unknown)
        if not quotes:
            raise TickError("stop exit needs quotes.json")
        if rotation:
            _cancel_working_exits(
                state, trade_date, state.account_id, exits | set(profit_hits), log, cancels
            )
        if exits:
            result["submit"].extend(
                _plan_exits(
                    state,
                    quotes,
                    trade_date,
                    state.account_id,
                    now_utc,
                    now_et,
                    session,
                    config,
                    log,
                    "STOP_HIT" if stop_hits else "STOP_UNKNOWN",
                    symbols=exits,
                )
            )
        for reason in ("TARGET_HIT", "TRAIL_HIT"):
            chosen = {symbol for symbol, why in profit_hits.items() if why == reason}
            if chosen:
                result["submit"].extend(
                    _plan_exits(
                        state,
                        quotes,
                        trade_date,
                        state.account_id,
                        now_utc,
                        now_et,
                        session,
                        config,
                        log,
                        reason,
                        symbols=chosen,
                    )
                )

    # Without rotation a stop hit ends the tick's entries, as before. With
    # ``rotation.same_fire`` the names being sold in this tick count as closed
    # and their slots and exposure are offered to new entries at once.
    same_fire = bool(rotation and rotation["same_fire"])
    if job == JOB_ENTRY and not unknown and not entry_block and (same_fire or not stop_hits):
        signals = [] if options is not None and options["underlyings"] else None
        if signals is not None:
            result["option_signals"] = signals  # filled by _plan_entries, read by v1_options.py
        result["submit"].extend(
            _plan_entries(
                state=state,
                quotes=quotes,
                trade_date=trade_date,
                now_text=now_text,
                now_utc=now_utc,
                now_et=now_et,
                config=config,
                operator=operator,
                universe=universe,
                captures_dir=captures_dir,
                cache_dir=cache_dir,
                log=log,
                notes=result["notes"],
                nav_day_start=day["nav_day_start"] if day is not None else state.nav,
                base=base,
                calendar=calendar,
                options=options,
                rotation=rotation,
                marks=marks,
                exiting=(set(stop_hits) | set(profit_hits)) if same_fire else (),
                signals=signals,
            )
        )
    elif job == JOB_MONITOR and not state.positions:
        result["notes"].append("flat")

    result["cancel"] = cancels
    if not result["submit"] and not cancels and not result["notes"]:
        result["notes"].append("nothing to do")
    return result


def _plan_entries(
    *,
    state,
    quotes,
    trade_date,
    now_text,
    now_utc,
    now_et,
    config,
    operator,
    universe,
    captures_dir,
    cache_dir,
    log,
    notes,
    nav_day_start,
    base,
    calendar,
    options=None,
    rotation=None,
    marks=None,
    exiting=(),
    signals=None,
):
    regime_symbol = universe["regime_symbol"]
    # Ranges load and cache before the regime check so a non-SUNNY tick still
    # fills the cache and later ticks of the date capture no kline.
    incremental, _ = range_capture_options(config)
    ranges, source, wrote = load_opening_ranges(
        captures_dir, trade_date, cache_dir, universe, log, now_text, incremental
    )
    if source == "missing":
        log.add("opening_range", "NO_ENTRY", "OR_UNAVAILABLE", detail="no kline capture for any symbol")
        notes.append("opening ranges missing")
    if source in ("capture", "merge") and wrote:
        log.add(
            "opening_range",
            "STATE_CHANGE",
            "OPENING_RANGE_CACHED",
            detail=f"{sum(1 for value in ranges.values() if value)} symbols"
            + (" after a later capture" if source == "merge" else ""),
        )
    regime_range = ranges.get(regime_symbol)
    if regime_range is not None:
        log.add(
            "opening_range",
            "CANDIDATE",
            "OPENING_RANGE_OK",
            symbol=regime_symbol,
            detail=f"high {regime_range[0]} low {regime_range[1]} src {source}",
        )

    try:
        regime = quote_fields(quotes, regime_symbol)
    except TickError as exc:
        log.add("regime", "NO_ENTRY", "QUOTE_INVALID_REGIME", symbol=regime_symbol, detail=str(exc))
        notes.append("regime quote invalid")
        return []
    if regime["last"] > regime["open"] and regime["last"] > regime["prev_close"]:
        label = "SUNNY"
    elif regime["last"] < regime["open"] and regime["last"] < regime["prev_close"]:
        label = "RAINY"
    else:
        label = "CLOUDY"
    # CHG-11: config ``regime_filter_enabled`` false keeps the regime in the
    # log and the notes but no longer stops entries on a non-SUNNY tick.
    regime_filter = config.get("regime_filter_enabled", True)
    if not isinstance(regime_filter, bool):
        raise TickError("config regime_filter_enabled must be true or false")
    regime_passes = label == "SUNNY" or not regime_filter
    log.add(
        "regime",
        "CANDIDATE" if regime_passes else "NO_ENTRY",
        "REGIME_" + label,
        symbol=regime_symbol,
        detail="" if regime_filter else "regime filter off",
    )
    if label != "SUNNY":
        notes.append(f"regime {label}" if regime_filter else f"regime {label} (filter off)")
        if regime_filter:
            return []
    if source == "missing":
        return []

    working = state.working(trade_date)
    working_symbols = {o["symbol"] for o in working}
    traded = state.symbols_traded_today(trade_date)
    entries_today = len(state.entries_today(trade_date))
    # Rotation: a name being sold in this tick no longer holds a slot, a group
    # place or exposure; a symbol may be bought again up to the configured
    # count, and only above the highest price seen while it was held.
    exiting = set(exiting) & state.held
    marks = marks or {}
    buys_filled = state.buys_filled_today(trade_date)
    max_trades = rotation["max_trades_per_symbol"] if rotation else 1
    group_counts = {}
    for symbol in state.held:
        if symbol in exiting:
            continue
        group = _group_of(universe, symbol)
        if group:
            group_counts[group] = group_counts.get(group, 0) + 1
    for order in working:
        if order["side"] == SIDE_BUY:
            group = _group_of(universe, order["symbol"])
            if group:
                group_counts[group] = group_counts.get(group, 0) + 1

    max_positions = int(config["max_concurrent_positions"])
    max_entries = int(config["max_entries_per_day"])
    max_orders = int(config["max_orders_per_day"])
    orders_today = len(state.today_orders(trade_date))
    nav = min(state.nav, base)
    day_start = min(nav_day_start, base)
    # The caps use the base-capped NAV; the day-loss term must use the real
    # NAV change or a realised loss above the base would not consume budget.
    day_pnl = state.nav - nav_day_start
    open_risk = state.open_risk_usd(trade_date)
    gross_used = state.cash_mv
    for position in state.positions:
        if position["symbol"] in exiting and position["symbol"] in quotes:
            try:
                gross_used -= position["qty"] * quote_fields(quotes, position["symbol"])["last"]
            except TickError:
                pass
    gross_used = max(gross_used, ZERO)
    gross_used += sum((o["qty"] * o["price"] for o in working if o["side"] == SIDE_BUY), ZERO)
    option_slots = 0
    option_underlyings = set()
    option_bought = set()
    if options is not None:
        # CHG-13: a call takes the slot, the entry and the budget its
        # underlying would have taken as shares.
        option_underlyings = state.option_underlyings(trade_date)
        share_side = set(state.held) | {o["symbol"] for o in working if o["side"] == SIDE_BUY}
        # CHG-21: with ``max_positions`` the calls are counted on their own
        # and leave the share slots and the group counts alone.
        own_slots = options["max_positions"] > 0
        for symbol in sorted(set() if own_slots else option_underlyings - share_side):
            option_slots += 1
            group = _group_of(universe, symbol)
            if group:
                group_counts[group] = group_counts.get(group, 0) + 1
        share_entries = {o["symbol"] for o in state.entries_today(trade_date)}
        option_bought = state.option_underlyings_bought(trade_date)
        entries_today += len(option_bought - share_entries)
        orders_today += len(state.option_today_orders(trade_date))
        if not options["premium_pct"] > ZERO:
            # CHG-21: a call sized by premium is outside the day-loss budget
            # of the shares; its loss reaches the desk through NAV (DAY_STOP).
            open_risk += state.option_open_risk_usd(trade_date, options)
        gross_used += state.option_working_premium(trade_date, options)
    worst_case = sizing.worst_case_loss_from_pnl(open_risk, day_pnl)
    # Slots in use: positions that stay, plus working orders. With rotation a
    # working SELL is not a second slot for a position already counted.
    slots_used = len(state.positions) - len(exiting)
    slots_used += len([o for o in working if o["side"] == SIDE_BUY]) if rotation else len(working)
    slots_used += option_slots

    try:
        fallback = fallback_settings(config)
    except TickError as exc:
        log.add("gate", "ALERT", "FALLBACK_CONFIG", detail=str(exc)[:480])
        fallback = None
    if fallback and now_et.strftime("%H:%M") < fallback["not_before"]:
        fallback = None

    def fallback_ok(values, or_mid):
        """CHG-18: up on the day by the configured amount and not below the range mid."""
        if not fallback or values["open"] <= ZERO:
            return False
        return values["last"] / values["open"] - ONE >= fallback["min_gain_pct"] and values["last"] >= or_mid

    try:
        pick_settings = agent_pick_settings(config)
    except TickError as exc:
        log.add("gate", "ALERT", "AGENT_PICK_CONFIG", detail=str(exc)[:480])
        pick_settings = None
    picked = load_picks(captures_dir, pick_settings, set(watchlist(universe)), log) if pick_settings else {}
    picks_sent = len(
        [o for o in state.entries_today(trade_date) if f"{_KIND_SUFFIX[KIND_PICK]} stop=" in o["text"]]
    )

    candidates = []
    for item in universe["symbols"]:
        symbol = item["symbol"]
        if not item.get("enabled"):
            continue
        rejected = static_rejection(item, trade_date, config, calendar)
        if rejected:
            log.add("gate", "REJECT", rejected[0], symbol=symbol, detail=rejected[1])
            continue
        if symbol not in quotes:
            log.add("gate", "REJECT", "G06_QUOTE_MISSING", symbol=symbol)
            continue
        try:
            values = quote_fields(quotes, symbol)
        except TickError as exc:
            log.add("gate", "REJECT", "G06_QUOTE", symbol=symbol, detail=str(exc))
            continue
        halted = halt_rejection(quotes[symbol], item)
        if halted:
            log.add("gate", "REJECT", halted[0], symbol=symbol, detail=halted[1])
            continue
        if not quote_age_ok(values, now_utc, int(config["quote_max_age_sec"])):
            log.add("gate", "REJECT", "G06_STALE", symbol=symbol)
            continue
        rng = ranges.get(symbol)
        if rng is None:
            log.add("opening_range", "NO_ENTRY", "OR_UNAVAILABLE", symbol=symbol)
            continue
        or_high, or_low, or_mid = rng
        kind = KIND_BREAKOUT
        if not values["last"] > or_high and symbol in picked:
            kind = KIND_PICK
        elif not values["last"] > or_high and fallback_ok(values, or_mid):
            kind = KIND_FALLBACK
        elif not values["last"] > or_high:
            log.add(
                "opening_range",
                "NO_ENTRY",
                "BELOW_OR_HIGH",
                symbol=symbol,
                detail=f"last {values['last']} or_high {or_high}",
            )
            continue
        mid = (values["bid"] + values["ask"]) / 2
        if (values["ask"] - values["bid"]) / mid > _dec(config["max_spread_pct"], "max_spread_pct"):
            log.add("gate", "REJECT", "G06_SPREAD", symbol=symbol, detail="spread above max_spread_pct")
            continue
        if values["last"] < _dec(config["price_floor"], "price_floor"):
            log.add("gate", "REJECT", "G05_PRICE_FLOOR", symbol=symbol)
            continue
        chase = or_high * (ONE + _dec(config["max_chase_pct"], "max_chase_pct"))
        if kind == KIND_BREAKOUT and values["ask"] > chase:
            if symbol in picked:
                kind = KIND_PICK
            elif fallback_ok(values, or_mid):
                kind = KIND_FALLBACK
            else:
                log.add("gate", "REJECT", "G09_CHASE", symbol=symbol, detail=f"ask {values['ask']} cap {chase}")
                continue
        ret_from_open = values["last"] / values["open"] - ONE
        if ret_from_open <= ZERO:
            log.add("gate", "REJECT", "G10_MOMENTUM", symbol=symbol)
            continue
        if symbol in state.held or symbol in working_symbols or buys_filled.get(symbol, 0) >= max_trades:
            log.add("gate", "REJECT", "G19_ALREADY", symbol=symbol)
            continue
        if symbol in option_underlyings or symbol in option_bought:
            # One option trade per underlying and date, whatever
            # ``rotation.max_trades_per_symbol`` allows for shares.
            log.add("gate", "REJECT", "G19_ALREADY", symbol=symbol, detail="call held, working or bought today")
            continue
        if symbol in traded and rotation and rotation["reentry_above_peak"]:
            peak = marks.get(symbol, {}).get("day_peak")
            if peak is None or not values["last"] > peak:
                log.add(
                    "gate",
                    "REJECT",
                    "G19_REENTRY_BELOW_PEAK",
                    symbol=symbol,
                    detail=f"last {values['last']} peak {peak if peak is not None else 'unknown'}",
                )
                continue
        candidates.append(
            {
                "symbol": symbol,
                "values": values,
                "ret_from_open": ret_from_open,
                "or_high": or_high,
                "or_mid": or_mid,
                "kind": kind,
            }
        )

    # Breakouts first, then the Desk Chief's picks in its own order, then
    # fallback names: each only takes a slot the ones before it leave free.
    candidates.sort(
        key=lambda c: (
            _KIND_RANK[c["kind"]],
            picked[c["symbol"]][0] if c["kind"] == KIND_PICK else -c["ret_from_open"],
        )
    )

    if signals is not None:
        # CHG-21: every name that passed the gates above, before the slot,
        # count and size checks of the shares. v1_options.py may open a call
        # on one of ``options.underlyings`` from this alone.
        for candidate in candidates:
            if candidate["symbol"] not in options["underlyings"]:
                continue
            stop = _signal_stop(config, candidate)
            if stop is None:
                continue
            signals.append(
                {
                    "symbol": candidate["symbol"],
                    "kind": candidate["kind"],
                    "intent_id": f"{trade_date}-{candidate['symbol']}-{now_et.strftime('%H%M')}"
                    + _KIND_SUFFIX[candidate["kind"]],
                    "stop": f"{stop:.2f}",
                    "ask": str(candidate["values"]["ask"]),
                }
            )

    submits = []
    approved_risk = ZERO
    for candidate in candidates:
        symbol = candidate["symbol"]
        values = candidate["values"]
        or_high = candidate["or_high"]
        or_mid = candidate["or_mid"]
        kind = candidate["kind"]
        if kind != KIND_BREAKOUT:
            # Not priced off the range high: the ask stands in for it, so the
            # limit is the ask plus the entry buffer and never below the ask.
            or_high = values["ask"]
        planned = len(submits)
        if kind == KIND_PICK:
            planned_picks = len([entry for entry in submits if entry.get("kind") == KIND_PICK])
            if picks_sent + planned_picks >= pick_settings["max_per_date"]:
                log.add(
                    "gate",
                    "REJECT",
                    "AGENT_PICK_LIMIT",
                    symbol=symbol,
                    detail=f"{picks_sent + planned_picks} pick entries today, at most {pick_settings['max_per_date']}",
                )
                continue
        if slots_used + planned + 1 > max_positions:
            log.add("gate", "REJECT", "G15_POSITIONS", symbol=symbol)
            continue
        if entries_today + planned >= max_entries:
            log.add("gate", "REJECT", "G15_ENTRIES", symbol=symbol)
            continue
        if orders_today + planned + 1 > max_orders:
            log.add("gate", "REJECT", "G17_ORDER_COUNT", symbol=symbol)
            continue

        intent_id = f"{trade_date}-{symbol}-{now_et.strftime('%H%M')}"
        if any(intent_id in o["text"] for o in state.today_orders(trade_date)):
            log.add("gate", "REJECT", "G19_DUPLICATE_INTENT", symbol=symbol, candidate_id=intent_id)
            continue
        intent_id += _KIND_SUFFIX[kind]
        if any(intent_id in o["text"] for o in state.today_orders(trade_date)):
            log.add("gate", "REJECT", "G19_DUPLICATE_INTENT", symbol=symbol, candidate_id=intent_id)
            continue

        try:
            sized = sizing.size_order(
                config=config,
                operator=operator,
                size_tier="NORMAL",
                intent_id=intent_id,
                symbol=symbol,
                ask=values["ask"],
                or_high=or_high,
                or_mid=or_mid,
                nav=nav,
                nav_day_start=day_start,
                day_pnl_usd=day_pnl,
                gross_used=gross_used,
                open_risk_usd=open_risk,
                approved_risk_usd=approved_risk,
            )
        except sizing.SizingError as exc:
            log.add("size", "REJECT", "G11_SIZE_ERROR", symbol=symbol, candidate_id=intent_id, detail=str(exc))
            continue
        if sized.order is None:
            log.add("size", "REJECT", "G11_SIZE_TOO_SMALL", symbol=symbol, candidate_id=intent_id)
            continue

        order = sized.order
        group = _group_of(universe, symbol)
        limit_count = universe["groups"].get(group, {}).get("max_concurrent")
        if limit_count is None:
            log.add("gate", "REJECT", "G04_UNIVERSE", symbol=symbol)
            continue
        if group_counts.get(group, 0) + 1 > limit_count:
            log.add("gate", "REJECT", "G16_GROUP", symbol=symbol, detail=f"group {group} cap {limit_count}")
            continue

        risk_usd = _dec(f"{order['risk_usd']}", "risk_usd")
        budget = day_start * _dec(config["daily_loss_limit_pct"], "daily_loss_limit_pct")
        if worst_case + approved_risk + risk_usd > budget:
            log.add(
                "gate",
                "REJECT",
                "G18_BUDGET",
                symbol=symbol,
                candidate_id=intent_id,
                detail=(
                    f"day pnl {day_pnl} worst {worst_case} approved {approved_risk} "
                    f"risk {risk_usd} budget {budget}"
                ),
            )
            continue

        text = f"V1 ENTRY {intent_id} stop={order['stop_price']:.2f}"
        if not _ENTRY_TEXT.match(text) or len(text) > 100 or "," in text:
            raise TickError("generated order text is not transport-safe")
        limit_price = _dec(f"{order['limit']:.2f}", "entry limit", positive=True)
        params = _entry_params(state.account_id, symbol, order["qty"], limit_price, text)
        submits.append(_submit(params, "ENTRY", symbol, intent_id, text))
        if kind != KIND_BREAKOUT:
            submits[-1]["kind"] = kind
            log.add(
                "gate",
                "CANDIDATE",
                f"{kind}_ENTRY",
                symbol=symbol,
                candidate_id=intent_id,
                detail=(
                    f"last {values['last']} open {values['open']} up "
                    f"{(candidate['ret_from_open'] * 100).quantize(Decimal('0.01'))}% "
                    f"or_high {candidate['or_high']} or_mid {or_mid}"
                ),
            )
        approved_risk += risk_usd
        gross_used += order["qty"] * limit_price
        group_counts[group] = group_counts.get(group, 0) + 1
        log.add(
            "gate",
            "APPROVE",
            "APPROVE",
            symbol=symbol,
            candidate_id=intent_id,
            detail=(
                f"qty {order['qty']} limit {limit_price} stop {order['stop_price']:.2f} "
                f"r {order['r_per_share']:.2f} binding {sized.binding_constraint}"
            ),
        )

    if not submits:
        notes.append("no qualifying symbol")
    return submits


def _signal_stop(config, candidate):
    """The share stop the size call would set for this candidate, or None.

    Same arithmetic as ``sizing.size_order``: the entry limit, then the
    distance to the range mid clamped to ``stop_dist_min`` .. ``stop_dist_max``.
    """
    values = candidate["values"]
    or_high = candidate["or_high"] if candidate["kind"] == KIND_BREAKOUT else values["ask"]
    try:
        buffer = _dec(config["entry_buffer_pct"], "entry_buffer_pct", non_negative=True)
        chase = _dec(config["max_chase_pct"], "max_chase_pct", non_negative=True)
        low = _dec(config["stop_dist_min"], "stop_dist_min", positive=True)
        high = _dec(config["stop_dist_max"], "stop_dist_max", positive=True)
    except (TickError, KeyError):
        return None
    limit = sizing.floor_cent(min(values["ask"] * (ONE + buffer), or_high * (ONE + chase)))
    if limit <= ZERO:
        return None
    distance = min(max(limit - candidate["or_mid"], limit * low), limit * high)
    stop = sizing.round_cent(limit - distance)
    return stop if ZERO < stop < limit else None


def _group_of(universe, symbol):
    for item in universe["symbols"]:
        if item["symbol"] == symbol:
            return item.get("group")
    return None


def watchlist(universe):
    """Every watchlist symbol, in file order; the capture lists come only from here."""
    return [item["symbol"] for item in universe.get("symbols", []) if isinstance(item, dict)]


def validate_universe(universe, config):
    """Structural problems in universe.json; an empty list means it is usable."""
    symbols = universe.get("symbols") if isinstance(universe, dict) else None
    if not isinstance(symbols, list) or not symbols:
        return ["universe.json needs a non-empty symbols list"]
    problems = []
    limit = int(config["max_watchlist_symbols"])
    if len(symbols) > limit:
        problems.append(f"watchlist has {len(symbols)} symbols, maximum {limit}")
    groups = universe.get("groups") if isinstance(universe.get("groups"), dict) else {}
    seen = set()
    for item in symbols:
        symbol = item.get("symbol") if isinstance(item, dict) else None
        if not isinstance(symbol, str) or not _SYMBOL.match(symbol):
            problems.append(f"bad symbol {symbol!r}")
            continue
        if symbol in seen:
            problems.append(f"{symbol} listed twice")
        seen.add(symbol)
        if item.get("group") not in groups or not isinstance(groups[item["group"]].get("max_concurrent"), int):
            problems.append(f"{symbol} group {item.get('group')!r} has no max_concurrent")
        if item.get("type") not in INSTRUMENT_TYPES:
            problems.append(f"{symbol} type must be ETF or STOCK")
        if item.get("leveraged_or_inverse") is not False:
            problems.append(f"{symbol} leveraged_or_inverse must be false")
        for key in ("market_cap_usd", "market_cap_as_of", "market_cap_source"):
            if not item.get(key):
                problems.append(f"{symbol} has no {key}")
    if universe.get("regime_symbol") not in seen:
        problems.append("regime_symbol is not on the watchlist")
    return problems


def _next_session_day(calendar, after):
    days = sorted(
        d["date"] for d in calendar.get("days", []) if d.get("status") in ("FULL", "HALF") and d.get("date", "") > after
    )
    return days[0] if days else None


def earnings_block(calendar, symbol, trade_date, block_next_session=True):
    """Reason entries in a STOCK are blocked on trade_date, or None.

    Blocked on the report date and the next session (the post-report gap), and
    on any date the calendar's earnings list does not cover. The next-session
    block is lifted when config ``earnings_block_next_session`` is false
    (CHG-10); the report date itself and unknown dates stay blocked."""
    known = calendar.get("earnings_known_through")
    if not known or trade_date > known:
        return f"earnings dates known only through {known}"
    rows = [r for r in calendar.get("earnings", []) if isinstance(r, dict) and r.get("symbol") == symbol]
    if not rows:
        return "no earnings record for this stock"
    for row in rows:
        report = row.get("date")
        if trade_date == report:
            return f"report day {report} {row.get('timing', '')}".strip()
        if block_next_session and trade_date == _next_session_day(calendar, report or ""):
            return f"session after report {report} {row.get('timing', '')}".strip()
    return None


def static_rejection(item, trade_date, config, calendar):
    """(code, detail) when the symbol may not be entered on trade_date, else None."""
    try:
        cap = Decimal(str(item.get("market_cap_usd")))
    except ArithmeticError:
        return "G04_MARKET_CAP", "market_cap_usd unreadable"
    floor = _dec(config["min_market_cap_usd"], "min_market_cap_usd", positive=True)
    if not cap.is_finite() or cap < floor:
        return "G04_MARKET_CAP", f"market cap {cap} below {floor}"
    try:
        as_of = date.fromisoformat(str(item.get("market_cap_as_of")))
    except ValueError:
        return "G04_ATTESTATION_STALE", "market_cap_as_of unreadable"
    age = (date.fromisoformat(trade_date) - as_of).days
    max_age = int(config["market_cap_attestation_max_age_days"])
    if age < 0 or age > max_age:
        return "G04_ATTESTATION_STALE", f"attested {as_of}, {age} days old, maximum {max_age}"
    earnings_enabled = config.get("earnings_block_enabled", True)
    if not isinstance(earnings_enabled, bool):
        return "G20_EARNINGS", "config earnings_block_enabled must be true or false"
    if item.get("type") == "STOCK" and earnings_enabled:
        next_session = config.get("earnings_block_next_session", True)
        if not isinstance(next_session, bool):
            return "G20_EARNINGS", "config earnings_block_next_session must be true or false"
        reason = earnings_block(calendar, item["symbol"], trade_date, next_session)
        if reason:
            return "G20_EARNINGS", reason
    return None


def halt_rejection(row, item):
    """(code, detail) when the quote row shows a halt, or a STOCK row cannot show one."""
    status = row.get("sec_status")
    suspended = row.get("suspension")
    if status in (None, "") and suspended in (None, ""):
        if item.get("type") == "STOCK":
            return "G06_HALT_UNKNOWN", "quote has no sec_status or suspension"
        return None
    if suspended in (True, 1, "1") or str(suspended).lower() == "true":
        return "G06_HALT", f"suspension {suspended}"
    if status not in (None, "") and str(status).upper() != "NORMAL":
        return "G06_HALT", f"sec_status {status}"
    return None


def kline_symbols(universe, cache_dir, trade_date, job, now_et, session, incremental=False, batch_max=None):
    """Symbols whose opening-range kline this tick must capture.

    With ``incremental`` a valid cache no longer ends the captures: the tick
    asks for the watchlist symbols the cache does not hold, at most
    ``batch_max`` of them per tick.
    """
    if job != JOB_ENTRY or session is None:
        return []
    if now_et.strftime("%H:%M") < session["or_capture_not_before"]:
        return []
    cached = _cached_ranges(cache_dir, trade_date) if cache_dir else None
    if not incremental:
        return [] if cached is not None else watchlist(universe)
    wanted = [symbol for symbol in watchlist(universe) if symbol not in (cached or {})]
    return wanted[:batch_max] if batch_max else wanted


def range_capture_options(config):
    """(incremental, batch_max) from config; the defaults keep the write-once cache."""
    incremental = config.get("opening_range_incremental", False)
    if not isinstance(incremental, bool):
        raise TickError("config opening_range_incremental must be true or false")
    batch = config.get("kline_batch_max")
    if batch is not None and (isinstance(batch, bool) or not isinstance(batch, int) or batch < 1):
        raise TickError("config kline_batch_max must be a positive integer")
    return incremental, batch


def screener_settings(config):
    """The ``screener`` block with defaults, or None when the screener is off."""
    block = config.get("screener")
    if block is None:
        return None
    if not isinstance(block, dict) or not isinstance(block.get("enabled"), bool):
        raise TickError("config screener.enabled must be true or false")
    if not block["enabled"]:
        return None
    settings = {
        "not_before": "09:31",
        "max_candidates": 40,
        "max_dynamic_symbols": 10,
        "group": "DYN",
        "group_max_concurrent": 3,
        "min_turnover_usd": 0,
        "ranks": ["turnover"],
        "rank_limit": 60,
        "max_change_pct": None,
        "refresh_minutes": 0,
        "refresh_until": None,
    }
    settings.update({key: value for key, value in block.items() if key in settings})
    if not re.fullmatch(r"\d{2}:\d{2}", str(settings["not_before"])):
        raise TickError("config screener.not_before must be HH:MM")
    ranks = settings["ranks"]
    if (
        not isinstance(ranks, list)
        or not ranks
        or len(set(ranks)) != len(ranks)
        or any(name not in SCREEN_RANKS for name in ranks)
    ):
        raise TickError("config screener.ranks must list distinct names from: " + ", ".join(SCREEN_RANKS))
    for key in ("max_candidates", "max_dynamic_symbols", "group_max_concurrent", "rank_limit"):
        value = settings[key]
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise TickError(f"config screener.{key} must be a positive integer")
    if not isinstance(settings["group"], str) or not re.fullmatch(r"[A-Z][A-Z0-9]{0,7}", settings["group"]):
        raise TickError("config screener.group must be a short upper-case name")
    _dec(settings["min_turnover_usd"], "config screener.min_turnover_usd", non_negative=True)
    if settings["max_change_pct"] is not None:
        _dec(settings["max_change_pct"], "config screener.max_change_pct", positive=True)
    refresh = settings["refresh_minutes"]
    if isinstance(refresh, bool) or not isinstance(refresh, int) or refresh < 0:
        raise TickError("config screener.refresh_minutes must be a whole number of minutes, 0 for off")
    if settings["refresh_until"] is not None and not re.fullmatch(r"\d{2}:\d{2}", str(settings["refresh_until"])):
        raise TickError("config screener.refresh_until must be HH:MM")
    return settings


def watchlist_path(watchlist_dir, trade_date):
    return os.path.join(watchlist_dir, f"{trade_date}.json")


def day_universe(static, watchlist_dir, trade_date, config):
    """(universe, note): the date's screened watchlist when one is on file.

    The screened file must carry every symbol of the static list, so a held
    static symbol is always quoted. A file that fails any check is ignored and
    the static list is used, with the reason in ``note``.
    """
    if not watchlist_dir:
        return static, None
    path = watchlist_path(watchlist_dir, trade_date)
    if not os.path.exists(path):
        return static, None
    try:
        data = _json(path)
    except TickError:
        return static, "screened watchlist unreadable, static list used"
    if (
        not isinstance(data, dict)
        or data.get("format") != WATCHLIST_FORMAT
        or data.get("trade_date") != trade_date
    ):
        return static, "screened watchlist is not for this date, static list used"
    problems = validate_universe(data, config)
    if problems:
        return static, "screened watchlist invalid (" + problems[0] + "), static list used"
    if data.get("regime_symbol") != static.get("regime_symbol"):
        return static, "screened watchlist changes the regime symbol, static list used"
    listed = set(watchlist(data))
    missing = [symbol for symbol in watchlist(static) if symbol not in listed]
    if missing:
        return static, f"screened watchlist lacks {missing[0]}, static list used"
    return data, None


def held_symbols(watchlist_dir):
    """Symbols the last tick saw held or working (``held.json``), else []."""
    if not watchlist_dir:
        return []
    path = os.path.join(watchlist_dir, HELD_FILE)
    if not os.path.exists(path):
        return []
    try:
        data = _json(path)
    except TickError:
        return []
    rows = data.get("symbols") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return []
    return [symbol for symbol in rows if isinstance(symbol, str) and _SYMBOL.match(symbol)]


def write_held(watchlist_dir, symbols, now_text):
    os.makedirs(watchlist_dir, exist_ok=True)
    path = os.path.join(watchlist_dir, HELD_FILE)
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump({"symbols": sorted(symbols), "updated_ts": now_text}, handle, ensure_ascii=True)
        handle.write("\n")
    os.replace(temp, path)


def quote_symbols(universe, watchlist_dir):
    """The watchlist plus any held name that is no longer on it.

    A screened name leaves the list when the date changes or its file is
    rejected; a position in it must still be quoted or it cannot be stopped
    out or flattened.
    """
    listed = watchlist(universe)
    return listed + [symbol for symbol in held_symbols(watchlist_dir) if symbol not in listed]


def last_screen_et(document):
    """ET wall time of the newest screen recorded in a day watchlist, or None."""
    stamp = document.get("built_ts")
    refreshes = document.get("refreshes")
    if isinstance(refreshes, list) and refreshes:
        last = refreshes[-1]
        stamp = last.get("ts") if isinstance(last, dict) else None
    try:
        return et_time(parse_now(stamp)) if isinstance(stamp, str) else None
    except TickError:
        return None


def screen_mode(config, watchlist_dir, trade_date, now_et, session):
    """``"build"``, ``"refresh"`` or None: what this tick's screen should do.

    ``build`` writes the date's file (none exists yet). ``refresh`` (CHG-16,
    config ``screener.refresh_minutes`` above zero) appends to an existing
    file: it is due when the file is the date's, valid, still has room for a
    screened name, the clock is before ``screener.refresh_until`` and the
    last recorded screen is at least ``refresh_minutes`` old. A file that
    cannot be read or fails a check is never refreshed.
    """
    settings = screener_settings(config)
    if settings is None or not watchlist_dir or session is None:
        return None
    clock = now_et.strftime("%H:%M")
    if not settings["not_before"] <= clock < session["entry_end"]:
        return None
    path = watchlist_path(watchlist_dir, trade_date)
    if not os.path.exists(path):
        return "build"
    if not settings["refresh_minutes"]:
        return None
    if settings["refresh_until"] is not None and clock >= settings["refresh_until"]:
        return None
    try:
        data = _json(path)
    except TickError:
        return None
    if (
        not isinstance(data, dict)
        or data.get("format") != WATCHLIST_FORMAT
        or data.get("trade_date") != trade_date
        or not isinstance(data.get("screened"), list)
        or validate_universe(data, config)
    ):
        return None
    if len(data["screened"]) >= int(settings["max_dynamic_symbols"]):
        return None
    if len(watchlist(data)) >= int(config["max_watchlist_symbols"]):
        return None
    last = last_screen_et(data)
    if last is None or now_et - last < timedelta(minutes=settings["refresh_minutes"]):
        return None
    return "refresh"


def screen_due(config, watchlist_dir, trade_date, now_et, session):
    """True when this tick should build or refresh the date's screened watchlist."""
    return screen_mode(config, watchlist_dir, trade_date, now_et, session) is not None


def verify(actions, captures_dir, now_text, split_options=False):
    """Compare the actions with the broker's orders.

    With ``split_options`` an option order that is missing, mispriced or left
    working is listed in ``state.option_problems`` instead of the returned
    problems: the next tick deals with it, and the share book is not closed
    because an option order did not arrive.
    """
    now_utc = parse_now(now_text)
    now_et = et_time(now_utc)
    trade_date = now_et.date().isoformat()
    state = State(captures_dir, split_options)
    today = state.today_orders(trade_date) + state.option_today_orders(trade_date)
    by_id = {o["order_id"]: o for o in today}
    problems = []
    state.option_problems = []

    def sink(symbol):
        return state.option_problems if split_options and is_option_code(symbol) else problems

    for item in actions.get("submit", []):
        params = item.get("params", {})
        symbol = params.get("symbol")
        side = int(params.get("order_side", 0))
        qty = int(params.get("qty") or 0)
        price = _dec(params.get("price"), "price", positive=True)
        text = str(params.get("text", "")).strip()
        match = [
            o
            for o in today
            if o["symbol"] == symbol
            and o["side"] == side
            and o["qty"] == qty
            and o["text"] == text
            and o["status"] in (STATUS_WORKING, STATUS_FILLED)
        ]
        if not match:
            sink(symbol).append(f"{item.get('role')} {symbol} {text or '(no text)'} not found")
            continue
        order = match[-1]
        if abs(order["price"] - price) > CENT:
            sink(symbol).append(f"order {order['order_id']} price {order['price']} != {price}")
    for item in actions.get("cancel", []):
        order_id = int(item["order_id"])
        order = by_id.get(order_id)
        if order is not None and order["status"] == STATUS_WORKING:
            sink(order["symbol"]).append(f"cancel {order_id} left working")
    return problems, state, trade_date, now_et, now_utc


def _close_all(state, trade_date, quotes, now_utc, now_et, session, config, log):
    cancels = []
    for order in state.working(trade_date) + state.option_working(trade_date):
        cancels.append(_cancel_action(state.account_id, order, "VERIFY_MISMATCH"))
        log.add("verify", "ENTRY_CANCELLED", "ORDER_MISMATCH", symbol=order["symbol"], detail=f"cancel {order['order_id']}")
    submits = []
    if state.positions:
        if not quotes:
            raise TickError("verify mismatch with positions held but no quotes to close with")
        submits = _plan_exits(
            state, quotes, trade_date, state.account_id, now_utc, now_et, session, config, log, "ORDER_MISMATCH"
        )
    return cancels, submits


def _write(path, payload):
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=True, indent=2, sort_keys=True)
        handle.write("\n")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Stateless V1 tick (Risk Manager directive, 2026-11-17).")
    parser.add_argument("--now", required=True, help="UTC ISO 8601 timestamp ending in Z")
    parser.add_argument("--captures", default=None, help="folder of capture JSON files")
    parser.add_argument("--precheck", action="store_true")
    parser.add_argument("--out", required=True, help="actions JSON to write")
    parser.add_argument("--log", default="logs/decisions.jsonl")
    parser.add_argument("--config", default="data/config.json")
    parser.add_argument("--operator", default="data/operator.json")
    parser.add_argument("--universe", default="data/universe.json")
    parser.add_argument("--calendar", default="data/calendar.json")
    parser.add_argument("--cache-dir", default=None)
    parser.add_argument(
        "--watchlist-dir",
        default=None,
        help="folder of screened <date>.json watchlists (scripts/v1_screen.py); the date's file replaces --universe",
    )
    parser.add_argument("--state-dir", default=None, help="durable day/HALT state (required on ENTRY)")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--actions", default=None)
    args = parser.parse_args(argv)

    try:
        config = sizing.load_config(args.config)
        operator = sizing.load_operator(args.operator)
        universe = _json(args.universe)
        calendar = _json(args.calendar)
        now_utc = parse_now(args.now)
        now_et = et_time(now_utc)
        trade_date = now_et.date().isoformat()
        status = calendar_status(calendar, trade_date)
        session = config["session"].get(status) if status in ("FULL", "HALF") else None
        run_id = f"{trade_date}/{now_et.strftime('%H%M')}"

        if args.precheck:
            universe, watchlist_note = day_universe(universe, args.watchlist_dir, trade_date, config)
            job = JOB_SKIP if session is None else select_job(now_et, status, session)
            day = None
            if args.state_dir and session is not None:
                try:
                    day = _read_day(args.state_dir, trade_date)
                except StateError:
                    day = None
            complete = day is not None and bool(day["flat_at"])
            day_missing = bool(args.state_dir) and session is not None and day is None
            if not complete and (job != JOB_SKIP or day_missing):
                # The first tick of a trade date, even a SKIP tick, must capture
                # the NAV that becomes nav_day_start.
                problems = validate_universe(universe, config)
                if problems and job == JOB_ENTRY:
                    raise TickError("universe.json: " + "; ".join(problems))
                incremental, batch_max = range_capture_options(config)
                klines = kline_symbols(
                    universe, args.cache_dir, trade_date, job, now_et, session, incremental, batch_max
                )
                print(f"PRECHECK CAPTURES {job}")
                print("QUOTES " + ",".join(quote_symbols(universe, args.watchlist_dir)))
                print("KLINES " + (",".join(klines) if klines else "none"))
                try:
                    pick_settings = agent_pick_settings(config)
                except TickError:
                    pick_settings = None  # the tick logs AGENT_PICK_CONFIG
                if pick_settings:
                    asks = (
                        job == JOB_ENTRY
                        and session is not None
                        and now_et.strftime("%H:%M") >= session["or_capture_not_before"]
                    )
                    print("PICKS " + (str(pick_settings["max_per_fire"]) if asks else "none"))
                if args.watchlist_dir:
                    due = screen_due(config, args.watchlist_dir, trade_date, now_et, session)
                    print("SCREEN " + (trade_date if due else "none"))
                    if watchlist_note:
                        print("NOTE " + watchlist_note)
                if options_settings(config, lenient=True) is not None:
                    print("OPTIONS " + trade_date)
                return 0
            notes = ["outside V1 job windows", "precheck: no captures read"]
            if complete:
                notes = [
                    f"date complete: flat after {day['flat_reason']} at {day['flat_at']}",
                    "precheck: no captures read",
                ]
            _write(
                args.out,
                {
                    "run_id": run_id,
                    "now": args.now,
                    "trade_date": trade_date,
                    "et_time": now_et.strftime("%H:%M:%S"),
                    "calendar_status": status,
                    "job": JOB_SKIP,
                    "account_id": None,
                    "mode": "precheck",
                    "dry_run": args.dry_run,
                    "date_complete": complete,
                    "cancel": [],
                    "submit": [],
                    "notes": notes,
                },
            )
            print(f"PRECHECK {JOB_SKIP}")
            return 0

        if not args.captures:
            raise TickError("--captures is required unless --precheck is used")

        if args.verify:
            if not args.actions:
                raise TickError("--verify needs --actions")
            log = Log(args.log, args.now, run_id, "VERIFY", args.dry_run)
            actions = _json(args.actions)
            split = options_settings(config, lenient=True) is not None
            problems, state, trade_date, now_et, now_utc = verify(actions, args.captures, args.now, split)
            quotes = load_quotes(args.captures) if os.path.exists(os.path.join(args.captures, "quotes.json")) else {}
            option_problems = state.option_problems
            if option_problems:
                log.add("verify", "ALERT", "OPT_ORDER_MISMATCH", detail="; ".join(option_problems)[:480])
            if problems:
                cancels, submits = _close_all(state, trade_date, quotes, now_utc, now_et, session, config, log)
                _write(
                    args.out,
                    {
                        "run_id": run_id,
                        "now": args.now,
                        "trade_date": trade_date,
                        "job": "VERIFY",
                        "mode": "verify",
                        "status": "MISMATCH",
                        "dry_run": args.dry_run,
                        "problems": problems,
                        "cancel": cancels,
                        "submit": submits,
                        **({"option_problems": option_problems} if option_problems else {}),
                    },
                )
                log.add("verify", "ALERT", "ORDER_MISMATCH", detail="; ".join(problems)[:480])
                return 3
            _write(
                args.out,
                {
                    "run_id": run_id,
                    "now": args.now,
                    "trade_date": trade_date,
                    "job": "VERIFY",
                    "mode": "verify",
                    "status": "OK",
                    "dry_run": args.dry_run,
                    "problems": [],
                    "cancel": [],
                    "submit": [],
                    **({"option_problems": option_problems} if option_problems else {}),
                },
            )
            log.add(
                "verify",
                "KEEP",
                "VERIFY_OK",
                detail=f"{len(actions.get('submit', []))} submits and {len(actions.get('cancel', []))} cancels match",
            )
            return 0

        result = run_tick(
            now_text=args.now,
            captures_dir=args.captures,
            config=config,
            operator=operator,
            universe=universe,
            calendar=calendar,
            log_path=args.log,
            cache_dir=args.cache_dir,
            state_dir=args.state_dir,
            dry_run=args.dry_run,
            watchlist_dir=args.watchlist_dir,
        )
        _write(args.out, result)
        return 0
    except (TickError, decision_log.DecisionLogError, OSError) as exc:
        print(f"v1_tick: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
