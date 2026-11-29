# Request from the assistant (Risk Manager's decisions of 2026-11-27): the last half day

The Risk Manager's words (2026-11-27, GMT+8):
- "After today's brief I want MAX to have one desk run, then the runs at 09:42, 10:32, 11:32, 12:32 and 12:52 ET and the 16:05 snapshot; flat before the time given in the picture" (the organiser's slide);
- "Go with the safe reading of the organiser's answer" (everything is closed before the 13:00 ET close);
- "There must be no more mistakes";
- 2026-11-25: "MAX decides entirely for itself … I will not step into any of MAX's decisions."

For today this replaces the schedule list of `FINAL-DIRECTIVE-2026-11-24.md`. The EVIDENCE RULE in `HANDOFF.md` applies: every value in the report comes from a `tool_result` payload, with its hash.

Rules:
- no order on any account; no trading, account or crypto tool; no manual fire; no subagent;
- **one drive session for parts B and C together**;
- **start nothing new after 08:20 ET (21:20 GMT+8). Everything is finished, or restored from its backup, by 08:35 ET (21:35 GMT+8).** The brief fires at 08:40 ET and the first desk run at 08:55 ET;
- do the parts in the order Z, A, B, C. A part that cannot start in time is skipped and reported as NOT DONE. B matters more than C;
- change nothing that is not named here.

## Z. Read first (management API only, no session)

1. `list_forward_schedules`: the full list.
2. `list_forward_schedule_runs` for DESK-R1 and DESK-V1, newest first: say whether the entries of 2026-11-25 are the last ones, and whether `upcoming_runs_at` shows today.

If the list is not the 10 records of `reports\2352-final-S3.md` (`sched_list_after.json`), go on, and say what differs.

## A. Schedules (management API only)

| schedule | change |
| --- | --- |
| DESK-V1 `sched_<masked>` | `trigger_policy.expression` from `2,17,32,47 10-14 23-25,27 11 *` to `32 10-12 27 11 *`; send the timezone `America/New_York` and type `cron` again; every other field unchanged |
| DESK-V1W | pause |
| DESK-AU2 | pause |
| DESK-AUS2 | pause |
| DESK-R1, DESK-V1P, DESK-V1A, DESK-V1C, DESK-V1S | unchanged |

If the API has no pause, leave those three as they are and say so. Archive and delete nothing.

Read back the full list. Expected next runs today (UTC): DESK-R1 13:40, DESK-V1P 13:55, DESK-V1A 14:42, DESK-V1 15:32 (then 16:32 and 17:32), DESK-V1C 17:52, DESK-V1S 21:05. Every field of the five unchanged schedules is identical to the read of part Z.

## B. The half-day flatten: `REQUEST-max-lastday-2026-11-26.md`, L0 to L2

Do it exactly as written there, today instead of 11-26. After it the check command prints, for the clock, `08:50 08:50 15:00 15:02 15:32 15:47 16:00`.

Checked locally today on the guard `dd0eb56f…` with these seven clock values and the 2026-11-27 calendar: 08:55, 09:42, 10:32 and 11:32 ET are `OPEN`; 12:32 and 12:52 are `FLATTEN (flatten from 12:32 ET)`; 13:02 is `SKIP CLOSED`. With the config as it is now, 12:32 is still `OPEN` and nothing is sold.

On any difference: byte-copy the L1 backup back, read it back, report, and do not go on to C.

## C. MAX decides alone: `REQUEST-max-selfdecide-2026-11-26.md`, W0 to W4, with one file replaced

The desk prompt of that request listed fires every 15 minutes for today. Today has six fires, so the desk prompt is replaced by this one. It differs from `v2_desk-d5144180-SELF.md` in lines 44 and 45 only (the fire list). Use these values wherever the request names `d5144180`:

| file (in this folder, LF, no CR) | sha256 | bytes | lines |
| --- | --- | --- | --- |
| `v2_desk-3195ac9d-SELF2.md` | `3195ac9dc144e49606dcfd6f3ec50507e71713b1c49d68fd1ad27e591fa221a1` | 51,016 | 792 |
| `v2_desk-972f21f6-to-3195ac9d.diff` (`patch` on the live desk prompt gives the file above; checked) | `6f087c2d4f89cec79898b24e9e224f7d504532f25063f27f117d2f78837f8c4f` | 12,895 | 198 |

The research files are the ones of the request: `v2_research-c73cd62c-SELF.md`, `c73cd62ccb9ad56cbc7d8f22c3fbb732e3b580b6a5011ff548f434e3bdfbaba7`, 12,246 B, 191 lines.

Order inside C: **W3 (research) first**, because the brief is written at 08:40 ET; then W2 (desk). If W3 is done and there is no time for W2, leave the desk prompt on `972f21f6` and say so: that state is allowed. Never leave a text that is neither the old nor the new one.

## Report

`reports\HHMM-lastday-go.md` and one line in `reports\INDEX.md`: for Z, A, B and C say DONE, NOT DONE or RESTORED, with the read-back values, their hashes and their source payloads; and the list of schedules as it stands.
