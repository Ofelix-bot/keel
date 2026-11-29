#!/usr/bin/env python3
"""V1 market screener: build one trade date's watchlist from market-wide ranks.

The V1 tick trades the symbols of ``data/universe.json``. This script adds the
day's movers to that list so the desk is not limited to names chosen in
advance. It never calls a broker or the network: it reads the files the Desk
Chief wrote from two kinds of tool call and writes one JSON file.

Three stages, all on files only:

``request``
    Prints one ``RANK <name> <json>`` line per entry of ``screener.ranks``:
    the exact arguments of the market-wide screen call (moomoo
    ``quote.stock_screen``, US market, sorted by that rank, ``rank_limit``
    rows). The body is the one the moomoo CLI ``rank`` command sends
    (``internal/service/quote.go`` ``rankScreenBody``, v0.5.0), retrieving
    turnover only. The Desk Chief makes the call and writes the returned
    ``items[].code`` values to ``<screen-dir>/rank_<name>.json``.

``candidates``
    Reads every ``<screen-dir>/rank_*.json`` (one file per market-wide rank or
    screen call) and prints ``SNAPSHOT <comma-separated symbols>``: the ranked
    names that are not already on the static list, taken in turn from each
    file, at most ``screener.max_candidates``. ``SNAPSHOT none`` when no file
    yields a usable name. A rank file is::

        {"codes": ["AAPL", "US.TSLA", ...], "_capture": {"tool": "<tool name>"}}

    ``codes`` may also be a list of objects carrying ``code`` or ``symbol``,
    and the tool's own ``items`` list is accepted in its place.

``build``
    Reads ``<screen-dir>/snapshot.json``, the ``quote_market_snapshot`` rows
    for the symbols the first stage printed::

        {"quotes": [{"symbol": "US.X", "last": "..", "prev_close": "..",
                     "turnover": "..", "market_cap": "..", "sec_status": "NORMAL",
                     "suspension": false, "equity_valid": true}],
         "_capture": {"tool": "quote_market_snapshot"}}

    (the raw field names ``code``, ``last_price``, ``prev_close_price`` and
    ``total_market_val`` are accepted too). A row is kept only when it was a
    stage-one candidate, is a common stock (``equity_valid`` true, which keeps
    ETFs and leveraged products out), is not halted or suspended, trades at or
    above ``price_floor``, has a market cap of at least ``min_market_cap_usd``
    and turnover of at least ``screener.min_turnover_usd``, and passes the
    tick's own static gates for the date. Kept rows are ranked by
    ``turnover * max(last / prev_close - 1, 0)`` (dollar-weighted upward move,
    the liquid names already moving up), then turnover, then symbol. The top
    ``screener.max_dynamic_symbols`` that fit under ``max_watchlist_symbols``
    are appended to the static list and written to
    ``<watchlist-dir>/<trade_date>.json`` in the ``universe.json`` shape.
    ``v1_tick.py --watchlist-dir`` then uses it for every later tick of that
    date. With ``screener.refresh_minutes`` 0 (the default) the file is
    written once per date and never touched again.

    Refresh (CHG-16, ``screener.refresh_minutes`` above zero): when the date's
    file exists and ``v1_tick.screen_mode`` says a refresh is due, ``build``
    appends to it. Every row already in the file stays as it is and in its
    place; names already listed are skipped; the best new rows are added
    after them, up to ``max_dynamic_symbols`` screened names and
    ``max_watchlist_symbols`` in all. The screen is recorded under
    ``refreshes`` even when it adds nothing, so the next one waits the
    interval. Nothing is ever removed. A file that fails the tick's own
    checks is left alone (``WATCHLIST_EXISTS``).

Exit codes: 0 done (``WATCHLIST_WRITTEN``, ``WATCHLIST_EXISTS``, ``RANK`` lines
or a ``SNAPSHOT`` line), 2 unusable input (``v1_screen: <message>`` on stderr,
nothing written). A failed screen is never a reason to stop trading: without
the date's file the tick uses the static list.
"""

import argparse
import glob
import json
import os
import sys
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import decision_log  # noqa: E402
import sizing  # noqa: E402
import v1_tick  # noqa: E402

ZERO = Decimal(0)
SNAPSHOT_TOOLS = ("quote_market_snapshot",)
# moomoo stock-screen codes, from the CLI's rank command: market field 1 with
# value 2 = US; cumulative one-day properties 3102 change, 3103 amplitude,
# 3104 volume, 3105 turnover; sort direction 2 descending, 1 ascending.
SCREEN_MARKET_FIELD = 1
SCREEN_MARKET_US = 2
SCREEN_TURNOVER = 3105
RANK_SORTS = {
    "turnover": (3105, 2),
    "volume": (3104, 2),
    "gainers": (3102, 2),
    "losers": (3102, 1),
    "amplitude": (3103, 2),
}


