# Cloud schedules

The 13 schedules the desk ran on, as the Qoder Cloud Agents API listed them on 25 Nov 2026 (12 live, and DESK-R2 from the record kept when it was archived). Ids are masked. `schedules.json` is the same list in full.

| Schedule | Agent | Cron (New York time) | Timeout | Status when saved | What it starts |
|---|---|---|---|---|---|
| DESK-V1 | manager (desk-chief) | `2,17,32,47 10-14 23-25,27 11 *` | 12 min | active | Run the V1 tick procedure exactly as specified in your system prompt, starting at step 1. This is a scheduled fire; it carries no other instruction. |
| DESK-V1B | manager (desk-chief) | `2,32,47 15 23-25 11 *` | 12 min | active | Run the V1 tick procedure exactly as specified in your system prompt, starting at step 1. This is a scheduled fire; it carries no other instruction. |
| DESK-V1A | manager (desk-chief) | `42 9 23-25,27 11 *` | 12 min | active | Run the V1 tick procedure exactly as specified in your system prompt, starting at step 1. This is a scheduled fire; it carries no other instruction. |
| DESK-V1W | reporter | `39 12 23-25,27 11 *` | 12 min | active | Risk auditor: 15 minutes after each trading fire, audit the last fire from files and answer WATCH OK / WATCH ALERT. |
| DESK-V1S | reporter | `5 16 23-25,27 11 *` | 12 min | active | Daily reporter: one DAILY line plus the summary command output after the close. |
| DESK-R1 | research | `40 8 23-25,27 11 *` | 12 min | active | Pre-open research brief for the Desk v2 |
| DESK-R2 | research | `40 11 23-25 11 *` | 12 min | archived 23 Nov | Midday research brief refresh for the Desk v2 |
| DESK-AU | audit | `20 16 23-25 11 *` | 12 min | active | V2 post-close risk audit 2026-11-23/24/25 (request retry2, prompt 4a3b28b0, rehearsal 3 passed) |
| DESK-AU2 | audit | `20 13 27 11 *` | 12 min | active | V2 post-close risk audit 2026-11-27 half day (request retry2, prompt 4a3b28b0, rehearsal 3 passed) |
| DESK-AUS | reporter | `35 16 23-25 11 *` | 5 min | active | Forward the audit headline lines to the Risk Manager's Slack DM, 15 min after DESK-AU (request audit-forward 2026-11-23, step F2). |
| DESK-AUS2 | reporter | `35 13 27 11 *` | 5 min | active | Forward the audit headline lines to the Risk Manager's Slack DM, 15 min after DESK-AU2 (request audit-forward 2026-11-23, step F2). |
| DESK-V1C | manager (desk-chief) | `52 12 27 11 *` | 12 min | active | 11-27 half-day flatten retry (12:52 ET) |
| DESK-V1P | manager (desk-chief) | `55 8 24-25,27 11 *` | 12 min | active | MAX pre-market fire after the 08:40 brief |
