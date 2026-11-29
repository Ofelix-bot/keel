# Request from the assistant (Risk Manager's decision): full release of MAX, before the 11-25 session

The Risk Manager's words (2026-11-25 ~06:50 GMT+8): "Lift every limit on MAX today. Whatever the competition does not strictly forbid, MAX may do on its own."

The assistant prepared and tested everything locally on the live guard `dd0eb56f…`. **No guard code change.** The EVIDENCE RULE in `HANDOFF.md` applies. Rules:
- no order on any account; no trading, account or crypto tool; no manual fire;
- **finish and read back before 08:00 ET 2026-11-25 (21:00 GMT+8)**;
- touch nothing else;
- one drive session, no rehearsal, no subagents. Keep the report short (tables and raw lines only).

The account holds positions overnight on purpose. Do not touch them. The three backstops (day stop, stock stop, option stop) are **not** changed here.

## Files in this folder (LF, no CR)

| file | sha256 | bytes | lines |
| --- | --- | --- | --- |
| `v2_desk-972f21f6-MAX.md` | `972f21f6e776be1304f5e26fc37e69740775a1d0b5f7f05d8c965d98b187309d` | 51,203 | 796 |
| `v2_desk-2e0e49f6-to-972f21f6-MAX.diff` | `2236feb6bc16d8a64356492c5a7b5c36cc2b6af92d323eaddfa6e030f9b947f4` | 2,227 | 35 |
| `max-free-keys-2026-11-25.json` | `41598631c107523e65cc0d69752373b2f11dffe292577e2af9114d16118117e4` | 843 | |

The diff is one insertion of 24 lines (the bullet "FULL RELEASE") just before "Unchanged and never to be broken". No line is removed.

## F0. Pre-check (stop on a mismatch)

| live item | expected |
| --- | --- |
| config | `29a75cbf…`, 3,817 B |
| drive `prompts/v2_desk.md` and desk-chief template `tmpl_<masked>` `system` | `2e0e49f6…`, 49,647 B, 772 lines |
| guard | `dd0eb56f…` |
| running desk-chief sessions | none |

## F1. Back up

Copy the config and the drive prompt to `/data/drive/v1/backup/pre-free-2026-11-25/`. Read back both hashes.

## F2. Config: the six `v2` keys of `max-free-keys-2026-11-25.json`

JSON method (as X2 of `REQUEST-max-mode-2026-11-24.md`); replace `etf_weight_overrides` whole.

| key | value |
| --- | --- |
| `max_short_exposure_pct` | `"2.00"` |
| `option_premium_per_trade_pct` | `"1.00"` |
| `option_premium_total_pct` | `"1.00"` |
| `option_max_contracts` | `10000` |
| `max_stock_positions` | `100` |
| `etf_weight_overrides` | the 28 ETFs in the json, each `"1.00"` |

The key-by-key diff against F1 may list only these keys. Then run:

```
cd /data/drive/v1/app && python3 -c "import sys; sys.path.insert(0,'scripts'); import v2_guard as g; s=g.load_settings('data/config.json'); print(s['day_stop_pct'], s['stock_stop_pct'], s['option_stop_pct'], s['option_premium_per_trade_pct'], s['option_premium_total_pct'], s['max_long_exposure_pct'], s['max_short_exposure_pct'], s['margin_enabled'], s['short_enabled'], s['protect_trigger_pct'], s['day_gain_lock_pct'], s['config_problem']); print(*(s[k] for k in g._CLOCK_KEYS)); print(s['max_stock_positions'], s['option_max_contracts'], s['max_orders_per_day'], len(s['etf_weight_overrides']), sorted({str(v) for v in s['etf_weight_overrides'].values()}), s['stock_stop_overrides'])"
```

Expected exactly:

```
0.20 0.30 0.70 1.00 1.00 2 2.00 True True 0 0 None
08:50 08:50 15:47 15:47 16:00 16:00 16:00
100 10000 190 28 ['1.00'] {}
```

**On any difference:** byte-copy the F1 config back and stop.

## F3. Prompt

Install `v2_desk-972f21f6-MAX.md` on the drive and in the desk-chief template `system`. Use the method that worked; the first template write of the last release was truncated, so check the length of the text **before** sending it. Prove the template by hashing the stored value. Only `created_at` / `updated_at` may move.

**On a failure:** restore `2e0e49f6` in both places and the F1 config, read back, and report.

## F4. Read back

Config, guard, drive prompt and template hashes, and the 12 schedules unchanged (names, crons and next runs only).

## Report

Write `reports\HHMM-max-free.md` and one line in `reports\INDEX.md`, with every value's source.
