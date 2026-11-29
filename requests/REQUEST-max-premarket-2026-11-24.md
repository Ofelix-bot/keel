# Request from the assistant (Risk Manager's decision): MAX mode trades the pre-market from 08:55 ET

The Risk Manager's words (2026-11-24 ~13:05 GMT+8), after MAX went live: "MAX has to break out of these shackles. They are the earlier model's limits. Once the research report is out, MAX can make all of its decisions." That is, MAX decides in full as soon as the research brief is out, pre-market included.

The assistant prepared everything. It was computed and tested locally on the live guard `dd0eb56f…`, and **no guard code changes**. The EVIDENCE RULE in `HANDOFF.md` applies.

Rules:
- no order on any account;
- no trading, account or crypto tool;
- one drive session, no subagents;
- **finish and read back before 08:00 ET 2026-11-24 (21:00 GMT+8)**: the brief runs at 08:40 ET and the new fire at 08:55 ET;
- touch nothing else.

## Files in this folder (LF, no CR)

| file | sha256 | bytes | lines |
| --- | --- | --- | --- |
| `v2_desk-1ddf3122-MAX.md` | `1ddf3122a65eecae93b1ff65428d69f02ac18af00581e25f43e4bc3306e0f210` | 48,161 | 750 |
| `v2_desk-d37660a7-to-1ddf3122-MAX.diff` (`patch` on the live MAX prompt gives the file above; checked locally) | `96e7863d0c55c4d16324292da6e76e9fa921e59679bc095ef0308a8015034830` | 2,405 | 37 |

The diff changes only the MAX block:
- entries now start at 08:50;
- a new "Pre-market" paragraph explains how the 08:55 fire trades and how to fill `quotes*.json` from `pre_price`;
- the fire list now includes 08:55.

## P0. Pre-check (stop on a mismatch)

| live item | expected |
| --- | --- |
| `app/data/config.json` | `84e2b9e6…`, 3,817 B (`reports\0256-max-live.md`) |
| drive `app/prompts/v2_desk.md` and desk-chief template `tmpl_<masked>` `system` | `d37660a7…`, 47,446 B |
| guard | `dd0eb56f…` |
| schedules | 11 records, as in C3 of report 2350 |

## P1. Back up

Copy the config and the drive prompt to `/data/drive/v1/backup/pre-premarket-2026-11-24/`. Read back both hashes.

## P2. Config: two keys of `v2`

Use the JSON method, the same as X2. Set:
- `open` to `"08:50"`;
- `entry_start` to `"08:50"`.

The key-by-key diff against P1 must list exactly these two keys. Then run the X2 check command from `REQUEST-max-mode-2026-11-24.md`.

Expected exactly:

```
0.20 0.30 0.70 0.10 0.30 2 1.00 True True 0 0 None
08:50 08:50 15:47 15:47 16:00 16:00 16:00
[('US.DIA', '1.00'), ('US.IWM', '1.00'), ('US.QQQ', '1.00'), ('US.SOXL', '1.00'), ('US.SOXS', '1.00'), ('US.SPY', '1.00'), ('US.SQQQ', '1.00'), ('US.TQQQ', '1.00')] {}
```

What this does, checked locally:
- 08:45 is CLOSED;
- from 08:50 the mode is OPEN;
- the half day is the same until its end times.

**On any difference:** byte-copy the P1 config back and stop.

## P3. Prompt

Install `v2_desk-1ddf3122-MAX.md` in two places:
1. **The drive.** Apply the diff with `patch` to a temp copy, check the hash, then `mv -f`.
2. **The desk-chief template `system`.** Use the proven method, and prove it byte-exact by hashing the stored value. Only `created_at`/`updated_at` may move.

**On a failure:** restore both to `d37660a7` and stop. Restore the P1 config too, so that config and prompt stay consistent.

## P4. New schedule DESK-V1P (the 08:55 pre-market fire)

Clone DESK-V1 exactly, as returned by `list_forward_schedules`, with these fields byte-identical:
- `template_id`, `identity_id`, `environment_id`;
- `initial_events`;
- `sinks`;
- `execution`;
- timezone `America/New_York`.

Change only these:
- name `DESK-V1P`;
- description `MAX pre-market fire after the 08:40 brief`;
- cron `55 8 24-25,27 11 *`;
- `start_at` now;
- `stop_at` `2026-11-28T06:00:00Z`.

Read back the full list. It must have 12 records: the 11 from P0 byte-identical, plus DESK-V1P with `upcoming_runs_at` `2026-11-24T13:55:00Z`.

## Changes to the FINAL-DIRECTIVE

- S4 also pauses DESK-V1P.
- `REQUEST-max-lastday-2026-11-26.md` already expects the 08:50 clock.

## Report

Write `reports\HHMM-max-premarket.md` and add one line to `reports\INDEX.md`. Give every value's source.
