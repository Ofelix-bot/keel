---
name: keel-desk-run
description: Use for one scheduled Keel desk-manager fire (the schedule message that begins Run the V1 tick procedure) or a REHEARSAL replay, from begin and captures through guard check, approved placement, verify and report.
---

# Keel desk run

## When to use

- Run this procedure for one scheduled desk-manager fire. The schedule message starts the numbered procedure; it is not itself a trade instruction.
- Use the active manager prompt and live guard configuration. Follow the numbered procedure in the MAX reference. Its MAX MODE, Released rules and FULL RELEASE blocks (lines 17-126 of the MAX reference) are the MAX mandate, not defaults: replace them with your own mandate, and replace the stand-in `COMP-ACCT` with your account id in both the guard and the prompt.
- Treat a `REHEARSAL` message as a dry replay: call no market or account tool, place no order, and use the replay `NOW` for every guard command.

## Inputs

- The guard installed as in the keel-guard skill: an application root (`/data/drive/v1/app` on the drive) containing `scripts/v2_guard.py`, `scripts/v2_tools.py`, `scripts/decision_log.py`, `data/config.json`, `data/calendar.json`, `research/` and `audit/`, and the drive root (`/data/drive/v1`, the `begin --root` default) containing `state-v2/` and `logs/`.
- Market-data and account tools, the order tools `sim_trade_input_order` and `sim_trade_cancel_order` (this manager seat only), and Bash, Read, Write, Edit, Glob, Grep.
- Clock values `NOW` and `EPOCH`, the `RUN` path printed by `begin`, and the active prompt and config.
- Account, cash, positions, orders, and quotes captured for the run.
- When present, `research/brief-<trade date>.md` and the latest `audit/audit-*.md`, written by separate research and audit agents that these skills do not cover (MAX step 3 prints `no brief` or `no audit` and goes on); `state-v2/journal-<trade date>.md`; and the guard's `state` output.
- Market snapshots, klines, screens, and option candidates needed for the decision. Save every snapshot used for trading as `captures/quotes_<name>.json`.

## Steps

1. **Begin.** Set literal `NOW` and `EPOCH`, run `begin`, and retain the printed `RUN`. Shell variables do not persist between calls. On `V2 SKIP`, report the reason and stop. On exit 2, report the guard message and stop.
2. **Capture.** Write single-line JSON files under `$RUN/captures`: `account.json`, `cash.json`, `positions.json`, `orders.json`, then `quotes.json`. Copy returned numbers exactly. Include `US.SPY`, `US.QQQ`, every held symbol, and every working-order symbol in the quote call. Retry a failed account capture once; a second failure is `STOP-capture`.
3. **Read state.** Run `state` and read all of it: mode, NAV, day P&L, positions, stops, working orders, remaining limits, `BACKSTOPS`, `QUOTES_NEEDED`, notes, and journal. Capture any quoted symbol still requested into `quotes_held.json` and rerun `state` once. Refresh `orders.json` when `NOTE ORDERS INCOMPLETE` appears.
4. **Read context.** Read the research brief's section headers and `REGIME` lines, then its latest section. Read the auditor's last `## AUDIT` section without `### For the developer`, and check prior journal answers. Answer each unanswered `A` item as `ACCEPT` or `DECLINE` with a one-line reason, or as `REQUEST` only when the active prompt allows requests (the MAX block does not). Advice is input, never an order.
5. **Look at the market.** Use only the calls the decision needs. Save tradable snapshots and daily bars in the capture formats. A quote older than 120 seconds cannot support a planned entry or exit. For stock `AUTO` take-profit, capture `kline_day_<TICKER>.json`; the guard uses the last 10 completed sessions.
6. **Write `$RUN/plan.json`.** Use top-level keys `source`, `view`, `journal`, and `actions`. Set `source` to `AGENT`. Give every action a one-line `reason`. Agent actions are `BUY`, `SELL`, `TP`, `STOP`, `SHORT`, `COVER`, and `CANCEL`. Use exactly one of `qty`, `pct`, or `usd` for a `BUY` or `SHORT`; `limit` is a price or `MKT`.
7. **State the decisions.** In `view`, `journal`, action reasons, and the final reply, give every post-fire position one of `SELL`, `REDUCE`, `ADD`, `SWAP`, or `HOLD` with the price or event that changes it. In `OPEN` mode, idle cash also needs the best long-side and short-side candidates, each with a trigger price.
8. **Check.** Run `check` with a fresh clock. Read every `APPROVED`, `REJECTED`, `OVERRIDE`, and `NOTE` line. The guard runs backstops before plan actions and writes identical `approved.json` and `actions.json`. Fix a rejectable plan error at most once; the guard allows two checks per run. Repeat every order still wanted in a revised plan and refresh its quotes before the second check.
9. **Handle recapture.** Exit 4 means take fresh cash, positions, orders, and quotes into the same capture folder, then run `check` again. Allow at most two recaptures; after a third exit 4, place nothing and report. Exit 2 also places nothing.
10. **Place only approvals.** Call cancel for every `cancel[]` entry first, then submit for every `submit[]` entry in order, with `params` unchanged. Never add, reorder, resize, or reprice. Write `$RUN/executed.json` with one result per call. If both approval lists are empty, skip placement, `placed`, the 45-second wait and the `after/` recapture. Then run `verify` (with nothing approved and no `after/cash.json`, it reads `captures/`) and report.
11. **Release and verify.** After placement, run `placed` and wait 45 seconds. Recapture cash, positions, and orders under `$RUN/after` with a fresh order window, then run `verify`. It writes `verify.json` and final `status.txt`.
12. **Report.** Confirm `status.txt` exists and is not `job=STOP-unfinished`. If it is, write the one-line status yourself in the V1 format `job=<job> run=<run_id> cancels=<n> submits=<n> order_ids=<list|none> verify=<OK|PARTIAL|MISMATCH|NA|STOP> notes=<notes>` (MAX step 9). Reply with run id, mode, NAV, day P&L, placements, guard rejections or cuts, verification, a decision for every position, and the status line.

