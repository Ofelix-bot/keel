"""Mode and size-tier state machine (PRD Sections 6.11 and 7.3; risk policy 6).

Every run calls this script once after reconciliation. It applies the account
check (G01), the terminal drawdown halt (RSK-06), the daily loss limit
(RSK-04), reconciliation mismatches (F-08) and data anomalies (F-03), and
writes ``state/risk_state.json``. ``--preopen`` starts a trade date
(PRD 10.1 steps 4 to 6), ``--close`` evaluates the size tier and the
invalidation rules STR-27 to STR-30 from ``state/trades.json``, ``--event``
records a condition found by another script, ``--clear-halt`` clears an
operational halt (PRD 10.6) and ``--init`` creates the state files once.

The mode only escalates here (``LIVE`` < ``DAY_STOP`` < ``HALT``). It returns
to ``LIVE`` only through ``--preopen`` on a new trade date and leaves ``HALT``
only through ``--clear-halt``, which refuses a terminal halt.

Standard library only; no network and no clock reads (PRD NFR-01, NFR-06).
The current time is supplied through ``--now`` (PRD INV-14). Every limit is
read from ``data/config.json``.

Command line::

    python scripts/killswitch.py --run-dir D --now T [--preopen | --close]
    python scripts/killswitch.py --run-dir D --now T --event ORDER_MISMATCH
    python scripts/killswitch.py --run-dir D --now T --init
    python scripts/killswitch.py --clear-halt --reason "text" --now T
    common options: [--data-dir data] [--state-dir state] [--log logs/decisions.jsonl]

Reads ``account_snapshot.json`` and, if present, ``reconcile.json``,
``market_snapshot.json`` and ``run.json`` in the run directory. Writes
``state/risk_state.json``, the ``state/HALT`` flag and ``killswitch.json`` in
the run directory, and appends every state change to the decision log.
``--preopen`` also resets ``state/orders_today.json`` and
``state/open_orders.json``. Exits 0 when the state was evaluated, 1 when a
request was refused, and 2 on unreadable or invalid input.
"""

import argparse
import os
import sys
from decimal import Decimal

import decision_log
import strategy_orb as orb

ACTOR = "killswitch.py"
ZERO = Decimal(0)
RANK = {"LIVE": 0, "DAY_STOP": 1, "HALT": 2}
TIERS = ("NORMAL", "REDUCED", "OBSERVE")
REASONS = ("DRAWDOWN", "STREAK", "MEAN_R")
REASON_CODES = {"DRAWDOWN": "DRAWDOWN_REDUCED", "STREAK": "LOSING_STREAK",
                "MEAN_R": "MEAN_R_REDUCED"}
DAY_STOP_EVENTS = ("ORDER_MISMATCH", "OVERNIGHT_POSITION")
HALT_EVENTS = ("ACCOUNT_MISMATCH", "INTEGRITY_FAILURE", "STATE_CORRUPT",
               "FLATTEN_INCOMPLETE")
COUNTED_EVENT = "BROKER_UNREACHABLE"
EVENTS = DAY_STOP_EVENTS + HALT_EVENTS + (COUNTED_EVENT,)
ANOMALY_LIMIT = 2
UNREACHABLE_LIMIT = 2
MISMATCH_DATE_LIMIT = 2
STATE_FIELDS = (
    "mode", "mode_reason", "mode_since", "halt_terminal", "preopen_done_for",
    "account_flat", "size_tier", "reduced_reasons", "observe_reason", "nav_start",
    "nav_peak", "nav_close_peak", "nav_day_start", "full_trades",
    "full_stopouts_first6", "cumulative_r", "mean_r", "losing_streak",
    "distinct_symbols", "data_anomalies_today", "broker_unreachable_runs",
    "recon_mismatch_dates",
)


class KillswitchError(orb.StrategyError):
    """An input is missing or invalid, so the state was not changed."""


def _number(value, name, **kind):
    try:
        return orb.number(value, name, **kind)
    except orb.StrategyError as exc:
        raise KillswitchError(str(exc)) from exc


def _threshold(config, key, **kind):
    return _number(orb.field(config, key, "config"), f"config.{key}", **kind)


