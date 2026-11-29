# AGENTS.md: Keel agent version record

This file is the agent version record the organiser's handbook asks for in section 8.1. It covers the Keel paper-trading desk in the Moomoo x Qoder AI Trading Agent Challenge (17-27 Nov 2026). For each agent it gives the system prompt, model, tool permissions, MCP connections and skill bindings, with the handbook comment block.

How the desk was run:

- The agents were Qoder Cloud Agents (QCA) templates in Forward mode, started by forward schedules.
- Local Qoder deployed changes from written REQUEST files: 34, of which 28 reached the desk, each with a read-back (sha256, file compare or field read-back). Every limit change under MAX had one; the earlier changes, 19 to 23 Nov, did not all have one, and each row below says where a request is NOT FOUND.
- A separate nightly reviewer ran as a scheduled task on the Risk Manager's PC. It was not on Qoder.

How hashes were checked:

- "sha256 (8)" is the first 8 hex characters of the sha256 of the prompt file as deployed, before masking. Each prompt hash was recomputed on the local handoff file with Get-FileHash or python hashlib. It matches the hash the cited report read back from the drive and the template.
- Copies under `keel/agents/` and `keel/guard/` are masked: the account becomes COMP-ACCT and Slack ids become placeholders. Their hashes differ from the deployed files, and the masked hashes are given where they matter.
- Some files have no local copy: the guards c4c0b347 and fcadbdeb, and every live config. For these, the hash is the one the drive printed in the report, and the row says so.
- Template-record and schedule-list hashes (409b0483, 5bc20b9a, ed1f394a, 3c8857d7 and others) are hashes of the saved QCA payload files.
- Every row cites the REQUEST file that ordered the change and the report that verified it. NOT FOUND means no file on this computer holds the fact.

What "Cloud version" means here:

- `get_forward_template` returns no version field.
- "Cloud version" is the template version QCA returned on a session record (`template.version` or `forward_template_version`) or in an update response.
- Where no session ran a text, the version is NOT FOUND. It was not filled in by counting updates.
- Each update re-stamps the template's `created_at` to `updated_at`, so `created_at` is not a creation date.

Path tokens and conventions:

- `<Q>` is the Documents/Qoder folder on the Risk Manager's PC. `<H>` is the local user profile.
- `<briefing-folder>` is the reviewer's working folder under `<Q>`.
- `handoff/` is `<Q>/2026-11-19/d046c305/handoff-2026-11-19/`, and `reports/` is `<Q>/2026-11-19/d046c305/reports/`.
- `ev2/` is `reports/ev/max-ignore-limits-2/`, which holds the final reads of 27 Nov.
- Template, schedule, vault, environment and session ids show only their last 6 characters.
- Times are UTC unless marked ET (America/New_York, UTC-5 in November) or GMT+8.

| Agent | Template | Model at the end | Prompt at the end | Cloud version |
|---|---|---|---|---|
| Manager (desk-chief) | tmpl_…89e821 | fast | v2_desk 972f21f6 | 42 |
| Research (desk-research) | tmpl_…9e10ed | fast | v2_research 2a8c9ebf | NOT FOUND after 27 Nov writes; last returned 8 |
| Audit (desk-audit) | tmpl_…6dcf12 | fast | v2_audit 4a3b28b0 | 5 |
| Slack reporter | tmpl_…5f0cce | fast | none (system is "") | 18 |
| Human command | none | not applicable | v2_human 7f19bc18 (drive only) | NOT FOUND (no template) |
| Nightly reviewer (off the desk) | not Qoder | NOT FOUND | SKILL.md d89b0164 | not applicable |

All four Qoder templates use environment env_…0n7473.

Shared broker and market-data connection:

- MCP server `moomoo`, type url, https://mcp.moomoo.com/mcp.
- Vault vault_…98pua4, display name "moomoo-mcp", created 2026-11-17T05:02:35Z. It holds one MCP OAuth credential for that URL. The Risk Manager attested this from the console; the vault read API returns metadata only, and no secret was read.
- The credential was re-authorised on 2026-11-17 at 15:43 SGT with scopes "Market Data + Watchlists only". Its later scope is NOT FOUND.
- Sources: `<Q>/2026-11-17/cee92d09/agents/AGENTS.md` (lines 95-113) and `<Q>/2026-11-17/cee92d09/docs/CHANGELOG.md` (lines 12, 157-170).
- Bound on desk-chief, desk-research, the Slack template and the two probe templates (read-only probe tmpl_…b079ba; practice-account probe tmpl_…90b6f9, which is order-capable and has no schedule), per handoff/HANDOFF.md line 57 (reports 0556-amendment-4-probe.md, 1029-short-probe-early.md and 0653-handoff-check.md). The probes' state after that HANDOFF record (their model change of 2026-11-21 11:51:54Z) is NOT FOUND. Not bound on desk-audit, the rehearsal template or the drive relay `deploy-oneoff-2`.
- On every template, the mcp_toolset default is always_deny, and only the tools listed in each section are enabled. No trading_*, account_* or crypto_* tool is enabled anywhere.

---

## 1. Manager (desk-chief)

Role: the execution agent. It runs one fire per schedule message and is the only scheduled Keel agent with sim_trade order tools. `scripts/v2_guard.py` on the drive enforces the hard limits.

| Field | Value |
|---|---|
| Template | tmpl_…89e821, name `desk-chief`, description "Desk Chief execution agent (WP0 proposal)", status active |
| Model | `fast` in every desk-chief payload from 23 Nov on, and in the final read of 2026-11-27T13:19:15Z. On 19 Nov only the model field changed, with the system text staying d7abf29c: smodel (v26), then fast at 15:24:56Z (v27), smodel at 16:56:38Z (v28) and fast at 17:46:57Z (v29). Every session from v29 on shows fast. |
| Agent tools | `agent_toolset_20260401`, permission always_allow: Bash, Read, Write, Edit, Glob, Grep, DeliverArtifacts |
| Managed tools | drive |
| MCP | One server, `moomoo`, type url, https://mcp.moomoo.com/mcp. The mcp_toolset default is always_deny, and 14 tools are enabled with always_allow: quote_stock_quote, quote_market_snapshot, quote_cur_kline, quote_history_kline, quote_market_state, quote_stock_screen, quote_option_expiration_date, sim_trade_account_list, sim_trade_cash_info, sim_trade_position_list, sim_trade_history_order_list, sim_trade_max_buy_sell, sim_trade_input_order, sim_trade_cancel_order |
| Vault | one binding, enabled (vault_…98pua4) |
| Skills | none (`skills = []`) |
| Other | multiagent null; environment_variables, files and github_repositories empty |
| Source | `ev2/w4_desk_template_full.json`: 54,648 B, sha256 409b0483, byte-identical to `ev2/pre_desk_template_full.json`. The read time 2026-11-27T13:19:15Z comes from `ev2/payload_index.json`, entry 066, a get_forward_template at 13:19:15.153Z. The saved full record is not itself listed in that index. |

Schedules that start it, as listed at 2026-11-27T13:16:32Z (`ev2/048_list_forward_schedules_.json`, 13,751 B, sha256 3c8857d7, 10 records, has_more false):

- All five are America/New_York cron, timeout 720,000 ms, max_attempts 1, max_concurrent_runs 1, session_mode new_session, no sinks.
- Each sends one `user.message`: "Run the V1 tick procedure exactly as specified in your system prompt, starting at step 1. This is a scheduled fire; it carries no other instruction."

| Schedule | Created | Final cron | State on 27 Nov |
|---|---|---|---|
| DESK-V1 sched_…825644 | 2026-11-17T09:43:26Z | `32 10-12 27 11 *` | active, next 2026-11-27T15:32:00Z, updated 2026-11-27T10:41:53Z |
| DESK-V1A sched_…588d5a | 2026-11-18T00:37:54Z | `42 9 23-25,27 11 *` | active, next 2026-11-27T14:42:00Z |
| DESK-V1B sched_…413725 | 2026-11-17T19:29:26Z | `2,32,47 15 23-25 11 *` | active, upcoming_runs_at 2027-11-23, no run on 27 Nov |
| DESK-V1C sched_…2d5f66 | 2026-11-23T23:45:13Z | `52 12 27 11 *` | active, next 2026-11-27T17:52:00Z, stop_at 2026-11-28T06:00:00Z; "11-27 half-day flatten retry (12:52 ET)" |
| DESK-V1P sched_…b38943 | 2026-11-24T05:25:54Z | `55 8 24-25,27 11 *` | active, next 2026-11-27T13:55:00Z, start 2026-11-24T05:30:00Z, stop 2026-11-28T06:00:00Z; "MAX pre-market fire after the 08:40 brief" |

Cron history:

- 2026-11-19, 06:51Z read (`reports/0653-handoff-check.md`) and 07:32Z read (`reports/0735-part0-state.md`): V1A `32,47 9 * * 1-5`, V1 `2,17,32,47 10-14 * * 1-5`, V1B `2,17,32,47 15 * * 1-5`.
- 2026-11-19 (`reports/0820-part4-6.md`): moved to 10-minute crons: V1A `32,42,52 9 * * 1-5`, V1 `2,12,22,32,42,52 10-14 * * 1-5`, V1B `2,12,22,32,47 15 * * 1-5`.
- 2026-11-21T14:13Z (`reports/1152-weekend-batch.md`, REQUEST-weekend-batch-2026-11-22.md): dates narrowed to `23-25,27 11`. For V1B the dates are `23-25 11`.
- 2026-11-23T23:45Z, step C1 (report 2350, REQUEST-cadence-2026-11-24.md): V1A `42 9 …`, V1 `2,32 10-14 …`, V1B `2,32,47 15 …`. DESK-V1C was created in step C2.
- 2026-11-24T05:25:54Z (`reports/0607-max-premarket.md`, REQUEST-max-premarket-2026-11-24.md): DESK-V1P created.
- 2026-11-25T13:33:21Z, step N1 (`reports/1345-cadence-note.md`, REQUEST-cadence-note-2026-11-25.md): V1 `2,17,32,47 10-14 23-25,27 11 *`.
- 2026-11-27T10:41:53Z, part A (`reports/1050-lastday-go.md`, REQUEST-lastday-go-2026-11-27.md): V1 `32 10-12 27 11 *`.

There was one manual session, ordered by the Risk Manager, at 2026-11-27T12:04:46Z (07:04 ET). It used DESK-V1P's fields and template v42 (`reports/2010-early-fire.md`, REQUEST-early-fire-2026-11-27.md).

