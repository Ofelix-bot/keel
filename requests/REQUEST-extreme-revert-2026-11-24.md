# Request from the assistant (Risk Manager's decision): revert the extreme tier to the middle version after the 11-23 session

The extreme tier was the Risk Manager's grant **for 2026-11-23 only**: "Let it run free today". He then said "From here on, just keep everything fully automatic" before going to rest. So, after the 11-23 close, put the desk back on the **middle version**, which was his standing choice ("I want the middle one"). He can raise it again after the morning reflection.

The EVIDENCE RULE in `HANDOFF.md` applies. Rules:
- no order on any account; no trading, account or crypto tool;
- do it **after 16:30 ET 2026-11-23** and finish before 09:00 ET 2026-11-24 (22:00 GMT+8);
- touch nothing else.

## R1. Check what is live

The extreme deployment was in `reports\HHMM-extreme-live.md`. Hash these three:
- the live config;
- desk-chief template `tmpl_<masked>` `system`;
- the drive `app/prompts/v2_desk.md`.

**If the extreme tier never went live, or was already rolled back** (config `4d87e637…`, prompt `d8d927cc…`), change nothing: report that and stop.

## R2. Config back to the middle version

Byte-copy `/data/drive/v1/backup/pre-extreme-2026-11-23/config.json` back over the live config:
1. `cp` to a temp file next to the live config;
2. check its sha256 equals the backup's;
3. `mv -f` it into place.

Read back: it must be **`4d87e637…`**, 3,639 B (the middle version: margin 1.5x, ETF caps 1.00, day stop 0.03, stock stop 0.05, options 0.05/0.10, shorts 1.00). Then run exactly:

```
cd /data/drive/v1/app && python3 -c "import sys; sys.path.insert(0,'scripts'); import v2_guard as g; s=g.load_settings('data/config.json'); print(s['day_stop_pct'], s['stock_stop_pct'], s['option_premium_per_trade_pct'], s['option_premium_total_pct'], s['max_long_exposure_pct'], s['max_short_exposure_pct'], s['margin_enabled'], s['config_problem'])"
```

Expected exactly: `0.03 0.05 0.05 0.10 1.5 1.00 True None`

If the backup's hash is not `4d87e637…`, stop and report; do not improvise.

## R3. Prompt back to the middle version

- desk-chief template `system`: the exact text of `v2_desk-d8d927cc.md`.
- drive `app/prompts/v2_desk.md`: the same text. The backup is `backup/pre-extreme-2026-11-23/`; the reverse of `v2_desk-d8d927cc-to-0607e182.diff` gives the same result.

Read both back as `d8d927ccc63e50899116fd3e5f2313dd62b5edd285f7f4274ed462ce7668e9c5`, 43,996 B, 685 lines. Nothing else on the template may change.

## Report

Write `reports\HHMM-extreme-revert.md` and add one line to `reports\INDEX.md`, with every value's source.
