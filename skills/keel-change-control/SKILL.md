---
name: keel-change-control
description: Use when an authorized Keel prompt, guard, config, or schedule change must be deployed to the cloud and proven by exact SHA-256 read-back and a report.
---

# Keel change control

## When to use

- Apply a Risk Manager decision to a cloud agent template, drive prompt, guard script, config file, or schedule.
- Verify that deployed content is byte-exact, restore a failed change, or write the required change report.
- Do not use this procedure for a trade. A change request grants no authority to place an order.

## Inputs

- A dated written request named `REQUEST-<topic>-<YYYY-MM-DD>.md`, quoting the authorized decision.
- Exact scope, target files or template fields, prohibitions, and deadline.
- Locally prepared payload files and their predicted SHA-256, byte count, line count, and verified diff where applicable.
- Fresh live reads of the current drive files, template text, config, guard, schedules, and running-session state required by the request.
- Verified backups of every object to be changed.
- An authorized cloud deployment mechanism. The source package does not specify a complete remote deployment CLI command.
- The guard installed as in the keel-guard skill: an application root (`/data/drive/v1/app` on the drive) with `scripts/v2_guard.py` and its sibling modules, the live `data/config.json` and `data/calendar.json`, and an earlier live run's `captures/` folder for the rehearsal. This skill ships no files.

## Steps

1. **Write the request first.** Quote the decision verbatim. Name the only permitted objects and fields, the forbidden changes, the start and finish conditions, the verification method, and the rollback trigger.
2. **Prepare locally.** Build each payload from its file. Record predicted SHA-256, bytes, lines, and diff. For a config, load live JSON, set only the requested `v2` keys, replace whole values for object-valued keys, dump with `indent=2, ensure_ascii=False` and a final newline, `json.load` the temp file to prove it parses, then `mv -f` that temp file into place. Never edit config JSON as text.
3. **Pre-check live state.** Read current hashes, byte counts, line counts, relevant running sessions, and unrelated fields. Stop on any mismatch with the request. Do not begin a change while a forbidden session is running or outside the permitted window.
4. **Back up and prove the backup.** Save each prior drive file and template `system` text. Read every backup back and compare its hash with the pre-check value before writing.
5. **Deploy only the named content.** Update the drive file and each named template field only. Send template `system` from the payload file through code; never retype or paste it. Preserve every unrelated field.
6. **Gate the outgoing string.** Before the update, code must hash the exact string it will send and stop unless it equals the locally predicted target hash. If the text cannot be sent from the file through code, stop before any write.
7. **Read back freshly.** Retrieve the stored drive file or template text again. Require the target SHA-256, byte count, and line count. For templates, compare every non-`system` field with the pre-change read; only `created_at` and `updated_at` (and `version`, if the read returns one) may differ; each update re-stamps `created_at`.
8. **Verify function.** For a config change, compare the `load_settings` print with the locally predicted lines exactly. Then run the requested dry rehearsal (Commands: `begin --rehearsal`, captures copied from an earlier live run, then `state`). Check its raw `MODE`, clock, `MARGIN`, `LIMITS` and `BACKSTOPS` lines against the request's pass conditions, for example `BACKSTOPS` contains `day stop at -20.0%`, and there is no `CONFIG_UNREADABLE` and no `GuardError`. A rehearsal places no order.
9. **Rollback on failure.** If hash, size, lines, fields, or rehearsal differ, make at most the retry allowed by the request and deadline. Otherwise byte-copy the verified backup to every target and read each one back again. Leave each prompt's drive file and template both old or both new, never one of each, and never a text that is neither the old nor the new payload.
10. **Report from evidence.** Write `reports/HHMM-<topic>.md` and add one line to `reports/INDEX.md`. Use raw tool-result text, not reconstructed prose. Give each value's source. Mark unavailable values `NOT READ`.

## Commands

Use the authorized native cloud operations (the source reads a template back with `get_forward_template`, which returns no `version` field, and checks running sessions with `list_forward_sessions`) and perform the SHA-256 comparison in code over the exact bytes or string.

For step 8, print the loaded settings from the application root. Compare the lines exactly with the lines predicted locally from the payload, and require `config_problem` `None`. Add a print of every other key your request changes:

```bash
python3 -c "import sys; sys.path.insert(0,'scripts'); import v2_guard as g; s=g.load_settings('data/config.json'); print(s['day_stop_pct'], s['stock_stop_pct'], s['option_stop_pct'], s['option_premium_per_trade_pct'], s['option_premium_total_pct'], s['max_long_exposure_pct'], s['max_short_exposure_pct'], s['margin_enabled'], s['short_enabled'], s['protect_trigger_pct'], s['day_gain_lock_pct'], s['config_problem']); print(*(s[k] for k in g._CLOCK_KEYS)); print(sorted((k,str(v)) for k,v in s['etf_weight_overrides'].items()), s['stock_stop_overrides'])"
```

For the requested dry guard rehearsal, run from the application root with the live config:

```bash
python3 scripts/v2_guard.py begin --root "$ROOT" --config "$CONFIG" --calendar "$CALENDAR" --source AGENT --rehearsal --now "$NOW"
python3 scripts/v2_guard.py state --run "$RUN" --now "$NOW"
```

Use the `RUN` printed by that `begin` (it is under `rehearsal/`). On a date the calendar does not list, `begin` also prints `V2 SKIP CLOSED: calendar CLOSED` and exits 0; the rehearsal run is still used, and `state` then prints `MODE CLOSED - calendar CLOSED` with the `BACKSTOPS`, `MARGIN` and `LIMITS` lines. Before `state`, copy an earlier live run's `captures/` folder into `$RUN/captures`; do not call an account or order tool. Without captures, `state` exits 2: stderr says `v2_guard: missing account.json`, and stdout prints a `job=STOP-input` status line. Paste the raw state lines named by the request; do not paraphrase them.

## Outputs

- A dated request with the quoted decision and bounded scope.
- Verified backup files and backup hashes.
- Deployed drive files and template `system` text whose fresh SHA-256, bytes, and lines match the predicted payload.
- A key-by-key config diff or field-by-field template comparison showing no unrelated change.
- Raw rehearsal output and a pass/fail result.
- `reports/HHMM-<topic>.md` and a matching `reports/INDEX.md` entry.

## Limits and failure modes

- Stop before writing if the request, authorization, payload, live pre-check, backup, or outgoing-string hash is missing or mismatched.
- A correct byte count and line count do not prove correctness; line wrapping or retyping can change SHA-256.
- Do not deploy by hand-copying large prompt text. Do not reconstruct output or relabel a value as read.
- On mismatch, restore from the verified backup and read it back. A failed restore is itself a failure to report.
- Do not change schedules, prompts, guard code, config keys, tools, sinks, or template metadata outside the request.
- Do not call order, trading, account, or crypto tools during change control.
- The source package contains requests and compiled records, but not the cited raw cloud update responses or all report payloads. Do not claim those absent values were independently verified.
- No runtime control prevents the manager from writing guard or config files; operator hash read-back is the control for those changes.

## References

- None are shipped; the steps above are self-contained. They follow `requests/REQUEST-max-mode-2026-11-24.md` (pre-check, backup, JSON config merge, `load_settings` check, rehearsal, rollback), `requests/REQUEST-max-ignore-limits-2026-11-27.md` (outgoing-string hash gate, fresh read-back, retry and restore), `requests/REQUEST-weekend-batch-2026-11-22.md` section 2 step 4 (rehearsal with copied captures, also on a closed date), and `AGENTS.md` (template read-back fields).
