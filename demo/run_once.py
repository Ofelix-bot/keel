#!/usr/bin/env python3
"""One run of the Keel guard, offline, with a made-up account.

    python demo/run_once.py            # from the repository root
    python demo/run_once.py --keep     # also print where the run folder was left

No broker and no network: this script plays the two parts the guard never plays
itself. It writes the files a desk agent would save from its broker tools (the
"captures"), writes a plan the way the manager agent does, and after the check
it pretends the approved orders were placed. Everything between is the real
guard, called through the same five commands the agents use:

    begin -> state -> check -> placed -> verify

The prices and the account are invented. The limits are the guard's defaults.
"""
import argparse
import contextlib
import io
import json
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "guard" / "scripts"))
import v2_guard  # noqa: E402

NOW = "2026-11-19T15:32:07Z"          # 10:32 in New York, a regular session
ACCOUNT = v2_guard.ACCOUNT_ID


def epoch_ms(now):
    return int(datetime.strptime(now, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp() * 1000)


def quote(symbol, bid, ask, age_sec=5):
    return {"symbol": symbol, "bid": str(bid), "ask": str(ask), "last": str(bid), "open": str(bid), "prev_close": str(bid),
            "update_time": epoch_ms(NOW) - age_sec * 1000, "sec_status": "NORMAL", "suspension": False,
            "market_cap": "2000000000000"}


def write(path, document):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, indent=1), encoding="utf-8")


def guard(*argv):
    """Call one guard command; return (exit code, what it printed)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = v2_guard.main(list(argv))
    return code, out.getvalue()


def show(title, text):
    print(f"\n=== {title} ===")
    print(text.rstrip())


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--keep", action="store_true", help="leave the run folder on disk and print its path")
    args = parser.parse_args()

    drive = Path(tempfile.mkdtemp(prefix="keel-demo-"))
    root = drive / "v1"
    root.mkdir()
    config = drive / "config.json"
    write(config, {"accounts": {"COMPETITION": ACCOUNT}})          # no "v2" block: the guard runs on its defaults
    calendar = REPO / "guard" / "data" / "calendar.json"

    # 1. begin: the guard makes the run folder and says which captures it wants
    code, out = guard("begin", "--now", NOW, "--root", str(root), "--config", str(config), "--calendar", str(calendar))
    show("begin", out)
    run = Path(next(line for line in out.splitlines() if line.startswith("RUN ")).split(" ", 1)[1])

    # 2. what the agent would save from its broker tools. One position is already 2.4% under its cost.
    captures = run / "captures"
    write(captures / "account.json", {"account_id": ACCOUNT, "trade_env": "SIMULATE"})
    write(captures / "cash.json", {"balance": "85360.00", "mv": "14640.00", "total_asset": "100000.00"})
    write(captures / "positions.json", {"positions": [
        {"code": "US.AMD", "qty": "60", "buy_avg_price": "250.00", "cur_price": "244.00"}]})
    write(captures / "orders.json", {"orders": []})
    write(captures / "quotes.json", {"quotes": [
        quote("US.AMD", "244.00", "244.05"),
        quote("US.NVDA", "154.20", "154.25"),
        quote("US.TSLA", "410.00", "410.10", age_sec=600)]})        # ten minutes old
    code, out = guard("state", "--now", NOW, "--run", str(run))
    show("state: the briefing the manager reads", out)

    # 3. the manager's plan: one buy far above the 40% cap, one buy on a stale quote, and nothing about AMD
    write(run / "plan.json", {
        "source": "AGENT",
        "view": "Demo: semis bid, the rest of the tape flat.",
        "journal": ["Demo run with invented prices."],
        "actions": [
            {"action": "BUY", "symbol": "US.NVDA", "pct": 0.60, "limit": "MKT", "reason": "demo: asks for 60% of the account in one name"},
            {"action": "BUY", "symbol": "US.TSLA", "pct": 0.10, "limit": "MKT", "reason": "demo: the only quote is ten minutes old"},
        ]})
    code, out = guard("check", "--now", NOW, "--run", str(run))
    show("check: what the guard decided", out)
    approved = json.loads((run / "approved.json").read_text(encoding="utf-8"))
    lines = [f'{order["role"]:7} {order["params"]["symbol"]:8} qty {order["params"]["qty"]:>4} limit {order["params"]["price"]:>7}  text "{order["text"]}"'
             for order in approved["submit"]]
    show("approved.json: the only orders that may be placed", "\n".join(lines))

    # 4. the agent places exactly those orders, tells the guard, and saves the broker's order list again
    code, out = guard("placed", "--now", NOW, "--run", str(run))
    show("placed", out)
    after = run / "after"
    after.mkdir(exist_ok=True)
    for name in ("account.json", "cash.json", "positions.json", "quotes.json"):
        shutil.copy(captures / name, after / name)
    write(after / "orders.json", {"orders": [
        {"order_id": 9000001 + at, "code": order["params"]["symbol"], "order_side": order["params"]["order_side"],
         "qty": order["params"]["qty"], "price": order["params"]["price"], "status": 2, "cum_qty": "0", "avg_fill_price": "0",
         "create_time": "2026-11-19 10:33:00", "text": order["text"]}
        for at, order in enumerate(approved["submit"])]})

    # 5. verify: the guard compares that list with approved.json and writes the run's final status
    code, out = guard("verify", "--now", NOW, "--run", str(run))
    show("verify", out)
    show("files of this run", "\n".join(sorted(str(path.relative_to(run)).replace("\\", "/") for path in run.rglob("*") if path.is_file())))

    if args.keep:
        print(f"\nRun folder kept: {run}")
    else:
        shutil.rmtree(drive, ignore_errors=True)
    return 0 if code == 0 else 1

if __name__ == "__main__":
    sys.exit(main())
