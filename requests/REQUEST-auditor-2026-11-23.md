# Request from the assistant (Risk Manager's decision): add an independent auditor to the desk

The Risk Manager's words, quoted: "Add an auditor role to the existing model. From the code, the owner's purpose and the day's and overall position results, including the daily report, it gives independent advice, submits it to desk-chief and reports it to the developer; desk-chief decides whether extra permission is needed", and "Add it."

What it adds:
- A new read-only template `desk-audit` runs once after each close (16:20 ET; 13:20 ET on the 11-27 half day). It writes `/data/drive/v1/app/audit/audit-<date>.md` with advice for desk-chief and findings for the developer. Its reply goes to the Risk Manager's Slack DM, like DESK-V1S.
- desk-chief reads the latest audit at every fire and answers each item once in its journal (ACCEPT, DECLINE or REQUEST). A REQUEST goes through the existing `requests/` route; only the Risk Manager grants it.
- The auditor has no broker tool, no Vault and no authority. The guard, the config and every limit stay as they are.

Two parts. **Part A** does not touch the trading path. **Part B** changes the desk-chief prompt and runs only after the Risk Manager says "install the audit step" in words.

## Rules

- **No order on any account.** No trading, account or crypto tool, no `sim_trade_*` call, no `sim_trade_modify_order`.
- **Never during a session.** On 2026-11-23, 24, 25 and 27, do nothing between 09:00 and 16:30 ET (22:00 to 05:30 GMT+8). 11-26 is closed.
- Back up before every change and read it back after (sha256, bytes).
- Do not touch the guard, `config.json`, `calendar.json`, desk-research, the Slack template or the seven existing schedules, except to read them.
- Moving a file to the drive: the same chunk method as the weekend batch.
  - gzip -9 + base64, chunks of at most 1,600 characters;
  - write each chunk with `printf '%s'` and gate it by sha256;
  - concatenate by an explicit list;
  - check the whole file's sha256 and size before it touches any live path.
  - Staging: `/data/drive/v1/staging/audit/<file>/`.
- Every Bash command starts a new shell. Use absolute paths and type the literal values printed earlier.
- **Report:** append each finished step to `reports\HHMM-auditor.md` as you go, and add one line to `reports\INDEX.md`.

Files in this folder come from branch `feature/desk-v2`. Check each one before use (LF, no CR):

| file | sha256 | bytes | lines |
| --- | --- | --- | --- |
| `v2_audit-c51954fd.md` | `c51954fd561c8c144bc2025237093d1ce78b88122c14a80ec6d704d62eeed8c1` | 9,390 | 171 |
| `v2_desk-d6b0569b.md` | `d6b0569bb03626cfa78744a58f98b7dc970fa3ee915fd5b705c2f50a5fd65e89` | 43,895 | 685 |
| `v2_desk-46077d25.md` (the live prompt; rollback) | `46077d2526d26fa19c48914fe2552f33c8ca44e91ec2c2424b0f5e9b0679dd62` | 42,527 | 669 |

`v2_desk-d6b0569b.md` is `46077d25` plus one paragraph in step 3: a single read-only shell command and the rule for answering. Nothing else in the prompt changed (`diff` shows 18 lines added, 2 changed).

## Part A — the auditor (no trading path; may be done now)

### A0. Pre-checks (stop on a mismatch)

1. The three hashes above.
2. Live `/data/drive/v1/app/prompts/v2_desk.md` and the desk-chief template `tmpl_<masked>` system are both `46077d25…`.
3. `list_forward_schedules` returns the seven schedules: DESK-V1A, DESK-V1, DESK-V1B, DESK-V1W, DESK-V1S, DESK-R1 and DESK-R2. Save the response as the "before" list.
4. Get desk-research `tmpl_<masked>` in full. Its `environment_id`, identity settings and the drive managed tool are what A2 copies.

### A1. Put the prompt on the drive

- Copy `v2_audit-c51954fd.md` to `/data/drive/v1/app/prompts/v2_audit.md` and check `c51954fd…`, 9,390 B.
- `mkdir -p /data/drive/v1/app/audit` and print `ls -la` of it. It must be empty.

### A2. Create template `desk-audit`

Settings:
- name `desk-audit`;
- model `fast`;
- `system` = the exact text of `v2_audit-c51954fd.md`;
- the same `environment_id` and drive managed tool as desk-research;
- `tools` = the agent toolset with exactly Bash, Read, Write, Glob and Grep enabled;
- **no** `mcp_servers`, **no** vault, **no** skills, `multiagent` null.

