# Request from the assistant (Risk Manager's delegation), 2026-11-19 ~15:10Z (10:10 ET)

The Risk Manager is resting and gave the assistant discretion for tonight's session.
Three small changes. **No order on any account.** Do
not touch desk-chief, the desk crons, the guard, the config, the prompts or
any drive file under `/data/drive/v1/app/`. Backups first, read-backs after.

## 1. DESK-V1W: stop the false "STOP-unfinished" alerts

Report 1505-fire-0942 found the cause: V1W fires at :12 and :42, the same
minutes as desk fires, so it always reads a run that is still in progress
and raises `WATCH ALERT ... STOP-unfinished`.

- Change the DESK-V1W cron from `12,42 9-16 * * 1-5` to `9,39 9-16 * * 1-5`
  (America/New_York). Desk fires start at :02/:12/:22/:32/:42/:52 and take
  110-280 s, so :09 and :39 fall between fires.
- Add one line at the top of the DESK-V1W message, keep the rest exactly:
  "A run folder created less than 12 minutes before this watch that has no
  final status line yet is IN PROGRESS: list it as RUNNING, not as an alert.
  Alert only on a run older than 12 minutes without a final status line, or
  on a final status that starts with STOP-."
- Template, Slack sink, everything else unchanged. Read back cron, next run
  and the message's first lines.

## 2. Slack template to the fast model

`tmpl_<masked>` (used by DESK-V1W and DESK-V1S): model
`smodel` -> `fast`. Nothing else in the template changes. Read back.

## 3. Report

A report in `reports\`: the two read-backs and backups. Update HANDOFF.md (V1W cron and
Slack model). Then stop.
