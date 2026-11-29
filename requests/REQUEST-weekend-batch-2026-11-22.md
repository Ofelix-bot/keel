# Request from the assistant (Risk Manager's approval), for Sunday 2026-11-22 20:00-22:00 GMT+8: ONE batch before the 11-23 open

The Risk Manager's words, quoted:
- "Get into the top ten first";
- "Follow the handbook, but whatever it does not forbid counts as allowed";
- "Leave the ETFs out of it" (the 40%-per-stock rule does not apply to ETFs).
- On the admin's judging brief of 11-21 (profit is one metric; the judges score strategy design, Qoder automation, expected value and risk management): "Go with this."

Goal: finish the competition in the leaderboard top 10 with a clean, risk-managed record. Climb with index-ETF size and options inside the 1.2%-per-position rule, then lock in a total-return floor.

Rules for this batch:
- **No order on any account.** No trading, account or crypto tool, no `sim_trade_modify_order`.
- Do it in ONE turn. No subagents, no audits, no rehearsal fires or replays. The guard calls in steps 2 and 4 are the only guard runs.
- Back up before every change and read it back after.
- On a mismatch, roll back THAT step as written there, then continue or stop as that step says. Write the report (step 7) in every case.
- **Every Bash command starts a new shell.** Shell variables do not carry over. Type the literal values a command printed (the `RUN` path, the `NOW` time) into the next command, and use absolute paths.
- **Moving a file to the drive:**
  - gzip -9 + base64, cut into chunks of at most about 6,400 characters;
  - use one staging folder per file (`/data/drive/v1/staging/top10/guard/`, `.../desk/`, `.../research/`, `.../human/`);
  - write each chunk to its own file there (c00, c01, ...) with `printf '%s'` (no trailing newline), overwriting;
  - check each chunk file's sha256 against the one computed for the same bytes. On a mismatch, delete that chunk file and send it again, at most twice;
  - concatenate the chunks by their explicit list (c00 to cNN, in order), decode, then check the whole file's sha256 and size before it touches any live path. Only that whole-file check counts as a step mismatch.
- **Writing a JSON file on the drive** (any change to config.json, now or later):
  - load it, change it, and dump it with `indent=2, ensure_ascii=False` plus a final newline, as the live file is written, to a temp file in the same folder;
  - check the temp file with `python3 -c 'import json;json.load(open("<temp>",encoding="utf-8"))'`;
  - `mv -f` it over the live file and read back its sha256.
  - Never edit JSON by text replacement.
- **Restoring a file from a backup** (config.json, the guard, a prompt) is a byte copy, never a JSON round trip: `cp` the backup to a temp file in the same folder, check its sha256 against the backup's, `mv -f` it over the live file, and read back the sha256.
- **The report:** append each finished step to `reports\HHMM-weekend-batch.md` as you go, not only at the end.

Paths:
- The app is `/data/drive/v1/app`.
- The guard's state root is `/data/drive/v1`, not the app folder. Live state is in `/data/drive/v1/state-v2/` and `/data/drive/v1/state-comp/`; rehearsal state is in `/data/drive/v1/rehearsal/`.
- Backups go to `/data/drive/v1/backup/pre-top10-2026-11-22/`.

Files in this folder come from commit `4910e0e` on feature/desk-v2. Check each hash (LF, no CR) before use:

| file | sha256 | bytes | lines |
| --- | --- | --- | --- |
| `v2_guard-dd0eb56f.py` | `dd0eb56fcf329e27f0daa8be91575deb1c056b8958fc9b085b41a4b6a914c196` | 166,869 | 3,086 |
| `v2_desk-46077d25.md` | `46077d2526d26fa19c48914fe2552f33c8ca44e91ec2c2424b0f5e9b0679dd62` | 42,527 | 669 |
| `v2_research-2a8c9ebf.md` | `2a8c9ebfcacfd88d3f22afc916ef4b2ec0da0f24011c1435a79a4385c2a1c0a2` | 12,163 | 176 |
| `v2_human-7f19bc18.md` | `7f19bc18ae3403505b2089326467c40306c96f7e43948001307835d2a7a9d75d` | 8,037 | 167 |

Rollback copies of what is live now: `v2_desk-b513.md` (b513fc7d, 32,251 B) and `v2_research-775f.md` (775f327c, 6,564 B).