def new_state(nav_start, nav, now_text):
    return {
        "mode": "LIVE", "mode_reason": "", "mode_since": now_text,
        "halt_terminal": False, "preopen_done_for": "", "account_flat": True,
        "size_tier": "NORMAL", "reduced_reasons": [], "observe_reason": None,
        "nav_start": nav_start, "nav_peak": max(nav_start, nav),
        "nav_close_peak": max(nav_start, nav), "nav_day_start": nav,
        "full_trades": 0, "full_stopouts_first6": 0, "cumulative_r": ZERO,
        "mean_r": None, "losing_streak": 0, "distinct_symbols": [],
        "data_anomalies_today": 0, "broker_unreachable_runs": 0,
        "recon_mismatch_dates": [],
    }


def valid_state(state):
    """True if ``state`` has every field with a usable value."""
    if not isinstance(state, dict) or any(name not in state for name in STATE_FIELDS):
        return False
    if state["mode"] not in RANK or state["size_tier"] not in TIERS:
        return False
    try:
        for name in ("nav_start", "nav_peak", "nav_close_peak", "nav_day_start"):
            orb.number(state[name], name, positive=True)
    except orb.StrategyError:
        return False
    return isinstance(state["reduced_reasons"], list) and isinstance(
        state["recon_mismatch_dates"], list
    )


def account_matches(config, operator, account):
    """G01."""
    accounts = orb.field(config, "accounts", "config")
    expected = orb.field(accounts, orb.field(operator, "account_profile", "operator"),
                         "config.accounts")
    return (
        str(account.get("account_id")) == str(expected)
        and account.get("trade_env") == orb.field(config, "trade_env", "config")
    )


def is_flat(account):
    return not orb.field(account, "positions", "account") and not orb.field(
        account, "open_orders", "account"
    )


class _Machine:
    def __init__(self, state, now_text):
        self.state = state
        self.now = now_text
        self.mode_before = state["mode"]
        self.tier_before = state["size_tier"]
        self.changes = []
        self.alerts = []

    def escalate(self, mode, reason, *, terminal=False):
        state = self.state
        current = state["mode"]
        upgrade = terminal and not state["halt_terminal"]
        if RANK[mode] < RANK[current] or (mode == current and not upgrade):
            return False
        state.update(mode=mode, mode_reason=reason, mode_since=self.now)
        if terminal:
            state["halt_terminal"] = True
        self.changes.append({"field": "mode", "from": current, "to": mode,
                             "reason": reason})
        self.alerts.append({"level": "CRITICAL" if mode == "HALT" else "HIGH",
                            "code": reason})
        return True

    def set_tier(self, reasons, observe_reason):
        state = self.state
        before = list(state["reduced_reasons"])
        state["reduced_reasons"] = [name for name in REASONS if name in reasons]
        for name in state["reduced_reasons"]:
            if name not in before:
                self.changes.append({"field": "reduced_reasons", "from": "", "to": name,
                                     "reason": REASON_CODES[name]})
        for name in before:
            if name not in state["reduced_reasons"]:
                self.changes.append({"field": "reduced_reasons", "from": name, "to": "",
                                     "reason": REASON_CODES[name]})
        if observe_reason and not state["observe_reason"]:
            state["observe_reason"] = observe_reason
            self.changes.append({"field": "observe_reason", "from": "",
                                 "to": observe_reason, "reason": "STRATEGY_OBSERVE"})
        if state["observe_reason"]:
            state["size_tier"] = "OBSERVE"
        elif state["reduced_reasons"]:
            state["size_tier"] = "REDUCED"
        else:
            state["size_tier"] = "NORMAL"


