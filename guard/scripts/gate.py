"""Entry and exit gate (PRD Sections 9.3 and 12).

Entry mode evaluates rules G01 to G20 for every qualifying candidate in
STR-12 order. Each order is sized by ``sizing.py`` against running totals and
then re-verified by ``check_order`` with independent arithmetic (G12, G13,
G14, G18). A ``PASS`` adds the order to the running totals. Exit mode
evaluates G01 only (PRD RSK-09).

Standard library only; no network and no clock reads (PRD NFR-01, NFR-06).
The current time is supplied through ``--now`` (PRD INV-14). Every threshold
is read from ``data/config.json`` and ``data/operator.json``.

Command line::

    python scripts/gate.py --run-dir runs/2026-11-20/1017 \
        --now 2026-11-20T15:19:40Z --mode entry \
        [--data-dir data] [--state-dir state] [--log logs/decisions.jsonl]

Entry mode reads ``run.json``, ``account_snapshot.json``, ``pregate_a.json``,
``pregate_b.json``, ``candidates.json`` and, if present, ``redteam.json`` in
the run directory; ``opening_range.json`` in its parent; ``risk_state.json``,
``positions.json``, ``orders_today.json``, ``run.lock`` and the ``HALT`` flag
in the state directory; and the data files. Exit mode reads
``account_snapshot.json`` and the data files. Both write ``verdicts.json`` to
the run directory and append to the decision log. The command exits 0 when
verdicts were written, whatever they are, and non-zero on unreadable or
invalid input.
"""

import argparse
import os
import sys
from decimal import Decimal

import decision_log
import sizing
import strategy_orb as orb

GATE_VERSION = "1.0.0"
ACTOR = "gate.py"
ZERO = Decimal(0)
TWO = Decimal(2)
RULES = tuple(f"G{index:02d}" for index in range(1, 21))
TIER_RANK = {"NORMAL": 0, "REDUCED": 1, "OBSERVE": 2}
SIZE_FLOORS = ("NORMAL", "REDUCED")
STOP_MODES = ("SYNTHETIC", "NATIVE")
MODES = ("entry", "exit")


class GateError(orb.StrategyError):
    """An input is missing or invalid, so no verdict was written."""


def _number(value, name, **kind):
    try:
        return orb.number(value, name, **kind)
    except orb.StrategyError as exc:
        raise GateError(str(exc)) from exc


def _threshold(config, key, **kind):
    return _number(orb.field(config, key, "config"), f"config.{key}", **kind)


def _count(value, name):
    number = _number(value, name, non_negative=True)
    if number != number.to_integral_value():
        raise GateError(f"{name} must be a whole number")
    return int(number)


def _trim(text):
    limit = decision_log.MAX_DETAIL
    return text if len(text) <= limit else text[: limit - 3] + "..."


def effective_limits(config, operator, size_tier):
    """Return ``(tier, cap_pct, risk_pct)`` used by G12 and G13."""
    floor = orb.field(operator, "size_floor", "operator")
    stop_mode = orb.field(operator, "stop_mode", "operator")
    if size_tier not in TIER_RANK:
        raise GateError("risk_state.size_tier must be one of: " + ", ".join(TIER_RANK))
    if floor not in SIZE_FLOORS:
        raise GateError("operator.size_floor must be one of: " + ", ".join(SIZE_FLOORS))
    if stop_mode not in STOP_MODES:
        raise GateError("operator.stop_mode must be one of: " + ", ".join(STOP_MODES))
    tier = size_tier if TIER_RANK[size_tier] >= TIER_RANK[floor] else floor
    row_name = "REDUCED" if tier == "OBSERVE" else tier
    limits = orb.field(config, "limits", "config")
    row = orb.field(limits, row_name, "config.limits")
    cap_pct = _number(orb.field(row, "cap_pct", "config.limits"), "cap_pct", positive=True)
    risk_pct = _number(orb.field(row, "risk_pct", "config.limits"), "risk_pct",
                       positive=True)
    if stop_mode == "SYNTHETIC":
        cap_pct = cap_pct * _threshold(config, "synthetic_cap_multiplier", positive=True)
    return tier, cap_pct, risk_pct