The suite passes (1005 tests in the repo, 4 skipped). Under the CURRENT config the new guard still changes these (intended; they stay under the planned config):
1. BACKSTOPS gains `protect off`.
2. A DAY_STOP sale or cover at or after the flatten retry (15:47; 12:47 on 11-27) is priced like the flatten retry: bid -1% / ask +1% (options -15%).
3. verify reports MISMATCH "positions still held after the second flatten fire ... close by hand" in DAY_STOP too. It judges the last fire by the run's begin time.
4. Held minutes follow the net position, and SHORT lines show them (display only).
5. Temp files are unique per write.
6. An approved entry on a date marked flat clears flat_at/flat_reason, so the flatten fires run.
7. A stop_pct above the ceiling on a new position leaves the ceiling, not an earlier stop of the date.
8. **cash.json check.** The guard checks that a capture's cash.json is not miscopied. A capture is suspect when:
   - with no short held, total_asset is not balance + mv (or balance + hold + mv) within 0.2%;
   - total_asset equals max_power_long but not the balance (the 11-19 slip);
   - total_asset equals the cash balance while positions are held.
   A suspect capture:
   - prints `NOTE PEAK_SUSPECT`;
   - never sets the day start, the day's last NAV or the peak;
   - opens no position and no add (`SUSPECT_CAPTURE`); exits work;
   - trips no backstop; each position's own stop still works.
   Kill switch: `"nav_sum_check": false`. With the new key `cash_recapture` (off by default, on in step 4), check asks once per run for a new cash.json (exit 4) when a capture is suspect, or when it cannot be checked (a short held) and is under a backstop. The check after that uses what the new capture shows.
9. **No readable mv:** a NOTE.
10. **An unreadable config.json:** a `CONFIG_UNREADABLE` alert. The guard keeps running on its DEFAULTS, as before.

The total-return peak files are written only while the floor is on (after step 4). Only a capture that adds up raises the peak.

## 0. Pre-checks (abort the batch on a mismatch, unless the line says otherwise)
- The live files must be exactly:
  - guard `/data/drive/v1/app/scripts/v2_guard.py`: `4a5eafc72407a8864e1ad8e7d9396f5c203a125781a0335a7e198cea5cde73a9`, 128,195 B;
  - config `/data/drive/v1/app/data/config.json`: `dc0437d7a236d79c3aba90934e1841bc7c595778fbd99333462c9ffee351502d`, 3,168 B;
  - drive prompt `/data/drive/v1/app/prompts/v2_desk.md`: `b513fc7dde440b9e839193e6d14c2133e6a1c9dd6f58b9da8d994af2e95661fa`, 32,251 B;
  - `/data/drive/v1/app/scripts/v2_tools.py`: `b7c9fddfa8b0b8c601838aa5169bf248958d1e1e3262d8993999ca4a53bcac2e`;
  - `/data/drive/v1/app/data/calendar.json`: `dbd191c66b641bff8105d864f737cf12cb854174734a32a2683f0f6882b2ce67`. Print 2026-11-23..27: 23-25 must be FULL, 26 CLOSED, 27 HALF.
- Print the sha256 and size of `/data/drive/v1/app/prompts/v2_human.md`, or MISSING. Do not abort on any value. It was never recorded; the records point to `2e6cbb8fa7e6d729d80a8a46ea21b86a9ff663aff72ba734c89558a460168c2d` (6,735 B) or a missing file.
- There must be no HALT file in `/data/drive/v1/state-v2/` or `/data/drive/v1/state-comp/`.
- `/data/drive/v1/state-v2/total-peak.json` and `total-peak.bak.json` should not exist (the live guard never writes them). If either exists:
  - do not abort and do not touch them;
  - skip step 4, so the floor stays off;
  - put this on the first line of the report.
- `/data/drive/v1/runs/2026-11-20/1532/captures` must hold account.json, cash.json, positions.json and orders.json (quotes*.json optional). Print:
  - the file names and sizes;
  - cash.json's balance, hold (if present), mv, total_asset and max_power_long;
  - the positions (expected none).
  Compare as numbers. Expected: total_asset = 100878.44 = balance + mv (mv 0). Do not use 1547: it was a SKIP with no captures.

