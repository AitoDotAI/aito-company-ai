# 21 · Backups & restore

The agent writes to the real instance (`add_todo`, `log_touch`, deal updates,
…), and so does the dashboard. A bad write — or a bad batch —
needs a cheap undo. This is it.

## The mechanism: Aito environments

An Aito **environment** (env) is a copy-on-write branch of the whole database
([aito.ai/docs/api/envs](https://aito.ai/docs/api/envs/)). Branching master to a
snapshot is a **millisecond, ~zero-disk** operation; only later changes take
space. That is what makes frequent snapshots affordable where a daily full CSV
dump would not be.

Four admin calls on `AitoClient` (the `_envs` endpoints; a read-write key):

| | Call | Meaning |
|---|---|---|
| list | `GET /api/v1/_envs` | master + every snapshot |
| snapshot | `POST /api/v1/_envs` `{name}` | branch master (the backup) |
| restore | `POST /api/v1/_envs/{name}/promote` | atomic swap into master |
| drop | `DELETE /api/v1/_envs/{name}` | rotate a snapshot out |

## What we keep (`src/company_ai/backups.py`)

Two rolling sets, rotated automatically after each backup:

- **`daily-<YYYY-MM-DD>`** — the last **7** days.
- **`tx-<epoch>`** — the last **16**, for snapshotting *before* a risky
  write-burst (a bulk edit, a migration, letting the agent loose on a batch).

`stale(names, kind, keep)` is a pure function — our stamps sort lexically =
chronologically, so the newest `keep` are kept and the rest dropped. Booktested.

## Using it

```
company-ai backup                 # daily snapshot + rotate (keep 7)
company-ai backup --kind tx        # tx snapshot + rotate (keep 16)
company-ai backups                 # list restore points
company-ai restore daily-2026-07-13         # DRY RUN: prints the per-table diff
company-ai restore daily-2026-07-13 --force # actually promote it into master
```

**Restore is guarded.** It prints the current-vs-snapshot row counts per table
(so you see exactly what master becomes), and does nothing without `--force`.
When you do restore, it **first snapshots the current state** as
`prerestore-<epoch>` — so a restore is itself undoable (promote that back). It
targets `.env.aito` by default; `→ aito: <host>` is echoed before it acts.

**The agent can snapshot, but not restore.** MCP exposes `create_backup` (so
Claude can snapshot before a risky change it's about to make), but **not**
restore — promoting over master is an operator decision, CLI + `--force` only.

## Scheduling

A daily snapshot via a `systemd --user` timer (same pattern as the board timers,
`ops/`):

```
cp ops/systemd/company-ai-backup.{service,timer} ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now company-ai-backup.timer   # daily 03:30 Europe/Helsinki
systemctl --user list-timers 'company-ai-*'
```

`ops/backup.sh daily|tx` is the entry point (self-locating, enters the Nix
shell, defaults `COMPANY_AI_ENV=.env.aito`). For transaction snapshots, call
`ops/backup.sh tx` before a risky run, or wire a more frequent timer.

### Hourly compaction

Writes do not flush the table (td-20261014123607349120: the per-write
`optimize` cost seconds and was most of the engine's time). Each `_modify`
update leaves a pending delete and a one-row segment instead, and listings slow
2-5x as those pile up, so a timer compacts every table hourly, off any user
call:

```
cp ops/systemd/company-ai-compact.{service,timer} ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now company-ai-compact.timer
```

`ops/compact.sh` runs `company-ai compact` against the same instance as the
backups and prints the time per table. The hourly run skips the append-only
logs (`changelog`, `search_contexts`, `search_impressions`): they take no
updates, so no pending deletes build up, and on internal their compaction is a
full rebuild of several seconds that pins one of the engine's two API threads.
`company-ai-compact-nightly.timer` runs `ops/compact.sh --all` at 03:45 for
those. Aito core is measuring how listings
degrade after N writes without a compaction; if an hour proves too long for a
busy table, shorten the timer.

### When the network is gone

Every scheduled job here (snapshot, compactions, web pull, week prep and plan,
off-box backup, routines) starts through `ops/job.sh`, which lets it wait for a
lost network. A request that couldn't connect at all (name lookup, refused,
connect timeout) never arrived, so it is safe to send again, an insert too. The
job may spend 5 minutes waiting in all, however many requests it makes
(`COMPANY_AI_CONNECT_WAIT_S`, `src/company_ai/net.py`); then it fails as before.
The clock starts when a request's first attempt has failed, and after the budget
each later request still gets one try, so a job with several slow requests (the
web pull) can end some minutes later than that.
A connection lost later isn't retried here. Only our own requests
to Aito, Amplitude, the content map and the language model wait: rsync and
azcopy, the downloads of nix-shell and uv, and the embeddings (`embed.py`) don't.
Outside the jobs nothing waits: the app and the MCP server fail at once.

### When a job fails

`ops/job.sh` also **records every run** in `.jobs/` on this machine
(gitignored): start, success or failure, and for a failure the exit code, the
error's class and an HTTP status. Never the output itself, which can hold a key
or customer data; that stays in the machine's journal.

`company-ai jobs-check` (`src/company_ai/jobs.py`, hourly) reads the records and
keeps **one board ticket per failing job**.

- *Failing*: a daily or weekly job whose last run failed, or any job with no
  success in time (26 hours, a week and 2 hours; 4 hours for the hourly
  compaction, whose next run mends a single miss). So a run that never started,
  because the laptop was off or a timer is gone, counts too.
- *Works again*: a note is added, and the ticket goes to review unless somebody
  owns it or works on it. The text people wrote is never changed.
- *Closed by a person*: `archived` keeps it quiet until the job has worked once
  (use it for a job stopped on purpose); after `done`, a new failure files a new
  ticket.
- After the machine was off or asleep, the first check judges only failed runs.
  The missed timers fire on waking and get until the next check; the hourly
  compaction gets its four hours from waking. A sleep under 3.5 hours isn't
  noticed as one; the jobs' own limits are longer than that.
- What can't be read or written is a problem: the other jobs are still checked,
  and the check itself exits non-zero. A damaged line or file is reported once
  and moved to `<name>.bad`.

**Setting it up**, once per machine, from the checkout the other timers use. The
units in `ops/systemd` say `%h/aito-company-ai`; the `sed` puts in this path.
Deploy the app first, or don't press Run on this routine until it is deployed: an
older app doesn't know a routine that a program ticks (kind `machine`), so Run
would let the assistant tick it and hide a stopped check for that day.

```
ops/jobs-check.sh --setup        # pins the instance, adds the routine below
ops/jobs-check.sh --dry-run      # what it would do now
sed "s|%h/aito-company-ai|$PWD|" ops/systemd/company-ai-jobs-check.service \
  > ~/.config/systemd/user/company-ai-jobs-check.service
cp ops/systemd/company-ai-jobs-check.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now company-ai-jobs-check.timer
systemctl --user start company-ai-jobs-check.service    # one real run through the unit
systemctl --user status company-ai-jobs-check.service   # status=0/SUCCESS, "jobs checked"
```

The dry run doesn't show that the unit's path is right; the last two lines do.

**Is the check itself running?** The routine "The scheduled jobs are checked" is
ticked once a day by a check without problems. If it is overdue on the Routines
board, failing jobs are not being reported: it is overdue once a whole day has
passed without a good check. Nothing is reported while the machine is off.

`.jobs/` is ignored by git, so `git clean -fdx` deletes it: the records, the pin
and the known tickets. Run `--setup` again after that; it finds the routine by its
title and corrects its kind, and the open ticket of a failing job is found on the
board. One whose job works again by then isn't: close it by hand.

## The second plane: off-box

An env snapshot is a branch **inside the instance**. It undoes a bad write; it
does **not** survive losing the VM — same disk, same box. So a snapshot alone
is not a backup of the machine, only of the data's history on it.

`ops/backup-offbox.sh` is the other plane: `export-all` dumps every table to
CSVs, then rsync pushes them **off** the machine.

```
cp ops/systemd/company-ai-backup-offbox.{service,timer} ~/.config/systemd/user/
systemctl --user edit company-ai-backup-offbox.service   # set COMPANY_AI_OFFBOX_DEST
systemctl --user enable --now company-ai-backup-offbox.timer  # daily 03:50
```

**Azure blob destination.** With `COMPANY_AI_OFFBOX_DEST=https://<account>.blob.core.windows.net/company-ai`
the dump is uploaded with azcopy (from nixpkgs, nothing to install) under one
dated prefix per run, `offbox-<UTC stamp>/`. It is authorised by
`COMPANY_AI_OFFBOX_SAS`, which the operator sets in the same service drop-in, or appends to the instance env file alongside the destination (the scripts read only those two keys from it, and an environment value wins):
a container-scoped SAS with **create and write only**, no delete or list, so
this machine cannot wipe the history. It expires and is rotated yearly. The SAS
never appears in the script's output (`ops/offbox-ship.sh` blanks it;
`book/test_offbox_ship.py`). The storage account is aito-azure's: Standard_LRS,
Cool tier, West Europe. Retention is a lifecycle rule (delete after 90 days)
plus a 14-day soft delete on that side, for under €0.10/month.

The destination has **no default** and the script refuses to run without
`COMPANY_AI_OFFBOX_DEST` — an on-box-only copy that *looks* like a backup is
worse than none. Staging lands in `.backups/` (gitignored: it is the real
dataset). `COMPANY_AI_OFFBOX_KEEP` rotates local staging copies; retention on
the far side belongs to the destination, not to this script.

## Restore runbook

Pick by what broke. Every command that *writes* (`restore`, `create-schema`,
`load-all`, `backup`) echoes `→ aito: <host>` before it acts — read that line
before answering the prompt, especially under stress.

**A · A bad write or a bad batch, instance healthy.** The common case.

```
company-ai backups                       # list restore points
company-ai restore daily-2026-09-22      # DRY RUN: per-table diff, changes nothing
company-ai restore daily-2026-09-22 --force
```

The dry run prints current-vs-snapshot row counts per table — that is your
confirmation that master becomes what you expect. `--force` promotes, and
first snapshots the current state as `prerestore-<epoch>`, so the restore is
itself undoable (promote that back).

**B · Instance is up but the data is wrong beyond one batch.** Same as A;
reach further back through `company-ai backups`. If every snapshot is also
bad, the env plane is exhausted — go to C with the newest good off-box dump.

**C · The VM or the instance is gone.** The env snapshots went with it; this is
what the off-box CSVs are for.

1. Stand up an Aito instance and point `.env.aito` at it (`AITO_INSTANCE_URL`,
   `AITO_API_KEY`).
2. `company-ai create-schema` — an empty instance has no tables.
3. Fetch the newest `offbox-<stamp>/` from `COMPANY_AI_OFFBOX_DEST`.
4. `company-ai load-all --dir <that directory>`.
5. Verify before trusting it: `company-ai doctor`, then open the dashboard and
   check the counts against the dump (`wc -l` the CSVs).
6. Re-enable both timers on the new box, and take an immediate
   `ops/backup.sh daily` so there is a restore point on the new instance.

What you lose in C is everything written since the last off-box run — up to 24
hours at the default schedule. Run `ops/backup-offbox.sh` by hand before any
migration or risky operator work.

**Rehearsal status.** Plane A (env promote) is exercised by the booktests and
in normal use. **Plane C has not been rehearsed end-to-end** on this
deployment — until someone walks steps 1–5 against a scratch instance and
writes the date here, treat C as a documented intention, not a proven path.
An untested backup is a belief, not a backup.

## Notes

- Envs are database-scoped; a read-write key reads/writes any env in the
  database (no per-env credentials). Cross-tenant isolation is a separate
  database, not a separate env.
- Promote is an atomic swap, not a move: the snapshot env survives a restore
  and stays queryable, so you can re-promote or inspect it. Clean it up with
  `company-ai backups` + a delete when you're sure.
- This is the shallow, transaction-granular complement to Plane B (the CSV
  `export-all`/`load-all`, `docs/06`), which remains the portable, off-instance
  backup.
