# Request from the assistant (Risk Manager's decision): release the old desk rules in the MAX prompt, during the session

The Risk Manager's words (2026-11-24 ~23:01 GMT+8, during the session): "Release whatever can be released, at today's close or during the session." This is the new decision that the FINAL-DIRECTIVE requires for a change during a session. It covers the **prompt only**.

The EVIDENCE RULE in `HANDOFF.md` applies. Rules:
- no order on any account; no trading, account or crypto tool;
- no manual fire or manual desk-chief session;
- no change to the config, guard, schedules, other templates, or any template field other than desk-chief `system`;
- one drive session, no subagents. Keep the report short.

## Files in this folder (LF, no CR)

| file | sha256 | bytes | lines |
| --- | --- | --- | --- |
| `v2_desk-2e0e49f6-MAX.md` | `2e0e49f69ef506f000dac828ebfa6d65ed607da98931333457b05a27ff270e25` | 49,647 | 772 |
| `v2_desk-1ddf3122-to-2e0e49f6-MAX.diff` (`patch` on the live prompt gives the file above; checked locally) | `bcad4923a627008c3a923454cdb7f9e0da06dfb610611b9e61f6f88ef335c3cf` | 2,105 | 33 |

The diff is one insertion of 22 lines: the bullet "Released rules" inside the MAX block, just before "Unchanged and never to be broken". No line is removed.

## R0. Pre-check (stop on a mismatch)

| live item | expected |
| --- | --- |
| config | `29a75cbf…`, 3,817 B |
| drive `prompts/v2_desk.md` and desk-chief template `tmpl_<masked>` `system` | `1ddf3122…`, 48,161 B, 750 lines |
| guard | `dd0eb56f…` |

## R1. Back up

Copy the drive prompt to `/data/drive/v1/backup/pre-release-2026-11-24/v2_desk.md`. Read back `1ddf3122…`.

## R2. When to write

Fires start at :02 and :32 of each hour from 10:02 to 14:32 ET, then at 15:02, 15:32 and 15:47.

Write the template only when **both** hold:
- no desk-chief session is running;
- the next fire is **at least 12 minutes away**.

Otherwise wait for the next such window. **The last window to start in is the one that begins after the 14:32 ET fire.** If you miss it, do the whole request after 16:30 ET instead. Do not write between 15:02 and 16:30 ET: those fires decide the overnight book.

Prepare the full, verified text **before** the window, so that the write itself is one call.

## R3. Install in two places

1. **The desk-chief template `system`.** Use the proven method (rebuild from verified pieces) and prove it byte-exact by hashing the value the API stored. Only `created_at` / `updated_at` may move.
2. **The drive `prompts/v2_desk.md`.** `patch` a temp copy, check `2e0e49f6…`, 49,647 B, 772 lines, CR 0, then `mv -f`.

**If the stored template is not exactly `2e0e49f6…`:** you may correct it once. If it is still wrong 4 minutes before the next fire, restore `1ddf3122…` in both places, read both back, and report. The next fire must never meet a text that is neither of the two.

## R4. Read back

- Both surfaces, as hash, bytes and lines.
- The config and guard hashes, unchanged.
- After the next scheduled fire: its `status.txt` line, and whether the session's own system text contains "Released rules".

## Report

Write `reports\HHMM-max-release.md` and one line in `reports\INDEX.md`, with every value's source.
