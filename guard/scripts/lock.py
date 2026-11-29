"""Run record: acquire, ownership check, submission deadline, release
(PRD INV-12, INV-14, STR-14).

This is the one runtime script that reads the system clock: to stamp
``run.json`` and to enforce a submission deadline (PRD Section 8.2). The run
record ``state/run.lock`` is local to the run's container and is never saved
to the durable store. The latest ``acquire`` owns the record; an earlier run
then fails ``check`` and must take no order action.

Command line::

    python scripts/lock.py acquire --job TICK-ENTRY \
        [--data-dir data] [--state-dir state] [--runs-dir runs]
    python scripts/lock.py check --run-dir runs/2026-11-20/1017 \
        [--not-after 2026-11-20T15:21:10Z] [--state-dir state]
    python scripts/lock.py release --run-dir runs/2026-11-20/1017 [--state-dir state]

``acquire`` creates the run directory, writes ``run.json`` there and the run
record in the state directory, and prints the run identifier and directory.
``check`` exits 0 only if the record is this run's and the deadline, if one is
given, has not passed. ``release`` marks ``run.json`` finished and removes the
record if this run owns it. Every command prints one JSON line.
"""

import argparse
import json
import os
import secrets
import sys
from datetime import datetime, timezone

import strategy_orb as orb

JOBS = ("PREOPEN", "TICK-ENTRY", "TICK-MONITOR", "FLATTEN", "FLATTEN-2", "CLOSE",
        "CLEAR-HALT")
LOCK_NAME = "run.lock"


class LockError(orb.StrategyError):
    """The run record or an argument is invalid."""


def system_now():
    return datetime.now(timezone.utc).replace(microsecond=0)


def _read(path):
    try:
        document = orb.load_json(path)
    except orb.StrategyError:
        return None
    return document if isinstance(document, dict) else None


def owns(run, lock):
    """True if ``lock`` is the run record of ``run``."""
    return (
        isinstance(run, dict)
        and isinstance(lock, dict)
        and bool(run.get("token"))
        and lock.get("token") == run.get("token")
        and lock.get("run_id") == run.get("run_id")
    )


def acquire(*, job, config, state_dir, runs_dir):
    if job not in JOBS:
        raise LockError("job must be one of: " + ", ".join(JOBS))
    moment = system_now()
    local = orb.market_time(moment, config)
    trade_date = local.date().isoformat()
    name = f"{local.hour:02d}{local.minute:02d}"
    run_dir = os.path.join(runs_dir, trade_date, name)
    record = {
        "run_id": f"{trade_date}/{name}",
        "job": job,
        "token": secrets.token_hex(8),
        "started": orb.format_time(moment),
    }
    lock_path = os.path.join(state_dir, LOCK_NAME)
    previous = _read(lock_path) if os.path.exists(lock_path) else None
    os.makedirs(run_dir, exist_ok=True)
    os.makedirs(state_dir, exist_ok=True)
    orb.write_json(os.path.join(run_dir, "run.json"), record)
    orb.write_json(lock_path, record)
    return {
        "ok": True,
        "run_id": record["run_id"],
        "run_dir": run_dir.replace(os.sep, "/"),
        "job": job,
        "started": record["started"],
        "replaced": previous.get("run_id") if previous else None,
    }


def check(*, run_dir, state_dir, not_after=None):
    run = _read(os.path.join(run_dir, "run.json"))
    lock = _read(os.path.join(state_dir, LOCK_NAME))
    if not owns(run, lock):
        return {"ok": False, "reason": "LOCK_LOST"}
    if not_after is not None and system_now() > orb.parse_now(not_after):
        return {"ok": False, "reason": "VERDICT_EXPIRED"}
    return {"ok": True, "reason": ""}


def release(*, run_dir, state_dir):
    run_path = os.path.join(run_dir, "run.json")
    lock_path = os.path.join(state_dir, LOCK_NAME)
    run = _read(run_path)
    if run is None:
        raise LockError(f"no run record in {run_dir}")
    owned = owns(run, _read(lock_path))
    run["finished"] = orb.format_time(system_now())
    orb.write_json(run_path, run)
    if owned:
        os.remove(lock_path)
    return {"ok": owned, "reason": "" if owned else "LOCK_LOST",
            "finished": run["finished"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run record (PRD INV-12).")
    commands = parser.add_subparsers(dest="command", required=True)
    start = commands.add_parser("acquire")
    start.add_argument("--job", required=True)
    start.add_argument("--data-dir", default="data")
    start.add_argument("--runs-dir", default="runs")
    verify = commands.add_parser("check")
    verify.add_argument("--run-dir", required=True)
    verify.add_argument("--not-after")
    finish = commands.add_parser("release")
    finish.add_argument("--run-dir", required=True)
    for command in (start, verify, finish):
        command.add_argument("--state-dir", default="state")

    try:
        args = parser.parse_args(argv)
        if args.command == "acquire":
            outcome = acquire(
                job=args.job,
                config=orb.load_json(os.path.join(args.data_dir, "config.json")),
                state_dir=args.state_dir,
                runs_dir=args.runs_dir,
            )
        elif args.command == "check":
            outcome = check(run_dir=args.run_dir, state_dir=args.state_dir,
                            not_after=args.not_after)
        else:
            outcome = release(run_dir=args.run_dir, state_dir=args.state_dir)
        json.dump(outcome, sys.stdout, ensure_ascii=False, separators=(",", ":"))
        sys.stdout.write("\n")
    except (orb.StrategyError, OSError, ValueError) as exc:
        print(f"lock: {exc}", file=sys.stderr)
        return 2
    return 0 if outcome["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