<!--
Retrieved at (UTC): 2026-11-27T13:19:15Z
Agent ID: agent_…1bd07d (desk-chief agent, compiled from template tmpl_…89e821; agent versions are numbered separately from template versions: agent v34 ran with template v35 on 23 Nov, and agent v40 with template v41 at 2026-11-24T15:32Z)
Cloud version: 42
Local revision: v2_desk-972f21f6-MAX
Change summary: FULL RELEASE bullet added to the MAX block (2e0e49f6 to 972f21f6), written 2026-11-24T22:59:05Z, unchanged to the end. The 27 Nov self-decide prompt 3195ac9d was not deployed.
-->

Cloud version 42 is the `session.template.version` QCA returned on the desk-chief sessions that ran 972f21f6. They run from the scheduled fire of 2026-11-25T13:55:01Z to the manual session of 2026-11-27T12:04:46Z (version source `<Q>/2026-11-27/e314f032/work/maxignore/ev/sessions_desk.json`, cb980547; `reports/2010-early-fire.md` for the manual session; `reports/1428-max-0855-check.md` shows only the 13:55:01Z session, with no version). The template record has no version field. At the 13:19:15Z read its `updated_at` was still 2026-11-25T06:59:05+08:00 (2026-11-24T22:59:05Z).

Version table. File names are in `handoff/`. Sizes are bytes / LF lines, with CR 0 in every prompt file.

| label | sha256 (8) | deployed (UTC) | change | request | report |
|---|---|---|---|---|---|
| backup-desk-chief-system-b87d7c9e.md, 27,604 / 455 | b87d7c9e | NOT FOUND; it was on the template at the 2026-11-19T06:51Z read | First Desk v2 prompt ("the agent decides, the guard limits"), model smodel. QCA version NOT FOUND, and no scheduled fire ran it. It was replaced the same morning by the pre-open revisions 2ead2f25, 52464e4f, 9925ff8c, 14240f5a and b1272ff6, which have no files here. | handoff/deploy-request-2026-11-19-desk-v2.md | reports/0653-handoff-check.md |
| v2_desk.md, 35,348 / 566 | a71a87ba | 2026-11-19, in the 11:47-11:55Z window; exact time NOT FOUND | The b1272ff6 text plus margin use when `state` prints MARGIN ON, and `max_power_long` added to the step-2 cash.json capture. Shipped with guard 4a5eafc7, margin off. Model smodel. QCA version NOT FOUND; it was replaced by about 12:12Z. | handoff/REQUEST-margin-install.md | reports/1156-margin-install.md |
| v2_desk-d7ab.md, 36,344 / 580 | d7abf29c | 2026-11-19, by 12:12Z (window 12:00-12:12Z) | QCA v26-v29, all on this text; only the model changed: v26 smodel; v27 fast at 15:24:56Z (REQUEST-fallback-fast-2026-11-19.md); v28 smodel at 16:56:38Z; v29 fast at 17:46:57Z, with fires to 2026-11-20T19:02Z. The text adds a time exit for every position, and ANT is traded on its first 5 minutes with stops up to 12%, sized from risk. Risk Manager: "Do all of it. All approved." (SOXL stop ceiling 15.1%, ANT 12%, time stops, trailing exits). An earlier send stored e796d689, which had a line-wrap defect; it was replaced before install. | handoff/REQUEST-approvals-2026-11-19.md | reports/1212-approvals.md; versions in 1540-fallback-fast.md, 1749-switch-fast-1246.md and report 1855 |
| v2_desk-b513.md, 32,251 / 521 | b513fc7d | 2026-11-20T19:10:42Z (system only, model stays fast) | QCA v30, fires 19:12-20:47Z on 20 Nov. d7abf29c minus the section "Event: the ANT listing (2026-11-19)" (59 lines); nothing else changed. Risk Manager: "Delete that ANT section now.". | handoff/REQUEST-remove-ant-section-2026-11-20.md | reports/1913-remove-ant.md; fire window: `<Q>/2026-11-27/e314f032/work/maxignore/ev/sessions_desk.json` (cb980547) |
| v2_desk-46077d25.md, 42,527 / 669 | 46077d25 | 2026-11-21T13:42:14Z (repair read-back); drive 13:31:11Z (handoff/HANDOFF.md lines 52, 138) | QCA version NOT FOUND (no fire before d6b0569b). The top-10 weekend batch: REGIME and protect-floor rules for config 8c2a7d52 and guard dd0eb56f (day stop 3%, stock stop 5%, SOXL out, index ETFs 2.5% stop and 80% cap, short exposure 1.00, protect floor, order and cash recapture). The first write at 13:39:34Z stored a truncated text (cc3c8c1f, 25,698 B). Risk Manager: "Get into the top ten first"; "Follow the handbook, but whatever it does not forbid counts as allowed"; "Leave the ETFs out of it". | handoff/REQUEST-weekend-batch-2026-11-22.md | reports/1152-weekend-batch.md |
| v2_desk-d6b0569b.md, 43,895 / 685 | d6b0569b | 2026-11-23T07:34:29Z; drive 07:50:00Z | QCA v33, fires 14:32-15:12Z on 23 Nov. Step 3 gains a read-only command that prints the latest app/audit/audit-*.md, and the rule to answer each item once in the journal (ACCEPT, DECLINE or REQUEST): lines 284-285 replaced by 18 lines (284-301), net +16. Risk Manager: "Install it". | handoff/REQUEST-auditor-partB-go-2026-11-23.md (Part B of REQUEST-auditor-2026-11-23.md) | reports/0754-auditor-partB.md; version and fire window: `<Q>/2026-11-27/e314f032/work/maxignore/ev/sessions_desk.json` (cb980547) |
| v2_desk-d8d927cc.md (MIDDLE), 43,996 / 685 | d8d927cc | 2026-11-23T15:19:10Z, mid-session; drive 15:35:11Z | QCA v34, fires 15:22-15:52Z. Margin on at 1.5x NAV; index-ETF cap 80% to 100%; per-position risk 1.2% to 1.5%; the single-stock 40% and the 3% day stop stay. Risk Manager: "Middle version"; "I want the middle one. Put it live right now, in the next gap between runs.". This text is the base of the EXTREME and MAX diffs. | handoff/REQUEST-margin-middle-2026-11-23.md | reports/1540-middle-live.md; version and fire window: `<Q>/2026-11-27/e314f032/work/maxignore/ev/sessions_desk.json` (cb980547) |
| v2_desk-0607e182.md (EXTREME), 45,486 / 709 | 0607e182 | 2026-11-23T15:57:45Z; drive 16:05:46Z | QCA v35, fires 16:02-20:47Z. Inserts one 24-line block, "RISK MANAGER OVERRIDE FOR 2026-11-23", after `## Purpose` (diff 644b5eac, 1,995 B): day red line -10%; no per-position risk cap; stop ceilings of -15% for stocks and leveraged ETFs, -2.5% for index ETFs and -40% for options; option premium 15% per trade and 40% in all; margin 2x NAV; shorts to 200% NAV; the 15:32 flatten kept. Risk Manager: "Let it run free today; the extreme tier.". Live until the first S1 revert write at 22:50:00Z. | NOT FOUND (no REQUEST file; the decision is quoted in the report) | reports/1607-extreme-live.md; version: reports/1502-max-first-fire.md ("version":35) and `<Q>/2026-11-27/e314f032/work/maxignore/ev/sessions_desk.json` (cb980547, also the fire window) |
| v2_desk-d8d927cc.md, restored, 43,996 / 685 | d8d927cc | 2026-11-23T22:55:50Z. The first write at 22:50:00Z stored 43,992 B (9415c34d) and was corrected. | QCA version NOT FOUND (no fire before MAX at 02:48:26Z). The EXTREME grant was for 23 Nov only, so the desk returns to the standing middle version ("From here on, just keep everything fully automatic."). | handoff/REQUEST-extreme-revert-2026-11-24.md | reports/2310-final-S1.md |
| v2_desk-d37660a7-MAX.md, 47,446 / 739 | d37660a7 | 2026-11-24T02:48:26Z; drive 02:42:33Z | QCA version NOT FOUND (no session ran it; replaced at 05:24:35Z). Inserts one 54-line MAX MODE block after `## Purpose` (diff 9117b570, 3,981 B). Overnight holding is allowed. Day stop -20%; stop ceilings -30% for stocks and ETFs, -70% for options; no per-position cap. Longs to 2x NAV, shorts to 1x, longs plus shorts at most 2x. SPY, QQQ, IWM, DIA, TQQQ, SQQQ, SOXL and SOXS may go to 100%. Options long only, 10% NAV per trade and 30% in all. 1x NAV before the 26 Nov closure; the 27 Nov half-day flatten applies; the desk sends no requests. Risk Manager: "Write a risk-seeking investor model, MAX, that goes for the largest possible profit … anything is allowed, including holding overnight, buying ahead of the open, leverage and shorting"; "It has to go live today.". | handoff/REQUEST-max-mode-2026-11-24.md | reports/0256-max-live.md |
| v2_desk-1ddf3122-MAX.md, 48,161 / 750 | 1ddf3122 | 2026-11-24T05:24:35Z | QCA v39, fires 13:55-15:02Z on 24 Nov. Changes only the MAX block (diff 96e7863d, 2,405 B): entries from 08:50; a "Pre-market" paragraph for the 08:55 fire, with quotes from pre_price; 08:55 added to the fire list. DESK-V1P was created under the same request. Risk Manager: "MAX has to break out of these shackles. They are the earlier model's limits. Once the research report is out, MAX can make all of its decisions.". | handoff/REQUEST-max-premarket-2026-11-24.md | reports/0607-max-premarket.md; version: reports/1502-max-first-fire.md (v39) and `<Q>/2026-11-27/e314f032/work/maxignore/ev/sessions_desk.json` (cb980547, also the fire window) |
| v2_desk-2e0e49f6-MAX.md, 49,647 / 772 | 2e0e49f6 | 2026-11-24T15:15:29Z; drive 15:16:38Z. The first write was truncated (31,516 B, 44df4f43) and corrected. | QCA v41, fires 15:32-20:47Z on 24 Nov. Inserts one 22-line "Released rules" bullet (diff bcad4923, 2,105 B). It frees the before-10:00 rule, the direction rule, the 40% test for index ETFs, the option-expiry rule, the last-hour and time stops, the +5% target and protect floor, and the 3% / 1.5% rules. Still binding: the absolute rules, the competition rules, the guard, the numbered procedure, 2x NAV longs plus shorts, and 1x NAV before 26 Nov. Risk Manager: "Release whatever can be released, at today's close or during the session.". | handoff/REQUEST-max-release-2026-11-24.md | reports/1600-max-release.md; fire window: `<Q>/2026-11-27/e314f032/work/maxignore/ev/sessions_desk.json` (cb980547) |
| v2_desk-972f21f6-MAX.md, 51,203 / 796, LIVE TO THE END | 972f21f6 | 2026-11-24T22:59:05Z, first write, no correction | QCA v42, sessions 2026-11-25T13:55:01Z to the 2026-11-27T12:04:46Z manual run. Inserts one 24-line "FULL RELEASE" bullet before "Unchanged and never to be broken" (diff 2236feb6, 2,227 B). It drops the limits on position count, style, shorts (to 2x), option premium and expiry, and ETFs (all to 100%), and voids the 1x-before-26-Nov rule. The -20%/-30%/-70% backstops and the competition limits stay. It also adds advice on broker refusals. Risk Manager: "Lift every limit on MAX today. Whatever the competition does not strictly forbid, MAX may do on its own.". Still the template system at 2026-11-27T13:19:15Z. | handoff/REQUEST-max-free-2026-11-25.md | reports/2310-max-free.md; reports/2123-max-ignore-limits-2.md; version: reports/2010-early-fire.md (version 42) and `<Q>/2026-11-27/e314f032/work/maxignore/ev/sessions_desk.json` (cb980547, also the session range) |
| v2_desk-d5144180-SELF.md, 51,019 / 792 | d5144180 | NOT DEPLOYED | See section 4. | handoff/REQUEST-max-selfdecide-2026-11-26.md | reports/2352-final-S3.md |
| v2_desk-3195ac9d-SELF2.md, 51,016 / 792 | 3195ac9d | NOT DEPLOYED | See section 4. | handoff/REQUEST-max-ignore-limits-2026-11-27.md (part C of REQUEST-lastday-go-2026-11-27.md) | reports/2123-max-ignore-limits-2.md; reports/2026-max-ignore-limits.md |

