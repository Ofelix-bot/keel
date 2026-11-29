# reviewer/: the nightly brief

A fifth language model, kept off the desk. After each session it reads the desk's own Slack posts
(the half-hourly watch line and the 16:05 ET day summary), has `brief.py` compute every figure, then
writes the read of the day and its advice for the risk manager. The result is one bilingual PDF with
charts, a short Slack note and one email, at about 05:20 GMT+8.

| file | what it is |
| --- | --- |
| `TASK.md` | the task's full instructions, as it ran, with ids and paths masked (scheduled at `20 5 * * 2-6` GMT+8) |
| `brief.py` | builds the HTML, the email body and the PDF from one JSON file; standard library only |
| `sample-2026-11-24.json` | the input the task wrote for 24 Nov, narratives included |

Run it on the sample (the PDF needs Edge or Chrome installed; the HTML does not):

    python brief.py --data sample-2026-11-24.json

What it may not do, from `TASK.md`: place, change or cancel an order; call any broker, quote, account
or Qoder tool; change a schedule; recommend a trade, predict a price, or suggest wider or new limits.
Its numbers come only from the Slack text or from `brief.py`; a missing value stays missing.

Seven briefs were written, one for every session: 18, 19, 20, 23, 24, 25 and 27 Nov. On 26 Nov the
market was shut and the task said so and stopped. Slack ids, the email address and local paths are masked here.