## Commands

Run from the application root. Set `ROOT` to the drive root, `CONFIG` to the config file, and `CALENDAR` to the calendar file. Use the literal `RUN` printed by `begin`.

```bash
NOW=$(date -u +%Y-%m-%dT%H:%M:%SZ); EPOCH=$(date -u +%s); echo "$NOW $EPOCH"
python3 scripts/v2_guard.py begin --root "$ROOT" --config "$CONFIG" --calendar "$CALENDAR" --source AGENT --now "$NOW"
python3 scripts/v2_guard.py state --run "$RUN" --now "$NOW"
python3 scripts/v2_guard.py check --run "$RUN" --plan "$RUN/plan.json" --now "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
python3 scripts/v2_guard.py placed --run "$RUN" && sleep 45
python3 scripts/v2_guard.py verify --run "$RUN" --now "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
cat "$RUN/status.txt"
```

Read-only option helper examples from the source. Run them from the application root: `v2_tools.py` imports `scripts/v2_guard.py`, so it does not run from `references/` alone or under `python -I`.

```bash
python3 scripts/v2_tools.py option-codes --underlying US.SPY --side PUT --ref 730.30 --expiry 2026-11-19
python3 scripts/v2_tools.py dates --now 2026-11-19T15:02:07Z
```

## Outputs

- `$RUN/plan.json`, `approved.json`, `actions.json`, and `executed.json`.
- `$RUN/after/` captures, `verify.json`, and the final `status.txt`.
- Guard-written state, journal, and `$ROOT/logs/decisions.jsonl`. Decision rows carry the stage, actor, symbol, decision, reason code, and detail; approval and rejection details include the plan or guard reason.
- A short reply with the run result and an explicit decision for every position.

## Limits and failure modes

- Never place an order absent from `approved.json`, and never change approved `params`.
- `state` values and guard output win over written prompt numbers. Do not hardcode a schedule cadence or mandate.
- The reference's ETF lines ("index ETFs have 100%", "ETFs are not covered") are not limits: where the venue's 40% cap covers ETFs it applies, and the `LIMITS` line of `state` is authoritative.
- The guard runs only when called. `verify` checks approved-order existence and status; it does not compare broker quantity or price with the approval.
- A trade date that `data/calendar.json` does not list is `CLOSED`: `begin` prints `V2 SKIP CLOSED: calendar CLOSED` and the fire stops. The calendar shipped with keel-guard ends 2026-11-27; keep the deployed calendar current.
- A transient backend error permits one retry of that order after 10 seconds. Do not retry a refused `SELL`. Place no more than 15 orders in 30 seconds; wait 30 seconds after the fifteenth if more remain.
- `STOP_TOO_WIDE` on a `BUY` or `SHORT` does not block the approved order.
- The manager must not edit `scripts/` or `data/`. There is no runtime control preventing such a write; operator hash read-backs are the separate control.
- The replay helper named by the manager prompt is not included in the source package. Do not invent its location or command.

## References

- `references/desk-manager.MAX.972f21f6.md`: a copy of manager prompt 972f21f6 with the account ids masked (numbered procedure, capture formats in step 2, `executed.json` format in step 6). Its dated blocks and session list are not live values; `state` gives the live values.
- `references/v2_tools.py`: read-only copy of the option-code and expiry-date helpers. It imports `v2_guard`, so run the installed `scripts/v2_tools.py`, not this copy.
- `references/decision_log.py`: decision-row schema, validation, and append-only behavior.