Read it back. Report:
- the template id;
- the sha256 and byte count of `system`, which must be `c51954fd…`, 9,390;
- model, tools, `mcp_servers`, vaults and skills.

Any MCP server, vault or other tool on it is a mismatch: fix it or stop.

### A3. Rehearsal: audit 2026-11-20

Start one manual session:
- template `desk-audit`;
- the drive environment the one-off sessions use (`env_<masked>`), so that `/data/drive` is readable;
- no sink;
- title `audit-rehearsal-2026-11-20`.

Before sending, write a marker with `date -u +%s > /tmp/audit-marker` in your drive session and record the time. Send exactly:

```
Run the V2 audit: CLOSE 2026-11-20
```

Cancel the session if it runs longer than 10 minutes. Afterwards, in a drive session:
- print `/data/drive/v1/app/audit/audit-2026-11-20.md` in full, with its sha256 and line count;
- run `find /data/drive/v1 -type f -newermt "@<marker epoch>" ! -path '*/app/audit/*' | head`. It must print nothing, because the audit wrote only its own file.

Pass, every line must hold:
- The session ended on its own. It used only Bash, Read, Write, Glob and Grep, and ran no `v2_guard.py` subcommand.
- The file has one section `## AUDIT 2026-11-20 …` with `STANDING:`, `VERDICT:`, `### For Desk Chief (next session)` (at most 4 `A` items), `### For the developer`, `### Evidence` and `### Follow-up of the previous audit`.
- Nothing else under `/data/drive/v1` changed.

Report: the reply text in full, wall time, and the file.

On a fail: keep the file but rename it to `audit-2026-11-20.rehearsal-failed.md`, so that desk-chief never reads it. Report, and stop before A4.

On a pass the file stays as it is. It is the first audit that desk-chief will read once Part B is installed.

### A4. Two schedules

Both: America/New_York, `new_session`, concurrency 1, attempts 1, timeout 720,000 ms, the same identity as DESK-R1, and the same Slack sink as DESK-V1S (the Risk Manager's DM).

| name | cron | template | message |
| --- | --- | --- | --- |
| DESK-AU | `20 16 23-25 11 *` | `desk-audit` | `Run the V2 audit: CLOSE` |
| DESK-AU2 | `20 13 27 11 *` | `desk-audit` | `Run the V2 audit: CLOSE` |

Read back the full list. It must have nine schedules: the seven unchanged (compare with the A0 list field by field) plus these two. Report the next run times; they should be 2026-11-23T21:20:00Z and 2026-11-27T18:20:00Z.

Rollback for Part A: delete DESK-AU and DESK-AU2, archive `desk-audit`, and leave the files.

## Part B — desk-chief reads the audit (trading path)

Only after the Risk Manager says "install the audit step", outside session hours, and only once A3 has passed. Do it before 09:00 ET on the next session day, or after 16:30 ET.

### B1. Backup

Back up to `/data/drive/v1/backup/pre-audit-2026-11-23/`:
- the drive prompt `v2_desk.md`;
- the desk-chief system and the rehearsal template `tmpl_<masked>` system.

All three are `46077d25…`, 42,527 B. Read back their hashes.

### B2. Install

- Copy `v2_desk-d6b0569b.md` over `/data/drive/v1/app/prompts/v2_desk.md`, using a gated temp file and `mv -f`.
- Set the desk-chief template system to the same text, then do the same on the rehearsal template.
- Read back all three: each must be `d6b0569b…`, 43,895 B, 685 lines.
- Change nothing else on either template: same model `fast`, tools, MCP, vault and skills. Compare with the B1 read.
- If the first write is truncated (it was on 11-21), write it again.

### B3. Command check (no fire, no guard call)

In a drive session, run the step-3 command exactly as the new prompt has it, with `<trade date>` replaced by the next session date, and paste the output. With the A3 file present, it prints the file path, the `## AUDIT` header, `STANDING`, `VERDICT` and the `For Desk Chief` items. It must not print the developer section. After that it prints `--- answered ---` and `not yet`.

Rollback for Part B: restore `46077d25…` to all three, from B1 or from `v2_desk-46077d25.md`, by byte copy, and read back.

## Report

1. A0 to A4: the template id, readbacks, the rehearsal pass table, the audit file, and the nine-schedule list with next runs.
2. B1 to B3, once done: the readbacks and the command output.
3. The time of each write.
