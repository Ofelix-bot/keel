# Request from the assistant (Risk Manager's decision): one model must be working today

The Risk Manager's words (2026-11-24 ~22:37 GMT+8, during the session): "If MAX is not working, tell Qoder. One model has to be working today, whichever it is."

This is the Risk Manager's decision for a change **during the session**, limited to K2 below. The EVIDENCE RULE in `HANDOFF.md` applies.

Rules:
- no order on any account; no trading, account or crypto tool;
- nothing started by hand: no manual desk-chief session and no extra fire. The scheduled fires do the trading.

## K1. Is MAX working? (read only)

Read, for the 08:55 and 09:42 ET fires of 2026-11-24 (and 10:02 if it has run):
- the schedule's `last_run_at` and the session's status;
- the session's own events: the `begin` output, any error, and the final message;
- `runs/2026-11-24/<HHMM>/status.txt`.

**MAX is working** if the newest regular-session fire ended with a `status.txt` job of `V2-OPEN` or `V2-MANAGE_ONLY` and `verify=OK`, `NA` or `PARTIAL`. Placing no order is not a fault: the desk may decide to hold cash. A skipped or failed 08:55 fire alone is not a reason to roll back either; report its cause.

**A fire still running is not a fault.** If the newest fire's session is still running (its `status.txt` may say `STOP-unfinished`), wait until it ends, then judge. The wait may be at most until the next scheduled fire.

Already known, no need to read again: the 08:55 fire (`sess_<masked>`) never ran the procedure, because its sandbox could not be created (`sandbox API POST /v1/admin/sandboxes`: status 500, then 404). That is a platform fault. If the 09:42 fire shows the same error, it is K2 case 1: the middle version uses the same sandbox.

If it is working: change nothing, report, stop.

## K2. If it is not working

First name the cause from the events.

1. **Schedule or platform fault** (the fire did not start, paused schedule): rolling back would not help. Report it at once and change nothing.
2. **Config or prompt fault** (`GuardError`, `CONFIG_UNREADABLE`, wrong hash, the session ends without running the procedure). All three of these must hold first:
   - no desk-chief session is running;
   - the next fire is at least 8 minutes away;
   - the last account capture of today shows no position and no working order. If there is none from today, check that no run of 2026-11-24 has `submits` above 0.

   Then restore the **middle version** from `/data/drive/v1/backup/pre-max-2026-11-24/`:
   - config by byte copy through a temp file: `4d87e637…`, 3,639 B;
   - drive `prompts/v2_desk.md`: `d8d927cc…`, 43,996 B;
   - desk-chief template `system`: `d8d927cc…`, 43,996 B, proven by hashing the stored value.

   Read back all three, plus the guard line `0.03 0.05 0.05 0.10 1.5 1.00 True None`. Leave every schedule as it is. With the middle config, DESK-V1P answers `V2 SKIP CLOSED` before 09:30, which is harmless.
3. **Positions or working orders exist:** do not roll back. The middle version would apply other stops and the 15:32 flatten to a book it did not open. Report and wait for the Risk Manager.

## K3. Confirm

After the next scheduled fire, read its `status.txt` and say which model ran. Report to `reports\HHMM-model-working.md` plus one INDEX line.
