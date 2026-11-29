"""Append-only decision log for logs/decisions.jsonl (PRD Section 11, OBS-01).

The caller supplies the time through ``now`` (PRD INV-14); this module never
reads the system clock. It uses only the Python standard library and performs
no network access (PRD NFR-01, NFR-06).

Library use:

    from decision_log import append

    append(
        "logs/decisions.jsonl",
        now="2026-11-20T15:02:07Z",
        run_id="2026-11-20/1002",
        job="TICK-ENTRY",
        stage="gate",
        actor="gate.py",
        decision="REJECT",
        reason_code="G16",
        symbol="US.SMH",
        candidate_id="2026-11-20-US.SMH-1",
        detail="group A already holds 2",
    )

Command line:

    python scripts/decision_log.py --log logs/decisions.jsonl \
        --now 2026-11-20T15:02:07Z --run-id 2026-11-20/1002 \
        --job TICK-ENTRY --stage regime --actor strategy_orb.py \
        --decision NO_ENTRY --reason-code NO_ENTRY_REGIME
"""

import argparse
import json
import os
import re
import sys
from datetime import date

DECISIONS = (
    "SKIP",
    "NO_ENTRY",
    "CANDIDATE",
    "REJECT",
    "APPROVE",
    "ENTER",
    "PARTIAL_FILL",
    "ENTRY_CANCELLED",
    "STOP_PLACED",
    "EXIT",
    "STATE_CHANGE",
    "ALERT",
    "REPAIR",
    "KEEP",
    "KILL",
)

FIELDS = (
    "ts",
    "run_id",
    "job",
    "stage",
    "actor",
    "symbol",
    "candidate_id",
    "decision",
    "reason_code",
    "detail",
)

MAX_DETAIL = 500

_TS = re.compile(
    r"^(?P<date>\d{4}-\d{2}-\d{2})"
    r"T(?P<hour>\d{2}):(?P<minute>\d{2}):(?P<second>\d{2})"
    r"(?:\.\d+)?Z$"
)
_RUN_ID = re.compile(
    r"^(?P<date>\d{4}-\d{2}-\d{2})/(?P<hour>\d{2})(?P<minute>\d{2})$"
)
_REASON_CODE = re.compile(r"^[A-Z][A-Z0-9_]*$")
_CREDENTIAL = re.compile(
    r"(?ix)"
    r"(?:"
    r"\bbearer\s+[^\s,;]+"
    r"|(?:access[_-]?token|refresh[_-]?token|id[_-]?token|auth[_-]?token"
    r"|authorization|token|secret|client[_-]?secret|password|passwd|pwd"
    r"|api[_-]?key|apikey|private[_-]?key)\b[\"']?\s*[:=]"
    r"|\bsk-[a-z0-9_-]{8,}\b"
    r"|\bgh[pousr]_[a-z0-9]{20,}\b"
    r"|\bgithub_pat_[a-z0-9_]{20,}\b"
    r"|\bakia[0-9a-z]{16}\b"
    r"|-----begin (?:[a-z]+ )?private key-----"
    r"|https?://[^\s/@:]+:[^\s/@]+@"
    r")"
)
_LINE_BREAKS = ("\r", "\n", "\u2028", "\u2029")


class DecisionLogError(ValueError):
    """An entry is invalid, so nothing was written."""


def _valid_date(value):
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _valid_ts(value):
    match = _TS.fullmatch(value)
    if match is None or not _valid_date(match.group("date")):
        return False
    return (
        int(match.group("hour")) <= 23
        and int(match.group("minute")) <= 59
        and int(match.group("second")) <= 59
    )


def _valid_run_id(value):
    match = _RUN_ID.fullmatch(value)
    if match is None or not _valid_date(match.group("date")):
        return False
    return int(match.group("hour")) <= 23 and int(match.group("minute")) <= 59


def _text(name, value, *, required=True):
    if value is None:
        if required:
            raise DecisionLogError(f"{name} is required")
        return None
    if not isinstance(value, str):
        raise DecisionLogError(f"{name} must be text")
    if any(line_break in value for line_break in _LINE_BREAKS):
        raise DecisionLogError(f"{name} must be a single line")
    if not value.strip():
        if required:
            raise DecisionLogError(f"{name} is required")
        return None
    return value


