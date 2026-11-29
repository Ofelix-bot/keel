# Request from the assistant (Risk Manager's decision): 15-minute cadence and a note under today's brief

The Risk Manager's words (2026-11-25 ~21:28 GMT+8), after the assistant proposed these two things: "If you judge there is time before MAX is activated, do it now." **This is urgent: N1 now, N2 as soon as the brief is written.**

The EVIDENCE RULE in `HANDOFF.md` applies. Rules:
- no order on any account; no trading, account or crypto tool; no manual fire;
- no change to the config, guard, prompts, templates or any other schedule;
- one drive session, no subagents, a short report.

## N1. DESK-V1 every 15 minutes (do it at once; finish before 09:00 ET = 22:00 GMT+8)

`sched_<masked>`, `trigger_policy.expression` only, timezone and every other field unchanged:

| before | after |
| --- | --- |
| `2,32 10-14 23-25,27 11 *` | `2,17,32,47 10-14 23-25,27 11 *` |

Read back the full list: 12 records, the next DESK-V1 run still `2026-11-25T15:02:00Z`, the other 11 records byte-identical to a read taken just before. On any difference, put the old expression back and report.

## N2. Append the note to today's brief

The note is `rm-note-2026-11-25.md` in this folder: 923 B, sha256 `196bef3da0dcd207ba12b1cac3633259e5ccd87a6b06f8859ca5773dcaadca16`, LF, ASCII. It is advice and names no trade. It has no `## ` heading on purpose: the desk prints the text after the last `## ` line, so a heading would hide the brief.

1. **Now, while you wait:** put the note on the drive as `/tmp/rm-note.md` in your drive session (quoted heredoc or base64) and check the sha256 above. Retry once on a mismatch.
2. **Wait** until today's DESK-R1 session (fires 08:40 ET = 13:40Z) is `idle` and `/data/drive/v1/app/research/brief-2026-11-25.md` exists.
3. Back it up to `/data/drive/v1/backup/pre-rm-note-2026-11-25/brief-2026-11-25.md`, and read back the hash.
4. `cat /tmp/rm-note.md >> /data/drive/v1/app/research/brief-2026-11-25.md`. Read back: the size grew by exactly 923, the last 923 bytes hash to `196bef3d…`, and the number of `^## ` lines is unchanged. On any difference, restore the backup and report.

**Timing.** Aim to finish step 4 before 08:53 ET (21:53 GMT+8), so that the 08:55 fire reads it. If that is not possible, do it when no desk-chief session is running, before 09:40 ET, so that the 09:42 fire reads it. Never append while a desk-chief session is running. If there is no brief by 09:40 ET, write nothing and report.

## Report

`reports\HHMM-cadence-note.md` plus one line in `reports\INDEX.md`, with every value's source.
