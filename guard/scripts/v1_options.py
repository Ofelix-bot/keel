#!/usr/bin/env python3
"""V1 options leg (CHG-13): the tick's share entries expressed as long calls.

``scripts/v1_tick.py`` decides which symbols broke out of their opening range
and sizes a share order for each. This script runs after it, on the same run
folder, and (config ``options.enabled`` true) turns those entries into LONG
CALLS on the same underlying, and manages the calls already held. Long premium
only: it never sells to open, never builds a spread, never exercises. The most
a position can lose is the premium paid plus the fees of both sides, and that
whole amount is what the sizing treats as the risk, because the desk looks at
the market only every 30 minutes and an option stop cannot be relied on.

It never calls a broker or the network. It reads the files the Desk Chief
wrote from tool calls and rewrites ``actions.json``; every price, quantity and
contract comes from here.

Three stages, all on files only (``--options-dir`` is the run's own folder):

``plan``
    Copies the tick's ``actions.json`` to ``<options-dir>/actions.tick.json``
    and prints either ``OPTIONS_IDLE`` (no call held, no option order working,
    no share entry to convert: nothing more to do this run) or

    * ``OPTION_QUOTES <comma-separated contract codes>``: every call held
      (``OPTION_QUOTES none`` when none is). The Desk Chief makes one
      ``quote_market_snapshot`` call and writes ``<options-dir>/quotes.json``::

          {"quotes": [{"symbol": "US.NVDA261127C190000", "bid": "..",
                       "ask": "..", "last": "..", "update_time": 1794945389027,
                       "sec_status": "NORMAL", "suspension": false,
                       "open_interest": "..", "volume": ".."}],
           "_capture": {"tool": "quote_market_snapshot"}}

    * one line per candidate underlying, ``EXPIRY <symbol> <json>``: the exact
      arguments of the ``quote_option_expiration_date`` call (``EXPIRY none``
      when there is no candidate). The Desk Chief writes each result to
      ``<options-dir>/expiry_<TICKER>.json``::

          {"dates": ["2026-11-20", "2026-11-27"],
           "_capture": {"tool": "quote_option_expiration_date"}}

``candidates``
    Chooses, per candidate, the nearest listed expiry that is at least
    ``min_sessions_to_expiry`` sessions after the trade date (never the same
    day) and not past ``last_expiry``, builds the contract codes itself and
    prints ``OPTION_CANDIDATES <symbol> <comma-separated contract codes>``
    (``OPTION_CANDIDATES none`` when no candidate has a usable expiry). The
    Desk Chief makes one ``quote_market_snapshot`` call per line and writes
    ``<options-dir>/cand_<TICKER>.json`` in the shape of ``quotes.json``.

    The option chain is not fetched: on 2026-11-18 ``quote_option_chain`` had
    no type or strike filter and returned 474 rows (about 240,000 characters)
    for one SPY expiry, with no bid or ask. A code is
    ``US.<ROOT><YYMMDD>C<strike x 1000>``, so the script writes the calls on
    every interval of ``strike_steps`` around the underlying's ask
    (``strike_rule`` ``OTM``: the first ``strikes_per_step`` strikes at or
    above it; ``ATM``: that many on each side), inside ``strike_band_pct``,
    at most ``candidate_codes_max``. A strike that is not listed returns no
    usable quote and drops out; the listed ones are tried in preference
    order, at most ``contracts_per_underlying`` of them.

``build``
    Rewrites ``actions.json``: the tick's own cancels and orders, plus

    * cancels of option BUY orders left working past
      ``entry_check_delay_sec`` (all of them at flatten, DAY_STOP or HALT);
    * a SELL for every call that must go: at the flatten time, under DAY_STOP
      or HALT, on its expiry day, when its entry order is not on today's
      list (unknown or carried overnight), when the underlying trades at or
      below the share stop recorded at entry, when the option bid is at or
      below the stop or at or above the target recorded in the entry order
      text. A stale option quote never blocks a sale; with no quote at all
      the broker's own mark on the position row is used;
    * a BUY for each candidate whose contract passes the gates: quote no
      older than ``quote_max_age_sec`` (a missing ``update_time`` fails),
      bid below ask, spread within ``max(max_spread_abs_usd, max_spread_pct x
      mid)``, open interest, minimum premium, at least one contract inside
      the limits below, and round-trip fees of that order within
      ``max_fee_pct_of_premium`` of its premium. In mode ``REPLACE`` the share order of that
      symbol is then withdrawn; in mode ``ALONGSIDE`` it stays. A candidate
      with no acceptable contract keeps its share order (``fallback_shares``
      true) or loses it (false).

    No new call is opened while the option book is unclear (the position
    list short of today's fills, or a contract held short); the calls that
    are visible are still managed and the share entries stand.

Fees: one side of an order of n contracts costs ``fee_per_order_usd + n x
fee_per_contract_usd`` (2.00 + 0.315 n: the practice account charged 2.315 for
one contract and 2.945 for three, each side, on 2026-11-18).

Sizing, per contract of ``multiplier`` 100 shares, with f the per-contract
fee and F the per-order fee::

    limit    = ask x (1 + entry_buffer_pct), rounded up to the price tick
    premium  = limit x multiplier
    max loss = n x premium + 2 x (F + n x f)
    n_risk   = (risk_pct x min(NAV, capital_base_usd) - 2F) / (premium + 2f)
    n_budget = (day_start x daily_loss_limit_pct - worst_case
                - share risk kept this run - option loss approved this run - 2F) / (premium + 2f)
    n_gross  = (NAV x max_gross_exposure_pct - gross used) / premium
    n_cash   = (free cash - F) / (premium + f)
    contracts = floor(min(n_risk, n_budget, n_gross, n_cash, max_contracts))

``worst_case`` already counts every call held at its full cost plus the fee of
its sale, so the calls can never be sized past the ``DAY_STOP`` budget.

Order text is the state carrier: ``V1 OPT ENTRY <date>-<HHMM> stop=<p> tp=<p>
ustop=<p>`` and ``V1 OPT EXIT <date>-<contract>``. The entry text does not
repeat the contract (the order's own symbol carries it) and stays inside 64
bytes: the 64-character text of the 2026-11-18 probe was stored whole, and
nothing longer has been sent. Option orders are regular hours only
(``order_trade_time_type`` 1) with ``market`` 100, as both practice probes
placed them.

Exit codes: 0 done, 2 unusable input (``v1_options: <message>`` on stderr,
``actions.json`` left as the tick wrote it).
"""

