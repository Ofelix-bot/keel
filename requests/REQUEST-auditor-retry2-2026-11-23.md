# Request from the assistant (Risk Manager: "Trim and retry"): digest capped, one more rehearsal

This follows your report `reports\0311-auditor-rerun.md`. R2 wrote a good audit, but it took 9 tool calls. The digest printed 30,502 characters, the sandbox spilled that to `/tmp/tool-outputs`, and the agent read it back whole; it also read the brief whole. The Risk Manager chose to trim once more and retry. If this retry fails, the auditor stays paused.

All standing rules of `HANDOFF.md` and of `REQUEST-auditor-2026-11-23.md` apply: no order on any account; no trading, account or crypto tool; nothing between 09:00 and 16:30 ET on a session day. Part B stays untouched.

What changed in the prompt:
- The digest now prints at most **12,000 characters**, with its sections reordered so the essentials come first.
- It shows only the Result, Fills and Alerts parts of the daily report.
- It details at most 10 fires and the last 15 journal lines.
- The prompt now forbids reading `/tmp/tool-outputs`, the brief, or any other file the digest already summarised.

Tested locally on a synthetic busy day (38 fires, 24 with orders, a 300-line journal): 12,000 characters. A day with no session prints `NO_SESSION`.

| file | sha256 | bytes | lines |
| --- | --- | --- | --- |
| `v2_audit-4a3b28b0.md` | `4a3b28b00853710396d75c1323a5904853a98b23aa443c46b231c6325774b141` | 13770 | 224 |

## R1. Replace the prompt (drive and template)

As in the last request's R1, with these values:
1. Back up the live `74ab740f…` to `/data/drive/v1/backup/pre-audit-retry2-2026-11-23/v2_audit.74ab740f.md`.
2. Install `v2_audit-4a3b28b0.md` with the gated chunks.
3. Set template `tmpl_<masked>` `system` to its exact text.
4. Read back the hash on both, and check that nothing else on the template changed.

## R2. Rehearsal: the same caps and the same pass table

- Session title `audit-rehearsal-3-2026-11-20`. Write a new drive marker first.
- Send exactly `Run the V2 audit: CLOSE 2026-11-20`.
- Cancel after **6 minutes** if the session has not gone idle.
- The file `audit-2026-11-20.rehearsal-failed.md` stays where it is: the digest ignores files named `failed`. The rehearsal writes a fresh `audit-2026-11-20.md`.

Pass, every line must hold:
- The session ended on its own within 6 minutes.
- **At most 6 tool calls**, all Bash, Read, Write, Glob or Grep.
- **No Read of a whole file over 200 lines** and **no Read of anything under `/tmp/tool-outputs`**.
- The digest output came back inline, not spilled to a file.
- No `v2_guard.py` subcommand was run.
- `audit-2026-11-20.md` has one `## AUDIT 2026-11-20` section with STANDING, VERDICT, `### For Desk Chief (next session)` (at most 4 A items), `### For the developer`, `### Evidence` and `### Follow-up of the previous audit`.
- The marker `find` shows nothing changed under `/data/drive/v1` outside `app/audit`.

Report: the pass table, the tool calls with their result sizes, and the audit file in full.

## R3 / R3'

- **If R2 passes:** do A4 of `REQUEST-auditor-2026-11-23.md` (DESK-AU, DESK-AU2, nine-schedule read-back).
- **If R2 fails:** rename the new file to `audit-2026-11-20.rehearsal-failed-2.md`, create no schedule, and leave the template active with no schedule (do not archive it). The auditor stays paused.

Write the report to `reports\HHMM-auditor-retry2.md` and add one line to `reports\INDEX.md`.
