# Go-ahead from the Risk Manager: install Part B (desk-chief reads the audit)

The Risk Manager's words, quoted. He was asked "Install the audit step (Part B) before tonight's 22:00 cutoff?" and answered **"Install it"**. This is his "install the audit step".

Do **Part B of `REQUEST-auditor-2026-11-23.md`** (B1 backup, B2 install `v2_desk-d6b0569b.md`, B3 command check). Do B0 below first. All standing rules apply:
- no order on any account;
- no trading, account or crypto tool;
- **nothing between 09:00 and 16:30 ET**: finish and read back before 09:00 ET Monday (22:00 GMT+8). If B2 is not fully read back by 08:45 ET, roll it back as Part B says and report.

## B0. Move the failed rehearsal files out of the audit folder (do this first)

desk-chief's step-3 command reads the **last** file of `ls -1 /data/drive/v1/app/audit/audit-*.md`. Under the shell's sort, `audit-2026-11-20.rehearsal-failed.md` comes after `audit-2026-11-20.md`, so desk-chief would read the failed rehearsal instead of the good one.

1. `mkdir -p /data/drive/v1/backup/audit-rehearsals-2026-11-23/`.
2. `mv` every `/data/drive/v1/app/audit/*rehearsal-failed*` file there. Expected: one file, `audit-2026-11-20.rehearsal-failed.md`, 4,461 B, `1a9d643f…`.
3. Print `ls -la /data/drive/v1/app/audit/` and the hashes. Expected: only `audit-2026-11-20.md`, 4,271 B, `7c548a0d…`.
4. Print `ls -1 /data/drive/v1/app/audit/audit-*.md | tail -n 1`. It must print `audit-2026-11-20.md`.

## Then B1-B3 as written

| file | sha256 | bytes | lines |
| --- | --- | --- | --- |
| `v2_desk-d6b0569b.md` (new) | `d6b0569bb03626cfa78744a58f98b7dc970fa3ee915fd5b705c2f50a5fd65e89` | 43,895 | 685 |
| `v2_desk-46077d25.md` (live now; rollback) | `46077d2526d26fa19c48914fe2552f33c8ca44e91ec2c2424b0f5e9b0679dd62` | 42,527 | 669 |

Lessons from today's runs:
- **Write the template `system` the same way your retry2 R1.3 third send did**, then prove the stored text byte-exact by hash. The first two sends double-escaped quotes.
- If a write is truncated or mis-escaped, write it again.

The three places get the same text:
- the drive prompt `/data/drive/v1/app/prompts/v2_desk.md`;
- the desk-chief template `tmpl_<masked>` (`system` only);
- the rehearsal template `tmpl_<masked>` (`system` only).

Read all three back as `d6b0569b…` / 43,895 / 685 / CR 0. Nothing else on either template may change: compare model, tools, MCP, vault and skills with the B1 read.

B3: run the step-3 command exactly as the new prompt has it, with `<trade date>` = `2026-11-23`, in a drive session, and paste the output. It must show:
- the path `audit-2026-11-20.md`;
- the `## AUDIT` header, `STANDING`, `VERDICT` and the `For Desk Chief` items A1-A4;
- **no** developer section;
- then `--- answered ---` and `not yet`.

Rollback (Part B): byte-copy `46077d25…` back to all three places and read back.

Write the report to `reports\HHMM-auditor-partB.md` and add one line to `reports\INDEX.md`.