import argparse
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_CEILING, ROUND_FLOOR, Decimal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import decision_log  # noqa: E402
import sizing  # noqa: E402
import v1_tick  # noqa: E402

ZERO = Decimal(0)
ONE = Decimal(1)
CENT = Decimal("0.01")
EXPIRY_TOOL = "quote_option_expiration_date"
QUOTE_TOOL = "quote_market_snapshot"
TICK_COPY = "actions.tick.json"
QUOTES_FILE = "quotes.json"
CALL = "C"
REGULAR_HOURS = 1
ROLE_ENTRY = "OPT_ENTRY"
ROLE_EXIT = "OPT_EXIT"
CLOCK_SKEW_SEC = 60
RETRY_AFTER_MIN = 15
_DATE_KEYS = ("date", "strike_time", "expiry", "expiration_date", "expire_time")
ORDER_TEXT_MAX = 64  # bytes; the longest text a probe has sent and read back whole (2026-11-18)
_ENTRY_TEXT = re.compile(
    r"^V1 OPT ENTRY (?P<date>\d{4}-\d{2}-\d{2})-(?P<hhmm>\d{4})"
    r" stop=(?P<stop>\d+\.\d{2}) tp=(?P<tp>\d+\.\d{2}) ustop=(?P<ustop>\d+\.\d{2})$"
)


class OptionsError(ValueError):
    """The option inputs are unusable, so actions.json was not rewritten."""


# -- request bodies (the only place the tool arguments are written) -----------


def expiry_request(underlying):
    """Arguments of ``quote_option_expiration_date`` for one underlying.

    Accepted as written on 2026-11-18; the answer is ``data.expiration_list``,
    one row per date with the date under ``strike_time`` (YYYY-MM-DD).
    """
    return {"symbol": underlying}


# -- calendar and contract selection -----------------------------------------


def session_days(calendar):
    return sorted(
        day["date"] for day in calendar.get("days", []) if day.get("status") in ("FULL", "HALF") and day.get("date")
    )


def expiry_window(calendar, trade_date, settings):
    """(first, last) expiry dates a call bought on trade_date may carry, or None.

    ``first`` is the session ``min_sessions_to_expiry`` sessions after the
    trade date, so a call is never bought on or one session before its expiry;
    ``last`` is ``last_expiry``.
    """
    later = [day for day in session_days(calendar) if day > trade_date]
    need = int(settings["min_sessions_to_expiry"])
    if len(later) < need:
        return None
    first, last = later[need - 1], str(settings["last_expiry"])
    return (first, last) if first <= last else None


def _iso_date(value):
    if isinstance(value, dict):
        value = next((value[key] for key in _DATE_KEYS if value.get(key) not in (None, "")), None)
    if not isinstance(value, str):
        return None
    text = value.strip()
    if re.fullmatch(r"\d{8}", text):
        text = f"{text[:4]}-{text[4:6]}-{text[6:]}"
    text = text[:10].replace("/", "-")
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        return None


def _ticker(symbol):
    return symbol.split(".", 1)[-1]


def _capture(folder, name, tool):
    """The capture document, or None when the file does not exist."""
    if not os.path.exists(os.path.join(folder, name)):
        return None
    return v1_tick.Capture(folder, name, tool).raw


def load_expiries(options_dir, underlying):
    """Sorted expiry dates from ``expiry_<TICKER>.json``, or None without the file."""
    name = f"expiry_{_ticker(underlying)}.json"
    document = _capture(options_dir, name, EXPIRY_TOOL)
    if document is None:
        return None
    rows = document.get("dates")
    if not isinstance(rows, list):
        raise v1_tick.TickError(f"{name} needs a dates list")
    return sorted({day for day in (_iso_date(row) for row in rows) if day})


def choose_expiry(dates, window):
    """The nearest listed expiry inside the window, or None."""
    inside = [day for day in dates if window[0] <= day <= window[1]]
    return min(inside) if inside else None


def rank_strikes(strikes, reference, rule):
    """Strikes in preference order.

    ``OTM``: strikes at or above the reference price, nearest first (the first
    out-of-the-money call, then the next ones up). ``ATM``: strikes by distance
    from the reference price, the higher strike first on a tie.
    """
    if rule == "OTM":
        return sorted(strike for strike in strikes if strike >= reference)
    return sorted(strikes, key=lambda strike: (abs(strike - reference), -strike))


def candidate_strikes(reference, settings):
    """Strikes worth one quote each, in preference order.

    Listed strikes sit on a few intervals that change with the price and the
    expiry (on 2026-11-18 NVDA 2026-11-20: 1.00 up to 150, 2.50 above; SPY:
    1.00 near the money), so every interval of ``strike_steps`` contributes
    its ``strikes_per_step`` nearest strikes; an interval finer than
    ``strike_step_min_pct`` of the price is left out. The quote decides which
    of them exist.
    """
    band = reference * settings["strike_band_pct"]
    floor = reference * settings["strike_step_min_pct"]
    count = int(settings["strikes_per_step"])
    spread = range(-count, count) if settings["strike_rule"] == "ATM" else range(count)
    found = set()
    for step in settings["strike_steps"]:
        if step < floor:
            continue
        first = (reference / step).to_integral_value(rounding=ROUND_CEILING)
        for index in spread:
            strike = (first + index) * step
            if strike > ZERO and abs(strike - reference) <= band:
                found.add(strike)
    return rank_strikes(found, reference, settings["strike_rule"])[: int(settings["candidate_codes_max"])]


