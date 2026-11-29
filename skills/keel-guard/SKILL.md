---
name: keel-guard
description: Use when installing, configuring or testing the Keel v2 guard (v2_guard.py) for a paper desk, or diagnosing its codes offline. Not for a scheduled desk fire (use keel-desk-run) or a change to a live desk (use keel-change-control).
---

# Keel guard

## When to use

- Install `v2_guard.py` for a Keel paper-trading desk, set its `v2` limits, or rehearse the guard lifecycle offline on fixture captures.
- Diagnose `CONFIG_UNREADABLE`, a rejection code, a mandatory exit, recapture, or a verification status.
- Run the guard's local test suite before deploying a guard or configuration change.
- Do not use it during a scheduled desk fire (use keel-desk-run) or to change a live desk's guard or config (use keel-change-control).

## Inputs

- Python standard library; no broker, network, credentials, or third-party package is required.
- `guard/scripts/v2_guard.py` with sibling modules `v2_tools.py`, `decision_log.py`, `v1_summary.py`, `v1_tick.py`, and `sizing.py` (v1_tick imports it) for the packaged tests.
- `guard/data/config.json` holding your `v2` block (step 3; with no file the guard uses `DEFAULTS`) and `guard/data/calendar.json`.
- A drive root for runs, state, logs, and the placement lock.
- Broker captures for a live run: `account.json`, `cash.json`, `positions.json`, `orders.json`, and all applicable `quotes*.json`.
- For `AUTO` stock take-profit, `captures/kline_day_<TICKER>.json` with `bars` containing `time_key`, `high`, `low`, and `close`.

## Steps

1. **Install the file set.** Create `guard/scripts/`, `guard/data/` and `guard/tests/`. Copy `references/{v2_guard,v2_tools,decision_log,sizing,v1_summary,v1_tick}.py` to `guard/scripts/`, `references/calendar.json` to `guard/data/`, and `references/test_v2_guard.py` to `guard/tests/`. The two `max-*.json` overlays are optional (step 5). `guard/` is the application root; run every lifecycle command from it (on the cloud drive it is `/data/drive/v1/app`, and `begin --root` defaults to `/data/drive/v1`). The shipped calendar ends 2026-11-27, and a date it does not list takes `default_status` (`CLOSED`): `begin` prints `V2 SKIP CLOSED: calendar CLOSED` and the run places nothing. Before a live run, add each trade date to `days[]` of the deployed calendar as `{"date": "YYYY-MM-DD", "status": "FULL", "events": []}` (`HALF` for a half day, `CLOSED` for a holiday). Keep the 2026-11 rows: the tests read them.
2. **Run tests.** From the skill folder, run the install and test commands under Commands, on the unmodified files. Tests use local fixtures and temporary roots; no account is needed. They need `ACCOUNT_ID = "COMP-ACCT"` and fail with any other value.
3. **Create the `v2` block.** Only a top-level `v2` object overrides `DEFAULTS`. A readable config without `v2` uses V2 defaults; its V1 values do not configure V2. The package's V1 `guard/data/config.json` has no `v2` block and is not shipped here.
4. **Set limits.** Use the keys below. Keep decimal strings where the source examples use strings, booleans as booleans, and whole-number fields as integers. The table below is a subset: every key and default is in `DEFAULTS` (`references/v2_guard.py` lines 117-212), and unknown keys fail. `known_large_caps` defaults to `["US.ANT"]`; set your own list.
5. **Optional high-risk overlays.** `max-config-keys-2026-11-24.json` (day stop 20%, margin with long exposure 2x, shorts on, stock stop 30%, option stop 70%, eight ETF caps at 100%) and `max-free-keys-2026-11-25.json` (short exposure 2x, option premium up to 100%, `option_max_contracts` 10000, 100 stock positions, 28 ETF caps at 100%) are the key maps of the high-risk MAX mandate, not recommended limits. Merge a key into `config["v2"]` only when your Risk Manager has approved that value; passing either file directly to `--config` selects defaults. Neither overlay is a complete live config. Where the venue caps one stock or ETF at 40% of initial assets and one option contract at 1,000 contracts, keep `etf_weight_overrides` at `{}` and `option_max_contracts` at most `1000`.
6. **Validate config behavior.** Unknown `v2` keys, invalid types, negative decimals, malformed or out-of-order clocks, and limits above their allowed maxima fail. `max_stock_weight_pct` cannot exceed `0.40`; ETF overrides cannot exceed `1.00`; stock stop overrides cannot exceed `0.30`; long exposure cannot exceed `2`.
7. **Begin a run.** Pass an explicit `--root`. `begin` creates `captures/`, `after/`, `run.json`, and preliminary `status.txt`, then prints `RUN`, clock, calendar, source, and `V2 CAPTURES` or `V2 SKIP`. Use the printed path as `RUN`.
8. **Capture and read state.** Write fixture broker files into `$RUN/captures` in the capture formats (docstring at the top of `references/v2_guard.py`, lines 22-36), then run `state`.
9. **Write and check the plan.** `check` defaults to `$RUN/plan.json`; `--plan` can name another file. Plan `source` must match `begin --source`. Agent runs may check backstops without a plan; human runs require one. The plan format, including the HUMAN-only actions `FLATTEN_ALL`, `CANCEL_ALL`, `HOLD`, `RELEASE`, `PAUSE` and `RESUME`, is in the docstring of `references/v2_guard.py` (lines 38-68).
10. **Record placement and release.** This skill places no order; live placement belongs to keel-desk-run steps 10-11. Write a fixture `$RUN/executed.json`, as if every `cancel[]` had run before every `submit[]`, in order, with `params` unchanged, as `{"at":"<iso>","results":[{"intent_id":"<id>","role":"<role>","order_id":<int or null>,"ret_code":<int>,"message":"<text>"}]}`, one row per call, with role `CANCEL` for cancels. Then run `placed`, write fixture after-captures under `after/`, and run `verify`.
11. **Set the account constant last.** After step 2 has passed and steps 7-10 have run on fixture captures, set `ACCOUNT_ID` in the deployed copy of `v2_guard.py` to the authorized paper account id. The guard refuses another account. Keep the real account id only in the deployed `v2_guard.py` and the deployed manager prompt; never put it in a skill, request, report, or shared copy. Do not run the tests on the deployed copy: they fail with any account id other than `COMP-ACCT`.

