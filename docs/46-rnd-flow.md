# R&D flow: where work waits

One read-only screen over the R&D tickets, for the person who decides and for
the agents. `GET /api/flow`, MCP `flow_board`, and the
Flow tab on the R&D page (`#/rnd/flow`; the older `#/flow` still opens it). The
public demo doesn't show the tab: its data has no wait reasons. The words
themselves (why a ticket waits, what caused a problem) are in
`docs/12-todos-and-now.md`.

## The four blocks

1. **Waits for the operator.** Tickets with `waiting_for: operator`, longest
   first: the question, how long it has waited, and who asks: the session that
   holds the ticket, else its lane. That is an address, not a figure.
2. **Where work waits.** Open tickets by reason, with the longest wait beside
   each count. `review` and `unpicked` are timed from the ticket's last status
   change. `not stated` is open, not in work and unexplained.
3. **Problems.** Tickets with `found_by`, filed in the last 30 days, by cause and
   by origin. Counts out of the total, never a bare share. Under 20 the page
   says it is too few to read a pattern.
4. **Speed.** Tickets closed in the last 7 days and the median time per status,
   next to the problems that reached our cloud or a customer.

## How a time is worked out

The change log's rows for a ticket are read in order (`docs/22`). A move to the
same status is no move. A ticket created before the log kept the starting status
counts as `ready`, or as what it is today if it never moved. When the log's last
status isn't the ticket's own, its current wait has no time (`?`), and a closed
one is left out of the speed and counted beside it.

Sessions on older code leave gaps. The page says so until someone records the day
from which every session writes the full history:
`flow.mark_log_complete(client, "rnd", "2027-01-04")`. That is set by hand,
because the log can't tell which code wrote a row.

## What it doesn't do

- No figures per agent or session.
- No pull request approval: reviews here are comments, so it can't be measured.
- No machine queues yet.
- Nothing predicted, and nothing written. A row opens the ticket's text in place.