## 1. Rehearsal and probe templates to fast
- Set model smodel -> fast on the rehearsal and the two probes:
  - `tmpl_<masked>` (rehearsal);
  - `tmpl_<masked>` (read-only probe);
  - `tmpl_<masked>` (desk-probe-practice-PRACTICE-ACCT, the order-capable probe).
- Change nothing else. Confirm that no schedule is bound to tmpl_<masked>. If one is, change nothing for it, write that in the report and continue.
- Why: smodel bills the pack at 8x.
- Read back all three models. Rollback: smodel for all three.

## 2. Install the guard (BEFORE the prompts and the config)
1. Back up the live guard to `/data/drive/v1/backup/pre-top10-2026-11-22/v2_guard.4a5eafc7.py`.
2. Move the new guard to `/data/drive/v1/staging/top10/v2_guard.py` (chunks, as in the rules). Before touching `scripts/`, check that file:
   - sha256 `dd0eb56fcf329e27f0daa8be91575deb1c056b8958fc9b085b41a4b6a914c196`;
   - 166,869 B, no CR;
   - `python3 -m py_compile` passes.
3. Install it:
   - `cp /data/drive/v1/staging/top10/v2_guard.py /data/drive/v1/app/scripts/.v2_guard.py.tmp`, then check that file's sha256;
   - `mv -f /data/drive/v1/app/scripts/.v2_guard.py.tmp /data/drive/v1/app/scripts/v2_guard.py`;
   - read back the sha256.
4. Guard check, the first of the two guard runs of this batch (no MCP or trading tool):
   - Run `date -u +%Y-%m-%dT%H:%M:%SZ` and keep the printed time as NOW.
   - Run `cd /data/drive/v1/app && python3 scripts/v2_guard.py begin --now <NOW> --source AGENT --rehearsal` exactly once.
     - It prints `RUN <path>` (keep it as RUN) and, on Sunday, `V2 SKIP CLOSED: calendar CLOSED`, and exits 0.
     - That is expected: the run is still used.
   - Copy (read-only source) account.json, cash.json, positions.json, orders.json and any quotes*.json from `/data/drive/v1/runs/2026-11-20/1532/captures` into `<RUN>/captures`. Without them `state` exits 2 with "missing account.json".
   - Run `cd /data/drive/v1/app && python3 scripts/v2_guard.py state --run <RUN> --now <NOW>` with the CURRENT config.
     - It must exit 0. Expect `MODE CLOSED - calendar CLOSED`.
     - BACKSTOPS must contain `day stop at -6.0% (94825.73)`, `protect off` and `US.SOXL stop at most -15.1% (approved override)`.
     - LIMITS must not contain `ETF caps`.
     - There must be no `PEAK_SUSPECT` note (the 1532 cash.json adds up).
   - Paste the MODE, BACKSTOPS and LIMITS lines.
   - These calls write only under `/data/drive/v1/rehearsal/`. That is expected and is not live state.
   - If `state` exits 2 only because a value was missing from the command line, retype the full command once.
5. Rollback:
   - restore the backup the same way: cp `/data/drive/v1/backup/pre-top10-2026-11-22/v2_guard.4a5eafc7.py` to `/data/drive/v1/app/scripts/.v2_guard.py.tmp`, then `mv -f` it to `/data/drive/v1/app/scripts/v2_guard.py`;
   - read back 4a5eafc7;
   - stop the batch (go to step 7).

## 3. Prompts (BEFORE the config: a new prompt with the old config is the careful half state)
a. **Back up** each template's current `system`, by program, to `backup/pre-top10-2026-11-22/`, with its sha256:
   - desk-chief to `desk-chief.system.md`;
   - rehearsal to `rehearsal.system.md`;
   - desk-research to `desk-research.system.md`.

Every template `system` below is built by program from the hash-checked file's bytes, for example `json.dumps(open(path, encoding="utf-8", newline="").read())`. Never type or paste it by hand.

b. **Research first.**
   - Check the hash of v2_research-2a8c9ebf.md, then set it as the `system` of desk-research `tmpl_<masked>`. The model stays fast.
   - It must be live before the 08:40 ET PREOPEN on 11-23.
   - If `/data/drive/v1/app/prompts/v2_research.md` exists, back it up and replace it too.

