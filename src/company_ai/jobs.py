"""Telling somebody when a scheduled job fails (docs/21, "When a job fails").

ops/job.sh records every run on this machine. `check` reads the records and
gives a job that is failing ONE board ticket. The record is local, so a failure
met while the instance can't be reached is reported by a later check. And
because "no success in time" counts as failing, a job that never ran (laptop
off, timer gone, killed) is reported too.

Each job is judged on its own: trouble with one (a damaged record, a ticket
that can't be written) is a problem in the report, and the others are still
checked.
"""

import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import NamedTuple

from . import log, schema
from .aito import AitoClient, read_all


class Job(NamedTuple):
    title: str
    timer: str            # ops/systemd/company-ai-<timer>.timer
    hours: int            # a success is due at least this often
    rerun_soon: bool = False   # hourly: one failed run is mended by the next
    optional: bool = False     # watched only where it has run at least once


JOBS = {
    "backup": Job("The daily snapshot", "backup", 26),
    "compact": Job("The hourly compaction", "compact", 4, rerun_soon=True),
    "compact-nightly": Job("The nightly compaction", "compact-nightly", 26),
    "web-pull": Job("The daily web pull", "web-pull", 26),
    "week-prep": Job("The Saturday week prep", "weekprep", 7 * 24 + 2),
    "week-plan": Job("The Sunday week plan", "weekplan", 7 * 24 + 2),
    "backup-offbox": Job("The off-box backup", "backup-offbox", 26, optional=True),
    "routines": Job("The routines run", "routines", 26, optional=True),
}
# No check for this long (the longest normal gap is 07:20 to 10:20) means the
# machine was off or asleep. The timers it missed fire right after it wakes,
# together with the check, so lateness is judged at the next check instead.
ASLEEP = timedelta(hours=3, minutes=30)
RUNNING = timedelta(hours=1)      # a start older than this with no end was killed
AREA, ROLE = "rnd", "aito-company-ai"
FAILING, WORKS, UNKNOWN = "failing", "works", "unknown"
ROUTINE_TITLE = "The scheduled jobs are checked"


class Report(NamedTuple):
    said: list[str]        # what was found or done
    problems: list[str]    # what couldn't be judged or written; the run fails


def _time(text: str) -> datetime:
    at = datetime.fromisoformat(text.strip())
    assert at.tzinfo is not None, f"a time without its offset: {text!r}"
    return at


def _parse(text: str) -> tuple[list[tuple[datetime, str, str]], list[str]]:
    """(runs, unreadable lines). The good lines still say what they say."""
    runs, bad = [], []
    for line in text.splitlines():
        try:
            at, event, cause = line.split("\t")
            assert event in ("start", "ok", "fail")
            runs.append((_time(at), event, cause))
        except (ValueError, AssertionError):
            bad.append(f"unreadable line {line!r}")
    return runs, bad


def _local(at: datetime) -> str:
    return f"{at.day}.{at.month}.{at.year} {at:%H:%M}"