def candidate_codes(underlying, expiry, reference, settings):
    """Call codes of one underlying and expiry to ask a quote for, best first."""
    codes = []
    for strike in candidate_strikes(reference, settings):
        code = v1_tick.option_code(underlying, expiry, CALL, strike)
        if code and code not in codes:
            codes.append(code)
    return codes


def listed_contracts(codes, quotes, limit):
    """The candidate codes that came back with a price, in the given order, at most ``limit``."""
    listed = []
    for code in codes:
        row = quotes.get(code)
        if any(_positive(row, compact, raw) for compact, raw in (("ask", "ask_price"), ("bid", "bid_price"), ("last", "last_price"))):
            listed.append(code)
    return listed[:limit]


# -- prices and sizes ---------------------------------------------------------


def tick_size(price, settings):
    return settings["tick_below_3"] if price < 3 else settings["tick_from_3"]


def tick_floor(price, settings):
    step = tick_size(price, settings)
    return ((price / step).to_integral_value(rounding=ROUND_FLOOR) * step).quantize(CENT)


def tick_ceil(price, settings):
    step = tick_size(price, settings)
    return ((price / step).to_integral_value(rounding=ROUND_CEILING) * step).quantize(CENT)


def position_cost(limit, contracts, settings):
    """Most a position of that many contracts can lose: the premium plus the fees of both orders."""
    return contracts * limit * settings["multiplier"] + 2 * v1_tick.option_fee(contracts, settings)


def fee_share(limit, contracts, settings):
    """Round-trip fees of the order as a fraction of its premium."""
    return 2 * v1_tick.option_fee(contracts, settings) / (contracts * limit * settings["multiplier"])


def size_contracts(*, limit, settings, nav, risk_left, gross_room, cash_free, observe=False):
    """(contracts, binding constraint) for one long call.

    Each bound is the largest n whose premium and fees fit: the per-order fee
    is taken off the budget once (twice for the round trip), the per-contract
    fee with every contract.
    """
    premium = limit * settings["multiplier"]
    per_order, per_contract = settings["fee_per_order_usd"], settings["fee_per_contract_usd"]
    round_trip = premium + 2 * per_contract
    if settings["premium_pct"] > ZERO:
        # CHG-21: the Risk Manager's premium budget per trade. The whole
        # premium can be lost; the day-loss budget does not size it.
        risk_bounds = (("PREMIUM_BUDGET", nav * settings["premium_pct"] / premium),)
    else:
        risk_bounds = (
            ("RISK_PER_TRADE", (nav * settings["risk_pct"] - 2 * per_order) / round_trip),
            ("DAILY_BUDGET", (risk_left - 2 * per_order) / round_trip),
        )
    bounds = risk_bounds + (
        ("GROSS_EXPOSURE", gross_room / premium),
        ("CASH", (cash_free - per_order) / (premium + per_contract)),
        ("MAX_CONTRACTS", Decimal(settings["max_contracts"])),
    )
    binding, lowest = min(bounds, key=lambda item: item[1])
    contracts = max(int(lowest.to_integral_value(rounding=ROUND_FLOOR)), 0)
    if contracts >= 1 and observe:
        return 1, "OBSERVE"
    return contracts, binding


def _field(row, compact, raw):
    value = row.get(compact)
    return value if value not in (None, "") else row.get(raw)


def _positive(row, compact, raw):
    """A positive price from a quote row, else None."""
    if not isinstance(row, dict):
        return None
    try:
        return v1_tick._dec(_field(row, compact, raw), compact, positive=True)
    except v1_tick.TickError:
        return None


def quote_age_sec(row, now_utc):
    """Seconds since the quote's ``update_time`` (epoch milliseconds), or None."""
    stamp = row.get("update_time") if isinstance(row, dict) else None
    if stamp in (None, "") or isinstance(stamp, bool):
        return None
    try:
        moment = datetime.fromtimestamp(float(Decimal(str(stamp))) / 1000, tz=timezone.utc)
    except (ArithmeticError, OverflowError, OSError, ValueError):
        return None
    return (now_utc - moment).total_seconds()


def candidate_file(underlying):
    return f"cand_{_ticker(underlying)}.json"


def load_option_quotes(options_dir, name=QUOTES_FILE):
    """{contract code: row} from a snapshot capture; None without the file."""
    document = _capture(options_dir, name, QUOTE_TOOL)
    if document is None:
        return None
    rows = document.get("quotes")
    if not isinstance(rows, list):
        raise v1_tick.TickError(f"option {name} needs a quotes list")
    quotes = {}
    for row in rows:
        if isinstance(row, dict):
            quotes[v1_tick.symbol_key(row.get("symbol") or row.get("code"))] = row
    return quotes