class ScreenError(ValueError):
    """The screen inputs are unusable, so nothing was written."""


def rank_request(name, limit):
    """Arguments of the stock-screen call for one US rank."""
    prop, direction = RANK_SORTS[name]
    return {
        "screen_queries": [
            {"simple_field_query": {"simple_field": SCREEN_MARKET_FIELD, "screen_value_list": [SCREEN_MARKET_US]}}
        ],
        "retrieve_queries": [{"cumulative_property": {"name": SCREEN_TURNOVER, "days": 1}}],
        "sort": {"direction": direction, "cumulative_property": {"name": prop, "days": 1}},
        "limit": int(limit),
    }


def _codes(document, path):
    rows = None
    if isinstance(document, dict):
        rows = document.get("codes") if "codes" in document else document.get("items")
    if not isinstance(rows, list):
        raise ScreenError(f"{path} needs a codes list")
    capture = document.get("_capture")
    if not isinstance(capture, dict) or not isinstance(capture.get("tool"), str) or not capture["tool"]:
        raise ScreenError(f"{path} needs _capture.tool")
    symbols = []
    for row in rows:
        if isinstance(row, dict):
            row = row.get("symbol") or row.get("code")
        symbol = v1_tick.symbol_key(row) if isinstance(row, str) else ""
        if v1_tick._SYMBOL.match(symbol) and symbol not in symbols:
            symbols.append(symbol)
    return symbols, capture["tool"]


def load_candidates(screen_dir, static_symbols, limit):
    """(candidates, tools): ranked names not on the static list, taken in turn from each rank file."""
    paths = sorted(glob.glob(os.path.join(screen_dir, "rank_*.json")))
    if not paths:
        raise ScreenError(f"no rank_*.json in {screen_dir}")
    lists, tools = [], []
    for path in paths:
        try:
            document = v1_tick._json(path)
        except v1_tick.TickError as exc:
            raise ScreenError(str(exc)) from exc
        symbols, tool = _codes(document, path)
        lists.append([symbol for symbol in symbols if symbol not in static_symbols])
        tools.append(tool)
    candidates = []
    for index in range(max((len(rows) for rows in lists), default=0)):
        for rows in lists:
            if index < len(rows) and rows[index] not in candidates:
                candidates.append(rows[index])
    return candidates[:limit], tools


def _field(row, compact, raw):
    value = row.get(compact)
    return value if value not in (None, "") else row.get(raw)


def _truthy(value):
    return value is True or str(value).lower() == "true"


def assess(row, symbol, trade_date, config, calendar, settings, now_text):
    """(item, score, turnover) for a tradable row, or a (code, detail) rejection."""
    try:
        last = v1_tick._dec(_field(row, "last", "last_price"), f"{symbol} last", positive=True)
        prev_close = v1_tick._dec(_field(row, "prev_close", "prev_close_price"), f"{symbol} prev_close", positive=True)
        turnover = v1_tick._dec(row.get("turnover"), f"{symbol} turnover", non_negative=True)
        cap = v1_tick._dec(_field(row, "market_cap", "total_market_val"), f"{symbol} market_cap", positive=True)
    except v1_tick.TickError as exc:
        return ("SCREEN_ROW_INVALID", str(exc))
    if not _truthy(row.get("equity_valid")):
        return ("SCREEN_NOT_COMMON_STOCK", f"equity_valid {row.get('equity_valid')!r}")
    item = {
        "symbol": symbol,
        "group": settings["group"],
        "type": "STOCK",
        "leveraged_or_inverse": False,
        "enabled": True,
        "market_cap_usd": str(cap),
        "market_cap_as_of": trade_date,
        "market_cap_source": f"moomoo quote_market_snapshot total_market_val {now_text} (screener)",
    }
    halted = v1_tick.halt_rejection(row, item)
    if halted:
        return halted
    floor = v1_tick._dec(config["price_floor"], "price_floor", positive=True)
    if last < floor:
        return ("G05_PRICE_FLOOR", f"last {last} below {floor}")
    static = v1_tick.static_rejection(item, trade_date, config, calendar)
    if static:
        return static
    minimum = Decimal(str(settings["min_turnover_usd"]))
    if turnover < minimum:
        return ("SCREEN_TURNOVER", f"turnover {turnover} below {minimum}")
    change = last / prev_close - 1
    ceiling = settings.get("max_change_pct")
    if ceiling is not None and change * 100 > Decimal(str(ceiling)):
        return ("SCREEN_OVEREXTENDED", f"up {(change * 100).quantize(Decimal('0.01'))}% above {ceiling}%")
    score = turnover * max(change, ZERO)
    item["screen"] = {
        "score": str(score.quantize(Decimal("1"))),
        "turnover": str(turnover),
        "change_pct": str((change * 100).quantize(Decimal("0.01"))),
    }
    return (item, score, turnover)