def size_order(*, config, operator, size_tier, candidate, values, opening, nav,
               nav_day_start, gross_used, open_risk_usd, approved_risk_usd):
    """Size one candidate (G11). Return ``(order, detail)``; ``order`` may be ``None``."""
    if values is None or opening is None:
        return None, "not sized: quote or opening range unavailable"
    try:
        result = sizing.size_order(
            config=config,
            operator=operator,
            size_tier=size_tier,
            intent_id=candidate["intent_id"],
            symbol=candidate["symbol"],
            ask=values["ask"],
            or_high=opening["or_high"],
            or_mid=opening["or_mid"],
            nav=nav,
            nav_day_start=nav_day_start,
            gross_used=gross_used,
            open_risk_usd=open_risk_usd,
            approved_risk_usd=approved_risk_usd,
        )
    except sizing.SizingError as exc:
        return None, f"not sized: {exc}"
    if result.order is None:
        return None, result.status
    if result.order["qty"] < 1:
        return None, "sized quantity is below one share"
    return result.order, ""


def check_order(order, *, nav, nav_day_start, cap_pct, risk_pct, max_gross_exposure_pct,
                daily_loss_limit_pct, gross_used, worst_case_loss_usd,
                approved_risk_usd):
    """Re-verify a sized order without using ``sizing.py``.

    Returns ``{rule: (passed, detail)}`` for G12, G13, G14 and G18.
    """
    qty = _number(order.get("qty"), "order.qty", positive=True)
    limit = _number(order.get("limit"), "order.limit", positive=True)
    r_per_share = _number(order.get("r_per_share"), "order.r_per_share", positive=True)
    notional = max(_number(order.get("notional"), "order.notional", positive=True),
                   qty * limit)
    risk_usd = max(_number(order.get("risk_usd"), "order.risk_usd", positive=True),
                   qty * r_per_share)
    risk_limit = nav * risk_pct
    cap_limit = nav * cap_pct
    gross_limit = nav * max_gross_exposure_pct
    budget = nav_day_start * daily_loss_limit_pct
    return {
        "G12": (risk_usd <= risk_limit,
                f"order risk {risk_usd:.2f} exceeds {risk_limit:.2f}"),
        "G13": (notional <= cap_limit,
                f"notional {notional:.2f} exceeds {cap_limit:.2f}"),
        "G14": (gross_used + notional <= gross_limit,
                f"gross {gross_used + notional:.2f} exceeds {gross_limit:.2f}"),
        "G18": (worst_case_loss_usd + approved_risk_usd + risk_usd <= budget,
                f"day risk {worst_case_loss_usd + approved_risk_usd + risk_usd:.2f} "
                f"exceeds {budget:.2f}"),
    }


def account_rule(config, operator, account):
    """G01."""
    accounts = orb.field(config, "accounts", "config")
    profile = orb.field(operator, "account_profile", "operator")
    expected = orb.field(accounts, profile, "config.accounts")
    matches = (
        str(account.get("account_id")) == str(expected)
        and account.get("trade_env") == orb.field(config, "trade_env", "config")
    )
    return matches, f"account is not the {profile} simulated account"


def _mode_rule(risk_state, operator, halt_present):
    problems = []
    mode = orb.field(risk_state, "mode", "risk_state")
    if mode != "LIVE":
        problems.append(f"mode {mode}")
    if halt_present:
        problems.append("state/HALT is present")
    if orb.field(operator, "entries_enabled", "operator") is not True:
        problems.append("entries are disabled")
    return not problems, "; ".join(problems)