def assess_entry(row, settings, now_utc):
    """(limit price, None) when the quote allows a new long call, else (None, (code, detail))."""
    if not isinstance(row, dict):
        return None, ("OPT_QUOTE_MISSING", "no quote row")
    bid, ask = _positive(row, "bid", "bid_price"), _positive(row, "ask", "ask_price")
    if bid is None or ask is None or bid >= ask:
        return None, ("OPT_QUOTE_INVALID", f"bid {_field(row, 'bid', 'bid_price')} ask {_field(row, 'ask', 'ask_price')}")
    status, suspended = row.get("sec_status"), row.get("suspension")
    if suspended in (True, 1, "1") or str(suspended).lower() == "true":
        return None, ("OPT_HALT", f"suspension {suspended}")
    if status not in (None, "") and str(status).upper() != "NORMAL":
        return None, ("OPT_HALT", f"sec_status {status}")
    age = quote_age_sec(row, now_utc)
    limit_age = int(settings["quote_max_age_sec"])
    if age is None:
        return None, ("OPT_QUOTE_STALE", "quote has no update_time")
    if age > limit_age or age < -CLOCK_SKEW_SEC:
        return None, ("OPT_QUOTE_STALE", f"quote age {int(age)}s limit {limit_age}s")
    mid = (bid + ask) / 2
    allowed = max(settings["max_spread_abs_usd"], settings["max_spread_pct"] * mid)
    if ask - bid > allowed:
        return None, ("OPT_SPREAD", f"bid {bid} ask {ask} allowed {allowed.quantize(Decimal('0.0001'))}")
    floor = int(settings["min_open_interest"])
    if floor > 0:
        try:
            interest = v1_tick._dec(_field(row, "open_interest", "option_open_interest"), "open_interest")
        except v1_tick.TickError:
            return None, ("OPT_OPEN_INTEREST", "open interest missing")
        if interest < floor:
            return None, ("OPT_OPEN_INTEREST", f"open interest {interest} below {floor}")
    limit = tick_ceil(ask * (ONE + settings["entry_buffer_pct"]), settings)
    if limit < settings["min_premium_usd"]:
        return None, ("OPT_MIN_PREMIUM", f"limit {limit} below {settings['min_premium_usd']}")
    return limit, None


def entry_levels(state, code, trade_date):
    """{stop, tp, ustop, intent} from today's latest entry order of the contract, or None."""
    found = [
        order
        for order in state.option_today_orders(trade_date)
        if order["symbol"] == code and order["side"] == v1_tick.SIDE_BUY and _ENTRY_TEXT.match(order["text"])
    ]
    if not found:
        return None
    found.sort(key=lambda order: (order["create_time"] or datetime.min, order["order_id"]))
    match = _ENTRY_TEXT.match(found[-1]["text"])
    return {
        "intent": f"{match['date']}-{code}-{match['hhmm']}",
        "stop": Decimal(match["stop"]),
        "tp": Decimal(match["tp"]),
        "ustop": Decimal(match["ustop"]),
    }


def order_params(account_id, code, side, qty, price, text):
    return {
        "acc_id": account_id,
        "market": v1_tick.MARKET,
        "symbol": code,
        "order_type": v1_tick.LIMIT_ORDER,
        "order_side": side,
        "qty": str(qty),
        "price": f"{price:.2f}",
        "order_trade_time_type": REGULAR_HOURS,
        "text": text,
    }


# -- one run ------------------------------------------------------------------