Package copies in `keel/agents/`:

- `desk-manager.MAX.972f21f6.md` (51,229 B, c6215abc) and `desk-manager.MIN.0607e182.md` (45,512 B, 001391de) differ from the deployed files only by the account masks. The line counts are the same.
- The file labelled MIN is 0607e182, the one-day EXTREME override. It was live only from 2026-11-23T15:57:45Z to 22:50:00Z (v35). The standing text before and after it was d8d927cc (MIDDLE).
- The diffs in `keel/agents/history/` are mask-only copies: 44e83d10, 28704482, 96e7863d, 8713ba93 and 6f144feb. There is no diff for d6b0569b to d8d927cc or for any earlier step.

Manager facts NOT FOUND:

- Template versions 31, 32, 36, 37, 38 and 40 appear in no session template snapshot or report. The desk-chief agent record (agent_…1bd07d) has its own version numbering (agent v34 ran with template v35 on 23 Nov, and agent v40 with template v41 at 2026-11-24T15:32Z), so "version 40" in `<Q>/2026-11-24/c53d73a1/work/maxrel/ev/fire_evt_session_updated.json` is the agent version, not template v40.
- The template version of the scheduled fires of 27 Nov (08:55-12:52 ET): no session list was read after 12:25Z that day. The template record was unchanged at 13:19:15Z.
- There are no files for the pre-open revisions of 19 Nov: 2ead2f25, 52464e4f, 9925ff8c, 14240f5a and b1272ff6.

---

## 2. Research (desk-research)

Role: the read-only research analyst. It writes the PREOPEN section of `app/research/brief-<date>.md` on the drive, and until 23 Nov also the MIDDAY section. The Desk Chief reads that brief at every fire.

| Field | Value |
|---|---|
| Template | tmpl_…9e10ed, name `desk-research`, description "Research analyst (read-only) for the Desk v2: writes the pre-open and midday brief", status active |
| Model | smodel from creation (19 Nov, about 08:13Z; sessions on v1, v3 and v5). Changed to `fast` on 20 Nov at 21:43-21:44Z and read back at 21:48Z (REQUEST-fast-models-2026-11-21.md, Risk Manager: "Change it after the close."; report 2149). Every later read shows fast: 21 Nov 13:18:18Z, 25 Nov, and 27 Nov at 11:32Z, 12:01:45Z and 13:19:15Z. No other name for `smodel` or `fast` is given. |
| Agent tools | `agent_toolset_20260401`, always_allow: Bash, Read, Write, Glob, Grep, WebSearch, WebFetch |
| Managed tools | drive |
| MCP | `moomoo`, type url, https://mcp.moomoo.com/mcp. Default always_deny, with 9 tools enabled always_allow: quote_market_snapshot, quote_stock_quote, quote_cur_kline, quote_history_kline, quote_market_state, quote_stock_screen, quote_option_expiration_date, quote_unusual_capital, quote_unusual_technical. No sim_trade_*, trading_*, account_* or crypto_* tool. |
| MCP tool history | 6 tools at creation. quote_option_expiration_date was added on 19 Nov before 11:31:38Z (report 1137). quote_unusual_capital and quote_unusual_technical were added on 19 Nov between 12:20Z and 12:46Z, with the system unchanged (report 1245). There was no change after that: report 2149 says unchanged, and the 27 Nov field compare differs only in created_at and updated_at. |
| Vault | vault_…98pua4, enabled |
| Skills | 7 custom skills bound with version "latest" (no pinned number): moomoo-news-search (…6a4h7o), moomoo-stock-digest (…iijt3g), moomoo-unusual-capital-flows (…02h5uv), moomoo-unusual-derivatives-activity (…tsj5gb), moomoo-unusual-technical-signal-alerts (…st2s23), moomoo-comment-sentiment (…578vif), moomoo-quote (…0mdb1g). The 2026-11-17 project record (`<Q>/2026-11-17/cee92d09/agents/AGENTS.md` §4) lists their then-latest versions: news-search 1794895624561552, stock-digest 1794895643994815, unusual-capital-flows 1794895657849758, unusual-derivatives-activity 1794895681048938, unusual-technical-signal-alerts 1794895690572406, comment-sentiment 1794895585296084, quote 1794895632259165. The version "latest" resolved to on later runs is NOT FOUND. The request forbade moomoo-trading, moomoo-sim-trading and moomoo-grid-strategy, and none of them is bound (REQUEST-research-and-limits.md Part 3; report 0818). |
| Runtime gap | Report 0818 found the moomoo CLI missing from the runtime. The three unusual-* skills skipped themselves and moomoo-quote went unused; news came from the HTTP endpoint and quotes from the MCP tools. Whether this was fixed: NOT FOUND. |
| Other | multiagent null; environment env_…0n7473 |
| Source | `ev2/067_get_forward_template_tmpl_…9e10ed.json` = `ev2/pre_research_template.json`: 14,660 B, sha256 5bc20b9a, read at 2026-11-27T13:19:15.265Z (`ev2/payload_index.json`). It is byte-identical to `c_final_research_template.json` from the 12:01:45Z restore. |

Schedules that start it. Both run America/New_York cron, new_session, max_concurrent_runs 1, max_attempts 1, timeout 720,000 ms, no sinks.

| Schedule | Created | Message | Cron history | State |
|---|---|---|---|---|
| DESK-R1 sched_…fe9598 | 2026-11-19T08:13:24Z | "Run the V2 research brief: PREOPEN" | `40 8 * * 1-5`, then `40 8 23-25,27 11 *` at 2026-11-21T14:13:16Z (report 1152) | Paused 19 Nov 11:15:48Z (report 1118) and unpaused 14:05:27Z (report 1405); no run on 19 Nov. Completed runs at 13:40Z on 20, 23, 24 and 25 Nov. Active at 2026-11-27T13:16:32Z with last_run_at 2026-11-25T13:40:00Z. The outcome of the 27 Nov 13:40Z run is NOT FOUND. |
| DESK-R2 sched_…6a506c | 2026-11-19T08:13:24Z | "Run the V2 research brief: MIDDAY" | `40 11 * * 1-5`, then `40 11 23-25 11 *` at 2026-11-21T14:13:12Z | Runs at 16:40Z on 19, 20 and 23 Nov. Archived 2026-11-23T23:05:15Z by S1 cut #1 (report 2310-final-S1, FINAL-DIRECTIVE-2026-11-24.md). The pre-cut record is `handoff/DESK-R2-record-before-S1-cut.json` (5203406e, 1,233 B). Report 2352-final-S3 calls it "deleted", but the S1 call was archive_forward_schedule. |

<!--
Retrieved at (UTC): 2026-11-27T13:19:15Z
Agent ID: tmpl_…9e10ed (desk-research)
Cloud version: NOT FOUND for the state after 2026-11-27T11:58:28Z; last version returned by QCA: 8
Local revision: research.2a8c9ebf
Change summary: weekend-batch prompt 2a8c9ebf, live from 2026-11-21T13:18:18Z. The 27 Nov W3 write (016e8466) and a one-word mis-restore (1295e0c5) were followed by the exact restore of 2a8c9ebf at 12:01:45Z.
-->

The cloud versions come only from `template.version` on session records. v1: 19 Nov sessions at 08:13:29Z, 11:02:14Z and 11:05:27Z. v3: 19 Nov 11:31:38Z. v5: R2 on 19 Nov 16:40Z, and R1 and R2 on 20 Nov. v8: R1 23 Nov 13:40Z, R2 23 Nov 16:40Z, R1 24 Nov 13:40Z and R1 25 Nov 13:40:01Z (`<Q>/2026-11-26/c66792b2/work/lastday-go/ev/bc_sessions_research_all.json`, report 1502-max-first-fire.md). No session record exists after the three template writes of 27 Nov.

Version table. Line 6 of every deployed research prompt names the competition account (COMP-ACCT).

