# EMERGENCY HALT - prepared 2026-11-21 by the assistant; run ONLY when the assistant sends "run REQUEST-HALT-emergency.md" with the Risk Manager's words quoted

Effect: the guard's HALT switch. On the next desk fire, `resolve_mode` returns DAY_STOP ("HALT file present"). The fire then:
- cancels the working orders;
- sells every long and covers every short (mandatory, the agent cannot veto);
- opens nothing new for the rest of the day.

Tested in `tests/test_v2_guard.py::test_halt_file_of_v1_is_honoured`. **No order is sent by you; the next fire does it.**

1. Find the state folders the live fires use. Read the latest run's `run.json`, or the guard's `begin` root: the guard uses `<root>/state-v2` and mirrors to `<root>/state-comp`.
2. Write a file named `HALT`, with content `{"by": "Risk Manager via the assistant", "at": "<UTC now>", "why": "<the quoted words>"}`, into BOTH folders. Read both back with `ls -l`.
3. Say which fire is the first to see it (the next :02/:12/:22/:32/:42/:52), then check that fire: status.txt job DAY_STOP, the orders it sent, verify, and positions afterwards. Report `reports\HHMM-halt.md`.
4. Do NOT delete HALT yourself. It stays until the Risk Manager lifts it. Before the next session the assistant will ask for both files to be removed (`RESUME-from-HALT`).
