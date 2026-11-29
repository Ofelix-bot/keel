# Request from the assistant (Risk Manager's delegation), 2026-11-19 ~11:00Z (06:00 ET)

The Risk Manager sees the competition ranking moving down before the open and
wants, NOW: (1) the morning research brief brought forward, (2) to see what
the decision AI (the desk) would plan for the open. Read-only: no order on any
account, no change to config, templates, schedules or the live `runs/` tree.
Do this after the read-only competition-account check you are running.

## 1. Research brief now

One session on `desk-research` (`tmpl_<masked>`) with the
message "Run the V2 research brief: PREOPEN". It appends a new section to
`/data/drive/v1/app/research/brief-2026-11-19.md`. DESK-R1 at 08:40 ET stays
as scheduled (it will append a later refresh).

## 2. Opening plan preview (planning only)

One more session on `desk-research` (it has quote tools and no order tool).
Message, verbatim, with the bracketed values filled from your account check:

"PLANNING ONLY, no orders exist in this session. Read
/data/drive/v1/app/prompts/v2_desk.md in full: it is the Desk Chief's
instruction set; think as the Desk Chief would at the 09:35 ET open of
2026-11-19. Then read the newest section of
/data/drive/v1/app/research/brief-2026-11-19.md. Account COMP-ACCT now:
NAV [NAV], cash [cash], positions [positions or none]. Limits: day stop -6%,
stock stop ceiling -8%, one stock at most 40% of min(NAV,100000), shorts ON
(open side 2, cover side 1; all shorts <= 60% of NAV), options 5% per
contract / 10% in all, entries 09:35-15:00 ET, flatten 15:32 ET. Use
quote_market_snapshot, quote_cur_kline, quote_stock_screen as needed (pre-market
data). Write /data/drive/v1/app/research/plan-preview-2026-11-19.md: (a) your
read of the tape and the pre-market movers; (b) the plan for the first fires
09:35-10:30 ET: for each intended trade the symbol, side (buy/short/call/put),
size in % of NAV and USD, entry trigger price, stop (and why that distance for
that name), target, and what cancels the idea; (c) the ANT plan from its
first trade; (d) the best long and best short candidates you are NOT taking
and why; (e) total risk if every stop is hit, in USD and % of NAV. Be decisive
and specific."

## 3. Copy back

Copy both files (the new brief section and the plan preview) verbatim into
`<home>\Documents\Qoder\2026-11-19\d046c305\reports\HHMM-early-brief.md`
and `...\HHMM-plan-preview.md`, with each session's duration.
