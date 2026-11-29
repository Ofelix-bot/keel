# Request from the Risk Manager's assistant: MAX mode, last day. Put the flatten back for the 11-27 half day

Do this on **2026-11-26**, as part of FINAL-DIRECTIVE step S3. The market is closed for Thanksgiving that day.

The Risk Manager decided that on 11-27, the last session, everything is sold by the half-day close. MAX mode stays otherwise. The EVIDENCE RULE applies. Rules:
- no order on any account;
- no trading, account or crypto tool;
- change nothing else.

## L0. Pre-check

`app/data/config.json` must be `4e3f6d97e7ca37bc12c9e9d0411606a42fdb6cc2efb85fba06cb900154f92dbf`, 3,652 B (`reports\1240-rule-40pct.md`). The guard check line must print `08:50 08:50 15:47 15:47 16:00 16:00 16:00` for the clock.

## L1. Back up

Copy the live config to `/data/drive/v1/backup/pre-lastday-2026-11-26/config.json`. Read back its hash.

## L2. Set five clock keys

Use the JSON method, the same as X2. These are full-day times; the guard moves them three hours earlier on the half day.

| key | value |
| --- | --- |
| `entry_end` | `"15:00"` |
| `zero_dte_flatten` | `"15:02"` |
| `flatten` | `"15:32"` |
| `flatten_retry` | `"15:47"` |
| `close` | `"16:00"` |

Check the key-by-key diff against L1: at most these five keys may differ. Then run the check command of F2 in `REQUEST-max-free-2026-11-25.md`.

Expected:
- line 1: `0.20 0.30 0.70 1.00 1.00 2 2.00 True True 0 0 None`;
- line 2: `08:50 08:50 15:00 15:02 15:32 15:47 16:00`;
- line 3: `100 1000 190 0 [] {}` (after `REQUEST-rule-40pct-2026-11-25.md`).

With these times, the 11-27 half day runs:
- entries 08:50-12:00 ET (pre-market from the 08:55 fire);
- 0DTE options sold from 12:02;
- FLATTEN at 12:32, with the 12:52 DESK-V1C fire as the retry;
- close at 13:00.

This was checked locally on the live guard.

**On any difference:** byte-copy the L1 backup back and report.

## Report

Include it in `reports\HHMM-final-S3.md`, with every value's source.