class Run:
    """The tick's actions, the captures and the config of one run."""

    def __init__(self, args):
        self.config = sizing.load_config(args.config)
        self.operator = sizing.load_operator(args.operator)
        self.calendar = v1_tick._json(args.calendar)
        self.settings = v1_tick.options_settings(self.config, lenient=True)
        if self.settings is None:
            raise OptionsError("config options.enabled is not true")
        self.now_text = args.now
        self.now_utc = v1_tick.parse_now(args.now)
        self.now_et = v1_tick.et_time(self.now_utc)
        self.trade_date = self.now_et.date().isoformat()
        self.options_dir = args.options_dir
        self.actions_path = args.actions
        self.log_path = args.log
        self.tick = self._tick_actions()
        self.job = self.tick.get("job")
        self.run_id = str(self.tick.get("run_id"))
        self.dry_run = self.tick.get("dry_run") is True
        status = v1_tick.calendar_status(self.calendar, self.trade_date)
        self.session = self.config["session"].get(status) if status in ("FULL", "HALF") else None
        self.state = v1_tick.State(args.captures, split_options=True)
        expected = str(self.config["accounts"].get(self.operator["account_profile"], ""))
        if (
            self.state.account_id != expected
            or self.state.trade_env != self.config["trade_env"]
            or self.tick.get("account_id") != self.state.account_id
        ):
            raise OptionsError("G01: the captured account is not the configured one")
        quotes_path = os.path.join(args.captures, "quotes.json")
        self.quotes = v1_tick.load_quotes(args.captures) if os.path.exists(quotes_path) else {}

    def _tick_actions(self):
        """The tick's own actions: actions.json before this script touched it."""
        copy = os.path.join(self.options_dir, TICK_COPY)
        current = v1_tick._json(self.actions_path)
        if isinstance(current, dict) and "options" not in current:
            os.makedirs(self.options_dir, exist_ok=True)
            v1_tick._write(copy, current)
            tick = current
        elif os.path.exists(copy):
            tick = v1_tick._json(copy)
        else:
            raise OptionsError("actions.json already carries the option leg and its tick copy is missing")
        if not isinstance(tick, dict) or tick.get("mode") in ("precheck", "verify"):
            raise OptionsError("actions.json is not the output of a tick with captures")
        if tick.get("trade_date") != self.trade_date:
            raise OptionsError(f"actions.json is for {tick.get('trade_date')}, the clock says {self.trade_date}")
        if not isinstance(tick.get("submit"), list) or not isinstance(tick.get("cancel"), list):
            raise OptionsError("actions.json needs submit and cancel lists")
        return tick

    def log(self, decision, reason, *, symbol=None, candidate_id=None, detail=""):
        if not self.log_path:
            return
        if self.dry_run:
            detail = ("dry-run: " + detail).strip()
        decision_log.append(
            self.log_path,
            now=self.now_text,
            run_id=self.run_id,
            job=str(self.job),
            stage="options",
            actor="v1_options.py",
            decision=decision,
            reason_code=reason,
            symbol=symbol,
            candidate_id=candidate_id,
            detail=detail[:480],
        )

    def in_session(self):
        """True between the regular open and the close: the only time a call can be sold."""
        if self.session is None:
            return False
        return self.session["or_start"] <= self.now_et.strftime("%H:%M") < self.session["close"]

    def exit_offset(self):
        late = self.session is not None and (
            self.now_et.hour * 60 + self.now_et.minute - v1_tick._minutes(self.session["flatten"]) >= RETRY_AFTER_MIN
        )
        return self.settings["exit_limit_retry_offset_pct" if late else "exit_limit_offset_pct"]

    def share_entries(self):
        """Every share entry the tick approved this run, in its order."""
        rows = []
        for item in self.tick["submit"]:
            params = item.get("params") if isinstance(item, dict) else None
            if not isinstance(params, dict) or item.get("role") != "ENTRY":
                continue
            match = v1_tick._ENTRY_TEXT.match(str(params.get("text", "")))
            if match is None:
                continue
            qty = int(v1_tick._dec(params.get("qty"), "entry qty", positive=True))
            price = v1_tick._dec(params.get("price"), "entry price", positive=True)
            stop = Decimal(match["stop"])
            rows.append(
                {
                    "symbol": item.get("symbol"),
                    "intent": item.get("intent_id"),
                    "notional": qty * price,
                    "risk": qty * max(price - stop, ZERO),
                    "stop": stop,
                }
            )
        return rows

    def book_unclear(self):
        """Why no new call may be opened, or '' when the option book is clear."""
        gaps = self.state.option_book_gaps(self.trade_date)
        if gaps:
            return "position list short of today's fills: " + ", ".join(code for code, _, _ in gaps)
        if self.state.option_shorts:
            return "contract held short: " + ", ".join(self.state.option_shorts)
        return ""

    def signals(self):
        """The tick's ``option_signals`` (CHG-21) as candidate rows; malformed rows are dropped."""
        rows = []
        found = self.tick.get("option_signals")
        for item in found if isinstance(found, list) else []:
            try:
                stop = v1_tick._dec(item["stop"], "signal stop", positive=True)
                symbol, intent, kind = item["symbol"], item["intent_id"], item["kind"]
            except (v1_tick.TickError, KeyError, TypeError):
                continue
            if isinstance(symbol, str) and isinstance(intent, str):
                rows.append(
                    {"symbol": symbol, "intent": intent, "notional": ZERO, "risk": ZERO, "stop": stop,
                     "signal": str(kind)}
                )
        return rows

    def free_slots(self):
        """Option positions still allowed (``max_positions``), or None when calls share the share slots."""
        limit = int(self.settings["max_positions"])
        if limit <= 0:
            return None
        return max(limit - len(self.state.option_underlyings(self.trade_date)), 0)

    def candidates(self):
        """Share entries, and with ``underlyings`` the tick's signals, that may become calls this run."""
        if self.settings.get("invalid") or self.job != v1_tick.JOB_ENTRY:
            return []
        if self.tick.get("halt") or self.tick.get("day_stop") or not isinstance(self.tick.get("state"), dict):
            return []
        if self.book_unclear():
            return []
        taken = self.state.option_underlyings(self.trade_date) | self.state.option_underlyings_bought(self.trade_date)
        allowed = set(self.settings["underlyings"])
        shares = self.share_entries()
        rows = [row for row in shares if not allowed or row["symbol"] in allowed]
        if allowed:
            share_symbols = {row["symbol"] for row in shares}
            for row in self.signals():
                if row["symbol"] in allowed and row["symbol"] not in share_symbols:
                    share_symbols.add(row["symbol"])
                    rows.append(row)
        return [row for row in rows if row["symbol"] not in taken]

    def pursued(self):
        rows = self.candidates()[: int(self.settings["max_new_per_tick"])]
        free = self.free_slots()
        return rows if free is None else rows[:free]

    def reference(self, symbol):
        """The underlying's ask from the tick's own quote capture."""
        return v1_tick.quote_fields(self.quotes, symbol)["ask"]

    def resolve(self, symbol):
        """(expiry, candidate codes in preference order, rejection) for one candidate underlying."""
        window = expiry_window(self.calendar, self.trade_date, self.settings)
        if window is None:
            return None, [], ("OPT_NO_EXPIRY_WINDOW", f"no session far enough before {self.settings['last_expiry']}")
        try:
            dates = load_expiries(self.options_dir, symbol)
        except v1_tick.TickError as exc:
            return None, [], ("OPT_EXPIRY_INVALID", str(exc))
        if dates is None:
            return None, [], ("OPT_EXPIRY_MISSING", "no expiry capture")
        expiry = choose_expiry(dates, window)
        if expiry is None:
            return None, [], ("OPT_NO_EXPIRY", f"no listed expiry from {window[0]} to {window[1]}")
        try:
            reference = self.reference(symbol)
        except v1_tick.TickError as exc:
            return expiry, [], ("OPT_REFERENCE_MISSING", str(exc))
        codes = candidate_codes(symbol, expiry, reference, self.settings)
        if not codes:
            return expiry, [], ("OPT_NO_CONTRACT", f"no call code can be written for {symbol} {expiry} near {reference}")
        return expiry, codes, None

    def listed(self, symbol, codes):
        """(contracts to try in order, their quote rows, rejection) from the candidate capture."""
        try:
            quotes = load_option_quotes(self.options_dir, candidate_file(symbol))
        except v1_tick.TickError as exc:
            return [], {}, ("OPT_QUOTES_INVALID", str(exc))
        if quotes is None:
            return [], {}, ("OPT_QUOTE_MISSING", "no candidate quote capture")
        contracts = listed_contracts(codes, quotes, int(self.settings["contracts_per_underlying"]))
        if not contracts:
            return [], quotes, ("OPT_NO_CONTRACT", f"none of {len(codes)} candidate codes came back with a price")
        return contracts, quotes, None


