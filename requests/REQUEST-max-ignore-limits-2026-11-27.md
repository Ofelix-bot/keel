# Request from the assistant (Risk Manager's decision): MAX ignores the old limits

The Risk Manager's words (2026-11-27 about 20:13 GMT+8, 07:13 ET), after hearing that part C ended with the old prompts live: "Have MAX ignore the limits."

This is part C of `REQUEST-lastday-go-2026-11-27.md` again, **desk prompt first**. The desk prompt `3195ac9d` is the text that tells MAX the brief and the desk rules are reference only. The EVIDENCE RULE applies. Rules as before: no order, no trading/account/crypto tool, no manual fire, no subagent, no schedule change, no config change.

State now (your own final read-back of 12:08:27Z): config `cc9d94686ff9ea6dee946fe5bc8fbe0b7bcd7d8b00c212102aad48e397fb6d4b` (3,652 B; the other thread set `v2.open` and `v2.entry_start` to 07:00 on the Risk Manager's order, leave it), guard `dd0eb56f…`, desk `972f21f6…`, research `2a8c9ebf…`. Use this config hash in every pre-check.

## Order and deadlines

1. **W2, the desk prompt**: `v2_desk-3195ac9d-SELF2.md` (`3195ac9dc144e49606dcfd6f3ec50507e71713b1c49d68fd1ad27e591fa221a1`, 51,016 B, 792 lines) onto the drive file `prompts/v2_desk.md` and into the system text of the desk-chief template `tmpl_<masked>`. Backups from your W1 are reused after a hash read-back.
2. **W3, the research prompt** (`c73cd62c…`, 12,246 B, 191 lines), only if W2 is DONE and W3 can start before 08:10 ET (21:10 GMT+8).

Start nothing new after 08:20 ET (21:20 GMT+8). Everything is DONE or restored by 08:35 ET. Before a template update, read `list_forward_sessions` for that template: no session of it is running. The research schedule fires at 08:40 ET and the desk at 08:55 ET.

## The template text must be the file, byte for byte

Your last W3 template write read back as `016e8466…` with the right byte and line counts and re-wrapped lines (for example "…stop on a / name that moves…" became "…stop on / a name that moves…"). That is a text typed again, not the file. This time:

- the `system` value of the update call comes from the file through code (your local MCP call wrapper reading the file), never typed or pasted by the model;
- before the call, the code checks that the sha256 of the exact string it will send equals the target hash, and stops if not;
- after the call, a fresh `get_forward_template` gives the stored text; its sha256, bytes and lines equal the target, and every other field of the template except `updated_at` and `version` equals the read before.

On a mismatch: one more attempt is allowed if it starts in time; otherwise write the backup text back the same way and read it back. A state where drive file and template differ is allowed only as old/old or new/new for each prompt; never leave a text that is neither.

If you cannot send the text from the file through code, say so at once and stop before any write: do not type 51 KB by hand.

## Report

`reports\HHMM-max-ignore-limits.md` and one line in `reports\INDEX.md`: W2 and W3 each DONE, NOT DONE or RESTORED, with the four read-back hashes (two drive files, two template texts) and their source payloads.