| label | sha256 (8) | deployed (UTC) | change | request | report |
|---|---|---|---|---|---|
| research.0cb5e701, 3,536 / 66 (local copy `<Q>/2026-11-19/2c9c8c85/.verify/research_old.md`) | 0cb5e701 | Template created 2026-11-19T08:13:06Z; no drive copy | QCA v1, model smodel. First prompt: a read-only analyst that writes one PREOPEN or MIDDAY section of at most about 80 lines (regime, ET calendar, an avoid list, a watchlist with levels and invalidation, sources). The template was created with 6 quote tools, 7 skills and no trading tools; DESK-R1 and DESK-R2 were created at the same time. Risk Manager: "This paper trade is short, so go hard for short-term return…". | handoff/REQUEST-research-and-limits.md (Part 3) | reports/0818-part3-research.md; reports/1137-aggressive-brief.md |
| v2_research.md, 5,847 / 94 | 56fe5e39 | 2026-11-19, after 11:05:27Z and before 11:31:38Z; exact time NOT FOUND | QCA v3, model smodel. Rewritten as an "aggressive" analyst with a Mandate section: about 3-4% of NAV in stop risk under the 6% day red line; best idea up to the 40% per-stock maximum; stops at 1-1.5x the daily range; options, leveraged ETFs and shorts. It adds an option-contract lookup step, and the brief grows to about 90 lines. quote_option_expiration_date was added (7 tools). The first install had a stray '>' and was fixed by a second update (v1 to v3). Read-back cmp SAME. | NOT FOUND as a REQUEST file; recorded as T5 in handoff/HANDOFF.md | reports/1137-aggressive-brief.md |
| v2_research-dd61.md, 6,761 / 105 | dd61c950 | System 2026-11-19, in the 12:00-12:12Z window (exact time NOT FOUND); tools 12:20-12:46Z; no drive copy | QCA v5, model smodel. Adds 11 lines: an exit in time as well as price for every trade (part at T1, trail the rest, a time stop at about 90 minutes); wide-range names sized from their stop; listings use their first 5 minutes; stop ceilings US.SOXL 15.1% and US.ANT 12%, and the ANT mandate. Risk Manager: "Do all of it. All approved.". Report 1245 then enabled quote_unusual_capital and quote_unusual_technical (9 tools), with the system unchanged. The QCA version of the 12:12-12:45Z state (7 tools) is NOT FOUND. | handoff/REQUEST-approvals-2026-11-19.md (system). The tools change has no REQUEST file (report 1245). | reports/1212-approvals.md; reports/1245-unusual-tools.md; reports/1405-r1-resume.md |
| v2_research-775f.md, 6,564 / 102 | 775f327c | 2026-11-20T21:43Z. That call also carried an older read-back as system; it was corrected at 21:44Z and read back at 21:48Z. No drive copy. | QCA version NOT FOUND, model fast. This is dd61c950 without the ANT mandate and the ANT 12% ceiling; SOXL 15.1% stays and the Listings line is generic. The model moved from smodel to fast in the same request. Risk Manager: "Change it after the close.". No scheduled run used it. | handoff/REQUEST-fast-models-2026-11-21.md | report 2149 |
| v2_research-2a8c9ebf.md, 12,163 / 176 | 2a8c9ebf | Template 2026-11-21T13:18:18Z; drive copy app/prompts/v2_research.md at 13:12:46Z (the first drive copy); both times from handoff/HANDOFF.md lines 55, 137 | QCA v8, model fast. The weekend-batch rewrite for the week of 23 Nov. Goal: finish top-10 with a clean risk record. 3% day red line; about 1.2% of NAV per idea at its stop; the protect floor; an index ETF up to 80% with a -2.5% ceiling; options only 2-4 weeks out (2026-12-11 or 2026-12-18); before 10:00 ET at most one small entry; direction set per market; a mandatory first line `REGIME:` that only a MIDDAY section can flip; a limits block dated 23 Nov (margin OFF, shorts up to 100%, half-day times for 27 Nov). The update sent only the system field. Risk Manager: "Get into the top ten first"; "Follow the handbook, but whatever it does not forbid counts as allowed"; "Leave the ETFs out of it"; "Go with this.". | handoff/REQUEST-weekend-batch-2026-11-22.md | reports/1152-weekend-batch.md; re-verified in 2352-final-S3.md, 1210-lastday-go-3.md, 2123-max-ignore-limits-2.md |
| v2_research-f9c188f7.md, 12,201 / 176 | f9c188f7 | NOT DEPLOYED | See section 4. | handoff/REQUEST-margin-middle-2026-11-23.md (step M3) | reports/1540-middle-live.md |
| v2_research-c73cd62c-SELF.md, 12,246 / 191 | c73cd62c | Drive only, 2026-11-27T11:51:03Z to 12:00:03Z; never stored on the template | See section 4. | handoff/REQUEST-lastday-go-2026-11-27.md (part C) | reports/1210-lastday-go-3.md |
| template state 016e8466 (W3 write), 12,246 / 191 | 016e8466 | 2026-11-27T11:58:28Z to 12:00:52Z | QCA version NOT FOUND. The template stored a retyped c73cd62c with three line-wrap differences (6 lines removed, 6 added), so the exact-hash gate failed. Model, tools, MCP, skills and vault were unchanged. Hash computed on the stored system in `<Q>/2026-11-26/c66792b2/work/lastday-go-3/ev/c_w3_research_readback.json`. | handoff/REQUEST-lastday-go-2026-11-27.md (part C, W3) | reports/1210-lastday-go-3.md |
| template state 1295e0c5 (first restore attempt), 12,163 / 176 | 1295e0c5 | 2026-11-27T12:00:52Z to 12:01:45Z | QCA version NOT FOUND. The first restore stored 2a8c9ebf with one word changed: "Since last brief (MIDDAY only)" became "(MIDDLE only)". It was live for 53 s, then overwritten. Hash computed on the system in `c_w3_research_restore_update.json` (same folder). | handoff/REQUEST-lastday-go-2026-11-27.md (failure rule: restore) | NOT FOUND (no report mentions it; the 1210 evidence manifest leaves the file out) |
| v2_research-2a8c9ebf.md, restored, 12,163 / 176, FINAL | 2a8c9ebf | Drive 2026-11-27T12:00:03Z (RESTORE_GATE_OK); template 12:01:45Z; unchanged at 13:19:15Z | QCA version NOT FOUND (last returned: v8), model fast. The drive was copied back from backup/pre-selfdecide-2026-11-27/. The template system is exact 2a8c9ebf. Compared with the W0 read (payload 1bc62280), only created_at and updated_at differ. | handoff/REQUEST-lastday-go-2026-11-27.md (failure rule); handoff/REQUEST-max-ignore-limits-2026-11-27.md | reports/1210-lastday-go-3.md; reports/2123-max-ignore-limits-2.md (final OLD/OLD) |

Research notes:

- Package copy `keel/agents/research.2a8c9ebf.md` is the deployed file with line 6 redacted (12,165 B, ad2e19bf). It is not byte-identical to the deployed 2a8c9ebf. `keel/agents/history` has no research diffs.
- From 23 Nov on, the live research prompt still stated the limits of 23 Nov: margin OFF, 3% red line, 80% ETF cap. The two texts meant to update it, f9c188f7 and c73cd62c, never went live.
- On 25 Nov the Risk Manager's corrections were appended to that day's brief file instead (REQUEST-cadence-note-2026-11-25.md, REQUEST-note2-2026-11-25.md, REQUEST-note3-2026-11-25.md). REQUEST-note2: "Today's brief was written with the research agent's old limits, and the first MAX fire followed them."
- In the package, the "What it starts" column of `schedules/schedules.md` shows the schedule description for R1 and R2, not the initial message.

Research facts NOT FOUND:

- The QCA version of the 775f327c state and of the intermediate writes on 19-20 Nov.
- The QCA version after the 27 Nov writes.
- Exact update times of 56fe5e39 and dd61c950.
- Template updated_at for versions before 2a8c9ebf. No full template record was saved before 25 Nov; only created_at 2026-11-19T16:13:06+08:00 is known, from report 0818.

---

## 3. Audit (desk-audit)

Role: an independent, read-only post-close auditor. It writes `/data/drive/v1/app/audit/audit-<trade date>.md`, which desk-chief reads at the next session's fires (step 3 of d6b0569b and later).

| Field | Value |
|---|---|
| Template | tmpl_…6dcf12, name `desk-audit` |
| Model | `fast`. Read back as fast at create (report 0154, A2), after the 74ab740f write (0311, R1.3) and after the 4a3b28b0 write (0631, R1.4). |
| Agent tools | `agent_toolset_20260401`, enabled_tools exactly Bash, Read, Write, Glob, Grep, always_allow. No WebSearch or WebFetch, and no broker, order, quote or trading tool. The prompt limits a run to at most 5 tool calls and forbids running v2_guard.py. |
| Managed tools | drive |
| MCP / vault | `mcp_servers []`, `vaults {}` |
| Skills | `skills []` |
| Other | multiagent null; environment env_…0n7473 |
| Source | The read-back tables in reports 0154, 0311 and 0631. No get_forward_template JSON for this template is on file. |

Schedules that start it. Both run America/New_York cron, message "Run the V2 audit: CLOSE", new_session, concurrency 1, attempts 1, timeout 720,000 ms, `sinks []`.

| Schedule | Created | Cron | State |
|---|---|---|---|
| DESK-AU sched_…753a09 | 2026-11-23T06:30:04Z | `20 16 23-25 11 *`, start 2026-11-23T07:00:00Z, stop 2026-11-26T06:00:00Z | Runs: 23 Nov 21:20Z completed (audit-2026-11-23.md, 37 lines); 24 Nov 21:20Z completed (audit-2026-11-24.md, 31 lines). Archived by the platform at 2026-11-25T21:20:06Z (`<Q>/2026-11-26/c66792b2/work/final-S3/ev/sched_au_archived.json`, a4ce9aea). |
| DESK-AU2 sched_…5c2a89 | 2026-11-23T06:30:11Z | `20 13 27 11 *`, stop 2026-11-28T06:00:00Z | Paused (manual) at 2026-11-27T10:41:59Z under REQUEST-lastday-go part A (report 1050). last_run_at null, so it never fired. |

There is no Slack sink. create_forward_schedule returned HTTP 400 for a Slack sink on this template (report 0631, "Deviation: no Slack sink"). The audit headline reached the Slack DM through DESK-AUS and DESK-AUS2 on the reporter template (section 4).

<!--
Retrieved at (UTC): 2026-11-23T06:11Z (template updated_at as read back in report 0631; the seconds and the exact read time are NOT FOUND)
Agent ID: tmpl_…6dcf12 (desk-audit)
Cloud version: 5
Local revision: v2_audit-4a3b28b0
Change summary: trimmed auditor (digest capped at 12,000 characters, at most 5 tool calls); rehearsal 3 passed; DESK-AU and DESK-AU2 created.
-->

Cloud versions: v3 after the 74ab740f write (report 0311: "template now version 3"); v5 after the 4a3b28b0 write (report 0631: "Template version 3 -> 5", with rehearsal 3 run on v5). The version for c51954fd is NOT FOUND. The template version used by the DESK-AU runs is NOT FOUND, because run records carry only schedule_version.

Version table.