def judge(job: str, text: str, ok_text: str | None, since: datetime | None, now: datetime,
          woke: bool = False, awake_since: datetime | None = None) -> dict:
    """{state, why, last_ok, last_fail, bad} for one job. `text` is its record,
    `ok_text` the file with its last success. `since` is when the watching
    began (None: unknown): a job with no recorded success is due from then.
    `woke`: the machine has just been off or asleep, so only a failed run
    counts, not a missing one. `awake_since`: when it last woke; an hourly job
    has its hours from then, as its first run often meets a network that isn't
    back yet and the next one mends it. UNKNOWN: nothing to say either way yet."""
    spec = JOBS[job]
    runs, bad = _parse(text)
    running = bool(runs) and runs[-1][1] == "start" and (woke or now - runs[-1][0] < RUNNING)
    ended = []
    for i, (at, event, cause) in enumerate(runs):
        if event != "start":
            ended.append((at, event, cause))
        elif not (running and i == len(runs) - 1) and (i + 1 == len(runs) or runs[i + 1][1] == "start"):
            ended.append((at, "fail", "started and never finished"))
    oks = [at for at, event, _ in ended if event == "ok"]
    if ok_text is not None:
        try:
            oks.append(_time(ok_text))
        except (ValueError, AssertionError):
            bad.append(f"unreadable last success {ok_text!r}")
    last_ok = max(oks, default=None)
    last_fail = max((at for at, event, _ in ended if event == "fail"), default=None)
    due_from = last_ok or since
    if spec.rerun_soon and due_from is not None and awake_since is not None:
        due_from = max(due_from, awake_since)
    failed = last_fail is not None and (last_ok is None or last_fail > last_ok)
    late = not woke and due_from is not None and now - due_from > timedelta(hours=spec.hours)
    if spec.optional and not runs and last_ok is None:
        late = False
    # a rerun under way gets its chance, unless the job is late anyway: one that
    # is killed on every run always looks as if it had just started
    failing = late or (failed and not spec.rerun_soon and not running)
    if failed:
        why = f"last run {_local(last_fail)} failed: {next(c for a, e, c in reversed(ended) if e == 'fail')}"
    elif last_ok:
        why = f"no success since {_local(last_ok)}" if late else f"last success {_local(last_ok)}"
    else:
        why = f"no run recorded since {_local(since)}" if since else "no run recorded"
    fresh = last_ok is not None and now - last_ok <= timedelta(hours=spec.hours)
    return {"state": FAILING if failing else WORKS if fresh and not failed else UNKNOWN,
            "why": why, "late": late, "last_ok": last_ok, "last_fail": last_fail, "bad": bad}


def _stamp_file(path: Path, now: datetime, renew: bool, apply: bool) -> datetime | None:
    """The time in `path`; written when it isn't there, or on every run (`renew`)."""
    text = path.read_text() if path.exists() else None
    if apply and (text is None or renew):
        path.write_text(now.isoformat(timespec="seconds") + "\n")
    return _time(text) if text is not None else None


def _iso(at: datetime | None) -> str | None:
    return at.isoformat(timespec="seconds") if at else None


class _Ticket:
    """What this machine knows of a job's ticket: its id, what was last said on
    it, and for which outage. Kept here and not in the ticket's text, which
    people edit."""

    def __init__(self, directory: Path, job: str, apply: bool):
        self.path, self.apply = directory / f"{job}.ticket", apply
        self.known, self.damaged = None, None
        text = self.path.read_text(errors="replace") if self.path.exists() else None
        try:
            if text is not None:
                known = json.loads(text)
                assert known["todo_id"] and known["state"] in (FAILING, WORKS)
                self.known = known
        except (ValueError, KeyError, TypeError, AssertionError):
            self.damaged = repr(text)

    def keep(self, **fields) -> None:
        self.known = {**(self.known or {}), **fields}
        if self.apply:
            new = self.path.with_suffix(".ticket.new")
            new.write_text(json.dumps(self.known, sort_keys=True) + "\n")
            new.replace(self.path)

    def forget(self) -> None:
        self.known = None
        if self.apply:
            self.path.unlink(missing_ok=True)


def _on_the_board(client: AitoClient, job: str) -> dict | None:
    """An open ticket of this job that this machine doesn't remember, in any
    area: the oldest. "Monitor" is a word of its own in the text index."""
    rows = read_all(client, "todos", "todo_id", {"detail": {"$match": "Monitor"}},
                    ["todo_id", "title", "status", "owner", "detail"])
    mine = [r for r in rows if r["status"] not in schema.TERMINAL_STATUSES
            and re.search(rf"^Monitor: timer {re.escape(job)}\s*$", r.get("detail") or "", re.M)]
    return min(mine, key=lambda r: r["todo_id"], default=None)


def _row(client: AitoClient, todo_id: str) -> dict | None:
    hits = client.query({"from": "todos", "where": {"todo_id": todo_id},
                         "select": ["todo_id", "status", "owner"], "limit": 1})["hits"]
    return hits[0] if hits else None


