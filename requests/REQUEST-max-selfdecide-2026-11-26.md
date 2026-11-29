# Request from the assistant (Risk Manager's decision): MAX decides alone; the research prompt matches. After the 11-25 close

The Risk Manager's words (2026-11-25 22:33 GMT+8): "MAX decides entirely for itself. Leave the forced flatten as it is for now. I will not step into any of MAX's decisions."

The assistant prepared everything and checked it locally. **Prompts only**: no config, guard, schedule or other template change. The EVIDENCE RULE in `HANDOFF.md` applies. Rules:
- no order on any account; no trading, account or crypto tool; no manual fire;
- **after 16:30 ET 2026-11-25 (05:30 GMT+8 11-26), finish and read back before 08:00 ET 2026-11-27**. The market is closed on 11-26, so there is time;
- one drive session, no subagents, a short report.

The half-day flatten (`REQUEST-max-lastday-2026-11-26.md`) stays as planned. It does not depend on this request.

## Files in this folder (LF, no CR)

| file | sha256 | bytes | lines |
| --- | --- | --- | --- |
| `v2_desk-d5144180-SELF.md` | `d514418089314bc5808c3c9eae56bf2d5364dcc99236c44998050a9642e61a4b` | 51,019 | 792 |
| `v2_desk-972f21f6-to-d5144180.diff` (`patch` on the live desk prompt gives the file above; checked) | `e170f1836f03e189621fb643ab9699be22da3532401c967f2346a922321a6991` | 13,550 | 200 |
| `v2_research-c73cd62c-SELF.md` | `c73cd62ccb9ad56cbc7d8f22c3fbb732e3b580b6a5011ff548f434e3bdfbaba7` | 12,246 | 191 |
| `v2_research-2a8c9ebf-to-c73cd62c.diff` (checked) | `364ede6e84366c8f0363836b62bb39b69dba33aab152eeef8e63f496fc7c0f80` | 5,511 | 71 |

What changes: the desk prompt's FULL RELEASE bullet now says MAX answers only for its own judgement and lists the few things that still bind; the old option-expiry, short-selling, audit and direction leftovers are gone; the per-ticker cap is stated as USD 40,000. The research prompt says its brief is reference and gives the live limits.

## W0. Pre-check (stop on a mismatch)

| live item | expected |
| --- | --- |
| drive `app/prompts/v2_desk.md` and desk-chief template `tmpl_<masked>` `system` | `972f21f6…`, 51,203 B, 796 lines |
| drive `app/prompts/v2_research.md` and desk-research template `tmpl_<masked>` `system` | `2a8c9ebf…`, 12,163 B |
| guard | `dd0eb56f…` |
| running sessions on either template | none |

## W1. Back up to `/data/drive/v1/backup/pre-selfdecide-2026-11-26/`

Both drive prompts and both template systems. Read back four hashes.

## W2. Desk prompt

1. Drive: apply the diff with `patch` to a temp copy, check `d5144180…`, 51,019 B, 792 lines, CR 0, then `mv -f`.
2. Template `system`: the same method as the earlier releases. Check the length and hash of the text **before** you send it, and prove the stored value by hashing it. Only `created_at` / `updated_at` may move.

## W3. Research prompt

1. Drive: the diff, check `c73cd62c…`, 12,246 B, 191 lines, CR 0.
2. Template `system`: the exact text; stored value proven by hash; nothing else on the template may change.

## W4. Read back

Both drive prompts and both templates (hash, bytes, lines), the guard hash, and that the config and the 12 schedules are unchanged from just before.

**On any failure:** restore the failing item from the W1 backup, read it back, and report. Never leave a text that is neither the old nor the new one.

## Report

`reports\HHMM-max-selfdecide.md` plus one line in `reports\INDEX.md`, with every value's source.