| label | sha256 (8) | deployed (UTC) | change | request | report |
|---|---|---|---|---|---|
| v2_audit-c51954fd.md, 9,390 / 171 | c51954fd | Drive 2026-11-23T02:01:56Z. Template created 02:03:37Z with a truncated system (9,258 B, 168 lines), fixed by a system-only update at 02:05:34Z (cmp-identical). | QCA version NOT FOUND. First auditor prompt: read-only, five tools, no authority. Risk Manager: add an auditor role that gives independent advice to desk-chief and the developer; "Add it." Rehearsal A3 FAILED (cancelled, no audit file) because of whole-file reads. The A4 schedules were not created. | handoff/REQUEST-auditor-2026-11-23.md | reports/0154-auditor.md |
| v2_audit-74ab740f.md, 13,246 / 214 | 74ab740f | Drive 2026-11-23T03:23:03Z; template 03:27:53Z (cmp-identical) | QCA v3. Risk Manager: "Slim it down; if that does not work, pause it.". The whole run is one bounded Python digest, at most 3 bounded checks of about 60 lines, and one Write; at most 5 tool calls; no whole-file reads. Rehearsal 2 FAILED (9 tool calls, one 427-line Read of a spilled /tmp/tool-outputs file). The auditor was paused with no schedule (R3'). | handoff/REQUEST-auditor-rerun-2026-11-23.md | reports/0311-auditor-rerun.md |
| v2_audit-4a3b28b0.md, 13,770 / 224, LIVE TO THE END | 4a3b28b0 | Template updated_at 2026-11-23T06:11Z (seconds NOT FOUND); drive in the 05:22Z-06:31Z run, exact time NOT FOUND | QCA v5. Risk Manager: "Trim and retry". Digest output capped at 12,000 characters, essentials first. The daily report is shown as Result, Fills and Alerts only. At most 10 fires and the last 15 journal lines are detailed. Reading /tmp/tool-outputs, the brief or any file the digest summarised is forbidden. Rehearsal 3 PASSED: 157 s, 5 tool calls, digest 11,306 characters. DESK-AU and DESK-AU2 were then created. | handoff/REQUEST-auditor-retry2-2026-11-23.md | reports/0631-auditor-retry2.md; drive hash re-read in 0817-auditor-partB-recheck.md and 0846-audit-forward.md |

Audit notes:

- Report 0817 found that an earlier local-Qoder report (0754, Part B) had composed a block it labelled raw. The read-backs above are trusted because they equal hashes predicted in advance in the REQUEST files.
- Package copy `keel/agents/audit.4a3b28b0.md` is 13,772 B, 72a35fc9. It differs from the deployed file only at line 9 (account masked).
- Package `schedules/schedules.md` shows DESK-AU and DESK-AU2 as active, which was their state on 25 Nov. By 27 Nov, DESK-AU was archived and DESK-AU2 paused.
- NOT FOUND: an agent id other than the template id, and the drive install time of 4a3b28b0.

---

## 4. Slack reporter

Role: the Slack-bound template that posts to the Risk Manager's DM. It runs DESK-V1W (midday watch), DESK-V1S (daily summary after the close), and DESK-AUS / DESK-AUS2 (audit headline forward). It has no system prompt: its instructions are the schedule messages. It is not the desk-audit agent.

| Field | Value |
|---|---|
| Template | tmpl_…5f0cce, name "Moomoo Ultimate Trader". The 2026-11-17 project record (`<Q>/2026-11-17/cee92d09/agents/AGENTS.md`) gives agent_…7z760v, version 2, as of 2026-11-17T07:30:49Z. No later agent id is on file. |
| Model | `fast` at v18 from 2026-11-20T21:46:50Z (report 2149). This is confirmed by the session template snapshot of the DESK-V1W run at 2026-11-25T17:39:00Z (`<Q>/2026-11-26/c66792b2/work/final-S3/ev/sessions_1125.json`). History: smodel until 2026-11-19T15:07:16Z, then fast as v16 (report 1525), smodel again at 2026-11-19T16:20:08Z (report 1620, because the fast model posted a preamble instead of the WATCH line), and fast at v18 (report 2149). Before that, the 2026-11-17 project record shows model "ultimate". |
| Agent tools | always_allow: Bash, Read, Write, Edit, Glob, Grep, WebFetch, WebSearch, ImageSearch, ImageGen, DeliverArtifacts. Read back at v16 (1525) and stated unchanged through v18 (2149, HANDOFF.md). |
| Managed tools | create_forward_schedule, delete_forward_schedule, list_forward_schedules, update_forward_schedule, drive |
| MCP | `moomoo`, url type, mcp.moomoo.com/mcp. The mcp_toolset default is always_deny, with only quote_stock_quote and quote_market_snapshot enabled. No sim_trade_*, trading_* or order tool. |
| Vault | vault_…98pua4, enabled |
| Skills | `skills []` |
| System | "" (empty) |
| Source | Backup `<Q>/2026-11-19/2c9c8c85/.verify/pre-v1w-2026-11-19/slack-template-before.json` (1,153 B, sha256 ed1f394a), the hash HANDOFF and report 1525 record. Its label says read_at 2026-11-19T15:14Z, but its content is the state before the 15:07:16Z model change (model smodel). Both are given as on file. No 27 Nov read of this template is on file. |

The four schedules below all carry a Slack sink of type im_channel with target type user, which is the Risk Manager's DM (ids withheld). All run new_session, concurrency 1, attempts 1.

| Schedule | Created | Cron history | Timeout | State |
|---|---|---|---|---|
| DESK-V1W sched_…ec7ea1, the watch ("Risk auditor: 15 minutes after each trading fire…") | 2026-11-18T13:24:55Z | `12,42 9-16 * * 1-5`, then `9,39 9-16 * * 1-5` (2026-11-19T15:07:01Z, report 1525), then `9,39 9-16 23-25,27 11 *` (report 1152), then `39 9-16 23-25,27 11 *` (S1 cut 2, 2026-11-23T23:05:23Z), then `39 12 23-25,27 11 *` (C1, 2026-11-23T23:45Z, REQUEST-cadence-2026-11-24.md) | 720,000 ms | Paused (manual) at 2026-11-27T10:41:59Z (report 1050) |
| DESK-V1S sched_…b05f1b, the daily summary ("one DAILY line plus the summary command output after the close") | 2026-11-18T13:25:06Z | `5 16 * * 1-5`, then `5 16 23-25,27 11 *` | 720,000 ms | Active at 2026-11-27T13:16:32Z. The 27 Nov 21:05Z outcome is NOT FOUND (after this record was written). |
| DESK-AUS sched_…fc647e, audit forward | 2026-11-23T08:39:07Z | `35 16 23-25 11 *`, start 2026-11-23T08:40:00Z, stop 2026-11-26T06:00:00Z | 300,000 ms | last_run_at 2026-11-25T21:35:00Z in the archived record (reports/2352-final-S3.md). The N1 list taken after the 2026-11-25T13:33:21Z update (`<Q>/2026-11-25/9811aa17/ev/n1-schedules.json`, 8481963d) still showed 2026-11-24T21:35:00Z. Archived by the platform at 2026-11-25T21:35:07Z (`sched_aus_archived.json`, b393410d). Whether the 23 and 24 Nov runs were delivered is NOT FOUND. |
| DESK-AUS2 sched_…7bee83, audit forward | 2026-11-23T08:40:07Z | `35 13 27 11 *`, stop 2026-11-28T06:00:00Z | 300,000 ms | Paused (manual) at 2026-11-27T10:41:59Z; it never ran |

A conversational Slack entry on this template, where a DM starts a session, was used for tests on 17 Nov. The Slack command route was STOPPED: a session started from Slack cannot read /data/drive or see the sender id (HANDOFF.md, "Slack command route"; report 0641).

<!--
Retrieved at (UTC): 2026-11-25T17:39:00Z (model and version, from a session template snapshot). Full template fields are from a backup labelled 2026-11-19T15:14Z.
Agent ID: tmpl_…5f0cce ("Moomoo Ultimate Trader"); project record of 2026-11-17: agent_…7z760v
Cloud version: 18
Local revision: no prompt (system ""); messages V1W v4 aeedc5ac, V1S v2 36b8f372, AUS/AUS2 v1 674adb97
Change summary: model fast (v18) and a one-message first line on the V1W and V1S messages, 2026-11-20T21:46Z.
-->

Version table. The 8-hex hashes for messages are of the message text, either in the 27 Nov schedule list (`ev2/048_list_forward_schedules_.json`) or in the backup file named.

| label | sha256 (8) | deployed (UTC) | change | request | report |
|---|---|---|---|---|---|
| Template system prompt, empty, v16 to v18 | e3b0c442 (sha256 of the empty string) | Empty since at least the 2026-11-18 read; v18 fast at 2026-11-20T21:46:50Z | No system prompt; only the model and the messages changed. 1525: fast v16. 1620: back to smodel. 2149: fast v18. | handoff/REQUEST-watch-2026-11-19.md (v16); handoff/REQUEST-watch-1115-2026-11-19.md (smodel); handoff/REQUEST-fast-models-2026-11-21.md (v18) | report 1525; reports/1620-watch-1115.md; report 2149 |
| DESK-V1W message v2 (`.verify/pre-v1w-2026-11-19/v1w-message-before.txt`), 2,204 B | 73cc8f1a | Superseded 2026-11-19T15:07:01Z | The watch message before version 3; the hash matches report 1525 and HANDOFF. | NOT FOUND | report 1525 |
| DESK-V1W message v3 | NOT FOUND | 2026-11-19T15:07:01Z | Adds the IN-PROGRESS rule. | handoff/REQUEST-watch-2026-11-19.md | report 1525 |
| DESK-V1W message v4, 2,613 B, LIVE TO THE END | aeedc5ac | 2026-11-20T21:46:56Z | Adds the one-message first line before the v3 text; nothing else changed. | handoff/REQUEST-fast-models-2026-11-21.md | report 2149 |
| DESK-V1S message v1 (`handoff/slack-v1s-message.pre-fast-2026-11-21.txt`), 375 B | 465c6a15 | Superseded 2026-11-20T21:46:58Z | The original daily-summary message. | NOT FOUND | report 2149 |
| DESK-V1S message v2, 520 B, LIVE TO THE END | 36b8f372 | 2026-11-20T21:46:58Z | First line "Reply with ONE message only…", then the v1 text: run v1_summary.py for today's ET date and reply with one DAILY line plus the output. | handoff/REQUEST-fast-models-2026-11-21.md | report 2149 |
| DESK-AUS / DESK-AUS2 message v1, 576 B | 674adb97 | DESK-AUS 2026-11-23T08:39:07Z; DESK-AUS2 08:40:07Z | New. It runs one awk/grep command over audit-<ET date>.md and replies "AUDIT REPORT" plus the ## AUDIT, STANDING, VERDICT, A1-A4 and D1-D5 lines verbatim, or "AUDIT MISSING for <date>". It exists because desk-audit cannot carry the Slack sink. Risk Manager: "set it up". The F1 test PASSED: the relayed tool_result was 3,054 B (6ec7a2b8). The same hash was computed on the AUS2 record of 27 Nov and on the archived AUS record. | handoff/REQUEST-audit-forward-2026-11-23.md | reports/0846-audit-forward.md |

Reporter notes:

- This Slack-bound template keeps the four forward-schedule management tools, WebFetch and WebSearch, the moomoo MCP (two quote tools, default deny) and the vault. It has no order tool. v2_human was never set on it (report 1152).
- In the package, `schedules/schedules.md` labels V1W, V1S, AUS and AUS2 "reporter", and shows V1W and AUS2 as active (their state on 25 Nov).
- NOT FOUND: a full template payload after v16/v18.

---

## 5. Human command (v2_human)

Role: a fixed procedure that carries one Risk Manager command through the guard with `--source HUMAN`. It was installed only as a drive file. No cloud template was ever created for it or bound to it.

| Field | Value |
|---|---|
| Template | none. REQUEST-weekend-batch step 3d: "No template uses v2_human. Never set it on a template". Report 1152: "No template was given v2_human". HANDOFF.md: "No template uses v2_human". |
| Model | not applicable (no template) |
| Tools | None configured. The prompt names, but nothing ever configured: quote_market_snapshot, quote_cur_kline, quote_option_expiration_date, sim_trade_account_list, sim_trade_cash_info, sim_trade_position_list, sim_trade_history_order_list, sim_trade_input_order, sim_trade_cancel_order, Bash, Read, Write, Edit, Glob, Grep. It forbids trading_*, sim_trade_modify_order, account_* and crypto_*. The planned H3 command template in handoff/deploy-request-2026-11-19-desk-v2.md (same tools, drive, "no schedule bound") was never created. |
| MCP / vault / skills | none configured |
| Slack binding | Intended for the Risk Manager's DM only, gated on the sender's Slack user id. The route was STOPPED because a session started from Slack cannot read /data/drive or see the sender id (HANDOFF.md; report 0641, "Slack route stopped"). The weekend batch called the prompt "Optional: nothing reads it, because the command route is stopped". |
| Schedules | none, by design (deploy-request H3), and none appears in any schedule list on file, including 27 Nov. |

<!--
Retrieved at (UTC): NOT FOUND (no template). Drive file /data/drive/v1/app/prompts/v2_human.md, install mtime 2026-11-21T13:54:24Z (handoff/HANDOFF.md), hash read back as HUMAN_OUT 7f19bc18 in report 1152.
Agent ID: none (no cloud template)
Cloud version: NOT FOUND (no cloud template)
Local revision: v2_human-7f19bc18 (drive only)
Change summary: V2 HUMAN COMMAND fixed procedure v1 installed on the drive in the weekend batch; it replaced drive file 2e6cbb8f. It was never run.
-->

| label | sha256 (8) | deployed (UTC) | change | request | report |
|---|---|---|---|---|---|
| previous drive v2_human.md, 6,735 B | 2e6cbb8f (as the drive printed it) | NOT FOUND | Backed up to backup/pre-top10-2026-11-22/v2_human.2e6cbb8f.md on the drive. There is no local copy. | NOT FOUND | reports/1152-weekend-batch.md |
| v2_human-7f19bc18.md, 8,037 / 167, drive only | 7f19bc18 | 2026-11-21T13:54:24Z (drive mtime, HANDOFF.md); no template | Refuses unless a direct message from the Risk Manager's verified Slack id started the session. Then: begin --source HUMAN, captures, state, plan.json (a literal translation of the command), check, place exactly approved.json, placed, verify, reply. Staged in 4 gated chunks; the first pass failed two gates and was repaired. Read back as HUMAN_OUT 7f19bc18. | handoff/REQUEST-weekend-batch-2026-11-22.md (step 3d) | reports/1152-weekend-batch.md |

Package copy `keel/agents/human-command.7f19bc18.md` is 8,048 B, aa5bf09a. It differs from the deployed file only at lines 15, 31 and 41, where the Slack id and account numbers are masked. The package README lists it as "not used in the record"; it never ran.

---

## 6. Off the desk: nightly reviewer (not Qoder)

Role: a scheduled task, `trading-desk-slack-digest`, on the Risk Manager's PC. It reads the desk's Slack WATCH and DAILY posts and writes a bilingual PDF brief, one Slack note and one email. It is not a Qoder agent.

| Field | Value |
|---|---|
| Definition | The task's SKILL.md, in the scheduling tool's task folder on the Risk Manager's PC (path withheld) |
| Model | NOT FOUND. The scheduled-task record has no model field, and no run transcript is on file. |
| Tools | Slack connector: reads the moomoo bot DM; sends at most ONE message to the user's own DM; uploads at most one PDF to the self DM, only if config.json allows it. Gmail send_message: at most ONE email to the config.json address. Bash/PowerShell to run brief.py; writes only inside `<briefing-folder>` (in/<date>.json, and what brief.py writes under out/ and to history.json); must not edit brief.py or config.json, and is told to "touch nothing else on the computer" (SKILL.md line 10). No separate limit on reads is stated. |
| Hard rules (in SKILL.md) | It never places, changes or cancels an order. It never calls a trading, broker, quote, account or Qoder cloud tool. It changes no schedule. It uses only numbers from Slack or from brief.py. It does nothing after 2026-11-28. |
| MCP / vault / skills | No moomoo MCP and no vault. It uses Slack and Gmail connectors. The task itself is a SKILL.md. brief.py is standard-library Python, and headless Edge prints the PDF. |
| Schedule | cron `20 5 * * 2-6`, local GMT+8 ("At 05:20 AM, Tuesday through Saturday"), jitter 322 s, enabled. Created 2026-11-18T14:11:44Z. Last runs: 2026-11-19T21:25:45.907Z, 2026-11-20T21:25:23.073Z, 2026-11-24T21:26:12.805Z, 2026-11-26T21:25:57.938Z. Next run 2026-11-27T21:25:22Z, as listed at 2026-11-27T18:14:03.656Z. Source: no saved evidence file; these values are the scheduling tool's own task listings (the last at 18:14:03.656Z, with cron, jitter, enabled and next run) and its task-creation record (2026-11-18T14:11:44.715Z), kept in its session log on the Risk Manager's PC (path withheld). The log is still being appended to, so no stable sha256 is given. |

<!--
Retrieved at (UTC): 2026-11-27T19:14:05Z (SKILL.md read and hashed for this record; task listing as of 2026-11-27T18:14:03Z)
Agent ID: trading-desk-slack-digest (scheduled task, not a QCA agent)
Cloud version: not applicable (not a Qoder agent; identified by the SKILL.md sha256)
Local revision: SKILL.md v3 d89b0164
Change summary: desk V2 rules (long and short, V2-* job names, watches at :09/:39), a no-DAILY fallback from history.json, and a stop after 2026-11-28.
-->

| label | sha256 (8) | deployed (UTC) | change | request | report |
|---|---|---|---|---|---|
| v0, Chinese Slack-only digest | NOT FOUND (exists only as the task-creation input in the scheduling tool's session log) | 2026-11-18T14:11:44.715Z | Created with cron `20 5 * * 2-6` and title "Daily trading digest in Chinese (sent to Slack)": a short Chinese digest to the user's own Slack DM. | NOT FOUND (no REQUEST file; not a Qoder change) | NOT FOUND |
| v1, bilingual PDF + Slack + email (the scheduling tool's saved snapshot 1), 10,435 B | 4ed7a067 | 2026-11-18T14:18:41Z (snapshot mtime) | One PDF (English then Chinese, with charts), a short Chinese Slack note and an optional email. | NOT FOUND | NOT FOUND |
| v2, email details (snapshot 2), 11,174 B | bc502a3f | 2026-11-18T14:24:26Z (snapshot mtime; the task list at 14:24:26.943Z shows the title "Daily trading brief (bilingual PDF + Slack + email)") | Extends the email step. | NOT FOUND | NOT FOUND |
| v3, live SKILL.md, 12,299 B, FINAL | d89b0164 | 2026-11-20T19:00:40Z (file mtime; identical to snapshot 3) | Desk V2: long and short trading, V2-* job names, watches at :09/:39, "held" means hand-held only. Adds the no-DAILY fallback from history.json, the email file reference by sha256, and a stop after 2026-11-28. | NOT FOUND | NOT FOUND |
| packaged `reviewer/TASK.md`, 12,047 B | a7ac78cd | Not deployed; package copy | Masked copy of v3: the account becomes COMP-ACCT, the Slack ids become placeholders, and local paths become <briefing-folder>/<desk-repo>, and two tool-loading notes are removed. `reviewer/README.md` is a4e72d86, 1,387 B. | NOT FOUND | NOT FOUND |
| brief.py generator (live `<briefing-folder>/brief.py`), 47,428 B | cfd280af | 2026-11-20T19:00:15Z (file mtime) | Builds the HTML, the email HTML and the PDF from in/<date>.json, and computes every figure. `package_src/reviewer/brief.py` (47,432 B, 6c6f7602) is the live file with the account default masked on 4 lines and the time-zone label written as GMT+8 on 2 lines. `package/keel/reviewer/brief.py` (46,602 B, 33a468e9) is the package_src file with CRLF converted to LF. | NOT FOUND | NOT FOUND |

Reviewer output on file, in `<briefing-folder>/out` (sha256 prefix, local GMT+8 write time):

| Trade date | PDF sha256 (8) | Written (GMT+8) |
|---|---|---|
| 18 Nov | e88d9b6e | 2026-11-19 05:26:59 |
| 19 Nov | 9f23991a | 2026-11-21 02:58:28 (resend) |
| 20 Nov | 147bec16 | 2026-11-21 05:29:28 |
| 23 Nov | a53b4787 | 2026-11-24 05:28:57 |
| 24 Nov | 19c15432 | 2026-11-25 05:29:06 |
| 25 Nov | cb60e3cf | 2026-11-26 05:27:04 |
| 27 Nov | fdc35825 | 2026-11-28 05:29 |

Reviewer gaps:

- Delivery of the Slack notes and emails is NOT verified; no Slack or email tool was used for this record.
- SKILL.md v3 still expects watches at :09/:39 every 10 minutes, but V1W ran hourly from 2026-11-23T23:05Z and only at 12:39 ET from 23:45Z. The prompt was not updated after the cadence cuts.
- The 26 Nov run (last run 2026-11-26T21:25:57.938Z) has no local output; the README says it reported the market closed.
- Two other local scheduled tasks are also off-Qoder automation, but they are outside the reviewer:
  - `desk-request-email` (cron `17,47 0,1,2,3,4,5,22,23 23-28 11 *`) reads Slack and emails only important requests. At 2026-11-27T18:14Z it showed waiting for input.
  - `refresh-trading-desk-dashboard` runs at `30 7 * * *`.
  - Source for both crons and states: the 2026-11-27T18:14:03.656Z task listing in the same session log. Their SKILL.md files hold no cron text.

---

## 7. Guard and config

The guard and the config are drive files, not LLM agents, so QCA returns no version for them; each is identified by its sha256.

All guard and config changes went through hash-gated drive sessions on the Bash-only relay template `deploy-oneoff-2` (tmpl_…a0dc8a, `mcp_servers []`).

### 7.1 Guard: app/scripts/v2_guard.py

The guard is the deterministic risk gate every desk-chief fire runs (begin, state, verify). It reads app/data/config.json and calendar.json, and enforces the backstops, the clock, the protect floor and the ETF caps.

| label | sha256 (8) | deployed (UTC) | change | request | report |
|---|---|---|---|---|---|
| pre-v2 live guard, 121,466 B | c4c0b347 (as the drive printed it; no local copy) | NOT FOUND (already live at the 2026-11-19T06:51Z read) | Guard as recorded in HANDOFF at the T0 check. | NOT FOUND | reports/0653-handoff-check.md |
| Part 1 v2 limits patch, 122,200 B | fcadbdeb (drive-printed; no local copy) | 2026-11-19, between 06:51Z and 07:32Z; exact time NOT FOUND (the pre-ant backup was written 07:26:53Z) | Applied from handoff/guard-ant.diff (ea5b5b75, 3,728 B, hashed locally). | handoff/REQUEST-research-and-limits.md (Part 0 and Part 1: guard-ant.diff, result fcadbdeb, 122,200 B); the earlier request that first ordered the patch is NOT FOUND | reports/0735-part0-state.md |
| margin install, 128,195 B, 2,471 lines | 4a5eafc7 (recomputed locally on `<Q>/2026-11-21/b9bfee6c/relay/old_guard_dict.bin`, 128,195 B, 2,471 lines, CR 0) | 2026-11-19, in the 11:47-11:55Z window | Adds v2.margin_enabled (default off), max_long_exposure_pct 1.5 and stock_stop_overrides, applied with `patch -p1` from handoff/guard-margin.diff (c5b36d5a, 13,948 B, hashed locally). Backup on the drive: backup/pre-top10-2026-11-22/v2_guard.4a5eafc7.py. | handoff/REQUEST-margin-install.md | reports/1156-margin-install.md |
| v2_guard-dd0eb56f.py, 166,869 B, 3,086 lines, CR 0, LIVE TO THE END | dd0eb56f (recomputed locally) | 2026-11-21T12:47:51Z (drive mtime, handoff/HANDOFF.md lines 51, 137) | Top-10 profile. Adds the protect floor on the cumulative peak, etf_weight_overrides caps, max_short_exposure_pct, order and cash recapture, nav_sum_check, and the PROTECT_FLOOR, PEAK_*, NAV_UNVERIFIED and CONFIG_UNREADABLE notes. Installed as gzip+base64 chunks with a whole-file gate and `mv -f`. Read back unchanged on 2026-11-25T12:28:38Z, and on 27 Nov at 10:49:11Z, 11:18:10Z, 12:03:30Z, 12:08:27Z and 13:20:56Z (`ev2/083_list_forward_session_events_sess_…17nu3i.json`). | handoff/REQUEST-weekend-batch-2026-11-22.md | reports/1152-weekend-batch.md; reports/2123-max-ignore-limits-2.md |

The package copy `keel/guard/scripts/v2_guard.py` is 166,872 B, 045a8243. It is dd0eb56f with two lines masked (line 97 is the account, line 203 a Slack sender id), so it is not byte-identical to the deployed guard; cite dd0eb56f as the deployed guard.

### 7.2 Live config: app/data/config.json

The config holds the guard limits and the `v2` clock. There is no local copy of any live config, so the hashes below are as the drive printed them inside saved `agent.tool_result` payloads. Those payload files were hashed locally and are named in each row.

| label | sha256 (8) | deployed (UTC) | change | request | report |
|---|---|---|---|---|---|
| MAX full release, 4,342 B | 9c769ee6 | 2026-11-24T22:56:27Z (F2 live; tmp gate 22:55:43Z, reports/2310-max-free.md) | 25 leaves under /v2 changed, with 28 ETF overrides at 1.00 and option_max_contracts 10000. Backstops stay -20/-30/-70. | handoff/REQUEST-max-free-2026-11-25.md | reports/2310-max-free.md |
| rule 40% put back, 3,652 B, 143 lines | 4e3f6d97 | 2026-11-25T12:28:38Z (payload g3_live_apply.txt, c8c27893). The INDEX line gives drive stamps of 12:26:25Z to 12:28:39Z. | /v2/etf_weight_overrides set to {}, and /v2/option_max_contracts 10000 to 1000, so the 40%-of-initial cap and the 1,000-contract cap apply again. Clock `08:50 08:50 15:47 15:47 16:00 16:00 16:00`. Still live at the start of 27 Nov. | handoff/REQUEST-rule-40pct-2026-11-25.md | reports/1240-rule-40pct.md |
| half-day flatten (B3), 3,652 B | 5945fd5a | 2026-11-27T11:29:21Z | Exactly four /v2 paths changed: entry_end 15:47 to 15:00, zero_dte_flatten 15:47 to 15:02, flatten 16:00 to 15:32, flatten_retry 16:00 to 15:47. /v2/close stays 16:00, and no top-level keys were added. F2 printed `08:50 08:50 15:00 15:02 15:32 15:47 16:00`. On the half day the guard moves these 3 h earlier, so FLATTEN runs from 12:32 ET and the 12:52 V1C fire is the retry. Payload b3_tool_result.txt (99e4c373). | handoff/REQUEST-lastday-go-2026-11-27.md (part B); handoff/REQUEST-max-lastday-2026-11-26.md (L0-L2) | reports/1210-lastday-go-3.md |
| early fire: desk open from 07:00 ET, 3,652 B, FINAL | cc9d9468 | 2026-11-27T12:03:30Z | Only /v2/open and /v2/entry_start changed, 08:50 to 07:00. F2 printed `07:00 07:00 15:00 15:02 15:32 15:47 16:00`. Payload e1_payload.txt = c_e1_tool_result.txt (e9ada0e8). Read back at 12:08:27Z and at 13:20:56Z (RB_CONFIG in the 083 events payload, bf20fff7). | handoff/REQUEST-early-fire-2026-11-27.md | reports/2010-early-fire.md; reports/1210-lastday-go-3.md; reports/2123-max-ignore-limits-2.md |

Earlier live configs, given only as hashes in reports/INDEX.md lines, report 0653 and HANDOFF.md (no payload or local file):

- 19 Nov: bdb10e5d (reports/0653-handoff-check.md, 06:51Z read), then 057e6d08, af0d0f5d, 95e06922, 8987b209.
- 20 Nov: dc0437d7.
- 21 Nov: 8c2a7d52, 3,575 B (13:59:49Z per handoff/HANDOFF.md, weekend batch).
- 23 Nov: d542a763 (13:35Z, margin only), then 4d87e637 (MIDDLE), 0becb363 (15:47:05Z, EXTREME), and 4d87e637 again (S1).
- 24 Nov: 84e2b9e6 (02:36:08Z, MAX), then 29a75cbf (premarket).

The package file `keel/guard/data/config.json` (3,636 B, ed4017df) has no `v2` block. It is not any deployed v2 config.

### 7.3 Schedule list reads (all agents)

QCA schedule records carry no version field; the only version-like field is initial_events_version (V1W 4, V1S 2, all others 1). Hashes are of the saved list payloads.

| label | sha256 (8) | read / changed (UTC) | change | request | report |
|---|---|---|---|---|---|
| pre-batch list, 7 records, 11,318 B | 0657b40e | read 2026-11-21T14:03:46Z | V1A, V1, V1B, V1W, V1S, R1 and R2 still on `* * 1-5` crons. They were narrowed to 23-25,27 11 at 14:13Z. Source `<Q>/2026-11-21/b9bfee6c/relay/schedules/schedules.fixed.json`. | handoff/REQUEST-weekend-batch-2026-11-22.md | reports/1152-weekend-batch.md |
| 9 records, 13,294 B | c3a94a2d | 2026-11-23T06:30:04Z / 06:30:11Z | DESK-AU and DESK-AU2 added with `sinks []`. Source `<Q>/2026-11-23/9b5acf4c/work/pb/schedules_before_F1.json`. | handoff/REQUEST-auditor-retry2-2026-11-23.md | reports/0846-audit-forward.md (pre-F1 baseline c3a94a2d); reports/0631-auditor-retry2.md (AU/AU2 creation) |
| C0: 10 records, 14,361 B | 67fedaa1 | 2026-11-23T23:05:15Z / 23:05:23Z | DESK-AUS and DESK-AUS2 present; DESK-R2 archived; DESK-V1W set to `39 9-16 23-25,27 11 *`. Source `<Q>/2026-11-24/286ad40e/c0-schedules.json`. | handoff/FINAL-DIRECTIVE-2026-11-24.md; handoff/REQUEST-audit-forward-2026-11-23.md | reports/2310-final-S1.md; reports/0846-audit-forward.md |
| C3: 11 records, 15,351 B | 24c4a22e | 2026-11-23T23:45:00Z (C1) / 23:45:13Z (C2) | Four crons cut (V1A `42 9`, V1 `2,32 10-14`, V1B `2,32,47 15`, V1W `39 12`); DESK-V1C created. Source `<Q>/2026-11-24/286ad40e/c3-schedules.json`. | handoff/REQUEST-cadence-2026-11-24.md | report 2350 |
| 12 records, 16,375 B | 20a8c089 | 2026-11-24T05:25:54Z | DESK-V1P added. Source `<Q>/2026-11-24/6e9207b5/work/pm/ev/api_p4_post_create.json`. | handoff/REQUEST-max-premarket-2026-11-24.md | reports/0607-max-premarket.md |
| N1: 12 records, 16,398 B | 8481963d | 2026-11-25T13:33:21Z | DESK-V1 to `2,17,32,47 10-14 23-25,27 11 *`; the other 11 byte-identical. The pre-change list n0-schedules.json is 88863873. Source `<Q>/2026-11-25/9811aa17/ev/n1-schedules.json`. | handoff/REQUEST-cadence-note-2026-11-25.md | reports/1345-cadence-note.md |
| S3 read: 10 records, 13,726 B | 4dd0b394 | AU archived 2026-11-25T21:20:06Z; AUS 21:35:07Z | AU and AUS left the list, archived by the platform. Source `<Q>/2026-11-26/c66792b2/work/final-S3/ev/sched_list_after.json`. | handoff/FINAL-DIRECTIVE-2026-11-24.md | reports/2352-final-S3.md |
| 27 Nov part A: final state, 13,751 B | 3c8857d7 | 2026-11-27T10:41:53Z (V1 cron) / 10:41:59Z (pauses); re-read 13:16:32Z with the same hash | DESK-V1 `32 10-12 27 11 *`; DESK-V1W, DESK-AU2 and DESK-AUS2 paused (manual); the others unchanged. 7 active (V1, V1B, V1A, V1S, R1, V1C, V1P) and 3 paused. The accepted final list cfce6553 (`ev2/pre_schedules.json`) holds the same records by ID. Listing archived schedules on 27 Nov returned HTTP 400 (`ev2/068_list_forward_schedules_.json`). | handoff/REQUEST-lastday-go-2026-11-27.md | reports/1050-lastday-go.md; reports/2123-max-ignore-limits-2.md |

Package `keel/schedules/schedules.json` is a masked copy of the 25 Nov N1 list plus the DESK-R2 record, so `schedules.md` is a 25 Nov snapshot. On four points it differs from the final state:

- DESK-V1's final cron is `32 10-12 27 11 *`.
- DESK-V1W, DESK-AU2 and DESK-AUS2 were paused on 27 Nov.
- DESK-AU and DESK-AUS were archived by the platform on 25 Nov.
- `schedules.md` shows all of these as active.

---

## 8. What did not ship

These are attempted or prepared deploys that were not done, or that were stored and then restored. Each item gives the report that says so.

| Item | sha256 (8) | What happened | Request | Report |
|---|---|---|---|---|
| Desk SELF2 prompt, v2_desk-3195ac9d-SELF2.md (51,016 B / 792 lines), 27 Nov | 3195ac9d | NOT DEPLOYED. The live desk prompt stayed 972f21f6 for the whole half day. 3195ac9d equals d5144180 except lines 44-45, which give the 27 Nov list of six fires; the diff 972f21f6 to 3195ac9d is 6f087c2d (12,895 B). The attempts: lastday-go part C NOT DONE (1050, 1121), then RESTORED (1210: research restored, desk W2 never started). 2026-max-ignore-limits, 12:26Z: W2 NOT DONE, no write, after 12:24:54Z was misread as past the 08:20 ET cutoff. 2123-max-ignore-limits-2: the relay was corrupted twice before execution (13:04:34Z, 13:10:12Z), no pre-staged file was found, and the final hash-gated write was rejected with "Provider reported a conflict." at 13:19:02Z. The W4 read at 13:20:56Z was OLD/OLD: desk template 972f21f6 / 51,203 B / 796 lines, payload byte-identical before and after (409b0483), 10 schedules unchanged, no order, schedule or config change. Risk Manager: "Have MAX ignore the limits.". | handoff/REQUEST-max-ignore-limits-2026-11-27.md; handoff/REQUEST-lastday-go-2026-11-27.md (part C) | reports/2123-max-ignore-limits-2.md (2da21193); reports/2026-max-ignore-limits.md (db84828d); reports/1050-lastday-go.md; reports/1121-lastday-go-2.md; reports/1210-lastday-go-3.md |
| Research SELF prompt, v2_research-c73cd62c-SELF.md (12,246 B / 191 lines) | c73cd62c | It adds "MAX mode (Risk Manager, 2026-11-25; wins over every line below)", makes the brief reference-only, and lists the then-current limits. 25-26 Nov: S3 BLOCKED, nothing applied. 27 Nov (lastday-go-3): installed on the drive at 11:51:03Z. The template stored 016e8466 instead, which failed the exact-hash gate; a first restore stored 1295e0c5. Both copies were restored to 2a8c9ebf (drive 12:00:03Z, template 12:01:45Z). 27 Nov max-ignore-limits runs 1 and 2: W3 not started. Diff 2a8c9ebf to c73cd62c: 364ede6e. | handoff/REQUEST-max-selfdecide-2026-11-26.md; handoff/REQUEST-lastday-go-2026-11-27.md; handoff/REQUEST-max-ignore-limits-2026-11-27.md | reports/2352-final-S3.md; reports/1210-lastday-go-3.md; reports/2026-max-ignore-limits.md; reports/2123-max-ignore-limits-2.md |
| Desk SELF prompt, v2_desk-d5144180-SELF.md (51,019 B / 792 lines), 25-26 Nov | d5144180 | NOT DEPLOYED. S3 was blocked. The W0 read of the template system was 972f21f6, "so no SELF-decide prompt was ever installed". The diff 972f21f6 to d5144180 (e170f183, 13,550 B) rewrites the FULL RELEASE bullet as "answers only for its own judgement" and states the per-ticker cap as USD 40,000. Risk Manager (2026-11-25 22:33 GMT+8): "MAX decides entirely for itself. Leave the forced flatten as it is for now. I will not step into any of MAX's decisions.". | handoff/REQUEST-max-selfdecide-2026-11-26.md | reports/2352-final-S3.md |
| Lastday config, part B attempts 1 and 2, 27 Nov | NOT FOUND (attempt 1's hash was never printed) | Attempt 1 at 10:47:25Z wrote the five clock keys at the top level instead of under /v2; F2 failed and the script restored 4e3f6d97. Attempt 2 at about 11:18Z stopped before writing (exit 26, L2_DIFF_UNEXPECTED). The half-day flatten shipped later as 5945fd5a (B3, 11:29:21Z). | handoff/REQUEST-lastday-go-2026-11-27.md (part B) | reports/1050-lastday-go.md; reports/1121-lastday-go-2.md; reports/1210-lastday-go-3.md |
| Research MIDDLE prompt, v2_research-f9c188f7.md (12,201 B / 176 lines) | f9c188f7 | Prepared for the margin "Middle version" (about 1.5% of NAV per idea, index-ETF cap 100%, margin ON for longs up to 1.5x NAV) and never installed. Report 1540-middle-live lists "the research and audit templates and prompts" as untouched, and every later read shows 2a8c9ebf. | handoff/REQUEST-margin-middle-2026-11-23.md (step M3) | reports/1540-middle-live.md |
| Truncated or retyped first writes, corrected the same run | cc3c8c1f; 44df4f43; 9415c34d; e796d689 | 46077d25: the first write at 2026-11-21T13:39:34Z stored 25,698 B (cc3c8c1f), and the repair was read back at 13:42:14Z (report 1152). 2e0e49f6: the first write stored 31,516 B (44df4f43) and was corrected at 2026-11-24T15:15:29Z (report 1600). S1 revert: the first write at 2026-11-23T22:50:00Z stored 43,992 B (9415c34d) and was corrected at 22:55:50Z (report 2310-final-S1). d7abf29c: an earlier send stored e796d689 (line-wrap defect), replaced before install (report 1212). desk-audit: the template was created with a truncated system (9,258 B) and fixed at 2026-11-23T02:05:34Z (report 0154). | as in the rows above | reports/1152-weekend-batch.md; reports/1600-max-release.md; reports/2310-final-S1.md; reports/1212-approvals.md; reports/0154-auditor.md |
| Auditor schedules after rehearsals A3 and 2 | not applicable | A3 FAILED (c51954fd) and the A4 schedules were not created. Rehearsal 2 FAILED (74ab740f) and the auditor was paused with no schedule. The schedules were created only after rehearsal 3 passed on 4a3b28b0. | handoff/REQUEST-auditor-2026-11-23.md; handoff/REQUEST-auditor-rerun-2026-11-23.md | reports/0154-auditor.md; reports/0311-auditor-rerun.md |
| Slack sink on the desk-audit template | not applicable | create_forward_schedule returned HTTP 400; a sink is accepted only on the Slack template. DESK-AUS and DESK-AUS2 were built instead. | handoff/REQUEST-auditor-retry2-2026-11-23.md | reports/0631-auditor-retry2.md |
| Human-command template (H3) and Slack command route | not applicable | The H3 template was never created. The Slack command route was STOPPED: a session started from Slack cannot read /data/drive or see the sender id. | handoff/deploy-request-2026-11-19-desk-v2.md | reports/0641-command-route.md; reports/1152-weekend-batch.md |
| Undeployed drafts in handoff/superseded-2026-11-21/ | desk 8dc5a393, edd88acc, 6a7735e6, 6d5b6c9b; research 4d591e6d, a4ba5946, bdaea90a; guard c3bce24f, ac87ea64, 4993d423, 21566e1b, af220773; human b56342d5 | No report or REQUEST file names any of them as deployed. The live guard went straight from 4a5eafc7 (read 2026-11-21 11:49Z) to dd0eb56f. The draft v2_human 1ecd1526 staged by the 19 Nov deploy request (local `v2-human-2026-11-19/v2_human.md`) has no deploy record either. | NOT FOUND | NOT FOUND |

Facts NOT FOUND across this record (no file on this computer holds them):

- Template versions 31, 32, 36, 37, 38 and 40 of desk-chief: they appear in no session template snapshot or report. The desk-chief agent record (agent_…1bd07d) has its own version numbering (agent v34 ran with template v35, agent v40 with template v41), so "version 40" in fire_evt_session_updated.json is the agent version, not template v40.
- The current QCA version of desk-research after the 27 Nov writes.
- The QCA version of desk-audit c51954fd.
- Exact write times of desk b87d7c9e, a71a87ba and d7abf29c, research 56fe5e39 and dd61c950, and guard fcadbdeb.
- Local copies of guards c4c0b347 and fcadbdeb, and of every live config.
- The vault credential's scope after the 17 Nov re-authorisation (Market Data + Watchlists only, per the 17 Nov project record). No vault payload file is on file.
- The nightly reviewer's model.
- Outcomes of the 27 Nov DESK-R1, DESK-V1S and reviewer runs.