def _session_rule(*, calendar, config, trade_date, local, run, lock):
    problems = []
    status = orb.session_status(calendar, trade_date)
    if status not in orb.OPEN_STATUSES:
        problems.append(f"calendar status {status}")
    else:
        sessions = orb.field(config, "session", "config")
        session = orb.field(sessions, status, "config.session")
        start = orb.clock_minutes(orb.field(session, "entry_start", "session"), "entry_start")
        end = orb.clock_minutes(orb.field(session, "entry_end", "session"), "entry_end")
        flatten = orb.clock_minutes(orb.field(session, "flatten", "session"), "flatten")
        started = orb.market_time(
            orb.parse_now(orb.field(run, "started", "run")), config
        )
        minute = started.hour * 60 + started.minute
        if started.date().isoformat() != trade_date or not start <= minute < end:
            problems.append("run did not start inside the entry window")
        if local.hour * 60 + local.minute >= flatten:
            problems.append("now is at or after the flatten time")
    owner = run.get("token")
    owns = (
        isinstance(lock, dict)
        and bool(owner)
        and lock.get("token") == owner
        and lock.get("run_id") == run.get("run_id")
    )
    if not owns:
        problems.append("this run does not own the lock")
    return not problems, "; ".join(problems)


def quote_quality(*, symbol, pregate_a, pregate_b, moment, config, quote_mode, symbols):
    """G06. Return ``(problems, quote_time_missing)``."""
    first = orb.quote_of(pregate_a, symbol)
    second = orb.quote_of(pregate_b, symbol)
    if first is None or second is None:
        return ["quote missing from a pre-gate capture"], False
    problems = []
    missing = False
    max_age = _threshold(config, "quote_max_age_sec", positive=True)
    for name, capture, quote in (("a", pregate_a, first), ("b", pregate_b, second)):
        stamp = quote.get("quote_ts")
        if stamp is None:
            missing = True
            stamp = capture.get("captured")
        try:
            age = Decimal(int((moment - orb.parse_now(stamp)).total_seconds()))
        except orb.StrategyError:
            problems.append(f"capture {name} has no usable time")
            continue
        if age > max_age:
            problems.append(f"capture {name} is {age} s old")
    try:
        one = orb.quote_values(first, quote_mode)
        two = orb.quote_values(second, quote_mode)
    except orb.StrategyError as exc:
        problems.append(str(exc))
        return problems, missing
    if one["open"] != two["open"] or one["prev_close"] != two["prev_close"]:
        problems.append("static fields differ between captures")
    tolerance = _threshold(config, "capture_agree_tol_pct", non_negative=True)
    moving = ("last",) if quote_mode == "LAST_ONLY" else ("last", "bid", "ask")
    for name in moving:
        if abs(one[name] - two[name]) > tolerance * two[name]:
            problems.append(f"CAPTURE_DISAGREE on {name}")
    if quote_mode == "BID_ASK":
        spread = (two["ask"] - two["bid"]) / ((two["ask"] + two["bid"]) / TWO)
        if spread > _threshold(config, "max_spread_pct", non_negative=True):
            problems.append("spread is too wide")
    if orb.flagged(pregate_a, symbol, symbols) or orb.flagged(pregate_b, symbol, symbols):
        problems.append("anomaly or disagreement flagged")
    return problems, missing


def _redteam_rule(mode, redteam, candidate_id, moment, config):
    if mode != "BLOCKING":
        return True, ""
    if not isinstance(redteam, dict):
        return False, "REDTEAM_ABSENT"
    try:
        age = Decimal(int((moment - orb.parse_now(redteam.get("now"))).total_seconds()))
    except orb.StrategyError:
        return False, "REDTEAM_ABSENT: review has no usable time"
    if age > _threshold(config, "redteam_max_age_sec", positive=True):
        return False, "REDTEAM_ABSENT: review is too old"
    for review in redteam.get("reviews") or []:
        if isinstance(review, dict) and review.get("candidate_id") == candidate_id:
            if review.get("verdict") == "KEEP":
                return True, ""
            return False, "REDTEAM_KILL"
    return False, "REDTEAM_ABSENT"


