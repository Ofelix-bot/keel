# Request from the assistant (Risk Manager's delegation), 2026-11-19 ~12:45Z - install before 21:30 GMT+8 (13:30Z)

The Risk Manager asked for the guard to be able to use margin once they
approve it, and the new analyst asked for a wider stop on one stock. This
installs both abilities, switched OFF; the config is not changed. No order on
any account. Backup before every change, read back after.

## 1. Guard

- Installed now: `/data/drive/v1/app/scripts/v2_guard.py` = `fcadbdeb...`,
  122,200 B. Back it up.
- Apply `guard-margin.diff` from this folder (plain-text unified diff of
  `scripts/v2_guard.py`, commit ce9b164 -> 8cfca10, 13,948 B, sha256
  `c5b36d5af654a8f820eaf59e58b94a23f5073bd8586cb32c755598f9157f83a7`), as you
  did for guard-ant.diff (quoted heredoc hunks, then patch or a small python
  apply). Result must be sha256
  `4a5eafc72407a8864e1ad8e7d9396f5c203a125781a0335a7e198cea5cde73a9`,
  128,195 B, LF only. `python3 -m py_compile`. If the hash differs, restore
  the backup and stop.
- What it adds (local suite 946 OK, independent review with 10 findings,
  all fixed): `v2.margin_enabled` (default false) and
  `v2.max_long_exposure_pct` (default 1.5, at most 2): with margin on and a
  readable `max_power_long` in cash.json, stock BUYs are limited by the long
  exposure cap and the broker's buying power instead of free cash; without
  `max_power_long` they stay on free cash. `v2.stock_stop_overrides` (default
  {}): per-stock wider stop ceilings, each at most 0.30. A new reject code
  `SIZE_UNDER_ONE`. `state` prints `MARGIN ON/OFF` and any override on the
  BACKSTOPS line.

## 2. Desk prompt

`v2_desk.md` in this folder: sha256
`a71a87ba99f30c1c2ea41928c073ce2bb0fc60e34c836779816d29e233158607`, 35,348 B
(commit e1a6f1b; the live b1272ff6 text plus: how to use margin when `state`
prints MARGIN ON, and `max_power_long` added to the step-2 cash.json
capture). Set it on desk-chief, the rehearsal template and
`/data/drive/v1/app/prompts/v2_desk.md`; read back all three.

## 3. Check

Run `state` on a rehearsal run with the installed config: BACKSTOPS still
`day stop at -6.0%` and `stock stop at most -8.0%`, `SHORTS ON (...)`, and the
new line `MARGIN OFF (a stock BUY needs free cash)`. Paste those lines.

## 4. Report

`reports\HHMM-margin-install.md`: hashes before/after, backups, read-backs,
the state lines. Also update HANDOFF.md. Do NOT change the config;
the Risk Manager decides on margin and on the SOXL stop separately.