def _common_checks(machine, *, config, operator, account, trade_date, reconcile=None,
                   market=None, halt_present=False):
    """Checks made in every run that has an account capture."""
    state = machine.state
    nav = _number(orb.field(account, "nav", "account"), "account.nav", positive=True)
    state["account_flat"] = is_flat(account)
    state["broker_unreachable_runs"] = 0
    if not account_matches(config, operator, account):
        machine.escalate("HALT", "ACCOUNT_MISMATCH")
    if halt_present and state["mode"] != "HALT":
        machine.escalate("HALT", "STATE_CORRUPT")

    peak = _number(state["nav_close_peak"], "nav_close_peak", positive=True)
    state["nav_peak"] = max(_number(state["nav_peak"], "nav_peak", positive=True), nav)
    drawdown = max(ZERO, (peak - nav) / peak)
    if drawdown >= _threshold(config, "dd_halt_pct", positive=True):
        machine.escalate("HALT", "DRAWDOWN_HALT", terminal=True)

    day_start = _number(state["nav_day_start"], "nav_day_start", positive=True)
    day_pnl = nav - day_start
    day_loss = max(ZERO, -day_pnl)
    if day_loss >= day_start * _threshold(config, "daily_loss_limit_pct", positive=True):
        machine.escalate("DAY_STOP", "DAILY_LOSS_LIMIT")

    if isinstance(reconcile, dict) and reconcile.get("result") == "MISMATCH":
        dates = state["recon_mismatch_dates"]
        if trade_date not in dates:
            dates.append(trade_date)
        if len(set(dates)) >= MISMATCH_DATE_LIMIT:
            machine.escalate("HALT", "RECON_MISMATCH")
        else:
            machine.escalate("DAY_STOP", "RECON_MISMATCH")

    anomalies = len((account.get("checks") or {}).get("errors") or [])
    if isinstance(market, dict):
        anomalies += len((market.get("checks") or {}).get("anomalies") or [])
    if anomalies:
        state["data_anomalies_today"] = int(state["data_anomalies_today"]) + anomalies
        if state["data_anomalies_today"] >= ANOMALY_LIMIT:
            machine.escalate("DAY_STOP", "DATA_ANOMALY")
    return {
        "nav": nav,
        "nav_day_start": day_start,
        "day_pnl_usd": day_pnl,
        "day_loss_usd": day_loss,
        "drawdown_pct": drawdown,
    }


def starting_nav(config):
    """``config.capital_base_usd``, else ``config.nav_start``, else ``None``."""
    for key in ("capital_base_usd", "nav_start"):
        if config.get(key) is not None:
            return _number(config[key], f"config.{key}", positive=True)
    return None


def rebuild_state(*, config, account, now_text, trade_date):
    """F-11: return ``(state, mode)`` for a missing or invalid state.

    The mode is ``DAY_STOP`` only if the account is flat and the starting NAV is
    recorded in the config, so that RSK-06 can be applied to the rebuilt peak.
    """
    nav = _number(orb.field(account, "nav", "account"), "account.nav", positive=True)
    recorded = starting_nav(config)
    state = new_state(nav if recorded is None else recorded, nav, now_text)
    state["preopen_done_for"] = trade_date
    if is_flat(account) and recorded is not None:
        return state, "DAY_STOP"
    return state, "HALT"


def trade_statistics(config, trades):
    """Return the invalidation statistics over ``FULL``-size trades."""
    rules = orb.field(config, "invalidation", "config")
    first_n = int(_number(orb.field(rules, "first_n", "invalidation"), "first_n",
                          positive=True))
    full = [row for row in trades if isinstance(row, dict) and row.get("size") == "FULL"]
    stopouts = sum(1 for row in full[:first_n] if row.get("exit_reason") == "STOP_HIT")
    cumulative = sum((_number(row.get("r_multiple"), "trade.r_multiple") for row in full),
                     ZERO)
    by_date = {}
    for row in full:
        day = orb.trade_date_of(orb.parse_now(row.get("exit_ts")), config)
        by_date[day] = by_date.get(day, ZERO) + _number(
            row.get("pnl_net_usd"), "trade.pnl_net_usd"
        )
    limit = int(_threshold(config, "losing_streak_reduced", positive=True))
    streak = 0
    streak_active = False
    for day in sorted(by_date):
        if by_date[day] < ZERO:
            streak += 1
            streak_active = streak_active or streak >= limit
        else:
            streak = 0
            if by_date[day] > ZERO:
                streak_active = False
    return {
        "full_trades": len(full),
        "full_stopouts_first6": stopouts,
        "cumulative_r": cumulative,
        "mean_r": cumulative / len(full) if full else None,
        "losing_streak": streak,
        "streak_active": streak_active,
        "distinct_symbols": sorted({row.get("symbol") for row in trades
                                    if isinstance(row, dict) and row.get("symbol")}),
    }