class _Totals:
    def __init__(self, *, gross_used, positions, pending, entries_today, counted_orders,
                 groups):
        self.gross_used = gross_used
        self.approved_risk_usd = ZERO
        self.positions = positions
        self.pending = pending
        self.entries_today = entries_today
        self.counted_orders = counted_orders
        self.groups = dict(groups)
        self.approved = 0
        self.symbols = set()
        self.intents = set()

    def add(self, order, group):
        self.gross_used += _number(order["notional"], "order.notional")
        self.approved_risk_usd += _number(order["risk_usd"], "order.risk_usd")
        self.approved += 1
        self.groups[group] = self.groups.get(group, 0) + 1
        self.symbols.add(order["symbol"])
        self.intents.add(order["intent_id"])

    def document(self):
        return {
            "gross_used": self.gross_used,
            "approved_risk_usd": self.approved_risk_usd,
            "positions": self.positions + self.pending + self.approved,
            "entries_today": self.entries_today + self.approved,
            "counted_orders": self.counted_orders + self.approved,
        }


def _book(*, account, positions, pregate_b, quote_mode, symbols, group_of, nav,
          nav_day_start):
    """Return ``(gross_used, open_risk_usd, worst_case, held, working, pending, groups)``."""
    stops = {}
    for row in orb.field(positions, "positions", "positions"):
        stops[orb.field(row, "symbol", "positions[]")] = row.get("stop_price")

    def last_of(symbol, fallback):
        values = orb.usable_quote(pregate_b, symbol, quote_mode, symbols)
        return values["last"] if values else fallback

    gross = ZERO
    open_risk = ZERO
    groups = {}
    held = set()
    for row in orb.field(account, "positions", "account"):
        symbol = orb.field(row, "symbol", "account.positions[]")
        qty = _number(row.get("qty"), "position.qty", positive=True)
        last = last_of(symbol, _number(row.get("last"), "position.last", positive=True))
        gross += _number(row.get("market_value"), "position.market_value",
                         non_negative=True)
        stop = stops.get(symbol)
        if stop is None:
            open_risk += qty * last
        else:
            open_risk += qty * max(ZERO, last - _number(stop, "stop_price", positive=True))
        held.add(symbol)
        if symbol in group_of:
            groups[group_of[symbol]] = groups.get(group_of[symbol], 0) + 1

    working = set()
    pending = 0
    for row in orb.field(account, "open_orders", "account"):
        symbol = orb.field(row, "symbol", "account.open_orders[]")
        working.add(symbol)
        if orb.field(row, "side", "account.open_orders[]") != "BUY":
            continue
        pending += 1
        price = row.get("price")
        price = last_of(symbol, None) if price is None else _number(
            price, "order.price", positive=True
        )
        if price is None:
            raise GateError(f"open buy order in {symbol} has no price")
        gross += _number(row.get("qty"), "order.qty", positive=True) * price
        if symbol in group_of:
            groups[group_of[symbol]] = groups.get(group_of[symbol], 0) + 1

    worst_case = max(ZERO, open_risk - (nav - nav_day_start))
    return gross, open_risk, worst_case, held, working, pending, groups