### Configuration keys and defaults

| Area | Keys and default behavior |
| --- | --- |
| Per-name cap | `max_stock_weight_pct` = `"0.40"`; `initial_assets_usd` = `"100000"`; cap is fraction * `min(NAV, initial_assets_usd)`. `etf_weight_overrides` = `{}`; each override is at most `1.00`. Leave it `{}` where the venue's 40% cap covers ETFs. |
| Position stops | `stock_stop_pct` = `"0.015"`; `option_stop_pct` = `"0.40"`; `stock_stop_overrides` = `{}`. Effective stop is the tighter of stored stop and configured ceiling. |
| Exit offsets | `stock_exit_offset_pct` = `"0.003"`; `stock_exit_retry_offset_pct` = `"0.01"`; `option_exit_offset_pct` = `"0.05"`; `option_exit_retry_offset_pct` = `"0.15"`. |
| Day and protect | `day_stop_pct` = `"0.03"`; `day_gain_lock_pct` = `"0"`; `protect_trigger_pct`, `protect_floor_pct`, `protect_giveback_pct`, and `protect_peak_step_pct` = `"0"` (off). |
| Margin | `margin_enabled` = `false`; `max_long_exposure_pct` = `"1.5"`. With margin on, `cash.json.max_power_long` supplies broker buying power; without it, buys use free cash. |
| Shorts | `short_enabled` = `false`; `max_short_exposure_pct` = `"0.60"`; `short_cash_buffer_pct` = `"0.60"`; `short_open_side` and `short_cover_side` must differ. |
| Order and position limits | `max_stock_positions` = `4`; `max_orders_per_day` = `190`; `competition_max_orders_per_day` = `200`. |
| Option limits | `option_premium_per_trade_pct` = `"0.10"`; `option_premium_total_pct` = `"0.20"`; `option_max_contracts` = `1000`; `option_multiplier` = `100`; `option_max_spread_pct` = `"0.15"`. |
| Symbol and quote limits | `price_floor` = `"1.00"`; `min_market_cap_usd` = `"500000000"`; `quote_max_age_sec` = `120`; `fee_reserve_usd` = `"25"`. |
| Full-day New York clock | `open` = `09:30`; `entry_start` = `09:45`; `entry_end` = `15:00`; `zero_dte_flatten` = `15:02`; `flatten` = `15:32`; `flatten_retry` = `15:47`; `close` = `16:00`. |
| Half-day clock | `half_day_shift_min` = `180`; it shifts `entry_end`, `zero_dte_flatten`, `flatten`, `flatten_retry`, and `close`, not `open` or `entry_start`. |
| Procedure | `max_checks_per_run` = `2`; `lock_stale_sec` = `180`; `orders_recapture` = `false`; `cash_recapture` = `false`; `nav_sum_check` = `true`. |

## Commands

Run the lifecycle from the application root. Set `CONFIG` and `CALENDAR` explicitly; set `ROOT` to the drive root.