def _same_outage(known: dict, status: str, v: dict, now: datetime, hours: int) -> bool:
    """A person closed the ticket and the job is failing: is it still what they
    closed? Archived means "I know", until the job has worked once. Done means
    "fixed", so a failure after that is news."""
    if known["state"] == WORKS or known.get("last_ok") != _iso(v["last_ok"]):
        return False
    if status == "archived":
        return True
    closed = _time(known["closed_seen"])
    return not ((v["last_fail"] and v["last_fail"] > closed)
                or (v["late"] and now - closed > timedelta(hours=hours)))


def _file(client: AitoClient, job: str, v: dict, ticket: _Ticket) -> list[str]:
    spec = JOBS[job]
    # the time is in the title: the board takes a title repeated within minutes for a retry
    ok, fail = v["last_ok"], v["last_fail"]
    title = f"{spec.title} " + (f"failed {_local(fail)}" if fail and (ok is None or fail > ok) else
                                f"has not run since {_local(ok)}" if ok else "has not run")
    success = f"Last success: {_local(ok) if ok else 'not recorded'}."
    if not ticket.apply:
        return [f"would file: {title} ({v['why']})"]
    new = log.add_todo(client, AREA, title, 2, role=ROLE, detail=(
        f"Monitor: timer {job}\n\n{v['why']}\n{success}\n\nThe job's own output is on the machine that runs the timers: "
        f"journalctl --user -u company-ai-{spec.timer}. When a run succeeds, a note is added here, and "
        "the ticket goes to review unless somebody has it."))
    assert not new.get("already_recorded"), f"the board took {title!r} for a repeat of {new['todo_id']}"
    ticket.forget()
    ticket.keep(todo_id=new["todo_id"], state=FAILING, last_ok=_iso(v["last_ok"]))
    return [f"filed {new['todo_id']}: {title} ({v['why']})"]


def _keep_in_step(client: AitoClient, job: str, v: dict, ticket: _Ticket, now: datetime) -> list[str]:
    spec = JOBS[job]
    row = _row(client, ticket.known["todo_id"]) if ticket.known else None
    if row is None:
        if v["state"] != FAILING:
            ticket.forget()
            return []
        row = _on_the_board(client, job)
        if row is None:
            return _file(client, job, v, ticket)
        ticket.forget()
        ticket.keep(todo_id=row["todo_id"], state=FAILING, last_ok=_iso(v["last_ok"]))
        return [f"{row['todo_id']} is already open for {job}"]
    known = ticket.known
    if row["status"] in schema.TERMINAL_STATUSES:
        if v["state"] == WORKS:
            ticket.forget()
            return []
        if "closed_seen" not in known:
            ticket.keep(closed_seen=_iso(now))
        if v["state"] != FAILING or _same_outage(ticket.known, row["status"], v, now, spec.hours):
            return []
        return _file(client, job, v, ticket)
    if "closed_seen" in known:      # somebody opened it again
        ticket.known.pop("closed_seen")
        ticket.keep()
    if v["state"] in (UNKNOWN, known["state"]):
        return []
    # A note is appended, never the text rewritten: people work in it. The
    # status moves only between ready and review, and only while nobody has it.
    free = not row.get("owner")
    if v["state"] == FAILING:
        note = f"[monitor, {_local(now)}] Failing again: {v['why']}"
        move = {"status": "ready"} if free and row["status"] == "review" else {}
    else:
        note = (f"{schema.HANDOFF_MARKER} (written by the monitor, {_local(now)})\n"
                f"CLAIM: {spec.title[0].lower()}{spec.title[1:]} works again.\n"
                f"VERIFY: last success {_local(v['last_ok'])}, in the job's record on that machine.\n"
                "SCOPE: only that a run succeeded; the monitor doesn't know what was fixed.\n"
                "RISK: the cause may still be there and come back.\nPUSHED: nothing by the monitor.")
        move = {"status": "review"} if free and row["status"] == "ready" else {}
        if not move:
            note = (f"[monitor, {_local(now)}] The job works again: last success {_local(v['last_ok'])}. "
                    "The status is left as it was.")
    did = (f"{row['todo_id']}: {spec.title} "
           + (f"is failing again ({v['why']})" if v["state"] == FAILING else "works again")
           + (f", to {move['status']}" if move else ", note only"))
    if not ticket.apply:
        return [f"would update {did}"]
    log.update_todo(client, row["todo_id"], move, append_detail=note)
    ticket.keep(state=v["state"], last_ok=_iso(v["last_ok"]))
    return [did]


