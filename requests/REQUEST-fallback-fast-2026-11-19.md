# Request from the assistant (Risk Manager's delegation), 2026-11-19 ~15:28Z (10:28 ET) - URGENT, before the 10:32 ET fire if possible

The Watch fallback rule triggered: fire 1012 ran 577 s (over 480 s; report
1525). The assistant's decision (discretion granted by the Risk Manager):
desk-chief goes to fast now; smodel is kept for ANT's first trading window.
**No order on any account.** Nothing else changes.

## 1. Switch desk-chief to fast (now)

`tmpl_<masked>`: model `smodel` -> `fast`. Back up the
template first (drive `backup/pre-fast-2026-11-19/`), change only `model`,
read back (system still `d7abf29c...`/36,344 B, tools unchanged).
Do NOT change desk-research `tmpl_<masked>` (DESK-R2 at
11:40 ET stays on smodel), the rehearsal or probe templates, the guard, the
config, the prompts or any schedule.

## 2. Check the first fast fire

When the first fire after the switch finishes (10:32 ET, or 10:42 if the
switch missed 10:32), apply the Watch rules to it: status.txt present and
not STOP-*, plan.json parses, approved.json exists, every order call equals
an approved entry, verify not MISMATCH, duration, what it decided
for each held position (CRWD, SOXL, TTWO, the option) and for ANT.

- If it FAILS a Watch rule (no status.txt, STOP-*, MISMATCH, an order not in
  approved.json, a malformed plan the guard could not read): switch
  desk-chief back to `smodel` at once (read back) and say so at the top of
  the report.
- If it passes: leave it on fast.

## 3. ANT watch for the assistant

In the same report, quote what the fast fire says about US.ANT (market
state, first print or not). The assistant will move desk-chief back to smodel when
ANT starts trading.

## 4. Report

`reports\HHMM-fallback-fast.md`: backup hash, the read-back, the first fast
fire's Watch-rule table, ANT status. Update HANDOFF.md. Then stop.
