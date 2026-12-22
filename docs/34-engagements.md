# 34 — Engagements: the sales funnel's raw rows

A row in `touches` is one **engagement**: an email, call, SMS, LinkedIn touch
or meeting, outbound or inbound, linked to its contact, its company and — when
there is one — its deal. This is the data the sales predictions learn from,
so this page is about getting enough of it in, with the details that matter.

Why it exists (12.10.2026): the live instance had 61 contacts against a
120-row rolodex, and every open deal read as stalled, because engagements were
not being logged. The predictions were starved, not wrong.

## The row

The original columns are unchanged (`touch_id`, `contact_id`, `ts`, `weekday`,
`window`, `channel`, `outcome`, `next_action`, `next_action_due`, `notes`).
All new columns are nullable; null means *not recorded*, never *none*.
Categoricals are `String` (one exact value, one feature), not `Text`.

| column | values | only on |
|---|---|---|
| `deal_id` | link → `deals.deal_id` | |
| `direction` | out, in | |
| `answered_by` | person, voicemail, switchboard, gatekeeper, none | channel = call |
| `linkedin_kind` | connect, dm, comment, post_engagement | channel = linkedin |
| `meeting_kind` | first, follow_up, demo, technical, pilot, negotiation | channel = meeting |
| `reply_sentiment` | positive, neutral, polite_no, negative | direction = in, or outcome = reply |
| `source` | warm, trigger, cold, referral (`SOURCES`) | |
| `hook` | the opener's angle, ≤ 120 characters | |
| `template` | id of the copy pattern | |
| `language` | fi, en, sv (`LANGUAGES`, deployment vocabulary) | |
| `gmail_thread_id` | | channel = email |
| `calendar_event_id` | | channel = meeting |

`channel` gains `sms`.