def stage_plan(run):
    held = run.state.option_holdings(run.trade_date)
    working = run.state.option_working(run.trade_date)
    if not held and not working and not run.candidates():
        return ["OPTIONS_IDLE"]
    codes = [position["symbol"] for position in held]
    lines = ["OPTION_QUOTES " + (",".join(codes) if codes else "none")]
    expiries = [
        f"EXPIRY {row['symbol']} " + json.dumps(expiry_request(row["symbol"]), separators=(",", ":"))
        for row in run.pursued()
    ]
    return lines + (expiries or ["EXPIRY none"])


def stage_candidates(run):
    lines = []
    for row in run.pursued():
        _, codes, rejection = run.resolve(row["symbol"])
        if not rejection:
            lines.append(f"OPTION_CANDIDATES {row['symbol']} " + ",".join(codes))
    return lines or ["OPTION_CANDIDATES none"]


def _expired_entry(order, run):
    """True when a working option BUY has outlived ``entry_check_delay_sec``."""
    if order["create_time"] is None:
        return False
    created_utc = order["create_time"] + timedelta(hours=-v1_tick.et_offset(run.now_utc))
    age = (run.now_utc.replace(tzinfo=None) - created_utc).total_seconds()
    return age >= int(run.config["entry_check_delay_sec"])


def _plan_exits(run, option_quotes, cancels, notes):
    """SELL orders for every call that must go; never blocked by a stale quote."""
    state, settings, trade_date = run.state, run.settings, run.trade_date
    halt, day_stop = bool(run.tick.get("halt")), bool(run.tick.get("day_stop"))
    exits = []
    for position in state.option_holdings(trade_date):
        code = position["symbol"]
        underlying, expiry, _, _ = v1_tick.parse_option_code(code)
        row = option_quotes.get(code)
        bid = _positive(row, "bid", "bid_price")
        levels = entry_levels(state, code, trade_date)
        reason, detail = None, ""
        if halt:
            reason = "HALT_EXIT"
        elif day_stop:
            reason = "DAY_STOP_EXIT"
        elif run.job == v1_tick.JOB_FLATTEN:
            reason = "TIME_EXIT"
        elif expiry <= trade_date:
            reason, detail = "OPT_EXPIRY_DAY", f"expiry {expiry}"
        elif levels is None:
            reason, detail = "OPT_STOP_UNKNOWN", "no entry order of today carries the levels"
        else:
            try:
                under_last = v1_tick.quote_fields(run.quotes, underlying)["last"]
            except v1_tick.TickError:
                under_last = None
            if under_last is not None and under_last <= levels["ustop"]:
                reason, detail = "OPT_UNDERLYING_STOP", f"{underlying} last {under_last} stop {levels['ustop']}"
            elif bid is not None and bid <= levels["stop"]:
                reason, detail = "OPT_STOP_HIT", f"bid {bid} stop {levels['stop']}"
            elif bid is not None and bid >= levels["tp"]:
                reason, detail = "OPT_TARGET_HIT", f"bid {bid} target {levels['tp']}"
            elif bid is None:
                run.log("ALERT", "OPT_QUOTE_MISSING", symbol=code, detail="held call has no bid; levels not checked")
        if reason is None:
            continue
        if not run.in_session():
            run.log("ALERT", "OPT_HELD_OUTSIDE_SESSION", symbol=code, detail=f"{reason}; options trade regular hours only")
            notes.append(f"option {code} held outside the session")
            continue
        mark = bid or _positive(row, "last", "last_price") or position.get("cur_price")
        if mark is None:
            run.log("ALERT", "OPT_EXIT_UNPRICED", symbol=code, detail=f"{reason}; no bid, last or position mark")
            notes.append(f"option {code} exit unpriced")
            continue
        limit = max(tick_floor(mark * (ONE - run.exit_offset()), settings), CENT)
        for order in state.option_working(trade_date):
            if order["symbol"] == code and order["side"] == v1_tick.SIDE_SELL:
                cancels.append(v1_tick._cancel_action(state.account_id, order, "REPRICE"))
                run.log("ENTRY_CANCELLED", "OPT_EXIT_REPRICE", symbol=code, detail=f"cancel {order['order_id']}")
        text = f"V1 OPT EXIT {trade_date}-{code}"
        item = v1_tick._submit(
            order_params(state.account_id, code, v1_tick.SIDE_SELL, position["qty"], limit, text),
            ROLE_EXIT,
            code,
            f"{trade_date}-{code}",
            text,
        )
        item["underlying"] = underlying
        exits.append(item)
        age = quote_age_sec(row, run.now_utc)
        source = "bid" if bid is not None else "mark"
        run.log(
            "EXIT",
            reason,
            symbol=code,
            detail=f"qty {position['qty']} limit {limit} {source} {mark} quote age {'none' if age is None else int(age)}s {detail}".strip(),
        )
    return exits


