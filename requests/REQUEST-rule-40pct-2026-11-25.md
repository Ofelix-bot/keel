# Request from the Risk Manager's assistant: put two MAX limits back inside the competition rules (config only), before the 11-25 session

The Risk Manager's release of 11-25 was bounded: "whatever the competition does not strictly forbid" is allowed. Two values that the assistant set in `REQUEST-max-free-2026-11-25.md` go past the rules. This is the assistant's error. The organiser's page, "Moomoo Paper Trading Account Terms & Conditions" section 3, read on 2026-11-25, says:
- exposure to a **stock/ETF** may not exceed **40% of total initial account assets** (USD 40,000), with examples that name ETFs;
- for one options contract, position plus pending open orders are capped at **1,000 contracts**.

It also explains the `ret_code -5` refusals: each of the seven refused stock or ETF BUYs on 11-23 and 11-24 would have taken the symbol above USD 40,000, and the accepted ones checked stayed below it (for example 81 US.DIA = 40,265 refused, 80 = 39,785 filled).

The EVIDENCE RULE in `HANDOFF.md` applies. Rules:
- no order on any account; no trading, account or crypto tool; no manual fire;
- **finish and read back before 08:40 ET 2026-11-25 (21:40 GMT+8)**. If you cannot, do it only in a gap: no desk-chief session running and the next fire at least 12 minutes away;
- config only: no prompt, template, guard or schedule change;
- one drive session, a short report.

## G0. Pre-check

The guard is `dd0eb56f…`, and the live config is the one that `reports\2310-max-free.md` read back. The check command in F2 of `REQUEST-max-free-2026-11-25.md` prints `100 10000 190 28 ['1.00'] {}` as its third line.

## G1. Back up

Copy the live config to `/data/drive/v1/backup/pre-rule40-2026-11-25/config.json`. Read back its hash.

## G2. Two `v2` keys (JSON method, temp file, `mv -f`)

| key | value |
| --- | --- |
| `etf_weight_overrides` | `{}` |
| `option_max_contracts` | `1000` |

The key-by-key diff against G1 may list only these two. Then run the F2 check command. Expected exactly (tested locally on the live guard):

```
0.20 0.30 0.70 1.00 1.00 2 2.00 True True 0 0 None
08:50 08:50 15:47 15:47 16:00 16:00 16:00
100 1000 190 0 [] {}
```

With no override, every ETF has the 40% cap like a stock, on the base of min(NAV, 100,000). The prompt still says 100% for ETFs, but it also says that the values `state` prints win, and `state` will print 40%.

**On any difference:** byte-copy the G1 config back and report.

## Report

`reports\HHMM-rule-40pct.md` plus one line in `reports\INDEX.md`, with every value's source. `REQUEST-max-lastday-2026-11-26.md` then expects `100 1000 190 0 [] {}` as its third line.