def evaluate_entry(*, now_text, config, operator, universe, calendar, account,
                   pregate_a, pregate_b, opening_range, candidates, risk_state,
                   positions, orders_today, run, lock, halt_present, redteam=None):
    """Return ``(verdicts_document, log_entries)`` for an entry round."""
    moment = orb.parse_now(now_text)
    local = orb.market_time(moment, config)
    trade_date = local.date().isoformat()
    quote_mode = orb.quote_mode_of(operator)
    redteam_mode = orb.redteam_mode_of(operator)
    listed = orb.enabled_symbols(universe)
    symbols = [symbol for symbol, _ in listed]
    group_of = dict(listed)
    group_limits = orb.field(universe, "groups", "universe")

    checks = account.get("checks") or {}
    if checks.get("nav_consistent") is not True or checks.get("errors"):
        raise GateError("account snapshot failed its consistency checks")
    if orb.field(orders_today, "trade_date", "orders_today") != trade_date:
        raise GateError("state/orders_today.json is for another trade date")

    nav = _number(orb.field(account, "nav", "account"), "account.nav", positive=True)
    nav_day_start = _number(orb.field(risk_state, "nav_day_start", "risk_state"),
                            "risk_state.nav_day_start", positive=True)
    size_tier = orb.field(risk_state, "size_tier", "risk_state")
    _, cap_pct, risk_pct = effective_limits(config, operator, size_tier)
    max_gross = _threshold(config, "max_gross_exposure_pct", positive=True)
    daily_limit = _threshold(config, "daily_loss_limit_pct", positive=True)
    price_floor = _threshold(config, "price_floor", non_negative=True)
    max_positions = _count(orb.field(config, "max_concurrent_positions", "config"),
                           "config.max_concurrent_positions")
    max_entries = _count(orb.field(config, "max_entries_per_day", "config"),
                         "config.max_entries_per_day")
    max_orders = _count(orb.field(config, "max_orders_per_day", "config"),
                        "config.max_orders_per_day")
    max_approvals = _count(orb.field(config, "max_approvals_per_run", "config"),
                           "config.max_approvals_per_run")
    delay = _count(orb.field(config, "order_submit_max_delay_sec", "config"),
                   "config.order_submit_max_delay_sec")

    traded = set(orb.field(orders_today, "symbols_traded_today", "orders_today"))
    used_intents = set(orb.field(orders_today, "intent_ids", "orders_today"))
    gross, open_risk, worst_case, held, working, pending, groups = _book(
        account=account, positions=positions, pregate_b=pregate_b,
        quote_mode=quote_mode, symbols=symbols, group_of=group_of, nav=nav,
        nav_day_start=nav_day_start,
    )
    totals = _Totals(
        gross_used=gross,
        positions=len(held),
        pending=pending,
        entries_today=_count(orb.field(orders_today, "entries_today", "orders_today"),
                             "orders_today.entries_today"),
        counted_orders=_count(orb.field(orders_today, "counted_orders", "orders_today"),
                              "orders_today.counted_orders"),
        groups=groups,
    )

    account_outcome = account_rule(config, operator, account)
    mode_outcome = _mode_rule(risk_state, operator, halt_present)
    session_outcome = _session_rule(calendar=calendar, config=config,
                                    trade_date=trade_date, local=local, run=run,
                                    lock=lock)
    common = {
        "now": now_text,
        "run_id": orb.field(run, "run_id", "run"),
        "job": orb.field(run, "job", "run"),
        "stage": "gate",
        "actor": ACTOR,
    }

    qualifying = sorted(
        (row for row in orb.field(candidates, "candidates", "candidates")
         if isinstance(row, dict) and row.get("qualifies") is True),
        key=lambda row: _count(row.get("order"), "candidate.order"),
    )
    verdicts = []
    entries = []
    time_missing = False
    for candidate in qualifying:
        symbol = orb.field(candidate, "symbol", "candidate")
        candidate_id = orb.field(candidate, "candidate_id", "candidate")
        intent_id = orb.field(candidate, "intent_id", "candidate")
        if totals.approved >= max_approvals:
            detail = "max_approvals_per_run reached"
            verdicts.append({"candidate_id": candidate_id, "result": "FAIL",
                             "failed_rules": ["NO_CAPACITY"], "detail": detail})
            entries.append(dict(common, decision="REJECT", reason_code="NO_CAPACITY",
                                symbol=symbol, candidate_id=candidate_id, detail=detail))
            continue

        values = orb.usable_quote(pregate_b, symbol, quote_mode, symbols)
        opening = orb.valid_range(opening_range, symbol, trade_date)
        problems, missing = quote_quality(
            symbol=symbol, pregate_a=pregate_a, pregate_b=pregate_b, moment=moment,
            config=config, quote_mode=quote_mode, symbols=symbols,
        )
        time_missing = time_missing or missing
        results = {
            "G01": account_outcome,
            "G02": mode_outcome,
            "G03": session_outcome,
            "G04": (symbol in group_of, "symbol is not an enabled universe symbol"),
            "G05": (values is not None and values["last"] >= price_floor,
                    "last is below the price floor or the quote is unusable"),
            "G06": (not problems, "; ".join(problems)),
        }
        results.update(orb.strategy_rules(
            snapshot=pregate_b, opening_range=opening_range, symbol=symbol,
            trade_date=trade_date, config=config, operator=operator, universe=universe,
        ))

        order, why = size_order(
            config=config, operator=operator, size_tier=size_tier, candidate=candidate,
            values=values, opening=opening, nav=nav, nav_day_start=nav_day_start,
            gross_used=totals.gross_used, open_risk_usd=open_risk,
            approved_risk_usd=totals.approved_risk_usd,
        )
        results["G11"] = (order is not None, why)
        if order is None:
            for rule in ("G12", "G13", "G14", "G18"):
                results[rule] = (True, "")
        else:
            results.update(check_order(
                order, nav=nav, nav_day_start=nav_day_start, cap_pct=cap_pct,
                risk_pct=risk_pct, max_gross_exposure_pct=max_gross,
                daily_loss_limit_pct=daily_limit, gross_used=totals.gross_used,
                worst_case_loss_usd=worst_case,
                approved_risk_usd=totals.approved_risk_usd,
            ))

        counts = []
        if totals.positions + totals.pending + totals.approved + 1 > max_positions:
            counts.append("position limit reached")
        if not totals.entries_today + totals.approved < max_entries:
            counts.append("daily entry limit reached")
        if symbol in traded or symbol in totals.symbols:
            counts.append("symbol already traded today")
        results["G15"] = (not counts, "; ".join(counts))

        group = group_of.get(symbol)
        group_limit = (
            _count(orb.field(orb.field(group_limits, group, "universe.groups"),
                             "max_concurrent", "universe.groups"),
                   "universe.groups.max_concurrent")
            if group is not None else 0
        )
        results["G16"] = (
            group is not None and totals.groups.get(group, 0) + 1 <= group_limit,
            f"group {group} is at its limit of {group_limit}",
        )
        results["G17"] = (
            totals.counted_orders + totals.approved + 1 <= max_orders,
            "daily order limit reached",
        )
        repeats = []
        if intent_id in used_intents or intent_id in totals.intents:
            repeats.append("intent_id already used today")
        if symbol in held:
            repeats.append("position already open in the symbol")
        if symbol in working:
            repeats.append("open order already working in the symbol")
        results["G19"] = (not repeats, "; ".join(repeats))
        results["G20"] = _redteam_rule(redteam_mode, redteam, candidate_id, moment, config)

        failed = [rule for rule in RULES if not results[rule][0]]
        if failed:
            detail = _trim("; ".join(f"{rule}: {results[rule][1]}" for rule in failed))
            verdicts.append({"candidate_id": candidate_id, "result": "FAIL",
                             "failed_rules": failed, "detail": detail})
            entries.append(dict(common, decision="REJECT", reason_code=failed[0],
                                symbol=symbol, candidate_id=candidate_id, detail=detail))
            continue
        detail = (f"qty {order['qty']} limit {order['limit']} stop {order['stop_price']} "
                  f"binding {order['binding_constraint']}")
        verdicts.append({"candidate_id": candidate_id, "result": "PASS",
                         "failed_rules": [], "detail": detail, "approved_order": order})
        entries.append(dict(common, decision="APPROVE", reason_code="PASS",
                            symbol=symbol, candidate_id=candidate_id, detail=detail))
        totals.add(order, group)

    if not qualifying:
        entries.append(dict(common, decision="NO_ENTRY",
                            reason_code="NO_QUALIFYING_CANDIDATE",
                            detail="no qualifying candidate reached the gate"))
    if time_missing:
        entries.append(dict(common, decision="ALERT", reason_code="QUOTE_TS_UNAVAILABLE",
                            detail="capture time used in place of the quote time"))

    document = {
        "now": now_text,
        "mode": "entry",
        "gate_version": GATE_VERSION,
        "submit_not_after": orb.format_time(orb.plus_seconds(moment, delay)),
        "verdicts": verdicts,
        "running_totals": totals.document(),
    }
    return document, entries