```bash
python3 scripts/v2_guard.py begin --root "$ROOT" --config "$CONFIG" --calendar "$CALENDAR" --source AGENT --now "$NOW"
python3 scripts/v2_guard.py state --run "$RUN" --now "$NOW"
python3 scripts/v2_guard.py check --run "$RUN" --plan "$RUN/plan.json" --now "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
python3 scripts/v2_guard.py placed --run "$RUN"
python3 scripts/v2_guard.py verify --run "$RUN" --now "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
```

Install (step 1) and run the tests (step 2) from the skill folder. `PYTHONDONTWRITEBYTECODE=1` keeps `__pycache__` out of `guard/`, so it is not deployed:

```bash
mkdir -p guard/scripts guard/data guard/tests
cp references/v2_guard.py references/v2_tools.py references/decision_log.py references/sizing.py references/v1_summary.py references/v1_tick.py guard/scripts/
cp references/calendar.json guard/data/
cp references/test_v2_guard.py guard/tests/
cd guard
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest tests.test_v2_guard
```

`begin` also accepts `--source HUMAN` and `--rehearsal`. `--source` defaults to `AGENT`; rehearsal places its root under `rehearsal/` and every approval is dry-run. Every command except `placed` requires `--now`, `begin` included. A `--source HUMAN` run is created as `runs-human/<trade date>/<HHMMSS>` instead of `runs/<trade date>/<HHMM>`.

## Outputs

- `state`: `MODE`, `NOW`, `NAV`, `BACKSTOPS`, `MARKET`, `POSITIONS`, `SHORTS`, `MARGIN`, `WORKING ORDERS`, `LIMITS`, optional `HUMAN FLAGS`, `QUOTES_NEEDED`, `NOTE`, and `JOURNAL`; also `state.txt`.
- `check`: identical `approved.json` and `actions.json`. Top-level fields include `schema`, `run_id`, `now`, `account_id`, `source`, `mode`, `job`, `dry_run`, `cancel`, `submit`, `rejected`, `overrides`, and `notes`.
- Submit rows include `role`, `symbol`, `intent_id`, `reason`, `mandatory`, `tool`, and exact broker `params`. Rejection rows include `action`, `symbol`, `code`, and `reason`.
- `verify`: `verify.json` with `status`, `problems`, `orders`, `flat`, `nav`, and signed `positions`; final one-line `status.txt`.
- Exit codes: `0` completed, `2` unusable input, `4` recapture required. Exit `0` does not mean all actions were approved or verification passed.

## Limits and failure modes

- Agent `check` runs backstops before plan actions: day stop and `HALT` flatten; long/short position stops; expiry sales from `zero_dte_flatten`; scheduled flatten and retry; an armed protect floor, which trips `DAY_STOP` and sells everything. Forced exits supersede conflicting plan items (`SUPERSEDED_BY_BACKSTOP`). The day gain lock sells nothing: it only turns `OPEN` into `MANAGE_ONLY` (no new entries).
- A suspect cash capture opens no new agent position and trips no NAV backstop, but individual position stops still operate.
- `CONFIG_UNREADABLE` uses defaults and blocks new agent positions. Report it; do not silently continue.
- A `--config` path that does not exist, or a readable config without a `v2` key, runs on `DEFAULTS` with no note; only unreadable JSON or a `v2` value that is not an object gives `CONFIG_UNREADABLE`. After any install or config change, check that `state` prints the `BACKSTOPS` and `LIMITS` you configured.
- Clock validation checks `HH:MM` syntax and order, not hour/minute ranges. `universe.json` is not consulted, and ETF override validation checks symbol format rather than ETF identity.
- Lock contention can yield empty agent actions with `OTHER_RUN_PLACING`; a changed placement sequence or configured capture gap yields exit `4`.
- `verify` checks order existence and status, failed cancels, unknown executed intents, and residual positions after final flatten. It does not compare broker price or quantity with approval.
- The guard never contacts the broker and checks nothing between fires. The wall clock is used only for the placement lock; decisions use injected `--now`.

## References

- `references/v2_guard.py`: CLI, defaults, config validation, backstops, approval documents, and verification.
- `references/test_v2_guard.py`: executable test suite and fixture patterns.
- `references/calendar.json`: the test calendar. It lists only 2026-11-17 to 2026-11-27 and has `default_status` `CLOSED`; the tests read it from `guard/data/`. Extend it before a live run (step 1).
- `references/max-config-keys-2026-11-24.json`, `references/max-free-keys-2026-11-25.json`: optional high-risk overlay key maps (step 5), not complete configs and not recommended limits.
- `references/v2_tools.py`, `references/decision_log.py`, `references/v1_summary.py`, `references/v1_tick.py`, `references/sizing.py`: local helper and test dependencies.
