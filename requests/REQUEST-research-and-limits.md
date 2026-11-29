# Request from the assistant (Risk Manager's delegation), 2026-11-19 ~07:45Z, revised 07:55Z

## Part 0 - first find out what is already done (read-only)

The previous desktop conversation that started this request failed several
times mid-way ("unexpected error") and was abandoned. It may have changed
some of the items below. Before changing anything, read back: the guard
hash on the drive (`c4c0b347...` = not yet patched, `fcadbdeb...` = patched),
the config hash and `v2` block, desk-chief's and the rehearsal template's
model and system hash, the list of templates (is there a `desk-research`?),
all schedules, and `/data/drive/v1/backup/` folders created today. Report
that as `HHMM-part0-state.md`, then continue from where it stopped; do not
redo a finished step, do not leave a step half done.

**Desk prompt hash correction:** use `v2_desk.md` in this folder, sha256
`2ead2f25431d4ddc9eb9c3a4457746bc5ef4b639ebddd645dc368a11c0302be9`,
31,985 B (commit 74f4faf; it supersedes `dae08f8a...` below and adds a step
in which the desk may ask the Risk Manager to widen a limit, see Part 6).

Keep each turn short: do one part per turn, write its report file, and stop
with a one-line summary. Long chains of tool calls in one turn are what made
the last conversation fail.

The Risk Manager's words today, quoted: "This paper trade is short, so go hard for short-term return. If more trades lift the return, run right up against the limits" and "Very big news, such as Anthropic listing today, must reach the AI that makes the decisions, so that it is ready at the open on its own judgement". This request implements that. Order of work matters; do the parts in order, each with backup and read-back. Nothing here places an order. One report file per part (`HHMM-<part>.md`).

## Part 1 - finish the ANT install with the NEWER prompt

The guard diff of the previous request (`guard-ant.diff`, result `fcadbdeb...`, 122,200 B) is unchanged. The desk prompt is superseded: use `v2_desk.md` in this folder, **sha256 `dae08f8ad9818b84c757158860c1b0696f1eb52e7e9842643d2fed855112ee25`, 30,821 B** (commit 82d26a0) for desk-chief, the rehearsal template and `/data/drive/v1/app/prompts/v2_desk.md`. It adds: the research-brief read in step 3, the ANT pre-market facts, and the red line -3% / stock stop ceiling -8% (Part 2 makes the guard match; install Part 1 and Part 2 together, before 21:30 GMT+8).

## Part 2 - looser limits (config block only, no code)

Replace the `v2` block of `/data/drive/v1/app/data/config.json` by exactly (backup first):

```
"v2": {"day_stop_pct": "0.03", "day_gain_lock_pct": "0", "option_premium_per_trade_pct": "0.05", "option_premium_total_pct": "0.10", "max_stock_positions": 10, "stock_stop_pct": "0.08", "entry_start": "09:35"}
```

Then `state` on a rehearsal run: BACKSTOPS must read `day stop at -3.0%` and `stock stop at most -8.0%`. If Part 4 of the earlier handoff (shorts) passes tonight, merge its keys into this block.

## Part 3 - research analyst agent (new, read-only)

- New template `desk-research`: system = `v2_research.md` in this folder (sha256 `0cb5e701f69bc95cc05e3dc16adf850d3b79ee13369cc651aa1a8f38cf3bad23`, 3,536 B); model `smodel`; environment and drive like desk-chief; vault as desk-chief.
- Tools: Bash, Read, Write, Glob, Grep, WebSearch, WebFetch; moomoo `quote_market_snapshot`, `quote_stock_quote`, `quote_cur_kline`, `quote_history_kline`, `quote_market_state`, `quote_stock_screen`; skills (bind the latest versions) `moomoo-news-search`, `moomoo-stock-digest`, `moomoo-unusual-capital-flows`, `moomoo-unusual-derivatives-activity`, `moomoo-unusual-technical-signal-alerts`, `moomoo-comment-sentiment`, `moomoo-quote`. **No `sim_trade_*`, no `trading_*`, `account_*`, `crypto_*`; never bind `moomoo-trading`, `moomoo-sim-trading` or `moomoo-grid-strategy`.** Read back the tool and skill lists.
- Schedules (America/New_York, new_session, concurrency 1, attempts 1, timeout 720000): `DESK-R1` cron `40 8 * * 1-5` message "Run the V2 research brief: PREOPEN"; `DESK-R2` cron `40 11 * * 1-5` message "Run the V2 research brief: MIDDAY". These are the only new schedules; the approved schedule list becomes V1, V1A, V1B, V1W, V1S, R1, R2.
- Run one test session now with "Run the V2 research brief: PREOPEN": check that it writes `/data/drive/v1/app/research/brief-2026-11-19.md`, calls no tool outside the list, and stays under 720 s. Paste the brief into the report, with its duration. (The real pre-open brief comes from DESK-R1 at 08:40 ET; the test section stays in the file, which is fine.)

## Part 4 - cadence 10 minutes (desk schedules only)

Change only the crons, read all back: DESK-V1A `32,42,52 9 * * 1-5`; DESK-V1 `2,12,22,32,42,52 10-14 * * 1-5`; DESK-V1B `2,12,22,32,47 15 * * 1-5`. V1W, V1S unchanged. Fallback rule changes to: if a live fire on smodel runs over 480 s or ends without `status.txt`, set desk-chief to `fast`.

## Part 6 - the desk's limit requests reach the Risk Manager

The desk prompt now lets the desk write
`/data/drive/v1/app/requests/req-<date>-<HHMM>.md` when it wants a limit
widened (never beyond a 6% day loss, never a competition rule). Those must
reach the Risk Manager's Slack DM within about 30 minutes:
- Check whether DESK-V1W (watch, `12,42 9-16`, im_channel sink to
  <slack-user>) sessions can read `/data/drive` (look at last night's V1W
  session events). If yes: add to the V1W message one instruction: "First
  list `/data/drive/v1/app/requests/` and quote every request file newer
  than the last watch in full at the top of your reply, marked
  REQUEST FOR THE RISK MANAGER." If no: move DESK-V1W to the
  `desk-research` template (read-only, has the drive) keeping its message,
  cron and sink, and add the same instruction; then trigger one manual V1W
  run and confirm the Slack DM still arrives.
- Approvals do not go through Slack: the Risk Manager tells the assistant, and
  the assistant asks you to change the config key. Nothing else to build.

## Part 5 - HANDOFF.md

Update its table (guard, config, prompt hashes, templates, schedules) and the T3 fallback number.