def build_watchlist(static, snapshot, candidates, trade_date, config, calendar, settings, now_text, existing=None):
    """(watchlist document, kept rows, {symbol: (code, detail)} dropped).

    ``existing`` is the date's valid watchlist on a refresh: its rows are
    kept unchanged and only names it does not list can be added.
    """
    base = existing if existing is not None else static
    rows = snapshot.get("quotes") if isinstance(snapshot, dict) else None
    if not isinstance(rows, list):
        raise ScreenError("snapshot.json needs a quotes list")
    capture = snapshot.get("_capture")
    if not isinstance(capture, dict) or capture.get("tool") not in SNAPSHOT_TOOLS:
        raise ScreenError("snapshot.json _capture.tool must be quote_market_snapshot")
    static_symbols = v1_tick.watchlist(base)
    candidates = [symbol for symbol in candidates if symbol not in static_symbols]
    passed, dropped, seen = [], {}, set()
    for row in rows:
        if not isinstance(row, dict):
            raise ScreenError("each snapshot row must be an object")
        symbol = v1_tick.symbol_key(row.get("symbol") or row.get("code"))
        if symbol in seen or symbol in static_symbols:
            continue
        seen.add(symbol)
        if symbol not in candidates:
            dropped[symbol] = ("SCREEN_NOT_A_CANDIDATE", "not on any rank list")
            continue
        verdict = assess(row, symbol, trade_date, config, calendar, settings, now_text)
        if len(verdict) == 2:
            dropped[symbol] = verdict
        else:
            passed.append(verdict)
    for symbol in candidates:
        if symbol not in seen:
            dropped[symbol] = ("SCREEN_NO_SNAPSHOT", "no snapshot row")
    passed.sort(key=lambda entry: (-entry[1], -entry[2], entry[0]["symbol"]))
    room = int(config["max_watchlist_symbols"]) - len(static_symbols)
    already = list(existing.get("screened") or []) if existing is not None else []
    keep = max(0, min(int(settings["max_dynamic_symbols"]) - len(already), room))
    for item, _, _ in passed[keep:]:
        dropped[item["symbol"]] = ("SCREEN_OUTRANKED", f"score {item['screen']['score']}")
    kept = [item for item, _, _ in passed[:keep]]
    groups = dict(base.get("groups") or {})
    if kept and settings["group"] not in groups:
        groups[settings["group"]] = {"max_concurrent": int(settings["group_max_concurrent"])}
    document = dict(base)
    added = [item["symbol"] for item in kept]
    if existing is None:
        document.update({"format": v1_tick.WATCHLIST_FORMAT, "trade_date": trade_date, "built_ts": now_text})
    else:
        document["refreshes"] = list(existing.get("refreshes") or []) + [
            {"ts": now_text, "added": added, "candidates": len(candidates)}
        ]
    document.update({"groups": groups, "symbols": list(base["symbols"]) + kept, "screened": already + added})
    problems = v1_tick.validate_universe(document, config)
    if problems:
        raise ScreenError("screened watchlist invalid: " + "; ".join(problems))
    return document, kept, dropped


def _write_once(path, document):
    """Create the date's file; an existing file is never replaced."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    temp = f"{path}.{os.getpid()}.tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump(document, handle, ensure_ascii=True, indent=2)
        handle.write("\n")
    try:
        os.link(temp, path)
    except FileExistsError:
        return False
    except OSError:
        if os.path.exists(path):
            return False
        os.replace(temp, path)
        return True
    finally:
        if os.path.exists(temp):
            os.remove(temp)
    return True


def _replace(path, document):
    """Rewrite the date's file in one step (refresh only)."""
    temp = f"{path}.{os.getpid()}.tmp"
    with open(temp, "w", encoding="utf-8") as handle:
        json.dump(document, handle, ensure_ascii=True, indent=2)
        handle.write("\n")
    os.replace(temp, path)