def _apply_close(machine, *, config, trades, nav):
    state = machine.state
    rules = orb.field(config, "invalidation", "config")
    peak = _number(state["nav_close_peak"], "nav_close_peak", positive=True)
    close_drawdown = max(ZERO, (peak - nav) / peak)
    state["nav_close_peak"] = max(peak, nav)

    reasons = set(state["reduced_reasons"])
    if close_drawdown >= _threshold(config, "dd_reduced_pct", positive=True):
        reasons.add("DRAWDOWN")
    elif close_drawdown < _threshold(config, "dd_reduced_clear_pct", positive=True):
        reasons.discard("DRAWDOWN")

    figures = trade_statistics(config, trades)
    for name in ("full_trades", "full_stopouts_first6", "cumulative_r", "mean_r",
                 "losing_streak", "distinct_symbols"):
        state[name] = figures[name]
    enough = figures["full_trades"] >= int(
        _number(orb.field(rules, "min_trades", "invalidation"), "min_trades",
                positive=True)
    )
    mean_r = figures["mean_r"]
    reasons.discard("STREAK")
    if figures["streak_active"]:
        reasons.add("STREAK")
    reasons.discard("MEAN_R")
    if enough and mean_r < _number(orb.field(rules, "mean_r_reduce_below",
                                             "invalidation"), "mean_r_reduce_below"):
        reasons.add("MEAN_R")

    observe = None
    if figures["full_stopouts_first6"] >= int(
        _number(orb.field(rules, "first_n_stopouts", "invalidation"), "first_n_stopouts",
                positive=True)
    ):
        observe = "STR-27"
    elif enough and mean_r <= _number(
        orb.field(rules, "mean_r_observe_at_or_below", "invalidation"),
        "mean_r_observe_at_or_below",
    ):
        observe = "STR-28"
    machine.set_tier(reasons, observe)
    return close_drawdown


def _document(machine, action, applied, metrics=None, extra=None):
    state = machine.state
    document = {
        "now": machine.now,
        "action": action,
        "applied": applied,
        "mode_before": machine.mode_before,
        "mode": state["mode"],
        "mode_reason": state["mode_reason"],
        "halt_terminal": state["halt_terminal"],
        "size_tier_before": machine.tier_before,
        "size_tier": state["size_tier"],
        "reduced_reasons": list(state["reduced_reasons"]),
        "observe_reason": state["observe_reason"],
        "account_flat": state["account_flat"],
        "metrics": metrics or {},
        "changes": machine.changes,
        "alerts": machine.alerts,
    }
    document.update(extra or {})
    return document


def evaluate(*, action, now_text, config, operator, state, account, trades=None,
             reconcile=None, market=None, halt_present=False):
    """Run one of ``TICK``, ``PREOPEN`` or ``CLOSE``; return ``(state, document)``."""
    moment = orb.parse_now(now_text)
    trade_date = orb.trade_date_of(moment, config)
    rebuilt = None
    if not valid_state(state):
        state, rebuilt = rebuild_state(config=config, account=account, now_text=now_text,
                                       trade_date=trade_date)
    state = {name: state[name] for name in STATE_FIELDS}
    state["reduced_reasons"] = list(state["reduced_reasons"])
    state["recon_mismatch_dates"] = list(state["recon_mismatch_dates"])
    machine = _Machine(state, now_text)
    if rebuilt is not None:
        machine.escalate(rebuilt, "STATE_CORRUPT")

    applied = True
    if action == "PREOPEN":
        if state["preopen_done_for"] == trade_date and rebuilt is None:
            applied = False
        else:
            if state["mode"] == "DAY_STOP" and rebuilt is None:
                machine.changes.append({"field": "mode", "from": "DAY_STOP", "to": "LIVE",
                                        "reason": "PREOPEN"})
                state.update(mode="LIVE", mode_reason="", mode_since=now_text)
            state["data_anomalies_today"] = 0
            state["preopen_done_for"] = trade_date
            state["nav_day_start"] = _number(orb.field(account, "nav", "account"),
                                             "account.nav", positive=True)
            machine.set_tier(set(state["reduced_reasons"]), None)

    metrics = {}
    if applied:
        metrics = _common_checks(
            machine, config=config, operator=operator, account=account,
            trade_date=trade_date, reconcile=reconcile, market=market,
            halt_present=halt_present,
        )
        if action == "PREOPEN" and orb.field(account, "positions", "account"):
            machine.escalate("DAY_STOP", "OVERNIGHT_POSITION")
        if action == "CLOSE":
            metrics["close_drawdown_pct"] = _apply_close(
                machine, config=config, trades=trades or [], nav=metrics["nav"]
            )
            if not state["account_flat"]:
                machine.escalate("HALT", "FLATTEN_INCOMPLETE")
    return state, _document(machine, action, applied, metrics)


