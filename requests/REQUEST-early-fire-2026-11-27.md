# Request from the assistant (Risk Manager's decision): one desk run now, before the brief

The Risk Manager's words (2026-11-27 about 19:55 GMT+8, 06:55 ET): "Bring MAX online once now. The pre-market is moving today; let it make one decision now, with the right to trade."

This is a new decision quoted from the Risk Manager, so the "no manual fire" rule is lifted for this one run only. The EVIDENCE RULE in `HANDOFF.md` applies. Rules:
- you place, cancel and change no order yourself and call no trading, account or crypto tool; the desk-chief session trades by itself;
- you add no instruction about what to trade;
- no subagent; change nothing that is not named here;
- **do this only after part C of `REQUEST-lastday-go-2026-11-27.md` is finished (DONE or restored) and no desk-chief session is running**;
- **the manual session must be created before 08:25 ET (21:25 GMT+8). If that is not possible, do E1 only if it is already under way, skip E2 and report.** The scheduled 08:55 ET run comes in any case.

## E1. Open the desk from 07:00 ET (config, two keys of `v2`)

Today the guard answers `V2 SKIP CLOSED` before 08:50 ET. Same JSON method as before, inside the `v2` object:

| key | from | to |
| --- | --- | --- |
| `open` | `"08:50"` | `"07:00"` |
| `entry_start` | `"08:50"` | `"07:00"` |

1. Pre-check: the config is the one your last step left (`5945fd5a…`, 3,652 B) and the guard is `dd0eb56f…`.
2. Back up to `/data/drive/v1/backup/pre-earlyfire-2026-11-27/config.json`; read back the hash.
3. Write. The key-by-key diff against the backup is exactly `/v2/open` and `/v2/entry_start`, nothing else.
4. The F2 check prints line 1 `0.20 0.30 0.70 1.00 1.00 2 2.00 True True 0 0 None`, line 2 `07:00 07:00 15:00 15:02 15:32 15:47 16:00`, line 3 `100 1000 190 0 [] {}`.

On any mismatch: byte-copy the backup back, read it back, **do not do E2**, report.

Checked locally on the guard `dd0eb56f…` with these seven clock values and the 2026-11-27 calendar: 07:05 to 11:32 ET are `OPEN`, 12:32 ET is `FLATTEN (flatten from 12:32 ET)`. The half-day flatten is not affected. The two keys stay at 07:00 for the rest of today.

## E2. One manual desk-chief session

Create **one** session on the desk-chief template `tmpl_<masked>`, with the environment, identity and resources that the schedule DESK-V1P uses, and exactly its initial message, byte for byte:

`Run the V1 tick procedure exactly as specified in your system prompt, starting at step 1. This is a scheduled fire; it carries no other instruction.`

Take the fields from the DESK-V1P record you read today, not from memory. Send nothing else to that session. Do not retry if it fails.

Wait until it is idle. Then report from the management API: the session id, status, and the last `agent.tool_result` of the guard commands it ran (the `begin` line with the mode, and the final status line), verbatim with hashes.

## Report

`reports\HHMM-early-fire.md` and one line in `reports\INDEX.md`: E1 and E2 each DONE, NOT DONE or RESTORED, with read-back values and their sources.