def check(client: AitoClient, directory: Path, now: datetime, apply: bool = False) -> Report:
    """Look at every job; with `apply`, keep its ticket in step:

      failing, no open ticket       -> file one; but not again for an outage
                                       whose ticket a person archived, nor for
                                       one marked done until it fails anew
      failing, was working          -> a note; from review back to ready
      works again, was failing      -> a note; from ready to review
      somebody owns it or works on
      it, or it is known already    -> the status stays

    Without `apply` nothing is written, here or on the board."""
    said, problems = [], []
    if apply:
        directory.mkdir(parents=True, exist_ok=True)

    def stamp(name: str, renew: bool) -> datetime | None:
        try:
            return _stamp_file(directory / name, now, renew, apply)
        except (ValueError, AssertionError) as e:
            problems.append(f"{name} can't be read: {e}")
            return None
    since, before = stamp("watching-since", renew=False), stamp("last-check", renew=True)
    if since is None and not problems:
        since = now
    woke = before is not None and now - before > ASLEEP
    awake_since = stamp("awake-since", renew=woke)
    if woke:
        awake_since = now
    for job in JOBS:
        try:
            record, ok = directory / f"{job}.log", directory / f"{job}.ok"
            v = judge(job, record.read_text(errors="replace") if record.exists() else "",
                      ok.read_text(errors="replace") if ok.exists() else None, since, now, woke, awake_since)
            problems += [f"{job}: {b}" for b in v["bad"]]
            ticket = _Ticket(directory, job, apply)
            if ticket.damaged:
                problems.append(f"{job}: its ticket file can't be read, looking on the board instead: {ticket.damaged}")
            said += _keep_in_step(client, job, v, ticket, now)
        except Exception as e:  # noqa: BLE001 — reported per job; the caller exits non-zero
            problems.append(f"{job}: {type(e).__name__}: {e}")
    return Report(said, problems)


# ---- where it runs, and showing that it does ----

def setup(client: AitoClient, directory: Path, host: str) -> list[str]:
    """Once per machine: pin the instance the tickets go to, and add the daily
    routine that shows when the jobs were last checked. Safe to repeat."""
    directory.mkdir(parents=True, exist_ok=True)
    pin, routine = directory / "instance", directory / "routine"
    if pin.exists():
        require_pinned(directory, host)
    else:
        pin.write_text(host + "\n")
    if not routine.exists():
        row = log.add_routine(client, ROUTINE_TITLE, "operations", "daily", notes=(
            "Ticked by the hourly check of the scheduled jobs (docs/21), once a day. Overdue means the "
            "check itself doesn't run or can't finish: then a failing job is not reported."))
        routine.write_text(row["routine_id"] + "\n")
    return [f"tickets go to {host}", f"last check shown as routine {routine.read_text().strip()}"]


def require_pinned(directory: Path, host: str) -> None:
    pin = directory / "instance"
    assert pin.exists(), "this machine isn't set up: run `company-ai jobs-check --setup` once (docs/21)"
    assert pin.read_text().strip() == host, \
        f"this machine's tickets go to {pin.read_text().strip()}, not to {host}"


def show_checked(client: AitoClient, directory: Path, today: date) -> None:
    """Tick the routine, once a day, after a check without problems."""
    done = directory / "ticked"
    if done.exists() and done.read_text().strip() == today.isoformat():
        return
    log.tick_routine(client, (directory / "routine").read_text().strip(), as_of=today)
    done.write_text(today.isoformat() + "\n")
