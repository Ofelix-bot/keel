# Request from the assistant (Risk Manager's delegation), 2026-11-19 ~11:55Z - AFTER the margin install

The Risk Manager approved, quoted: "Do all of it. All approved." - (1) the analyst's request to
widen the stock stop ceiling for US.SOXL to 15.1%, (2) a 12% stop ceiling for
US.ANT with ANT sized from its stop instead of skipped, (3) time stops and
trailing exits for every trade. Do this ONLY after `REQUEST-margin-install.md`
is done and the guard on the drive is `4a5eafc7...` (the older guard rejects
the new config key and would stop every desk fire). No order on any account.
Backups first, read-backs after. Finish before 21:30 GMT+8 (13:30Z).

## 1. Config

In `/data/drive/v1/app/data/config.json` add one key to the `v2` block, keep
every other key:

```
"stock_stop_overrides": {"US.SOXL": "0.151", "US.ANT": "0.12"}
```

Then `state` on a rehearsal run: the BACKSTOPS line must end with
`US.ANT stop at most -12.0% (approved override)  US.SOXL stop at most -15.1% (approved override)`
and still show day stop -6.0%, stock stop at most -8.0%, `SHORTS ON`,
`MARGIN OFF`. Paste those lines.

## 2. Desk prompt

`v2_desk-d7ab.md` in this folder: sha256
`d7abf29c2bcf9c28fb3a16ca85d19223dd91f4a7e08351f1f93ae8a666ca2249`, 36,344 B
(commit 00fa914; on top of a71a87ba: an exit plan in time for every position,
ANT on its first 5 minutes with stops up to the approved 12% sized from
risk). Set it on desk-chief, the rehearsal template and
`/data/drive/v1/app/prompts/v2_desk.md`; read back all three.

## 3. Research prompt

`v2_research-dd61.md` in this folder: sha256
`dd61c9503bdfdd8ffc90d69316a9d32368f26f7246d3d301115e92a8f542280f`, 6,761 B
(commit 00fa914): exit plans in time, wide-range names sized from the stop,
the approved ceilings. Set it as the system of `desk-research`
(`tmpl_<masked>`); read back. The 11:40 ET MIDDAY brief will
use it.

## 4. Report

`reports\HHMM-approvals.md`: config old/new hash and the pasted state lines,
the three read-backs; update HANDOFF.md.
