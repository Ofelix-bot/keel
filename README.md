# Keel

One desk of four LLM agents, run under two mandates. A Python guard decides what reaches the broker. A human sets its limits.

Start here: the [presentation](https://ofelix-bot.github.io/keel/deck/keel-phone-v14.html) and the [decision replay](https://ofelix-bot.github.io/keel/dashboard/replay-v13.html). Both also open from disk, at `deck/keel-phone-v14.html` and `dashboard/replay-v13.html`. The [38-second screen capture of the decision replay's guided tour](https://ofelix-bot.github.io/keel/dashboard/replay-tour.mp4) is also available.

Keel traded a moomoo paper account in the moomoo x Qoder AI Trading Agent Challenge. The package holds masked copies of the deployed prompts, the guard and its tests, the schedules, a selected record and an offline demo of one guard run. MIN and MAX are mandates, not people.

## Result: return beside risk

USD; times ET. The return is the change in broker-reported account value.

| Measure | Record |
| --- | --- |
| Return | +6,248.43 (+6.25%) in seven sessions |
| End of record, 27 Nov | 106,248.43 / flat 12:33 |
| Risk | Drawdown −1.04% on closes, −2.46% peak to trough |
| Exposure (gross: long plus short, as a multiple of account value) | Peak gross 1.32x, 24 Nov |
| Attribution | In session +2,625.81 · Between runs +3,622.62, 58.0% of the gain |

### Between-run attribution

+3,622.62 of +6,248.43 came between runs, on two nights under MAX.

| Night | Book held | Book at marks | Fills and the rest | In the account |
| --- | --- | --- | --- | --- |
| 24 to 25 Nov | IWM 140, KR 285, MRNA 78 | −924.99 | +2,811.55 | +1,886.56 |
| 25 Nov 14:02 to 27 Nov 07:04 | QQQ 63, IWM 148, SPY 55 | +1,834.37 | −98.31 | +1,736.06 |

Night 1 is a resting MRNA take-profit that filled overnight (+2,810.12). Night 2 is index beta: QQQ, IWM and SPY on 1.14x gross.

Gross carried overnight: 0.74x into 25 Nov, 1.14x into 27 Nov.

Market: QQQ +2.09% · IWM +1.12% · SPY +1.41%, 25 Nov 14:02 to 27 Nov 07:04.

No overnight edge was measured before the mandate change.

## How it works

The manager agent traded US stocks and ETFs, long and short, from a pre-open research brief: regime, levels and what would prove it wrong. Under MIN the book went flat each day; under MAX it could be held overnight.

### Agents

The scheduled desk roles are research, manager, audit and reporter. Human command and reviewer sit outside that schedule.

| Role | Responsibility | Authority |
| --- | --- | --- |
| Research | Writes the pre-open brief: regime, levels and invalidation. | Quote, web and file tools; writes only its brief; no order tools. |
| Manager | Reads the brief, the audit and the guard's briefing; writes a plan; places the orders the guard approved. | Only scheduled role with order tools. |
| Audit | Reviews the day's run record after the close and writes findings for the next session's manager. | File and shell tools; writes only its audit file; no broker, quote or order tools. |
| Reporter | Posts the midday watch, the daily summary and the audit headline to Slack. | Slack posting and two quote tools; no order tools. |
| Human command | Drive-only procedure that carries one risk-manager instruction through the guard with `--source HUMAN`. | No template and no schedule; not used in the record. |
| Reviewer | Reads the desk's Slack posts after each session; `brief.py` computes every figure in its brief. | No order, broker or Qoder tools; a scheduled task on the risk manager's PC, off Qoder. |

MIN and MAX are mandates for the same manager agent. The reporter has no system prompt; its instructions are its schedule messages in `schedules/schedules.json`.

### Guard lifecycle

Each fire follows `begin` → `state` → `check` → `placed` → `verify`.

| Command | What happens |
| --- | --- |
| `begin` | Creates the run folder and says whether to take broker captures (`V2 CAPTURES`) or skip the run (`V2 SKIP`). |
| `state` | Reads the saved account, positions, orders and quotes; writes the briefing. |
| `check` | Sizes, caps or rejects each planned order, adds its own mandatory exits, and writes `approved.json`. |
| `placed` | Records that the manager placed the approved orders and releases the placement lock. |
| `verify` | Reads the broker book the manager saved again (`after/`), checks that each approved order exists, flags cancels left working and unapproved rows in `executed.json`, and writes `verify.json` and the run status. |

The guard reads and writes files; it never contacts the broker. Market and session decisions use the injected `--now`; the wall clock is used only for placement-lock freshness.

The guard tells the manager to execute `approved.json` exactly: every cancel, then every submit, parameters unchanged. Placement is an agent action. `verify` does not check fill price or quantity, and it flags an extra order only if `executed.json` lists it. The independent broker-book match is reported below.

The guard runs only when a fire calls it. Nothing is checked between fires or overnight; resting orders can still fill.

### Mandates: MIN then MAX

The pilot is 18 Nov, a rules-only session with no LLM decisions, before the mandates. The step to MAX changed the manager prompt and the limit configuration; the guard code and the broker account did not change. Every limit change under MAX, 24 to 27 Nov, carried a written request.

- Day stop: MIN 6% (19 and 20 Nov), 3% then 10% (23 Nov, from the 10:52 run); MAX 20%.
- Position stop, widest: MIN 5% to 15.1%, options 40%; MAX 30%, options 70%.
- Margin: MIN off (19 and 20 Nov), 1.5x then 2x (23 Nov, 2x from the 10:52 run); MAX 2x.
- Pre-market orders: MIN none; MAX from 08:50 (07:00 on 27 Nov), 6 placed, all exits.
- End of day: MIN flat by 15:32; MAX book held through the close on 24 and 25 Nov, flat from 12:33 on 27 Nov.

| Realised | MIN | MAX |
| --- | --- | --- |
| Peak gross (realised) | 0.70x | 1.32x |
| Between runs | 0.00 | +3,622.62 |

Return: Pilot −0.06% · MIN +0.74% · MAX +5.53%. MAX split: +1,946.96 in session · +3,622.62 between runs.

### Change control

34 written requests; 28 reached the desk, each read back.

Hash read-back proves byte identity at the moment of the read; it is not runtime isolation. The `keel-change-control` skill describes the same procedure: a written request before deployment, a bounded payload, live pre-checks, verified backups, an outgoing-content hash gate, fresh read-back, rehearsal, rollback and an evidence report. The package holds the requests and `AGENTS.md`; the deploy reports and raw cloud responses that `AGENTS.md` cites are not packaged.

## Edge, sized to the sample

As booked, 18 to 27 Nov, with gap fills booked to the session the gap opens. Symbol-day figures are realised and before fees, so their sum is not the account return.

Hit rate 54.5% (18 of 33 symbol-days), payoff 2.03x.

- `18/33 × +602.01 − 15/33 × 297.12 = +193.31`
- Average win +602.01 · average loss −297.12 · expectancy +193.31 per symbol-day
- +6,379.37 before fees · profit factor 2.43
- Breakeven hit rate 33.0% at this payoff · Wilson 95% 38.0% to 70.2%
- Top three symbol-days (MRNA 25 Nov, SOXS 20 Nov, SMH 24 Nov): +5,322.68, 83.4% of the sum, 49.1% of gross gains; the other 30: +1,056.69.
- Three names (MRNA, QQQ, SOXS): +6,497.68, 101.9% of +6,379.37 before fees; the other 19 names −118.31.

The Wilson interval clears breakeven, but t = 1.67 (p ≈ 0.10): suggestive, not significant, and three names carry the sum. Seven sessions are a sample, not a track record; no out-of-sample record is claimed.

## One trade: short SMH

Short SMH, 24 Nov: +1,099.15 before fees, the third-best of 33 symbol-days.

- Thesis: "Semi-specific risk-off: SMH -5.8% (ADI -10.2%, DELL -7.5%) while SPY is back above its open and IWM green; short the semi laggard, not the index." (manager, 09:43)
- Wrong if: SMH reclaims 442.97
- Stop 445.75 at entry, trailed to 444.47, 437.53, 435.62 and 430.22
- 92 shares at most: 39.4% of account value; cap USD 40,000 per name
- Risk at the stop: 0.50% of NAV at entry, 0.99% at most
- 137 short at an average 429.66, covered at an average 421.64
- Held 09:44 to 12:06
- 6 of 6 approved; the 12:02 cover was held 13 s for a fresh quote

## What held and what broke

### Held

The guard counts start on 19 Nov; the four pilot orders of 18 Nov predate the guard.

- Every order the broker accepted matched its guard approval: 179 of 179.
- Orders in the broker's book without a guard approval: 0. Filled beyond the approved quantity: 0.
- Guard rulings: 71 entries approved · 111 exits approved · 26 rejected · 2 cuts · 10 stop exits · 1 flatten.
- Guard cut. QQQ 82 cut to 62 by the USD 40,000 per-name cap. Guard log, 27 Nov 10:32 ET.

The independent match compared symbol, side, quantity and limit across the broker book; it is separate from `verify`. It ran on the full run export, which is not packaged.

### Broke

- Stop exits: 10 orders on 9 positions; 8 of 9 found past their stop, the ninth at it.
- Worst: SOXL, stop −1.80%, found at −3.29%.
- Stop slippage, 9 filled stop exits: −1,025.13 against their stop levels.
- Refused by the broker after approval: at least 11, all buys.
- Two names passed 40% by price drift after entry: AMZN 40.3% (18 Nov), NVDA short 40.9% (20 Nov).

Stops act at runs, not at the price. The manager could write to the drive that holds the guard and its config; one prompt line and operator hash read-backs were the only controls on that.

### Before real capital

- Rest protective stops at the broker and monitor them between runs.
- Route placement through a control the manager cannot bypass.
- Remove manager write access to guard code and configuration.
- Keep independent order-to-approval reconciliation and stop-to-exit attribution.
- Build a longer out-of-sample record before treating hit rate as evidence of skill.

## Run it

Python standard library only; tested on Python 3.14. The tests and demo need no broker, network or credentials.

Guard tests, from the package root:

```bash
cd guard
python -m unittest tests.test_v2_guard
```

Offline demo, from the package root:

```bash
python demo/run_once.py
```

The demo uses an invented account and invented prices. Capture and placement are stubs; the guard logic between them is the packaged implementation. It exercises a mandatory exit, a size cap, a stale-quote rejection and the V2 `verify` check against `approved.json`. The tests use local fixtures; they test guard logic, not live broker integration or cloud deployment.

On your own paper account:

1. Put `guard/scripts` and `guard/data` on a drive the agents can read.
2. Set `ACCOUNT_ID` in `guard/scripts/v2_guard.py` to the paper account; the guard refuses any other account.
3. Create one agent template per prompt in `agents/`; give order tools to the manager only.
4. Create the schedules in `schedules/` with your own dates.
5. Set limits in a `v2` block of `guard/data/config.json`; without one the guard runs on the defaults at the top of `v2_guard.py`.
6. Start with `begin --rehearsal`. Rehearsal marks every approval a dry run and tells the caller to place nothing.

## File map

Prompts, the guard and its 148 tests, the 13 schedules, the reviewer and the record. Identifiers and local paths are masked.

| Path | Contents |
| --- | --- |
| `AGENTS.md` | Version record for templates, models, tools, MCP, skills, cloud versions, prompt hashes, requests and verifying reports, plus what did not ship. |
| `agents/` | Manager prompts (MAX, and the 23 Nov override filed as MIN), research, audit and human command; `history/` holds the manager diffs. |
| `guard/` | The v2 guard, sibling modules, its tests, data and the MAX key overlays. `data/config.json` has no `v2` block, so the guard runs on its defaults; the overlays are not complete live configs. |
| `schedules/` | The 13 schedules as a 25 Nov snapshot, not the final cloud state. |
| `record/` | Daily summaries for 18 to 24 Nov and selected run records for 25 and 27 Nov. The per-run folders (captures, plans, `approved.json`, `verify.json`) are not packaged. `nav-runs.json` carries its own totals, anchored on the 25 Nov 14:17 capture, and the daily files carry the reporter's figures as posted; the pages anchor 25 Nov at the 14:02 run, so their splits differ slightly. |
| `requests/` | Written requests and quoted decisions. |
| `dashboard/` | `replay-v13.html`, the record as a page; opens from disk. `replay-tour.mp4`, a screen capture of the decision replay's guided tour. |
| `deck/` | `keel-phone-v14.html`, the presentation; opens from disk. |
| `reviewer/` | Reviewer task, `brief.py` and sample input. |
| `demo/` | `run_once.py`, the offline run. |
| `skills/` | `keel-guard`, `keel-desk-run`, `keel-daily-brief`, `keel-change-control`: the operating procedures. |

`desk-manager.MIN.0607e182.md` is the one-day 23 Nov override, not the standing MIN text; `agents/history/desk-manager.d8d927cc-to-0607e182.diff` shows how it differs from the standing text.

## Who did what

Orders, reasons, research briefs and audits: the agents on Qoder Cloud Agents. Deploys, hash read-backs and reports: local Qoder.

The four `SKILL.md` files and this README were written in local Qoder, which also ran the builds and the 148 guard tests on the final version, recorded the screen capture and made this repository's commits. Prompts, the guard, the dashboard and the deck were written under the risk manager's direction. The nightly review is a scheduled task on the risk manager's PC, outside the desk.

The risk manager set the limits and the mandates.
