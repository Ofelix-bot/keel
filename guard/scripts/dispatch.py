"""Job dispatcher (PRD Sections 10.0 and 13: CAL-01, DSP-01 to DSP-03, SCH-01).

Maps a run's start time, the calendar, the operator switches, the risk state
and today's ``preopen.json`` to exactly one job, or ``SKIP`` with a reason.
With ``--stage clock`` only the calendar and the configuration are read, so
the check can run before LOAD-STATE. With ``--audit`` the triggers expected so
far on the trade date are compared with the run records under ``runs/``.

Standard library only; no network and no clock reads (PRD NFR-01, NFR-06).
The run's start time is supplied through ``--now`` (PRD INV-14). Session
times and the trigger interval are read from ``data/config.json``; the
interval is ``monitor_cadence_min.SYNTHETIC``, the cadence at which every
trigger is used.

Command line::

    python scripts/dispatch.py --now 2026-11-20T15:17:03Z [--stage clock] [--audit] \
        [--data-dir data] [--state-dir state] [--runs-dir runs]

Writes ``dispatch.json`` to ``<runs-dir>/<trade_date>/<HHMM>/`` and prints the
same document. Exits 0 for a job and for ``SKIP``, non-zero on unreadable or
invalid input.
"""

import argparse
import json
import os
import re
import sys

import strategy_orb as orb

SKIP = "SKIP"
CONTINUE = "CONTINUE"
JOBS = ("PREOPEN", "TICK-ENTRY", "TICK-MONITOR", "FLATTEN", "FLATTEN-2", "CLOSE")
ALWAYS_RUN = ("FLATTEN", "FLATTEN-2", "CLOSE")
OPENING = "OPENING"
PREOPEN_SLOTS = 2
STAGES = ("clock", "state")
_RUN_DIR = re.compile(r"^(?P<hour>\d{2})(?P<minute>\d{2})$")


class DispatchError(orb.StrategyError):
    """An input is missing or invalid, so no job was chosen."""


def interval_minutes(config):
    cadence = orb.field(config, "monitor_cadence_min", "config")
    value = orb.number(orb.field(cadence, "SYNTHETIC", "config.monitor_cadence_min"),
                       "config.monitor_cadence_min.SYNTHETIC", positive=True)
    if value != value.to_integral_value():
        raise DispatchError("config.monitor_cadence_min.SYNTHETIC must be whole minutes")
    return int(value)


def ranges(config, status):
    """Half-open ``(start, end, name)`` minute ranges of one session (DSP-01)."""
    sessions = orb.field(config, "session", "config")
    session = orb.field(sessions, status, "config.session")

    def minute(key):
        return orb.clock_minutes(orb.field(session, key, "config.session"), key)

    step = interval_minutes(config)
    opens = minute("or_start")
    entry_from = max(minute("entry_start"), minute("or_capture_not_before"))
    entry_end = minute("entry_end")
    flatten = minute("flatten")
    close = minute("close")
    table = [
        (opens - PREOPEN_SLOTS * step, opens, "PREOPEN"),
        (opens, entry_from, OPENING),
        (entry_from, entry_end, "TICK-ENTRY"),
        (entry_end, flatten, "TICK-MONITOR"),
        (flatten, flatten + step, "FLATTEN"),
        (flatten + step, close, "FLATTEN-2"),
        (close, close + step, "CLOSE"),
    ]
    return [row for row in table if row[0] < row[1]]


def range_at(table, minute):
    for start, end, name in table:
        if start <= minute < end:
            return name
    return None