**Derived, never written by a caller:** `hour` (from `ts`; null for a date-only
`ts`), `time_known` (false for a date-only `ts`), `company_id` (the
contact's), and `step` — the 1-based position of an outbound engagement in its
contact's sequence. Inbound rows have no step. A touch with no `direction`
(the older hand log) counts as outbound. `window`, when not given, is the call
window `ts` falls in: a window covers the two clock hours from its start hour
(`schema.window_for`), the convention the hand-logged rows already follow.

`step`, the recency bucket and the company are properties of the contact's
*whole* history, so `engagements.resequence` recomputes them for every touch of
every contact a write affects — a backfill arrives out of order, and one older
row renumbers the rows after it. The same pass:

- re-derives the contact's **funnel flags** (`ever_touched` … `ever_meeting`).
  These used to be stamped only at load time, so live-logged touches never
  moved the sales funnel;
- moves a linked deal's **`last_touch_date`** forward to its latest
  engagement, so a deal being worked does not read as stalled.

## Deals

- `source` (`SOURCES`), `first_meeting_date`, and `lost_reason`.
- **One reason vocabulary.** `blocker` (what stops an open deal now) and
  `lost_reason` (why a closed one was lost, `closed_lost` only) share
  `DEAL_BLOCKERS`, so stalls and losses count in one set. It gained
  `no_decider`, `group_owned`, `build_in_house`, `no_burning_need`, `capacity`,
  `competitor`, `gone_silent`; the sales lane's "timing" and "price" are the
  existing `timing_mismatch` and `budget`.
- **`deal_events`** — the path through the stages: one row each time a deal's
  stage or blocker changes (`deal_id`, `date`, `stage`, `prev_stage`,
  `blocker`, `segment`), written by `add_deal` and `log_deal_update`. App
  state like the changelog: no CSV, starts empty.
- `log_deal_update` now updates the row in place (`_modify`, read
  back). It used to drop and rewrite the whole table, which was safe only
  while nothing linked to deals.

## Writing engagements

- **One at a time:** MCP `log_touch` (and `company-ai log`) takes every column
  above as an optional argument; `ts` defaults to now, `window` to the window
  of `ts`. A detail on the wrong channel is refused.
- **In bulk:** `./do import-engagements <csv> [config] [--apply]`. The CSV
  header, in this order:

  ```
  touch_id,contact_id,deal_id,ts,channel,direction,outcome,answered_by,linkedin_kind,meeting_kind,reply_sentiment,source,hook,template,language,gmail_thread_id,calendar_event_id,next_action,next_action_due,notes
  ```

  - `touch_id` is the idempotency key: a stable id from the source
    (`gm-<gmail message id>`, `cal-<event id>`, …). Re-importing a row
    updates it in place; it never duplicates it. A touch_id that already
    belongs to another contact is refused.
  - `ts` is local time with no offset; a row in UTC (`Z`, `+00:00`) is
    refused, since a shifted hour is exactly what the call timing learns from.
    When only the DATE is known, write the bare date (`2026-09-24`): the row
    gets no hour, window `other` and `time_known=false`, so timing questions
    can leave it out while its outcome and who answered still count. Never
    invent a time.
  - `contact_id` and `deal_id` must already exist.
  - Every row is checked first and every problem reported at once, by line.
    If any row is refused, nothing is written.
  - Without `--apply` it only plans: new / changed / unchanged, plus
    *possible duplicates* — a new row on the same contact, channel and day as
    an existing hand-logged touch. Those are imported anyway (two calls in a
    day are real) but listed so a person can check.
  - With `--apply` it takes a `tx` backup first, then inserts, updates and
    resequences.

  Mapping guidance for a backfill: an inbound reply is `direction=in,
  outcome=reply` plus a sentiment; a held meeting is `outcome=conversation`, a
  no-show `outcome=no_answer`; the mail that booked a meeting is the outbound
  row with `outcome=meeting_booked`; a sent mail with no answer is
  `outcome=no_reply`.

## Email features (approved 21.12.2026, PR #110; built)

Antti asked (via the CRO lane, 21.12) for email engagement to feed KPIs,
context and actions from data: which opener, CTA and proof gets replies and
meetings, by segment and step. An outbound email already is a touch, so the
features go on its `touches` row, next to its outcome: one `_relate` or
`_predict` over `touches` answers the question, with `company_id` and `step`
already derived. No separate table, so no link between a question and its answer.

**New nullable columns,** only on `channel = email` (a feature on another
channel is refused, as `answered_by` is off calls):

| column | type | values |
|---|---|---|
| `email_context` | String | first_touch, follow_up, post_meeting, inbound_reply (`EMAIL_CONTEXTS`) |
| `event` | String | the event's short name, when the mail refers to one |
| `subject_style` | String | reply_re, benefit, question, personal, meeting_logistics, other (`SUBJECT_STYLES`) |
| `opener` | String | needs_first, shared_history, referral_name, event_reference, about_us, news_hook, apology, other (`OPENERS`) |
| `value_prop` | Boolean | whether the mail states a value proposition |
| `proof` | Text, whitespace | none, customer_case, number, screenshot, demo_link, benchmark; several allowed |
| `cta` | String | specific_slots, open_question, call_announce, yes_no, booking_link, none (`CTAS`) |
| `personalisation` | Int | 0–3 (`PERSONALISATION_MAX`) |
| `words`, `paragraphs`, `links`, `images_inline`, `attachments`, `slots_offered`, `touch_no_in_thread` | Int | counts |
| `link_targets` | Text, whitespace | demo, docs, benchmark, blog, github, site, pricing, console, booking, file (`LINK_TARGETS`): link kinds, not URLs |
| `phone_in_mail`, `first_touch_to_person` | Boolean | |

**Outcome labels on the outbound row,** all known only after the send:

- `replied` (Boolean): this mail was answered. True exactly when the outcome
  is `reply` or `meeting_booked`.
- `meeting_30d` (Boolean): a meeting with the contact within 30 days of the
  send, by any route. It can be true on an unanswered mail: the meeting came
  from a later follow-up or a call (33 of the first 311 real mails).
- `reply_latency_h` (Decimal): hours from the send to the reply; only with a reply.
- `followups_before_reply` (Int): the follow-ups sent in the thread after this
  mail, until the reply, or in all when none came. So it is on unanswered
  mails too, and it is a label, not a feature.

They go in `relations.LEAKS["touches"]`, with `reply_sentiment` (on an
outbound mail it restates that it was answered), so none is ever read as a
driver of another. They are only on a mail with `direction=out`. A hand-logged
touch with no direction, which counts as outbound, can take them through
`--email-only`.

`proof` and `link_targets` are whitespace Text, so a relation over touches
leaves them out like any Text field, unless the caller passes them in `keep`
(`keep=["proof", "link_targets"]`).
The inbound reply stays its own `direction=in` row, as above.

A value outside a vocabulary raises with the row (rule 3). `source` keeps its
four values: met at an event, an inbound reply and a post-meeting mail map to
`warm`, a cold request at an event to `cold` with the event in `event`, and
the finer label goes in `email_context`. That keeps first-touch rates apart
from follow-up rates without changing what `source` means.

**Not stored:** the recipient's address and name, and the subject text. The
row links its contact and company. `subject_style` is the feature. `notes`
stays free text.

**Import:** the same `./do import-engagements`, the new columns appended to
the header after `notes` (`engagements.IMPORT_COLUMNS`), with `channel=email`
and `direction=out` on every row. A file with the older header still imports,
and leaves a touch's email features as they are:

- `touch_id` is `gm-<gmail message id>`. A mail that matches a touch already
  logged by hand (same `gmail_thread_id` and day) carries that touch's
  `touch_id` instead, so the import updates it in place, not a second row.
- `ts` is Helsinki local time with no offset, as for every row. `weekday` and
  `hour` are derived, so leave them out.
- Every row needs a `contact_id` that exists. Rows without one are refused
  and listed. The CRO lane adds the real prospects (`add_contact`) and re-runs.
- Dry run first; `--apply` takes a `tx` backup.
- `--email-only`, for a backfill over touches already held: a row whose
  `touch_id` is held writes only its email columns, and its notes, hook, next
  action, outcome and the rest stay as logged. Its labels are checked against
  the stored outcome, so a mail logged `no_reply` can't be marked replied. A new
  `touch_id` is inserted whole. Without the flag, a held touch takes every
  column of the file, blanks included.
- A mail whose reply is not known is left out of the file, not written as
  `no_reply`: an outcome is a fact, never a default.

**Going forward:** `log_touch` takes the same fields as optional arguments.

**Honest at small counts:** a year of outbound is a few hundred mails, so most
relations will read thin (n < 5) at first, and the brief says so.

**Book:** `book/test_email_features.py` against an invented 8-row fixture in
the CSV's shape: a feature on a non-email row is refused, an unknown opener
raises with the row, a matched hand-logged touch is updated not duplicated,
the outcome labels never appear as drivers, and one `_relate` (opener →
replied) runs on the fixture.

## The weekly KPIs

`engagements.weekly` — MCP `engagement_kpis`, `GET /api/engagements`,
`company-ai engagement-kpis`, and the *Engagements by week* block on the Sales
→ Analytics tab. Per ISO week: engagements, outbound by channel, inbound, new
contacts touched (outbound step 1), calls answered by a person (over the calls
that recorded `answered_by`), email replies in vs mails out, meetings booked
and held, meetings per 10 first touches; plus open deals by blocker and lost
deals by reason.

This is counting, like `saleskpi.py` — deterministic accounting, not
prediction (rule 2). A rate over nothing is `null`, shown as "—", never 0.

**Weekly window corrected 22.12.2026** (td-20261105090816359072, PR #112). The
window is now `weeks` whole ISO weeks, Monday to Sunday, the last one the week
of `as_of`. Before, it started on a Tuesday: on a Monday the current week was
left out, and on other days an extra, partial week (missing its Monday) led
the series. Compare week-on-week numbers across this date with care.

## What the data is for (next)

Once the rows exist, the questions are Aito queries over them, not new code:
`_predict answered_by` given weekday, hour and role (when to call whom);
`_predict outcome` given source, hook, segment and step (which message, which
step); `_relate` over `deal_events` blockers by stage (what kills deals, and
where). Those land as their own booktested queries, each against the seed
first (rule 4).