c. **Then the desk.** Check the hash of v2_desk-46077d25.md, then:
   - set it as the `system` of desk-chief `tmpl_<masked>` (the model stays fast) and of rehearsal `tmpl_<masked>`;
   - back up b513 to `backup/pre-top10-2026-11-22/v2_desk.b513fc7d.md`, then write the new file to `/data/drive/v1/app/prompts/v2_desk.md`.

d. **HUMAN prompt.** Optional: nothing reads it, because the command route is stopped.
   - If the drive file exists, back it up as `v2_human.<first 8 hex of the hash found>.md`. If it was MISSING, the rollback deletes the new file.
   - Write v2_human-7f19bc18.md to `/data/drive/v1/app/prompts/v2_human.md` and read back its sha256.
   - No template uses v2_human. Never set it on a template, in particular not on `tmpl_<masked>`.

e. **Read back, byte-exact:**
   - Save each template's `system` from the raw API response, by program: json.loads, then write UTF-8 with newline='' and no BOM. Print its sha256, bytes and lines, then `cmp` it against the hash-named file:
     - desk-chief and rehearsal: `46077d25...`, 42,527 B, 669 lines;
     - desk-research: `2a8c9ebf...`, 12,163 B, 176 lines.
   - Check the markers: the desk prompt has "REGIME", "protect floor" and "SUSPECT_CAPTURE"; the research prompt has "REGIME:"; neither has "15.1%".
   - On a mismatch, send the exact file once more and read back again.
   - Read back each drive file by sha256. On a mismatch, write it once more. If it still does not match, restore that file from its backup and continue.

If only the rehearsal template still does not match: put b513 back on rehearsal, read it back, write that in the report, and go on with step 4.

Rollback, if desk-chief or desk-research still does not match:
- put back the old prompts: v2_desk-b513.md on desk-chief and rehearsal, v2_research-775f.md on desk-research, and the drive backups (v2_human.md: its backup, or delete it if it was MISSING);
- read them back;
- skip step 4 (the config stays as it is) and go to step 5.

## 4. Config (JSON round trip as in the rules; only these keys change, all others deep-equal to the backup)
Back up to `/data/drive/v1/backup/pre-top10-2026-11-22/config.json`. Then, in the `v2` block:
- `"day_stop_pct": "0.03"` (was "0.06");
- `"stock_stop_pct": "0.05"` (was "0.08": a 40% stock at the ceiling is 2.0% of NAV, not 3.2%);
- `"stock_stop_overrides": {"US.SPY": "0.025", "US.QQQ": "0.025", "US.IWM": "0.025", "US.DIA": "0.025"}`. This replaces the SOXL key, so SOXL goes to the normal stock ceiling;
- NEW `"etf_weight_overrides": {"US.SPY": "0.80", "US.QQQ": "0.80", "US.IWM": "0.80", "US.DIA": "0.80"}`;
- NEW `"max_short_exposure_pct": "1.00"`;
- NEW `"protect_trigger_pct": "0.06"`, `"protect_floor_pct": "0.05"`, `"protect_giveback_pct": "0.015"`;
- NEW `"orders_recapture": true` and `"cash_recapture": true` (JSON booleans, not strings).
- `"option_premium_total_pct"` stays "0.10", and the per-trade "0.05" stays.

Print `diff -u` old -> new, and the old and new hashes.

Then run `cd /data/drive/v1/app && python3 scripts/v2_guard.py state --run <RUN> --now <NOW>` with the RUN and NOW of step 2.4. Nothing is re-copied, and there is no other rehearsal state or check in between. Paste the MODE, BACKSTOPS and LIMITS lines. They must show:
- `day stop at -3.0% (97852.09)`;
- exactly `protect not armed (trigger +6.0%, peak 100,000.00) (a new high counts once a capture of the next run confirms it)`. `protect not armed (trigger +6.0%, peak 100,878.44)` with no suffix is also a match. A mismatch is `) armed, peak` anywhere in BACKSTOPS, or a peak above 100,878.44;
- `stock stop at most -5.0%`;
- the four index-ETF stop ceilings (`US.DIA stop at most -2.5%`, `US.IWM ... -2.5%`, `US.QQQ ... -2.5%`, `US.SPY ... -2.5%`, each "(approved override)") and no SOXL;
- in LIMITS: `ETF caps US.DIA 80% (80000 USD), US.IWM 80% (80000 USD), US.QQQ 80% (80000 USD), US.SPY 80% (80000 USD)` (80000 because the base is min(NAV, 100,000)) and `option premium 0 of 10088 (per trade max 5044)`;
- no `PEAK_SUSPECT` and no `CONFIG_UNREADABLE` note.