def main(argv=None):
    parser = argparse.ArgumentParser(description="V1 market screener (files only).")
    parser.add_argument("stage", choices=("request", "candidates", "build"))
    parser.add_argument("--now", required=True, help="UTC timestamp, e.g. 2026-11-19T14:32:05Z")
    parser.add_argument("--screen-dir", required=True, help="folder holding rank_*.json and snapshot.json")
    parser.add_argument("--watchlist-dir", default=None, help="folder for <trade_date>.json (build)")
    parser.add_argument("--config", default="data/config.json")
    parser.add_argument("--universe", default="data/universe.json")
    parser.add_argument("--calendar", default="data/calendar.json")
    parser.add_argument("--log", default=None, help="decisions.jsonl to append to (build)")
    args = parser.parse_args(argv)

    try:
        config = sizing.load_config(args.config)
        static = v1_tick._json(args.universe)
        calendar = v1_tick._json(args.calendar)
        now_et = v1_tick.et_time(v1_tick.parse_now(args.now))
        trade_date = now_et.date().isoformat()
        settings = v1_tick.screener_settings(config)
        if settings is None:
            raise ScreenError("config screener.enabled is not true")
        problems = v1_tick.validate_universe(static, config)
        if problems:
            raise ScreenError("universe.json: " + "; ".join(problems))
        if args.stage == "request":
            for name in settings["ranks"]:
                body = json.dumps(rank_request(name, settings["rank_limit"]), separators=(",", ":"))
                print(f"RANK {name} {body}")
            return 0
        candidates, tools = load_candidates(
            args.screen_dir, set(v1_tick.watchlist(static)), int(settings["max_candidates"])
        )
        if args.stage == "candidates":
            print("SNAPSHOT " + (",".join(candidates) if candidates else "none"))
            return 0

        if not args.watchlist_dir:
            raise ScreenError("build needs --watchlist-dir")
        path = v1_tick.watchlist_path(args.watchlist_dir, trade_date)
        existing = None
        if os.path.exists(path):
            status = v1_tick.calendar_status(calendar, trade_date)
            session = config["session"].get(status) if status in ("FULL", "HALF") else None
            mode = v1_tick.screen_mode(config, args.watchlist_dir, trade_date, now_et, session)
            existing, note = v1_tick.day_universe(static, args.watchlist_dir, trade_date, config)
            if mode != "refresh" or note is not None or existing is static:
                print(f"WATCHLIST_EXISTS {path}")
                return 0
        snapshot = {"quotes": [], "_capture": {"tool": SNAPSHOT_TOOLS[0]}}
        if candidates and (existing is None or any(s not in v1_tick.watchlist(existing) for s in candidates)):
            snapshot = v1_tick._json(os.path.join(args.screen_dir, "snapshot.json"))
        document, kept, dropped = build_watchlist(
            static, snapshot, candidates, trade_date, config, calendar, settings, args.now, existing=existing
        )
        if existing is None:
            document["screen_sources"] = tools
            if not _write_once(path, document):
                print(f"WATCHLIST_EXISTS {path}")
                return 0
        else:
            _replace(path, document)
        run_id = f"{trade_date}/{now_et.strftime('%H%M')}"
        for item in kept:
            print(f"KEEP {item['symbol']} score={item['screen']['score']} change_pct={item['screen']['change_pct']}")
        for symbol in sorted(dropped):
            print(f"DROP {symbol} {dropped[symbol][0]}")
        if args.log:
            def note(decision, reason, symbol=None, detail=""):
                decision_log.append(
                    args.log, now=args.now, run_id=run_id, job="SCREEN", stage="screen",
                    actor="v1_screen.py", decision=decision, reason_code=reason,
                    symbol=symbol, candidate_id=None, detail=detail[:480],
                )

            for item in kept:
                screen = item["screen"]
                note("CANDIDATE", "SCREEN_KEPT", item["symbol"],
                     f"score {screen['score']} turnover {screen['turnover']} change {screen['change_pct']}%")
            for symbol in sorted(dropped):
                note("REJECT", dropped[symbol][0], symbol, dropped[symbol][1])
            note("STATE_CHANGE", "WATCHLIST_WRITTEN" if existing is None else "WATCHLIST_REFRESHED",
                 detail=f"{len(document['symbols'])} symbols, {len(kept)} screened from {len(candidates)} candidates")
        suffix = "" if existing is None else f" added={len(kept)}"
        print(
            f"WATCHLIST_WRITTEN {path} static={len(static['symbols'])} screened={len(document['screened'])}{suffix}"
        )
        return 0
    except (ScreenError, v1_tick.TickError, decision_log.DecisionLogError, OSError) as exc:
        print(f"v1_screen: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