def make_entry(
    *,
    now=None,
    ts=None,
    run_id,
    job,
    stage,
    actor,
    decision,
    reason_code,
    symbol=None,
    candidate_id=None,
    detail="",
):
    """Validate fields and return one entry in the fixed PRD field order.

    ``now`` is the command-line name for the timestamp. ``ts`` is accepted as
    an equivalent keyword for direct library calls; pass exactly one.
    """
    if now is not None and ts is not None:
        raise DecisionLogError("pass either now or ts, not both")
    timestamp = _text("ts", now if now is not None else ts)
    if not _valid_ts(timestamp):
        raise DecisionLogError("ts must be a valid UTC ISO 8601 timestamp ending in Z")

    run_id = _text("run_id", run_id)
    if not _valid_run_id(run_id):
        raise DecisionLogError("run_id must be a valid <trade_date>/<HHMM>")

    if decision not in DECISIONS:
        raise DecisionLogError("decision must be one of: " + ", ".join(DECISIONS))

    reason_code = _text("reason_code", reason_code)
    if not _REASON_CODE.fullmatch(reason_code):
        raise DecisionLogError("reason_code must be an upper-case code such as G16")

    detail = _text("detail", detail, required=False) or ""
    if len(detail) > MAX_DETAIL:
        raise DecisionLogError(f"detail is longer than {MAX_DETAIL} characters")
    if _CREDENTIAL.search(detail):
        raise DecisionLogError("detail looks like it contains a credential")

    values = {
        "ts": timestamp,
        "run_id": run_id,
        "job": _text("job", job),
        "stage": _text("stage", stage),
        "actor": _text("actor", actor),
        "symbol": _text("symbol", symbol, required=False),
        "candidate_id": _text("candidate_id", candidate_id, required=False),
        "decision": decision,
        "reason_code": reason_code,
        "detail": detail,
    }
    return {name: values[name] for name in FIELDS}


def append(log_path, **fields):
    """Validate and append exactly one JSON object plus LF; return the entry.

    Existing bytes are never truncated or rewritten. The file is opened in
    binary append mode, so the newline is LF on every operating system.
    """
    try:
        entry = make_entry(**fields)
    except TypeError as exc:
        raise DecisionLogError(f"invalid fields: {exc}") from exc

    path = os.fspath(log_path)
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)

    line = json.dumps(entry, ensure_ascii=False, separators=(",", ":"))
    payload = line.encode("utf-8") + b"\n"

    with open(path, "a+b") as handle:
        handle.seek(0, os.SEEK_END)
        prefix = b""
        if handle.tell():
            handle.seek(-1, os.SEEK_END)
            if handle.read(1) != b"\n":
                prefix = b"\n"
        handle.write(prefix + payload)
        handle.flush()
        os.fsync(handle.fileno())

    return entry


class _ArgumentParser(argparse.ArgumentParser):
    def error(self, message):
        raise DecisionLogError(message)


def main(argv=None):
    parser = _ArgumentParser(description="Append one line to the decision log.")
    parser.add_argument("--log", required=True, help="path to decisions.jsonl")
    parser.add_argument("--now", required=True, help="UTC ISO 8601 timestamp ending in Z")
    parser.add_argument("--run-id", required=True, help="<trade_date>/<HHMM>")
    parser.add_argument("--job", required=True)
    parser.add_argument("--stage", required=True)
    parser.add_argument("--actor", required=True)
    parser.add_argument("--decision", required=True, choices=DECISIONS)
    parser.add_argument("--reason-code", required=True)
    parser.add_argument("--symbol")
    parser.add_argument("--candidate-id")
    parser.add_argument("--detail", default="")

    try:
        args = parser.parse_args(argv)
        append(
            args.log,
            now=args.now,
            run_id=args.run_id,
            job=args.job,
            stage=args.stage,
            actor=args.actor,
            decision=args.decision,
            reason_code=args.reason_code,
            symbol=args.symbol,
            candidate_id=args.candidate_id,
            detail=args.detail,
        )
    except (DecisionLogError, OSError) as exc:
        print(f"decision_log: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