Rollback:
- restore the config backup by byte copy (rules) and read back dc0437d7.
- The new prompts stay. The guard keeps enforcing the old limits, and the report must say so:
  - there is no protect floor;
  - index ETFs are cut to 40%, and their stop ceiling is back to -8%;
  - the 6% day stop and the 8% stock ceiling stay;
  - SOXL's -15.1% override is back;
  - shorts are cut to 60%;
  - orders_recapture and cash_recapture are off.
- Put "config not in force: the Risk Manager decides before 2026-11-23 09:32 ET" on the first line of the report, and in HANDOFF.
- Write that the Risk Manager decides on Monday, and go to step 5.

## 5. Schedules, last: only the remaining session dates (11-26 is closed; nothing after 11-27)
List the schedules and match them by name. Save the full list as JSON to `/data/drive/v1/backup/pre-top10-2026-11-22/schedules.json`. Change only the cron string, and send `"timezone": "America/New_York"` with every update, including every rollback update. Read back:
- each new string;
- its timezone (exactly America/New_York);
- its next run;
- every other field (template, message, sinks, new_session, concurrency, attempts, timeout). Each must be equal to the saved list.

| schedule | old | new |
| --- | --- | --- |
| DESK-V1A | `32,42,52 9 * * 1-5` | `32,42,52 9 23-25,27 11 *` |
| DESK-V1 | `2,12,22,32,42,52 10-14 * * 1-5` | `2,12,22,32,42,52 10-14 23-25,27 11 *` |
| DESK-V1B | `2,12,22,32,47 15 * * 1-5` | `2,12,22,32,47 15 23-25 11 *` |
| DESK-V1W | `9,39 9-16 * * 1-5` | `9,39 9-16 23-25,27 11 *` |
| DESK-V1S | `5 16 * * 1-5` | `5 16 23-25,27 11 *` |
| DESK-R1 | `40 8 * * 1-5` | `40 8 23-25,27 11 *` |
| DESK-R2 | `40 11 * * 1-5` | `40 11 23-25 11 *` |

Expected next runs, the same for the new and the old strings. The API reports UTC; ET is UTC-5 that week.
- R1 2026-11-23T13:40:00Z
- V1W 14:09:00Z
- V1A 14:32:00Z
- V1 15:02:00Z
- R2 16:40:00Z
- V1B 20:02:00Z
- V1S 21:05:00Z

A next run at 08:40Z or 09:32Z means the timezone was reset: a mismatch.

Known and accepted: on 11-27 (close 13:00 ET), DESK-V1 still fires 13:02-14:52 and V1W runs until 16:39. The guard answers each of those desk fires with `V2 SKIP CLOSED`.

On a mismatch:
- put all seven back to their old strings, with the timezone;
- read back the strings, timezones and next runs;
- keep every other step, and say so in the report;
- if V1B's next run is not 2026-11-23T20:02:00Z, write in large letters that the Risk Manager must fix the schedules before Monday 09:32 ET.