def apply_event(*, code, now_text, state):
    """Record a condition reported by another script; return ``(state, document)``."""
    if code not in EVENTS:
        raise KillswitchError("event must be one of: " + ", ".join(EVENTS))
    if not valid_state(state):
        raise KillswitchError("state/risk_state.json is missing or invalid")
    orb.parse_now(now_text)
    state = dict(state)
    machine = _Machine(state, now_text)
    if code == COUNTED_EVENT:
        state["broker_unreachable_runs"] = int(state["broker_unreachable_runs"]) + 1
        if state["broker_unreachable_runs"] >= UNREACHABLE_LIMIT:
            machine.escalate("DAY_STOP", code)
    elif code in HALT_EVENTS:
        machine.escalate("HALT", code)
    else:
        machine.escalate("DAY_STOP", code)
    return state, _document(machine, "EVENT", True, extra={"event": code})


def clear_halt(*, now_text, state, reason):
    """PRD 10.6. Return ``(state, document)``; ``applied`` is false when refused."""
    if not isinstance(reason, str) or not reason.strip():
        raise KillswitchError("--reason is required")
    if not valid_state(state):
        raise KillswitchError("state/risk_state.json is missing or invalid")
    orb.parse_now(now_text)
    state = dict(state)
    machine = _Machine(state, now_text)
    if state["mode"] != "HALT":
        return state, _document(machine, "CLEAR_HALT", False,
                                extra={"refused": "mode is not HALT"})
    if state["halt_terminal"]:
        return state, _document(machine, "CLEAR_HALT", False,
                                extra={"refused": "a terminal halt is not cleared"})
    machine.changes.append({"field": "mode", "from": "HALT", "to": "DAY_STOP",
                            "reason": "HALT_CLEARED"})
    state.update(mode="DAY_STOP", mode_reason="HALT_CLEARED", mode_since=now_text)
    return state, _document(machine, "CLEAR_HALT", True, extra={"reason": reason})


def log_entries(document, *, run_id, job, detail=""):
    entries = []
    for change in document["changes"]:
        text = f"{change['field']}: {change['from'] or '-'} -> {change['to'] or '-'}"
        if detail:
            text = f"{text}; {detail}"
        limit = decision_log.MAX_DETAIL
        entries.append({
            "now": document["now"], "run_id": run_id, "job": job, "stage": "killswitch",
            "actor": ACTOR, "decision": "STATE_CHANGE", "reason_code": change["reason"],
            "detail": text if len(text) <= limit else text[: limit - 3] + "...",
        })
    return entries


def _optional(path):
    return orb.load_json(path) if os.path.exists(path) else None


def _state_file(state_dir):
    path = os.path.join(state_dir, "risk_state.json")
    try:
        return _optional(path)
    except orb.StrategyError:
        return None


def _run_identity(run_dir, now_text, config, job):
    run = _optional(os.path.join(run_dir, "run.json")) if run_dir else None
    if isinstance(run, dict) and run.get("run_id") and run.get("job"):
        return run["run_id"], run["job"]
    local = orb.market_time(orb.parse_now(now_text), config)
    return f"{local.date().isoformat()}/{local.hour:02d}{local.minute:02d}", job


