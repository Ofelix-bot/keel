# Request from the assistant (Risk Manager's approval), 2026-11-21 ~05:45 GMT+8 - AFTER the 2026-11-20 close

The Risk Manager approved, quoted: "Change it after the close." This means: after the close, move the research and the watch jobs off smodel to the fast model.

**No order on any account.** Back up first and read back after every change. Do NOT touch:
- desk-chief (already fast; its prompt became b513 on 11-20);
- the guard;
- the config, except step 1b;
- any schedule, except as stated in step 3.

## 0. Precondition
Only start once the 2026-11-20 session is over (after 21:10Z): the last desk fire done, the account flat, DESK-V1S (16:05 ET) finished. If not, wait. If the account is not flat, stop and report.

## 1. desk-research to fast, with the new research prompt
`tmpl_<masked>`:
- model `smodel` -> `fast`;
- system -> `v2_research-775f.md` in this folder. It is sha256 `775f327c8e8b592e6e09cb57513792574a5c538dacf95de9105644b3748709ad`, 6,564 B, commit dd1df89. It is dd61c950 without the 2026-11-19 ANT mandate and the ANT stop ceiling. Check the hash before use.

Read both back. The 9 moomoo tools and 7 skills must be unchanged. DESK-R1 (08:40 ET) and DESK-R2 (11:40 ET) use it from 11-23.

## 1b. End the extra ANT stop ceiling (Risk Manager, quoted: "After this session ends, close the extra stop ceiling given to ANT")
In `/data/drive/v1/app/data/config.json`, `v2.stock_stop_overrides`:
- remove the `"US.ANT"` key;
- keep `"US.SOXL": "0.151"`;
- leave every other key unchanged.

Back up first (`backup/pre-ant-off-2026-11-21/config.json`). Then run `state` on a rehearsal run. Its BACKSTOPS line must show `US.SOXL stop at most -15.1% (approved override)` and no US.ANT override. Paste the line, with the old and new config hashes.

Do this only when the account is flat (step 0). If US.ANT is still held, stop and report.

## 2. Slack template to fast, with a one-message rule
1. `tmpl_<masked>` (used by DESK-V1W and DESK-V1S): model `smodel` -> `fast`.
2. Add this line at the TOP of the initial message of BOTH DESK-V1W (`sched_<masked>`) and DESK-V1S. Keep the rest of each message exactly:
   "Reply with ONE message only: write no text before or between tool calls; run every command first, then answer with only the final report lines."
3. Read back the model and the first lines of both messages.

## 3. Test the watch on fast (no Slack post)
1. Run ONE one-off session on the Slack template with the DESK-V1W message, with NO Slack sink (a direct session, not the schedule).
2. Read its events: is the FIRST assistant message the `WATCH ...` line, with no chat text before it?
3. If it passes, keep fast.
4. If it still writes text before the WATCH line:
   - put the Slack template back to `smodel`;
   - change the DESK-V1W cron from `9,39 9-16 * * 1-5` to `9 9-16 * * 1-5` (hourly; the 16:09 final watch stays);
   - read both back.

## 4. Why no DAILY message?
On 11-19 no `DAILY` message reached the Slack DM.
1. List the DESK-V1S sessions of 11-19 and 11-20 (21:05Z): did they run, how long, which model, what final message?
2. Did the sink post anything?
3. Give the cause, and the smallest fix as a proposal. Do not apply it.

## 5. Report
A report in `reports\` with:
- the backups and read-backs;
- the test result (with the first assistant message quoted);
- the V1S finding.

Also update HANDOFF.md. Then stop.
