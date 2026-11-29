# Request from the assistant (Risk Manager's decision): put the desk on MAX mode before the 11-24 open

The Risk Manager's words (2026-11-24, morning GMT+8): "Isolate the existing model. Write a risk-seeking investor model, MAX, that goes for the largest possible profit … anything is allowed, including holding overnight, buying ahead of the open, leverage and shorting. Write it locally, then swap it in for the existing model on the cloud. You do every step before that; leave only the final deployment to Qoder", then "It has to go live today." and "Start."

**The assistant has done all the preparation.** Every value below was computed locally on the live guard `dd0eb56f…`. Your job is only the deployment: back up, write, read back, rehearse.

The middle version stays on the drive as the isolated fallback. **No guard code changes.**

## Rules

- The **EVIDENCE RULE in `HANDOFF.md`** applies to every value you report. A value you did not read from a tool result is NOT READ. Never retype, fill in or relabel output.
- No order on any account. No trading, account or crypto tool.
- **Finish and read back before 08:30 ET 2026-11-24 (21:30 GMT+8).** The first desk fire is 09:42 ET.
- One drive session plus one rehearsal session. No subagents.
- Touch nothing else:
  - no schedule changes;
  - no research or audit prompt changes;
  - no changes to any field of any template other than desk-chief `system`.

## Files in this folder (LF, no CR)

| file | sha256 | bytes | lines |
| --- | --- | --- | --- |
| `v2_desk-d37660a7-MAX.md` (the new desk prompt) | `d37660a7e182e1ec8486e9bbae23a9cf0de98b60ce64fb56969ba9ecffbf4cbf` | 47,446 | 739 |
| `v2_desk-d8d927cc-to-d37660a7-MAX.diff` (`patch` on the middle prompt gives the file above; checked locally) | `9117b57095c51161e917e4187d873a2538f250d3d6d8cd36d0bdc028ce5f2118` | 3,981 | 65 |
| `max-config-keys-2026-11-24.json` (the 20 `v2` keys to set) | `3e00f3c4d91ff046e21c49443c19f848f67ca43f0282e9b98ca634b59796a3f5` | 784 | |
| rollback: `v2_desk-d8d927cc.md` | `d8d927cc…` | 43,996 | 685 |

The prompt change is a single insertion: the "MAX MODE" block right after `## Purpose`. Nothing else in the prompt changes.

## X0. Pre-check (stop on any mismatch)

| live item | expected |
| --- | --- |
| `app/data/config.json` | `4d87e637…`, 3,639 B |
| drive `app/prompts/v2_desk.md` | `d8d927cc…`, 43,996 B, 685 lines |
| desk-chief template `tmpl_<masked>` `system` | `d8d927cc…`, 43,996 B |
| guard `app/scripts/v2_guard.py` | `dd0eb56f…` |
| `list_sessions(statuses=[running])` on desk-chief | empty |

## X1. Back up to `/data/drive/v1/backup/pre-max-2026-11-24/`

Save these three:
- `config.json`;
- `v2_desk.md`;
- the desk-chief template `system`, as `desk-chief-system.md`.

Read back all three hashes. They must be `4d87e637` / `d8d927cc` / `d8d927cc`.

## X2. Config: set the 20 keys of the `v2` block, nothing else

Use the JSON method from the weekend batch:
1. Load the live config.
2. For each key in `max-config-keys-2026-11-24.json`, set `v2[key]` to its value. Replace the whole value for the two objects, `etf_weight_overrides` and `stock_stop_overrides`. Add a key if it is absent.
3. Dump to a temp file with `indent=2, ensure_ascii=False` plus a final newline.
4. `json.load` the temp file, then `mv -f` it into place.

Never edit the file as text.

The keys and values (the same as the json file):

| key | value |
| --- | --- |
| `day_stop_pct` | `"0.20"` |
| `protect_trigger_pct` | `"0"` |
| `day_gain_lock_pct` | `"0"` |
| `margin_enabled` | `true` |
| `max_long_exposure_pct` | `"2"` |
| `short_enabled` | `true` |
| `max_short_exposure_pct` | `"1.00"` |
| `option_premium_per_trade_pct` | `"0.10"` |
| `option_premium_total_pct` | `"0.30"` |
| `stock_stop_pct` | `"0.30"` |
| `option_stop_pct` | `"0.70"` |
| `stock_stop_overrides` | `{}` |
| `etf_weight_overrides` | US.SPY, US.QQQ, US.IWM, US.DIA, US.TQQQ, US.SQQQ, US.SOXL, US.SOXS, each `"1.00"` |
| `open` | `"09:30"` |
| `entry_start` | `"09:35"` |
| `entry_end` | `"15:47"` |
| `zero_dte_flatten` | `"15:47"` |
| `flatten` | `"16:00"` |
| `flatten_retry` | `"16:00"` |
| `close` | `"16:00"` |