def evaluate_exit(*, now_text, config, operator, account, run=None):
    """Return ``(verdicts_document, log_entries)`` for exit mode (G01 only)."""
    moment = orb.parse_now(now_text)
    delay = _count(orb.field(config, "order_submit_max_delay_sec", "config"),
                   "config.order_submit_max_delay_sec")
    passed, detail = account_rule(config, operator, account)
    verdict = {
        "candidate_id": "EXIT",
        "result": "PASS" if passed else "FAIL",
        "failed_rules": [] if passed else ["G01"],
        "detail": "" if passed else f"G01: {detail}",
    }
    document = {
        "now": now_text,
        "mode": "exit",
        "gate_version": GATE_VERSION,
        "submit_not_after": orb.format_time(orb.plus_seconds(moment, delay)),
        "verdicts": [verdict],
        "running_totals": {
            "gross_used": ZERO,
            "approved_risk_usd": ZERO,
            "positions": len(account.get("positions") or []),
            "entries_today": 0,
            "counted_orders": 0,
        },
    }
    entries = []
    if run is not None:
        entries.append({
            "now": now_text,
            "run_id": orb.field(run, "run_id", "run"),
            "job": orb.field(run, "job", "run"),
            "stage": "gate",
            "actor": ACTOR,
            "decision": "APPROVE" if passed else "REJECT",
            "reason_code": "PASS" if passed else "G01",
            "detail": "exit mode" if passed else verdict["detail"],
        })
    return document, entries


