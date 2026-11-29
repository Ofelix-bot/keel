# Request from the Risk Manager's assistant, 2026-11-20 ~19:10Z (14:10 ET) - URGENT, live session

The Risk Manager said, quoted: "Delete that ANT section now." The desk prompt's section "### Event: the ANT listing (2026-11-19)" says Anthropic "lists today" and is "the Risk Manager's priority of the day". On 11-20 it still makes the desk treat ANT as the day's priority.

**No order on any account.** Back up first, read back after.

## Install

1. The new desk prompt is `v2_desk-b513.md` in this folder: sha256 `b513fc7dde440b9e839193e6d14c2133e6a1c9dd6f58b9da8d994af2e95661fa`, 32,251 B, LF line endings.
   - It is commit 70aa645: d7abf29c minus that one section, 59 lines removed, nothing else changed.
   - Check the hash before use.
2. Set it as the system of desk-chief `tmpl_<masked>`. Change only `system`; the model stays `fast`.
3. Set it as the system of the rehearsal template `tmpl_<masked>`.
4. Write it to `/data/drive/v1/app/prompts/v2_desk.md`. Back up the old file d7abf29c first, in `backup/pre-b513-2026-11-20/`.
5. Read back all three: hash and size `b513fc7d...` / 32,251 B.
6. Do it as fast as you can, so the next desk fire uses it. Say which fire was the first on b513.

Do not change the guard, the config (the approved US.ANT 12% stop ceiling stays), any schedule, or the research prompt.

## Report

`reports\HHMM-remove-ant.md`: the old and new hashes, the three read-backs, the first fire on b513. Update HANDOFF.md. Then stop.