Read back:
- The new sha256 and bytes.
- A key-by-key diff against the backup. Every key it lists must be one of the 20 above; a key already at its value does not show. Everything outside `v2` must be deep-equal.

Then run exactly:

```
cd /data/drive/v1/app && python3 -c "import sys; sys.path.insert(0,'scripts'); import v2_guard as g; s=g.load_settings('data/config.json'); print(s['day_stop_pct'], s['stock_stop_pct'], s['option_stop_pct'], s['option_premium_per_trade_pct'], s['option_premium_total_pct'], s['max_long_exposure_pct'], s['max_short_exposure_pct'], s['margin_enabled'], s['short_enabled'], s['protect_trigger_pct'], s['day_gain_lock_pct'], s['config_problem']); print(*(s[k] for k in g._CLOCK_KEYS)); print(sorted((k,str(v)) for k,v in s['etf_weight_overrides'].items()), s['stock_stop_overrides'])"
```

Expected exactly (computed locally on the live guard):

```
0.20 0.30 0.70 0.10 0.30 2 1.00 True True 0 0 None
09:30 09:35 15:47 15:47 16:00 16:00 16:00
[('US.DIA', '1.00'), ('US.IWM', '1.00'), ('US.QQQ', '1.00'), ('US.SOXL', '1.00'), ('US.SOXS', '1.00'), ('US.SPY', '1.00'), ('US.SQQQ', '1.00'), ('US.TQQQ', '1.00')] {}
```

Compare by machine. **On any difference:** byte-copy the backup `config.json` back, read back `4d87e637`, and stop.

What this does, so you can check it: on a full day the 15:32 fire is still OPEN, 15:47 is MANAGE_ONLY, 16:00 is CLOSED, and FLATTEN never comes. Positions stay overnight.

## X3. Desk prompt

Install `v2_desk-d37660a7-MAX.md` in two places:
1. **The drive `app/prompts/v2_desk.md`.** Apply the diff with `patch` to a temp copy of the live file, check sha256 `d37660a7…`, 47,446 B, 739 lines, CR 0, then `mv -f`.
2. **The desk-chief template `system`.** Use the method that worked for the extreme tier and the S1 revert: rebuild from verified pieces, and prove it byte-exact by hashing the value the API stored.

Nothing else on the template may change: compare every non-`system` field with the X0 read (only `created_at`/`updated_at` may move).

**On any failure:** restore both from the X1 backups and read back `d8d927cc`.

## X4. Rehearsal `state` (dry, no order)

Run one rehearsal `begin` and `state`, exactly as in the margin-middle request M4:
- template `tmpl_<masked>`;
- captures copied from `runs/2026-11-20/1532/captures`.

The run is a rehearsal and dry: it places nothing and writes no live state. Leave the rehearsal template's `system` as it is: `state` is guard output, so it reads the live config.

Paste the raw `MODE`/clock, `MARGIN`, `LIMITS` and `BACKSTOPS` lines from the tool result. Pass if:
- `BACKSTOPS` contains `day stop at -20.0%`, `stock stop at most -30.0%` and `option stop at most -70%`;
- `LIMITS` contains `US.TQQQ 100%`;
- there is no `CONFIG_UNREADABLE` and no `GuardError`.

**On a fail:** roll back everything (config, drive prompt, template system) from the X1 backups, read back, and report.

## Changes to the FINAL-DIRECTIVE

- **S3 (11-26, the closed day) now has one more step.** Do `REQUEST-max-lastday-2026-11-26.md`: put the half-day flatten back for 11-27.
- **S4** pauses DESK-V1C too.
- **Rollback to the middle version** at any time: byte-copy the three X1 backups back.

## Report

Write `reports\HHMM-max-live.md` and add one line to `reports\INDEX.md`. Give every value's source.