def _optional(path):
    return orb.load_json(path) if os.path.exists(path) else None


def main(argv=None):
    parser = argparse.ArgumentParser(description="Entry and exit gate (PRD Section 12).")
    parser.add_argument("--run-dir", required=True, help="run directory")
    parser.add_argument("--now", required=True, help="UTC time, ISO 8601 ending in Z")
    parser.add_argument("--mode", required=True, choices=MODES)
    parser.add_argument("--data-dir", default="data", help="data directory")
    parser.add_argument("--state-dir", default="state", help="state directory")
    parser.add_argument("--log", default=os.path.join("logs", "decisions.jsonl"),
                        help="decision log")

    try:
        args = parser.parse_args(argv)
        run_dir = args.run_dir
        day_dir = os.path.dirname(os.path.abspath(run_dir))
        config = orb.load_json(os.path.join(args.data_dir, "config.json"))
        operator = orb.load_json(os.path.join(args.data_dir, "operator.json"))
        account = orb.load_json(os.path.join(run_dir, "account_snapshot.json"))
        if args.mode == "exit":
            document, entries = evaluate_exit(
                now_text=args.now, config=config, operator=operator, account=account,
                run=_optional(os.path.join(run_dir, "run.json")),
            )
        else:
            document, entries = evaluate_entry(
                now_text=args.now,
                config=config,
                operator=operator,
                universe=orb.load_json(os.path.join(args.data_dir, "universe.json")),
                calendar=orb.load_json(os.path.join(args.data_dir, "calendar.json")),
                account=account,
                pregate_a=orb.load_json(os.path.join(run_dir, "pregate_a.json")),
                pregate_b=orb.load_json(os.path.join(run_dir, "pregate_b.json")),
                opening_range=orb.load_json(os.path.join(day_dir, "opening_range.json")),
                candidates=orb.load_json(os.path.join(run_dir, "candidates.json")),
                risk_state=orb.load_json(os.path.join(args.state_dir, "risk_state.json")),
                positions=orb.load_json(os.path.join(args.state_dir, "positions.json")),
                orders_today=orb.load_json(
                    os.path.join(args.state_dir, "orders_today.json")
                ),
                run=orb.load_json(os.path.join(run_dir, "run.json")),
                lock=_optional(os.path.join(args.state_dir, "run.lock")),
                halt_present=os.path.exists(os.path.join(args.state_dir, "HALT")),
                redteam=_optional(os.path.join(run_dir, "redteam.json")),
            )
        for entry in entries:
            decision_log.make_entry(**entry)
        orb.write_json(os.path.join(run_dir, "verdicts.json"), document)
        for entry in entries:
            decision_log.append(args.log, **entry)
    except (orb.StrategyError, OSError, ValueError) as exc:
        print(f"gate: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
