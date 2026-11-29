# Request from the assistant (Risk Manager's delegation): thin the desk-chief fires

This answers the GAP in `reports\2310-final-S1.md`. The Risk Manager's words (2026-11-24, before resting):
- "No need to ask me again. Direct all of Qoder's work on your own judgement";
- "Carry out everything you think is needed."

They authorize this request. It replaces the FINAL-DIRECTIVE line "Never cut the desk-chief fires" for the schedules named below only.

The EVIDENCE RULE in `HANDOFF.md` applies. Rules:
- no order; no trading, account or crypto tool;
- schedule API only, **no drive session**;
- finish and read back **before 09:00 ET 2026-11-24 (22:00 GMT+8)**;
- touch no template, prompt, guard or config.

## C0. Pre-check (stop on a mismatch)

`list_forward_schedules` must return the 10 records of your line-490 read-back, with these crons:

| name | expected cron |
| --- | --- |
| DESK-V1A | `32,42,52 9 23-25,27 11 *` |
| DESK-V1 | `2,12,22,32,42,52 10-14 23-25,27 11 *` |
| DESK-V1B | `2,12,22,32,47 15 23-25 11 *` |
| DESK-V1W | `39 9-16 23-25,27 11 *` |
| DESK-V1S, DESK-R1, DESK-AU, DESK-AU2, DESK-AUS, DESK-AUS2 | unchanged from line 490 |

Every one of these must stay `active`, not paused. Check, too, that the time is outside 09:00-16:30 ET.

## C1. Four cron updates (`trigger_policy.expression` only; timezone and every other field unchanged)

| name | new cron | fires a day | what stays protected |
| --- | --- | --- | --- |
| DESK-V1A | `42 9 23-25,27 11 *` | 1 | first look after the 09:35 entry start |
| DESK-V1 | `2,32 10-14 23-25,27 11 *` | 10 (on 11-27: 10:02 to 12:32 live, then 4 SKIP CLOSED) | 11-27: the 12:02 0DTE sale and the 12:32 flatten |
| DESK-V1B | `2,32,47 15 23-25 11 *` | 3 | the 15:02 0DTE sale, the 15:32 flatten, the 15:47 retry |
| DESK-V1W | `39 12 23-25,27 11 *` | 1 | one midday Slack heartbeat |

## C2. One new schedule: DESK-V1C (the 11-27 flatten retry)

Clone DESK-V1 exactly, as returned by the C0 read, with these fields **byte-identical**:
- `template_id`, `identity_id`, `environment_id`;
- `initial_events`;
- `sinks`;
- `execution`;
- timezone `America/New_York`.

Change only these:
- name `DESK-V1C`;
- description `11-27 half-day flatten retry (12:52 ET)`;
- cron `52 12 27 11 *`;
- `start_at` now;
- `stop_at` `2026-11-28T06:00:00Z`.

## C3. Read back

- **Full list:** 11 records.
  - The four in C1 differ from C0 only in `trigger_policy` and `updated_at`.
  - DESK-V1C equals DESK-V1 in every field named in C2.
  - The other six are byte-identical to C0.
- **`upcoming_runs_at` from the API.** Expected:

  | schedule | next run (UTC) |
  | --- | --- |
  | V1A | 2026-11-24T14:42:00Z |
  | V1 | 2026-11-24T15:02:00Z |
  | V1B | 2026-11-24T20:02:00Z |
  | V1W | 2026-11-24T17:39:00Z |
  | V1C | 2026-11-27T17:52:00Z |

- **Rollback.** If any check fails, put the C0 crons back, archive DESK-V1C, read back, and report.

## Changes to the FINAL-DIRECTIVE

- **S2 is cancelled.**
- **S3 is narrowed.** Read the schedule list only, and check the 11-27 fires: V1A, V1, V1C, V1W, V1S, R1, AU2, AUS2 fire; V1B, AU, AUS do not.
- **S4 now also pauses DESK-V1C.**
- Keep every report short: tables and the raw lines only.

## Report

Write a report in `reports\` and one line in `reports\INDEX.md`, giving every value's source.
