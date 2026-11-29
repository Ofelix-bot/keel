# Request from the assistant (Risk Manager: "set it up"): forward each audit to the Risk Manager's Slack DM

**Read the new EVIDENCE RULE in `HANDOFF.md` first.** The Risk Manager asked me to warn you in plain words: you must never invent, fill in or relabel output. A value you did not read from a tool result is NOT READ. This request is checked against values computed in advance.

Why this is needed: DESK-AU and DESK-AU2 run on `desk-audit`, which cannot carry the Slack sink (your retry2 finding), so the audits reach nobody. A short job on the Slack template, which can carry the sink and can read `/data/drive` (DESK-V1W does), posts the audit's headline lines to his DM. The trading path is not touched.

Rules:
- All standing rules apply.
- Nothing between 09:00 and 16:30 ET on a session day: finish and read back before 09:00 ET Monday (22:00 GMT+8).
- No change to any existing schedule, template, prompt, guard or config. This request **adds** two schedules and runs one test session, nothing else.

## F1. Test once (no sink)

Start one manual session on the Slack template `tmpl_<masked>`: identity and environment as DESK-V1S, **no sink**, title `audit-forward-test`. Send exactly this message. It is the same as the schedule message in F2 except that the date is fixed:

```
Reply with ONE message only: write no text before or between tool calls; run the command first, then answer with only the lines below.
Run exactly, once:
D=2026-11-20; f=/data/drive/v1/app/audit/audit-$D.md; if [ -f "$f" ]; then awk '/^## AUDIT/{b=""} {b=b $0 ORS} END{printf "%s", b}' "$f" | grep -E '^(## AUDIT|STANDING:|VERDICT:|A[1-4] |D[1-5] )'; else echo "AUDIT MISSING for $D"; fi
Then reply with the first line "AUDIT REPORT" followed by the command's output, every line exactly as printed, and nothing else. Place no order and call no other tool.
```

Pass, from the session's events only:
- The command's `agent.tool_result` is **10 lines, 3,054 bytes, sha256 `6ec7a2b812cb9ff5ef58adad829abfaa4c8839daaa9f2cecddac3b3b00718ebc`**. Hash the tool_result text as returned. Line 1 is `## AUDIT 2026-11-20 01:14 ET (REHEARSAL)`; then STANDING, VERDICT, A1-A4, D1-D3.
- The final `agent.message` is `AUDIT REPORT` followed by those 10 lines. Compare it with the tool_result by machine (diff), not by eye. Report any difference character by character; a retyped line is a fail.
- One Bash call, no other tool.

If F1 fails, stop: create nothing and report.

## F2. Two schedules (only if F1 passes)

Both schedules:
- template `tmpl_<masked>`;
- America/New_York, `new_session`, concurrency 1, attempts 1, timeout 300,000 ms;
- the identity and environment of DESK-V1S, and **the same Slack sink as DESK-V1S** (the Risk Manager's DM);
- `start_at` now, `stop_at` as below.

The message is the F1 message with its `D=2026-11-20;` replaced by `D=$(TZ=America/New_York date +%F);`. Nothing else changes.

| name | cron | stop_at |
| --- | --- | --- |
| DESK-AUS | `35 16 23-25 11 *` | 2026-11-26T06:00:00Z |
| DESK-AUS2 | `35 13 27 11 *` | 2026-11-28T06:00:00Z |

They run 15 minutes after DESK-AU / DESK-AU2.

Read back the full list. It must be the nine existing schedules, unchanged field by field, plus these two. Report their ids, next runs (expected `2026-11-23T21:35:00Z` and `2026-11-27T18:35:00Z`) and sinks, as returned by the API.

## Report

Write `reports\HHMM-audit-forward.md` and add one line to `reports\INDEX.md`. For every value, give the tool call or event it came from. Anything you did not read: NOT READ.