## 6. HANDOFF additions (write these facts down)
**Protect floor.**
- It arms once the peak reaches 106,000. The floor is max(105,000, peak - 1,500), checked at every fire.
- The peak is in `/data/drive/v1/state-v2/total-peak.json`, mirrored in `total-peak.bak.json`. A new high counts once a capture of the next run confirms it. A capture whose cash.json does not add up never counts.
- A trip is DAY_STOP with reason PROTECT_FLOOR. It ends every remaining session: the flat account stays under the floor. After an earlier date's PROTECT_FLOOR trip, each later date's first capture prints `PROTECT_FLOOR ... the lock of the earlier trip holds`. Without an earlier lock (a PROTECT_FLOOR trip, or a day stop that left the account under the floor), a NAV more than 4,000 under the floor prints PROTECT_FLOOR_GAP, as within a day.
- With a short held, a capture cannot raise the peak (its cash.json cannot be checked); a high made while short counts only if the NAV is still there once no short is held.
- If every capture shows PEAK_SUSPECT while a BUY order is working (the broker's hold field), set `"nav_sum_check": false` and report it.
- Alerts, each shown as a NOTE line that the desk quotes:
  - PROTECT_ARMED;
  - PEAK_JUMP (a raise of more than 2,000 in one run);
  - PROTECT_FLOOR_GAP (a trip more than 4,000 under the floor: check the peak and that capture);
  - PEAK_SUSPECT;
  - NAV_UNVERIFIED (cash.json still looks miscopied after the recapture);
  - BREACH_UNVERIFIED (a capture that cannot be checked is under a backstop);
  - CASH_NO_MV;
  - CONFIG_UNREADABLE (config.json is not valid JSON: DEFAULTS, no new positions);
  - "was not confirmed";
  - any note naming total-peak.
- With a short held, the cash.json sum cannot be checked. Before accepting a DAY_STOP or PROTECT_FLOOR from such a fire, compare its NAV with the broker's NAV.

**Releasing a real trip** (Risk Manager only): set `protect_trigger_pct` to "0" before that session's first fire. Edit config.json only as a JSON round trip, as in this request's rules.

**Rolling back the guard:** first restore `backup/pre-top10-2026-11-22/config.json` (dc0437d7) by byte copy and read it back, then restore v2_guard 4a5eafc7. The old guard rejects the new keys (etf_weight_overrides, protect_*, orders_recapture, nav_sum_check, cash_recapture), and every fire would stop with exit 2. Never run the old guard with the new config.

**Fixing a wrong peak** (between two fires):
- write the same `{"peak_nav": "<NAV>"}` (ASCII digits, no $ or commas, UTF-8 without BOM) into BOTH `/data/drive/v1/state-v2/total-peak.json` and `total-peak.bak.json`, then read both back;
- or delete both files to restart from 100,000;
- if the wrong peak already tripped the current date, also set `"day_stop": false` and `"day_stop_reason"`, `"day_stop_since"`, `"flat_at"` and `"flat_reason"` to null in both `/data/drive/v1/state-v2/day-<date>.json` and `/data/drive/v1/state-comp/day-<date>.json`;
- confirm that the next fire's BACKSTOPS shows the new peak, with no NOTE line naming total-peak;
- never edit `/data/drive/v1/rehearsal/state-v2`: that is not live state.

**Last-fire alert.** "close by hand" comes only from the fire whose begin time is at or after the retry: 15:47, or the 12:52 fire on 11-27. Before selling by hand, cancel the working V2 M-FLAT / M-DSTOP order.

**Kill switches:**
- `"orders_recapture": false` (the record is `/data/drive/v1/state-v2/orders-seen-<date>.json`);
- `"nav_sum_check": false` (the cash.json sum test; the max_power_long test stays);
- `"cash_recapture": false` (no exit 4 for cash.json; a suspect capture still trips nothing).

**After 2026-11-27:** pause or delete the seven schedules. The strings carry no year, so they would fire again on 2027-11-23.

**Rewrite these table rows** (do not annotate them):
- guard dd0eb56f, 166,869 B (the stale row still says fcadbdeb; before this batch it was 4a5eafc7);
- config: the new hash and v2 block, SOXL removed;
- desk-chief and rehearsal 46077d25, 42,527 B, fast;
- the rehearsal and the two probes on fast;
- research 2a8c9ebf, 12,163 B;
- the seven new crons, with desk fires of 38/38/38 on 11-23..25, 0 on 11-26 and 33 on 11-27 (12 of them after the close);
- the backup folder `/data/drive/v1/backup/pre-top10-2026-11-22/`.

## 7. Close
- Re-check that `/data/drive/v1/state-v2/total-peak.json` is still absent and that `/data/drive/v1/app/state-v2` was not created.
- Write `reports\HHMM-weekend-batch.md`, even after an abort or a rollback. List every hash, read-back and pasted line. End it with the live hash of every file and every template system, and every cron.
- Update HANDOFF.md as in step 6, for the steps that were done.
- Then stop.
