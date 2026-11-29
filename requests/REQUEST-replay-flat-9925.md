# Request from the assistant (Risk Manager's delegation), 2026-11-19 ~08:50Z - replay only

The Risk Manager wants to see, as a line chart, what the CURRENT desk (prompt
`9925ff8c...`, config with day stop -6% and stock stop ceiling -8%) would have
done on 2026-11-18 starting flat, free to pick any name. Rehearsal only: no
order, no change to the live tree, desk-chief, schedules or config.

## Known blocker and the fix (rehearsal data only)

The flat replay this morning made no trade because the pack's quote rows that
come from the old engine's captures carry no `market_cap`, so the guard
rejected every BUY (`NO_MARKET_CAP`). Fix it in a COPY of the pack:

1. Copy `/data/drive/v1/rehearsal/pack-2026-11-18` to
   `/data/drive/v1/rehearsal/pack-2026-11-18-mcap`.
2. Collect every stock symbol that appears in any `fires/*/quotes.json` of the
   copy. One `quote_market_snapshot` call (batches of at most 50 codes) for
   them now; take `total_market_val`.
3. In the copy only, for every row that has no `market_cap` (or 0), set
   `market_cap` to that value, and in that fire's `provenance.json` mark the
   field `"market_cap": "snapshot-2026-11-19"` (a present-day value used for
   a past day: it only serves the 500M rule). ETFs: same. Leave prices as
   they are. Report how many rows were filled and any symbol without a value.

## The replay

- Fresh sim folder, variant `flat` (starts 10:02 ET with no position), all 24
  fires of the pack copy, one session per fire on the rehearsal template
  `tmpl_<masked>` (model `smodel`, system `9925ff8c...`), the
  same rehearsal message format as before, the current `data/config.json`
  (`--config`), rehearsal root separate from earlier sims.
- There is no research brief for 2026-11-18 and no option quotes in the pack:
  that is expected (option orders are refused by the simulator and listed).
- If a fire fails, record it and continue; stop only after two STOP-* in a row.
- Then `tools/v2_replay.py report` and write into
  `<home>\Documents\Qoder\2026-11-19\d046c305\v2-switch-2026-11-19\v2-rehearsal-desk-v2\`:
  `replay-flat-9925.json` (the report, unchanged) and
  `replay-flat-9925-decisions.md` (one section per fire: ET time, NAV and day
  P&L, view line, actions with reasons, guard result, fills, decisions per
  position, duration; the agent's words verbatim).
- Report file `reports\HHMM-replay-flat-9925.md` with totals (fills, day P&L,
  peak). Keep turns short: e.g. pack fix in one turn, fires 1-12 in
  the next, 13-24 and the report in the last.

Must finish before 21:00 GMT+8 (13:00Z); if it cannot, stop where it is and
report what exists. It must not delay the 21:57 pre-open check.