def main(argv=None):
    parser = argparse.ArgumentParser(description="Mode and size tier (PRD 7.3).")
    parser.add_argument("--run-dir", help="run directory")
    parser.add_argument("--now", required=True, help="UTC time, ISO 8601 ending in Z")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--preopen", action="store_true")
    action.add_argument("--close", action="store_true")
    action.add_argument("--event", choices=EVENTS)
    action.add_argument("--clear-halt", action="store_true")
    action.add_argument("--init", action="store_true")
    parser.add_argument("--reason", help="reason for --clear-halt")
    parser.add_argument("--data-dir", default="data", help="data directory")
    parser.add_argument("--state-dir", default="state", help="state directory")
    parser.add_argument("--log", default=os.path.join("logs", "decisions.jsonl"),
                        help="decision log")

    try:
        args = parser.parse_args(argv)
        config = orb.load_json(os.path.join(args.data_dir, "config.json"))
        operator = orb.load_json(os.path.join(args.data_dir, "operator.json"))
        state_path = os.path.join(args.state_dir, "risk_state.json")
        halt_path = os.path.join(args.state_dir, "HALT")
        state = _state_file(args.state_dir)
        trade_date = orb.trade_date_of(orb.parse_now(args.now), config)
        detail = ""
        resets = {}
        if not args.clear_halt and not args.run_dir:
            raise KillswitchError("--run-dir is required")

        if args.clear_halt:
            job = "CLEAR-HALT"
            state, document = clear_halt(now_text=args.now, state=state,
                                         reason=args.reason)
            detail = args.reason.strip()
        elif args.event:
            job = "EVENT"
            state, document = apply_event(code=args.event, now_text=args.now, state=state)
        else:
            account = orb.load_json(os.path.join(args.run_dir, "account_snapshot.json"))
            if args.init:
                job = "INIT"
                if state is not None:
                    raise KillswitchError("state/risk_state.json already exists")
                if not account_matches(config, operator, account) or not is_flat(account):
                    raise KillswitchError("--init needs the configured account, flat")
                nav = _number(orb.field(account, "nav", "account"), "account.nav",
                              positive=True)
                recorded = starting_nav(config)
                state = new_state(nav if recorded is None else recorded, nav, args.now)
                document = _document(_Machine(state, args.now), "INIT", True)
                resets = {
                    "positions.json": {"positions": []},
                    "trades.json": {"trades": []},
                    "open_orders.json": {"orders": []},
                    "orders_today.json": {
                        "trade_date": trade_date, "counted_orders": 0,
                        "entries_today": 0, "symbols_traded_today": [], "intent_ids": [],
                    },
                }
            else:
                job = "PREOPEN" if args.preopen else "CLOSE" if args.close else "TICK"
                trades = _optional(os.path.join(args.state_dir, "trades.json")) or {}
                state, document = evaluate(
                    action=job, now_text=args.now, config=config, operator=operator,
                    state=state, account=account, trades=trades.get("trades") or [],
                    reconcile=_optional(os.path.join(args.run_dir, "reconcile.json")),
                    market=_optional(os.path.join(args.run_dir, "market_snapshot.json")),
                    halt_present=os.path.exists(halt_path),
                )
                if job == "PREOPEN" and document["applied"]:
                    resets = {
                        "open_orders.json": {"orders": []},
                        "orders_today.json": {
                            "trade_date": trade_date, "counted_orders": 0,
                            "entries_today": 0, "symbols_traded_today": [],
                            "intent_ids": [],
                        },
                    }

        run_id, job_name = _run_identity(args.run_dir, args.now, config, job)
        entries = log_entries(document, run_id=run_id, job=job_name, detail=detail)
        for entry in entries:
            decision_log.make_entry(**entry)
        os.makedirs(args.state_dir, exist_ok=True)
        if document["applied"]:
            orb.write_json(state_path, state)
            for name, payload in resets.items():
                path = os.path.join(args.state_dir, name)
                if not (args.init and os.path.exists(path)):
                    orb.write_json(path, payload)
            if state["mode"] == "HALT":
                with open(halt_path, "a", encoding="utf-8"):
                    pass
            elif args.clear_halt and os.path.exists(halt_path):
                os.remove(halt_path)
        if args.run_dir:
            os.makedirs(args.run_dir, exist_ok=True)
            orb.write_json(os.path.join(args.run_dir, "killswitch.json"), document)
        for entry in entries:
            decision_log.append(args.log, **entry)
        print(f"{document['action']} applied={document['applied']} "
              f"mode={document['mode']} size_tier={document['size_tier']}")
    except (orb.StrategyError, OSError, ValueError) as exc:
        print(f"killswitch: {exc}", file=sys.stderr)
        return 2
    return 0 if document["applied"] or job == "PREOPEN" else 1


if __name__ == "__main__":
    raise SystemExit(main())
