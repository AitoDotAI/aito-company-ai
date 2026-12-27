# R&D flow: from taken to completed, and what holds the rest

One read-only screen over the R&D tickets, for the person who decides and for
the agents. `GET /api/flow`, MCP `flow_board`, and the
Flow tab on the R&D page (`#/rnd/flow`; the older `#/flow` still opens it). The
public demo doesn't show the tab: its data has no wait reasons. The words
themselves (why a ticket waits, what caused a problem) are in
`docs/12-todos-and-now.md`.

## What it shows

The key figure is **taken to completed** (Antti, 27.12.2026), then the inventory
and the reasons that keep tickets in it.

1. **Taken to completed.** Hours from an agent taking a ticket to completing it.
   *Taken*: claimed, given an owner, or set to `prog`, whichever comes first.
   *Completed*: handed to `review`, or `done`; what happens in review is not the
   agent's time. The median of the last 7 days with the middle half and the week
   before, then week by week: taken, completed, the median, and the inventory at
   the end. A ticket sent back from review, or let go and taken again, starts a
   new span, so it can be completed twice. A median of completed tickets says
   nothing about those still held: that is what the inventory is for.
2. **Inventory.** The open tickets in three stages: *taken, not completed* (the
   agents' inventory, the number in the weekly table), *in review*, *not taken*.
   Each is split by the reason that holds it (`waiting_for`, or the status when
   that says it), with the oldest beside the count. "No reason given" is a taken
   ticket that is neither in work nor says what it waits for. A taken ticket is
   timed from when it was taken, a stated wait from when it was stated.
3. **Waits for the operator.** Tickets with `waiting_for: operator`, longest
   first: the question, how long it has waited, and who asks: the session that
   holds the ticket, else its lane. That is an address, not a figure.
4. **Problems.** Tickets with `found_by`, filed in the last 30 days, by cause and
   by origin. Counts out of the total, never a bare share. Under 20 the page
   says it is too few to read a pattern.
5. **Speed.** Tickets closed in the last 7 days and the median time per status,
   next to the problems that reached our cloud or a customer.

## How a time is worked out

The change log's rows for a ticket are read in order (`docs/22`). A move to the
same status is no move. A ticket created before the log kept the starting status
counts as `ready`, or as what it is today if it never moved. When the log's last
status isn't the ticket's own, its current wait has no time (`?`), and a closed
one is left out of the speed and counted beside it.

A ticket filed with an owner already set didn't log that owner before
27.12.2026, so its start is unknown (`?`), and if completed it is counted as
"no start in the log". Past weeks' inventory is counted back from today's rows
with the logged moves, which keeps such tickets in every week.

Sessions on older code leave gaps. The page says so until someone records the day
from which every session writes the full history:
`flow.mark_log_complete(client, "rnd", "2027-01-04")`. That is set by hand,
because the log can't tell which code wrote a row.

## What it doesn't do

- No figures per agent or session.
- No pull request approval: reviews here are comments, so it can't be measured.
- No machine queues yet.
- Nothing predicted, and nothing written. A row opens the ticket's text in place.