def _plan_entries(run, exits):
    """(option BUY items, share symbols withdrawn) for this run's candidates."""
    state, settings, trade_date, config = run.state, run.settings, run.trade_date, run.config
    candidates = run.candidates()
    if not candidates:
        return [], set()
    shares = run.share_entries()
    kept = {row["symbol"] for row in shares}
    replace = settings["mode"] == "REPLACE"
    base = v1_tick._dec(config["capital_base_usd"], "config.capital_base_usd", positive=True)
    nav = min(state.nav, base)
    nav_day_start = v1_tick._dec(run.tick["state"].get("nav_day_start"), "nav_day_start", positive=True)
    day_pnl = state.nav - nav_day_start
    open_risk = state.open_risk_usd(trade_date) + state.option_open_risk_usd(trade_date, settings)
    worst_case = sizing.worst_case_loss_from_pnl(open_risk, day_pnl)
    budget = min(nav_day_start, base) * v1_tick._dec(config["daily_loss_limit_pct"], "daily_loss_limit_pct")
    priority = settings["premium_pct"] > ZERO
    total_pct = settings["max_total_exposure_pct"]
    if not total_pct > ZERO:
        total_pct = v1_tick._dec(config["max_gross_exposure_pct"], "max_gross_exposure_pct")
    gross_limit = nav * total_pct
    free = run.free_slots()
    gross_other = state.cash_mv + state.option_working_premium(trade_date, settings)
    gross_other += sum(
        (o["qty"] * o["price"] for o in state.working(trade_date) if o["side"] == v1_tick.SIDE_BUY), ZERO
    )
    orders_today = len(state.today_orders(trade_date)) + len(state.option_today_orders(trade_date))
    other_submits = len([item for item in run.tick["submit"] if item.get("role") != "ENTRY"]) + len(exits)
    max_orders = int(config["max_orders_per_day"])
    observe = run.operator.get("rollout_stage") == "OBSERVE"
    hhmm = run.run_id.split("/")[-1]
    entries, withdrawn = [], set()
    approved_cost = approved_premium = approved_cash = ZERO

    for index, row in enumerate(candidates):
        symbol = row["symbol"]
        built = None
        contracts, option_quotes = [], {}
        if row.get("signal"):
            run.log("CANDIDATE", "OPT_SIGNAL", symbol=symbol, candidate_id=row["intent"],
                    detail=f"{row['signal']} signal, no share entry this run; underlying stop {row['stop']}")
        if index >= int(settings["max_new_per_tick"]):
            rejection = ("OPT_MAX_PER_TICK", f"at most {settings['max_new_per_tick']} new calls a tick")
        elif free is not None and index >= free:
            rejection = ("OPT_MAX_POSITIONS", f"at most {settings['max_positions']} option positions, {free} free")
        else:
            _, codes, rejection = run.resolve(symbol)
            if not rejection:
                contracts, option_quotes, rejection = run.listed(symbol, codes)
        if rejection:
            run.log("REJECT", rejection[0], symbol=symbol, candidate_id=row["intent"], detail=rejection[1])
        # In REPLACE mode this call takes the place of its own share order.
        staying = [item for item in shares if item["symbol"] in kept and not (replace and item["symbol"] == symbol)]
        share_risk = sum((item["risk"] for item in staying), ZERO)
        share_notional = sum((item["notional"] for item in staying), ZERO)
        if priority:
            # CHG-21: the call is sized first; a share entry of this run that
            # no longer fits the cash is withdrawn below.
            share_notional = ZERO
        planned = orders_today + other_submits + len(staying) + len(entries) + 1
        for code in contracts:
            intent = f"{trade_date}-{code}-{hhmm}"
            if planned > max_orders:
                run.log("REJECT", "G17_ORDER_COUNT", symbol=code, candidate_id=intent)
                break
            stamp = f"V1 OPT ENTRY {trade_date}-{hhmm} "
            if any(
                order["symbol"] == code and order["text"].startswith(stamp)
                for order in state.option_today_orders(trade_date)
            ):
                run.log("REJECT", "G19_DUPLICATE_INTENT", symbol=code, candidate_id=intent)
                continue
            limit, why = assess_entry(option_quotes.get(code), settings, run.now_utc)
            if why:
                run.log("REJECT", why[0], symbol=code, candidate_id=intent, detail=why[1])
                continue
            qty, binding = size_contracts(
                limit=limit,
                settings=settings,
                nav=nav,
                risk_left=budget - worst_case - share_risk - approved_cost,
                gross_room=gross_limit - gross_other - share_notional - approved_premium,
                cash_free=state.cash_balance - share_notional - approved_cash,
                observe=observe,
            )
            if qty < 1:
                run.log(
                    "REJECT",
                    "OPT_SIZE_TOO_SMALL",
                    symbol=code,
                    candidate_id=intent,
                    detail=f"one contract can lose {position_cost(limit, 1, settings)} binding {binding}",
                )
                continue
            cost = position_cost(limit, qty, settings)
            share = fee_share(limit, qty, settings)
            if share > settings["max_fee_pct_of_premium"]:
                run.log(
                    "REJECT",
                    "OPT_FEE_SHARE",
                    symbol=code,
                    candidate_id=intent,
                    detail=(
                        f"round-trip fees {2 * v1_tick.option_fee(qty, settings)} are "
                        f"{(share * 100).quantize(CENT)}% of premium {qty * limit * settings['multiplier']} ({qty} contracts)"
                    ),
                )
                continue
            stop = max(tick_floor(limit * (ONE - settings["stop_loss_pct"]), settings), CENT)
            target = tick_ceil(limit * (ONE + settings["take_profit_pct"]), settings)
            text = f"{stamp}stop={stop:.2f} tp={target:.2f} ustop={row['stop']:.2f}"
            if not _ENTRY_TEXT.match(text) or "," in text:
                raise OptionsError("generated option order text is not transport-safe")
            if len(text.encode("utf-8")) > ORDER_TEXT_MAX:
                run.log("REJECT", "OPT_TEXT_TOO_LONG", symbol=code, candidate_id=intent, detail=f"{len(text)} bytes")
                continue
            built = v1_tick._submit(
                order_params(state.account_id, code, v1_tick.SIDE_BUY, qty, limit, text), ROLE_ENTRY, code, intent, text
            )
            built["underlying"] = symbol
            built["max_loss_usd"] = str(cost)
            entries.append(built)
            approved_cost += cost
            approved_premium += qty * limit * settings["multiplier"]
            approved_cash += qty * limit * settings["multiplier"] + v1_tick.option_fee(qty, settings)
            run.log(
                "APPROVE",
                "OPT_APPROVE",
                symbol=code,
                candidate_id=intent,
                detail=(
                    f"qty {qty} limit {limit} max loss {cost} stop {stop} target {target} "
                    f"underlying stop {row['stop']} binding {binding} mode {settings['mode']}"
                ),
            )
            break
        if row.get("signal"):
            continue  # no share order of this symbol to replace or keep
        if built is not None and replace:
            kept.discard(symbol)
            withdrawn.add(symbol)
            run.log("REJECT", "OPT_REPLACES_SHARES", symbol=symbol, candidate_id=row["intent"], detail=built["symbol"])
        elif built is None and replace and not settings["fallback_shares"]:
            kept.discard(symbol)
            withdrawn.add(symbol)
            run.log("REJECT", "OPT_NO_FALLBACK", symbol=symbol, candidate_id=row["intent"], detail="no call, no shares")
    if priority and entries:
        # No margin: the share entries of this run keep only what the calls left.
        cash_left = state.cash_balance - approved_cash
        room = gross_limit - gross_other - approved_premium
        for item in shares:
            if item["symbol"] not in kept:
                continue
            if item["notional"] > cash_left or item["notional"] > room:
                kept.discard(item["symbol"])
                withdrawn.add(item["symbol"])
                run.log(
                    "REJECT",
                    "OPT_CASH_PRIORITY",
                    symbol=item["symbol"],
                    candidate_id=item["intent"],
                    detail=f"share entry {item['notional']} above cash {cash_left} or room {room} after the calls",
                )
            else:
                cash_left -= item["notional"]
                room -= item["notional"]
    return entries, withdrawn


