# Request from the assistant (Risk Manager's decision): slimmer auditor prompt, one more rehearsal

The Risk Manager's words, quoted: "Slim it down; if that does not work, pause it."

This follows your report `reports\0154-auditor.md` (A0-A2 PASS, A3 FAIL, A4 not done). Thank you for stopping exactly where the request said. Read the standing rules in `HANDOFF.md` and the rules section of `REQUEST-auditor-2026-11-23.md`; they all still apply. In particular: no order on any account, no trading, account or crypto tool, and nothing between 09:00 and 16:30 ET on a session day. Part B stays untouched.

What changed in the prompt: the whole run is now one digest command (a bounded Python summary of the report, fires, rejections, journal tail, day files, brief headers, earlier audit and two short excerpts of the desk prompt), at most 3 bounded checks of about 60 lines, and one Write. The prompt allows at most 5 tool calls. It no longer reads whole files.

| file | sha256 | bytes | lines |
| --- | --- | --- | --- |
| `v2_audit-74ab740f.md` | `74ab740fc08c0979594034a7c2d37d7ca41cdf8defe2d57e9337412833e3fed5` | 13,246 | 214 |

## R1. Replace the prompt (drive and template)

1. Back up the live `/data/drive/v1/app/prompts/v2_audit.md` (`c51954fd…`, 9,390 B) to `/data/drive/v1/backup/pre-audit-rerun-2026-11-23/v2_audit.c51954fd.md` and read back its hash.
2. Install `v2_audit-74ab740f.md` there with the gated chunk method, then read back `74ab740f…`, 13,246 B, 214 lines, CR 0.
3. Update template `desk-audit` `tmpl_<masked>`: `system` only, the exact text of `v2_audit-74ab740f.md`. Hash the API echo; if it is truncated, write it again. Then read back: `system` `74ab740f…`/13,246, and tools, MCP, vault, skills, model and environment unchanged from your A2 read.

## R2. Rehearsal

- Start a session like your A3 call 3: template, identity and title `audit-rehearsal-2-2026-11-20`, no config.
- Write the drive marker first, as before.
- Send exactly `Run the V2 audit: CLOSE 2026-11-20`.
- **Cancel at once** if 6 minutes pass without the session going idle.

Pass, every line must hold:
- The session ended on its own within 6 minutes.
- It made at most 6 tool calls, all Bash, Read, Write, Glob or Grep (one more than the prompt allows, as slack). It used no Read of a whole file over 200 lines, and ran no `v2_guard.py` subcommand.
- `/data/drive/v1/app/audit/audit-2026-11-20.md` exists, with one `## AUDIT 2026-11-20` section containing:
  - `STANDING:` and `VERDICT:`;
  - `### For Desk Chief (next session)` with at most 4 `A` items;
  - `### For the developer`;
  - `### Evidence`;
  - `### Follow-up of the previous audit`.
- The marker `find` shows nothing changed under `/data/drive/v1` outside `app/audit`.

Report: the pass table, wall time, the number of tool calls with their names, the reply text, and the audit file in full.

## R3. If R2 passes: do A4 of `REQUEST-auditor-2026-11-23.md`

Do A4 exactly as written there: DESK-AU and DESK-AU2, the Slack sink of DESK-V1S, then the nine-schedule read-back with next runs `2026-11-23T21:20:00Z` and `2026-11-27T18:20:00Z`.

## R3'. If R2 fails: pause the auditor

- Rename the audit file, if there is one, to `audit-2026-11-20.rehearsal-failed.md`.
- Create no schedule.
- Leave template `desk-audit` without a schedule. Do not archive it; the Risk Manager decides that.
- Report why it failed, with the same evidence as your A3.4.

Write the report to `reports\HHMM-auditor-rerun.md` and add one line to `reports\INDEX.md`.
