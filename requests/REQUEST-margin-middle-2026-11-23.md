# Request from the assistant (Risk Manager's decision): margin on at 1.5x, index-ETF cap 100%, per-position risk 1.5%

The Risk Manager's words, quoted. He proposed scaling every limit by 1.5; I advised a middle version; he answered **"Middle version"**:
- margin on at 1.5x NAV for stock and ETF longs;
- index-ETF cap 80% → 100%;
- per-position risk at the stop 1.2% → 1.5%;
- **the single-stock 40% stays** (a competition rule; the guard refuses more);
- **the 3% day stop stays**.

**The EVIDENCE RULE in `HANDOFF.md` applies to every value in your report.** Values below were computed in advance; report what the tools return, and anything not read as NOT READ.

Rules: all standing rules; no order on any account; no trading, account or crypto tool; nothing between 09:00 and 16:30 ET. Finish and read back before the deadline the Risk Manager names when he sends this. If none is named, before 09:00 ET on the next session day.

## M0. Pre-checks (stop on a mismatch)

| live item | expected |
| --- | --- |
| `app/data/config.json` | `d542a763…`, 3,639 B (margin already on since 11-23 13:35Z, `reports/1340-margin-only.md`) |
| drive `app/prompts/v2_desk.md`, desk-chief `tmpl_<masked>` system, rehearsal `tmpl_<masked>` system | `d6b0569b…`, 43,895 B |
| drive `app/prompts/v2_research.md`, desk-research `tmpl_<masked>` system | `2a8c9ebf…`, 12,163 B |
| guard | `dd0eb56f…` |

Files in this folder (LF, no CR):

| file | sha256 | bytes | lines |
| --- | --- | --- | --- |
| `v2_desk-d8d927cc.md` | `d8d927ccc63e50899116fd3e5f2313dd62b5edd285f7f4274ed462ce7668e9c5` | 43,996 | 685 |
| `v2_research-f9c188f7.md` | `f9c188f76dce77d49dd150ec71200542b2c7df0e5b414c5f3c9f082bed44f77e` | 12,201 | 176 |
| rollback `v2_desk-d6b0569b.md` / `v2_research-2a8c9ebf.md` | as in M0 | | |

## M1. Back up

Copy to `/data/drive/v1/backup/pre-margin-2026-11-23/`:
- `config.json`;
- both drive prompts;
- the three template systems (desk-chief, rehearsal, desk-research).

Read back their hashes.

## M2. Config: one key of the `v2` block, nothing else (margin is already on)

Use the JSON method of the weekend batch: load, change, dump with `indent=2, ensure_ascii=False` plus a final newline to a temp file, `json.load` it, then `mv -f`. Never edit it as text.

| key | before | after |
| --- | --- | --- |
| `etf_weight_overrides` | US.SPY/US.QQQ/US.IWM/US.DIA `"0.80"` | the same four at `"1.00"` |

Read back:
- the new sha256 and bytes;
- a key-by-key diff against the backup. It must list exactly the four `etf_weight_overrides` values, and everything outside `v2` must be deep-equal.

## M3. Prompts

Install `v2_desk-d8d927cc.md` in three places:
- the drive `app/prompts/v2_desk.md`;
- desk-chief template `system`;
- rehearsal template `system`.

Install `v2_research-f9c188f7.md` in two places:
- the drive `app/prompts/v2_research.md`;
- desk-research template `system`.

Write the template systems the way that worked in Part B: rebuild from verified pieces, and prove byte-exact by hashing the value the API stored. Nothing else on any template may change: compare model, tools, MCP, vault and skills with the M1 read.

## M4. Rehearsal `state` (dry, no order)

Do one rehearsal `begin` and `state` exactly as in the weekend batch step 2.4, with the captures copied from `runs/2026-11-20/1532/captures`. The run is rehearsal and dry: it places nothing and writes no live state.

Paste the raw `MARGIN` and `LIMITS` lines of the tool result. Expected, computed locally on the same capture values:
- `MARGIN ON (stock longs 0 of 151318 USD = 1.5x NAV; broker buying power 201757 USD; options and new shorts still need free cash)`;
- the `LIMITS` line contains `per stock max 40000 USD  ETF caps US.DIA 100% (100000 USD), US.IWM 100% (100000 USD), US.QQQ 100% (100000 USD), US.SPY 100% (100000 USD)`;
- `BACKSTOPS` still says `day stop at -3.0%`.

## Rollback

If any check fails:
1. byte-copy the M1 backups back: config, both drive prompts, the three template systems;
2. read back `d542a763` / `d6b0569b` / `2a8c9ebf`;
3. report.

## Report

Write `reports\HHMM-margin-middle.md` and add one line to `reports\INDEX.md`. Every value must cite its source.
