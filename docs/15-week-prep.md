# 15 · Week-prep composer

A short, grounded **Sunday prep** written for you once a week: what the coming
week should focus on, drawn entirely from the live pipeline. It is the one
surviving half of the old board cluster — the advisory persona board and the
Friday board-review were removed; week-prep stayed because it stands on its
own (no advisor roster) and feeds the [routines](18-routines.md) rhythm.

## The doctrine (CLAUDE.md rule 1, exception a)

The composition runs **server-side**, but the reasoning is *grounded*: every
fact comes from Aito — the same queries the dashboard and MCP use — and the
LLM only writes prose from those facts. It has **no tools and no autonomy**;
it never scores, ranks, or predicts (that is Aito's, always — rule 2), and it
never acts. Weak-and-honest beats confident-and-fabricated: it may cite only
the numbers Aito produced.

## The reads

`board.WEEK_PREP_READS` — a fixed planning set:

```
week · week_rules · overdue_commitments · who_to_call · todos_now ·
todos_area · deal_pipeline · experiment_board · funnel · score_post ·
what_changed
```

- `week`: the five days after the run, with Finnish public holidays
  (`board.HOLIDAYS`, kept by hand; a year that isn't there is reported as
  unknown, not as free of holidays).
- `week_rules`: how the operator's week really runs. It is personal, so it is
  not in this repo: write it as one document with the topic `week-rules`, in the
  dashboard or over MCP. The next run follows it. Two such documents are refused.
- `who_to_call`: five contacts per window on that week's call days
  (`board.CALL_DAYS`), asked for those days and not for the weekend the plan is
  written on.
- `overdue_commitments`: what we owe and haven't delivered (docs/43); it leads
  the plan.

`gather()` collects those facts (deterministic given `as_of`); `assemble()`
builds the `(system, user)` messages (pure given its inputs); the LLM call is
the only non-deterministic step, and it is injected so a booktest can run the
whole pipeline with a fake composer (see `book/test_board.py`).

### How much of the board it reads

The plan is for the operator's week, mostly calls and distribution, so the board
is not sent whole. (Until 29.12.2026 it was: 12.4 M characters on internal,
which the model refused, and no plan was written.)

| | tickets | text |
|---|---|---|
| sales, marketing | first 50 | cut at 1,000 characters |
| operations, rnd | first 20 | title only |
| `for_operator`: overdue or `[AR]`, every area, not shown above | first 20 | title only |

The order is priority, then due date, then the oldest, and each list carries
its `total`. All facts together are held under `board.MAX_FACT_CHARS`: past it
the largest read is left out (`board.fit`). What was not shown is listed at the
end of the draft by the code, so it is there whatever the model writes.

## Running it

- **CLI / cron:** `board-run` (wraps `board.run("week-prep.md", mode="plan")`),
  driven by `ops/board-run.sh` and the `company-ai-weekplan` /
  `company-ai-weekprep` systemd timers.
- Each run writes its output to `.briefs/` (gitignored) so a scheduled run is
  readable. `prepare` mode writes a draft; `plan` mode the live plan. A run that
  fails writes a note that starts with "FAILED" in the draft's place (beside it,
  if a good draft of that day exists) and still exits with the error.

The prompt lives in `prompts/week-prep.md`; the composer in
`src/company_ai/board.py`. There is no dashboard trigger — week-prep is a
scheduled/CLI job, not an in-app button.