def stage_build(run):
    state, trade_date = run.state, run.trade_date
    halt, day_stop = bool(run.tick.get("halt")), bool(run.tick.get("day_stop"))
    notes, cancels = [], []
    if run.settings.get("invalid"):
        run.log("ALERT", "OPT_CONFIG_INVALID", detail=run.settings["invalid"])
    try:
        option_quotes = load_option_quotes(run.options_dir) or {}
    except v1_tick.TickError as exc:
        option_quotes = {}
        run.log("ALERT", "OPT_QUOTES_INVALID", detail=str(exc))
        notes.append("option quotes unreadable")
    unclear = run.book_unclear()
    if unclear:
        run.log("ALERT", "OPT_ENTRIES_BLOCKED", detail=unclear[:480])
        notes.append("no new option entry: " + unclear[:160])

    for order in state.option_working(trade_date):
        if order["side"] != v1_tick.SIDE_BUY:
            continue
        if halt or day_stop:
            reason = "HALT" if halt else "DAY_STOP"
        elif run.job == v1_tick.JOB_FLATTEN:
            reason = "FLATTEN"
        elif _expired_entry(order, run):
            reason = "REMAINDER"
        else:
            continue
        cancels.append(v1_tick._cancel_action(state.account_id, order, reason))
        run.log("ENTRY_CANCELLED", "OPT_" + reason, symbol=order["symbol"], detail=f"cancel {order['order_id']}")

    exits = _plan_exits(run, option_quotes, cancels, notes)
    entries, withdrawn = _plan_entries(run, exits)

    tick = run.tick
    others = [item for item in tick["submit"] if item.get("role") != "ENTRY"]
    shares = [item for item in tick["submit"] if item.get("role") == "ENTRY" and item.get("symbol") not in withdrawn]
    result = dict(tick)
    result["cancel"] = list(tick["cancel"]) + cancels
    result["submit"] = others + exits + shares + entries
    result["notes"] = [
        note for note in tick.get("notes", []) if not (note == "nothing to do" and (result["cancel"] or result["submit"]))
    ] + notes
    result["options"] = {
        "built_at": run.now_text,
        "mode": run.settings["mode"],
        "entries": len(entries),
        "exits": len(exits),
        "cancels": len(cancels),
        "withdrawn_share_entries": sorted(withdrawn),
        "signals": [row["symbol"] for row in run.signals()],
        "held": [position["symbol"] for position in state.option_holdings(trade_date)],
    }
    v1_tick._write(run.actions_path, result)
    return [
        f"OPTIONS_BUILT entries={len(entries)} exits={len(exits)} cancels={len(cancels)} withdrawn={len(withdrawn)}"
    ]


STAGES = {"plan": stage_plan, "candidates": stage_candidates, "build": stage_build}


def main(argv=None):
    parser = argparse.ArgumentParser(description="V1 options leg: long calls from the tick's share entries (files only).")
    parser.add_argument("stage", choices=tuple(STAGES))
    parser.add_argument("--now", required=True, help="UTC timestamp, e.g. 2026-11-19T15:03:40Z")
    parser.add_argument("--captures", required=True, help="the run's capture folder (step 2)")
    parser.add_argument("--actions", required=True, help="the tick's actions.json; build rewrites it")
    parser.add_argument("--options-dir", required=True, help="the run's folder for option captures")
    parser.add_argument("--log", default=None, help="decisions.jsonl to append to (build)")
    parser.add_argument("--config", default="data/config.json")
    parser.add_argument("--operator", default="data/operator.json")
    parser.add_argument("--calendar", default="data/calendar.json")
    args = parser.parse_args(argv)
    try:
        run = Run(args)
        for line in STAGES[args.stage](run):
            print(line)
        return 0
    except (OptionsError, v1_tick.TickError, sizing.SizingError, decision_log.DecisionLogError, OSError) as exc:
        print(f"v1_options: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