def _aligned(minute, step, cadence):
    return ((minute // step) * step) % cadence == 0


def _cadence(config, operator):
    stop_mode = orb.field(operator, "stop_mode", "operator")
    cadences = orb.field(config, "monitor_cadence_min", "config")
    value = orb.number(orb.field(cadences, stop_mode, "config.monitor_cadence_min"),
                       "config.monitor_cadence_min", positive=True)
    return int(value)


def decide(*, now_text, config, calendar, stage="state", operator=None, risk_state=None,
           preopen_done=False):
    """Return the dispatch document for one run."""
    if stage not in STAGES:
        raise DispatchError("stage must be one of: " + ", ".join(STAGES))
    moment = orb.parse_now(now_text)
    local = orb.market_time(moment, config)
    trade_date = local.date().isoformat()
    minute = local.hour * 60 + local.minute
    status = orb.session_status(calendar, trade_date)
    document = {
        "now": now_text,
        "trade_date": trade_date,
        "run_id": f"{trade_date}/{local.hour:02d}{local.minute:02d}",
        "stage": stage,
        "session_status": status,
        "job": SKIP,
        "reason": "",
        "detail": "",
        "preopen_catchup": False,
    }

    def result(job, reason="", detail=""):
        document.update(job=job, reason=reason, detail=detail)
        return document

    if status not in orb.OPEN_STATUSES:
        return result(SKIP, "MARKET_CLOSED", f"calendar status {status}")
    table = ranges(config, status)
    name = range_at(table, minute)
    if name is None:
        return result(SKIP, "MARKET_CLOSED", "start time is outside every job range")
    if stage == "clock":
        return result(CONTINUE)

    if operator is None:
        raise DispatchError("operator switches are required after LOAD-STATE")
    known = isinstance(risk_state, dict)
    mode = risk_state.get("mode") if known else None
    flat = known and risk_state.get("account_flat") is True
    terminal = known and mode == "HALT" and risk_state.get("halt_terminal") is True
    document["state_missing"] = not known
    if terminal and flat:
        return result(SKIP, "DRAWDOWN_HALT", "terminal halt with a flat account")

    def monitor():
        if flat:
            return result(SKIP, "ACCOUNT_FLAT", "nothing to watch")
        step = interval_minutes(config)
        if mode == "LIVE" and not _aligned(minute, step, _cadence(config, operator)):
            return result(SKIP, "MONITOR_CADENCE", "not a monitor slot in this stop mode")
        return result("TICK-MONITOR")

    if name == "PREOPEN":
        if preopen_done:
            return result(SKIP, "PREOPEN_DONE", "PREOPEN already completed today")
        return result("PREOPEN")
    if name == OPENING:
        if flat:
            return result(SKIP, "OR_FORMING", "opening range is forming")
        outcome = result("TICK-MONITOR")
    elif name == "TICK-ENTRY":
        entries = orb.field(operator, "entries_enabled", "operator") is True
        if known and (mode != "LIVE" or not entries):
            outcome = monitor()
        else:
            outcome = result("TICK-ENTRY")
    elif name == "TICK-MONITOR":
        outcome = monitor()
    else:
        outcome = result(name)
    outcome["preopen_catchup"] = outcome["job"] != SKIP and not preopen_done
    return outcome


def _minute_of(stamp, config, trade_date):
    """Minute of the trade date for a timestamp; ``None`` if it is another date."""
    try:
        local = orb.market_time(orb.parse_now(stamp), config)
    except orb.StrategyError:
        return None
    if local.date().isoformat() != trade_date:
        return None
    return local.hour * 60 + local.minute


def _held_intervals(config, trade_date, positions, trades):
    """``(from, to)`` minutes during which a position was open on the trade date."""
    day_end = 24 * 60
    intervals = []
    for row in (positions or {}).get("positions") or []:
        start = _minute_of(row.get("entry_ts"), config, trade_date)
        intervals.append((0 if start is None else start, day_end))
    for row in (trades or {}).get("trades") or []:
        end = _minute_of(row.get("exit_ts"), config, trade_date)
        if end is None:
            continue
        start = _minute_of(row.get("entry_ts"), config, trade_date)
        intervals.append((0 if start is None else start, end))
    return intervals


def run_records(runs_dir, trade_date):
    """Return ``[(minute, run_id, finished)]`` from ``runs/<trade_date>/*/run.json``."""
    day_dir = os.path.join(runs_dir, trade_date)
    records = []
    if not os.path.isdir(day_dir):
        return records
    for name in sorted(os.listdir(day_dir)):
        match = _RUN_DIR.fullmatch(name)
        path = os.path.join(day_dir, name, "run.json")
        if match is None or not os.path.exists(path):
            continue
        try:
            record = orb.load_json(path)
        except orb.StrategyError:
            record = {}
        minute = int(match["hour"]) * 60 + int(match["minute"])
        finished = isinstance(record, dict) and bool(record.get("finished"))
        records.append((minute, f"{trade_date}/{name}", finished))
    return records


def audit(*, now_text, config, calendar, operator, risk_state, preopen_done, records,
          positions=None, trades=None):
    """Compare the triggers expected so far with the run records (SCH-01)."""
    moment = orb.parse_now(now_text)
    local = orb.market_time(moment, config)
    trade_date = local.date().isoformat()
    report = {"expected": 0, "missing": [], "unfinished": [], "alert": None}
    status = orb.session_status(calendar, trade_date)
    if status not in orb.OPEN_STATUSES:
        return report

    step = interval_minutes(config)
    current = ((local.hour * 60 + local.minute) // step) * step
    known = isinstance(risk_state, dict)
    mode = risk_state.get("mode") if known else None
    flat = known and risk_state.get("account_flat") is True
    terminal = known and mode == "HALT" and risk_state.get("halt_terminal") is True
    entries = orb.field(operator, "entries_enabled", "operator") is True
    cadence = _cadence(config, operator)
    changed = _minute_of(risk_state.get("mode_since"), config, trade_date) if known else None
    held = _held_intervals(config, trade_date, positions, trades)

    def held_during(start, end):
        return any(begin < end and finish >= start for begin, finish in held)

    def required(name, start, end):
        if name in ALWAYS_RUN:
            return not (terminal and flat)
        if name == "PREOPEN":
            return False
        if held_during(start, end):
            return True
        if name != "TICK-ENTRY" or not entries:
            return False
        live = mode == "LIVE" or (changed is not None and changed >= start)
        return live or not known

    problems = []
    table = ranges(config, status)
    preopen_end = next((end for _, end, name in table if name == "PREOPEN"), None)
    if not preopen_done and preopen_end is not None and current >= preopen_end:
        report["expected"] += 1
        report["missing"].append("PREOPEN")
    first = (table[0][0] // step) * step
    for start in range(first, table[-1][1], step):
        end = start + step
        if end > current:
            break
        name = range_at(table, end - 1)
        if name is None or not required(name, start, end):
            continue
        if name == "TICK-MONITOR" and mode == "LIVE" and not _aligned(
            start, step, cadence
        ):
            continue
        report["expected"] += 1
        found = [record for record in records if start <= record[0] < end]
        if not found:
            report["missing"].append(f"{start // 60:02d}:{start % 60:02d}")
            problems.append(True)
        elif not any(record[2] for record in found):
            report["unfinished"].extend(record[1] for record in found)
            problems.append(True)
        else:
            problems.append(False)
    if any(first and second for first, second in zip(problems, problems[1:])):
        report["alert"] = "HIGH"
    return report


def _optional(path):
    return orb.load_json(path) if os.path.exists(path) else None


def main(argv=None):
    parser = argparse.ArgumentParser(description="Choose the job for this run (DSP-01).")
    parser.add_argument("--now", required=True, help="run start, UTC ISO 8601 ending in Z")
    parser.add_argument("--stage", choices=STAGES, default="state")
    parser.add_argument("--audit", action="store_true", help="add the run audit (SCH-01)")
    parser.add_argument("--data-dir", default="data", help="data directory")
    parser.add_argument("--state-dir", default="state", help="state directory")
    parser.add_argument("--runs-dir", default="runs", help="runs directory")

    try:
        args = parser.parse_args(argv)
        config = orb.load_json(os.path.join(args.data_dir, "config.json"))
        calendar = orb.load_json(os.path.join(args.data_dir, "calendar.json"))
        operator = None
        risk_state = None
        preopen_done = False
        if args.stage == "state":
            operator = orb.load_json(os.path.join(args.data_dir, "operator.json"))
            try:
                risk_state = _optional(os.path.join(args.state_dir, "risk_state.json"))
            except orb.StrategyError:
                risk_state = None
            trade_date = orb.trade_date_of(orb.parse_now(args.now), config)
            preopen_done = os.path.exists(
                os.path.join(args.runs_dir, trade_date, "preopen.json")
            )
        document = decide(
            now_text=args.now, config=config, calendar=calendar, stage=args.stage,
            operator=operator, risk_state=risk_state, preopen_done=preopen_done,
        )
        if args.audit:
            if args.stage != "state":
                raise DispatchError("--audit needs the state stage")
            document["audit"] = audit(
                now_text=args.now, config=config, calendar=calendar, operator=operator,
                risk_state=risk_state, preopen_done=preopen_done,
                records=run_records(args.runs_dir, document["trade_date"]),
                positions=_optional(os.path.join(args.state_dir, "positions.json")),
                trades=_optional(os.path.join(args.state_dir, "trades.json")),
            )
        run_dir = os.path.join(args.runs_dir, *document["run_id"].split("/"))
        os.makedirs(run_dir, exist_ok=True)
        orb.write_json(os.path.join(run_dir, "dispatch.json"), document)
        json.dump(document, sys.stdout, ensure_ascii=False, separators=(",", ":"))
        sys.stdout.write("\n")
    except (orb.StrategyError, OSError, ValueError) as exc:
        print(f"dispatch: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
