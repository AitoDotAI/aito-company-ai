"""The scheduled jobs (docs/21, "When a job fails"): every run is recorded on
this machine, and a failing job gets one board ticket
(td-20261229150350384950). The jobs here are stubs."""

import os
import re
import subprocess
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

import booktest as bt

from book.test_ticket_reasons import _fresh
from company_ai import jobs, log, schema, todos
from company_ai.config import REPO_ROOT

NOW = datetime.fromisoformat("2026-12-30T11:20:00+02:00")
STAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d")
LOST = "exit 1, ConnectionError, NameResolutionError"


# ---- the record of runs ----

def _job(tmp: Path, name: str, script: str) -> subprocess.CompletedProcess:
    return subprocess.run([str(REPO_ROOT / "ops" / "job.sh"), name, "bash", "-c", script],
                          env={**os.environ, "COMPANY_AI_JOBS_DIR": str(tmp)}, capture_output=True, text=True)


def _show_record(t: bt.TestCaseRun, path: Path) -> None:
    for line in STAMP.sub("<time>", path.read_text()).splitlines():
        t.tln("  " + line.replace("\t", " | "))


def test_each_run_is_recorded_on_this_machine(t: bt.TestCaseRun) -> None:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d) / "made-by-the-job"
        t.h1("A good run, then a failed one")
        ok, bad = _job(tmp, "backup", "echo fine"), _job(tmp, "backup", "echo working; echo broken >&2; exit 3")
        t.tln(f"exit codes: {ok.returncode}, {bad.returncode}")
        t.tln(f"output still goes to the journal: {ok.stdout.split()}, {bad.stdout.split()}")
        _show_record(t, tmp / "backup.log")
        assert (ok.returncode, bad.returncode) == (0, 3)
        assert (tmp / "backup.ok").read_text().strip() == (tmp / "backup.log").read_text().splitlines()[1].split("\t")[0]

        t.h1("A run that is killed leaves its start behind")
        _job(tmp, "killed", "kill -9 $PPID")
        _show_record(t, tmp / "killed.log")

        t.h1("The record stays short, and a long outage doesn't lose the last success")
        _job(tmp, "long", "true")
        last = (tmp / "long.ok").read_text()
        with open(tmp / "long.log", "a") as f:
            f.write("2026-12-30T03:00:00+02:00\tfail\texit 1\n" * 500)
        _job(tmp, "long", "false")
        lines = (tmp / "long.log").read_text().splitlines()
        t.tln(f"{len(lines)} lines, a success among them: {any('ok' in x for x in lines)}; "
              f"last success kept: {(tmp / 'long.ok').read_text() == last}")
        assert len(lines) == 200 and (tmp / "long.ok").read_text() == last

        t.h1("A run against another instance is not recorded as one of ours")
        env = {**os.environ, "COMPANY_AI_ENV": "another-instance"}
        env.pop("COMPANY_AI_JOBS_DIR", None)
        done = subprocess.run([str(REPO_ROOT / "ops" / "job.sh"), "elsewhere", "true"], env=env)
        t.tln(f"exit code {done.returncode}, recorded: {(REPO_ROOT / '.jobs' / 'elsewhere.log').exists()}")
        assert not (REPO_ROOT / ".jobs" / "elsewhere.log").exists()


def test_the_record_names_the_error_and_nothing_else(t: bt.TestCaseRun) -> None:
    outputs = {
        "a traceback": "Traceback (most recent call last):\n  File x\nrequests.exceptions.ConnectionError: "
                       "HTTPSConnectionPool(host='h'): (Caused by NameResolutionError(\"no\"))\n",
        "an answer over several lines": 'company_ai.llm.LLMError: LLM m -> 400: {\n  "error": {\n    "code": "x"\n  }\n}\n',
        "our own message": "newest day stored: none\n✗ pull-web: content_map: https://a/b: ConnectionError: no\n",
        "keys and customer data": "AitoError: POST /q -> 413: Authorization: Bearer SECRET1 api-key: SECRET2 "
                                  '{"api_key": "SECRET3"} https://user:SECRET4@h/x?sig=SECRET5 Customer Oy\n',
        "a carriage return and a tab": "ValueError: 10%\r20%\r\tdone\n",
        "no error named": "it just stopped\n",
        "nothing": "",
    }
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        for i, (label, output) in enumerate(outputs.items()):
            (tmp / f"out{i}").write_text(output)
            _job(tmp, f"j{i}", f"cat {tmp}/out{i}; exit 1")
            text = (tmp / f"j{i}.log").read_text()
            runs, bad = jobs._parse(text)
            t.tln(f"{label}: {runs[-1][2]}")
            assert not bad and len(runs) == 2
            assert not re.search(r"SECRET|Customer|Bearer", text), text


# ---- the verdict ----

def _at(hours_ago: float) -> str:
    return (NOW - timedelta(hours=hours_ago)).isoformat()


def _runs(*runs: tuple[float, str, str]) -> str:
    return "".join(f"{_at(h)}\t{event}\t{text}\n" for h, event, text in runs)


def test_what_counts_as_failing(t: bt.TestCaseRun) -> None:
    since = NOW - timedelta(days=30)
    F, W, U = jobs.FAILING, jobs.WORKS, jobs.UNKNOWN
    killed = [(h + 0.3, "start", "") for h in range(6, -1, -1)]
    for label, job, text, want in [
        ("daily, worked last night", "backup", _runs((8, "start", ""), (7.9, "ok", "")), W),
        ("daily, failed last night", "backup", _runs((32, "start", ""), (32, "ok", ""), (8, "start", ""), (7.9, "fail", LOST)), F),
        ("daily, rerun by hand since", "backup", _runs((8, "fail", LOST), (1, "start", ""), (0.9, "ok", "")), W),
        ("daily, failed and being rerun now", "backup", _runs((25, "ok", ""), (8, "fail", LOST), (0.1, "start", "")), U),
        ("daily, didn't run (laptop off)", "backup", _runs((32, "ok", "")), F),
        ("daily, was killed", "backup", _runs((25, "ok", ""), (8, "start", "")), F),
        ("daily, running now", "backup", _runs((24, "ok", ""), (0.1, "start", "")), W),
        ("hourly, one miss", "compact", _runs((1.3, "ok", ""), (0.3, "fail", LOST)), U),
        ("hourly, four hours without a success", "compact",
         _runs((4.3, "ok", ""), (2.3, "fail", LOST), (1.3, "fail", LOST), (0.3, "fail", LOST)), F),
        ("hourly, killed on every run", "compact", _runs((7.3, "ok", ""), *killed), F),
        ("weekly, worked five days ago", "week-prep", _runs((120, "ok", "")), W),
        ("weekly, missed", "week-prep", _runs((180, "ok", "")), F),
        ("weekly, never recorded, watched for 30 days", "week-prep", "", F),
        ("off-box copy, never used here", "backup-offbox", "", U),
    ]:
        v = jobs.judge(job, text, None, since, NOW)
        t.tln(f"{v['state']:8} {label}: {v['why']}")
        assert v["state"] == want, label

    t.h1("Watching started an hour ago: a job is given its normal time first")
    v = jobs.judge("week-prep", "", None, NOW - timedelta(hours=1), NOW)
    t.tln(f"{v['state']}: {v['why']}")
    assert v["state"] == U

    t.h1("The last success is known from its own file when the log has lost it")
    v = jobs.judge("compact", _runs((2, "fail", LOST), (1, "fail", LOST)), _at(300) + "\n", since, NOW)
    t.tln(f"{v['state']}: last success {v['last_ok']}")
    assert v["state"] == F and v["last_ok"] == NOW - timedelta(hours=300)

    t.h1("The laptop slept for nine hours: a missing run isn't judged yet, a failed one is")
    for job, text, want in (("compact", _runs((9.3, "ok", "")), U), ("backup", _runs((32, "ok", "")), U),
                            ("backup", _runs((32, "ok", ""), (9.2, "start", "")), U),
                            ("backup", _runs((32, "ok", ""), (0.1, "fail", LOST)), F)):
        v = jobs.judge(job, text, None, since, NOW, woke=True)
        t.tln(f"{v['state']:8} {job}: {v['why']}")
        assert v["state"] == want

    t.h1("Awake for a while: the missed daily and weekly runs get an hour, a failed one counts at once")
    for minutes, job, text, want in ((34, "backup", _runs((32, "ok", "")), U), (34, "week-prep", _runs((180, "ok", "")), U),
                                     (34, "backup", _runs((32, "ok", ""), (0.5, "fail", LOST)), F),
                                     (61, "backup", _runs((32, "ok", "")), F)):
        v = jobs.judge(job, text, None, since, NOW, awake_since=NOW - timedelta(minutes=minutes))
        t.tln(f"{v['state']:8} {job}, awake {minutes} minutes: {v['why']}")
        assert v["state"] == want


# ---- the ticket ----

class _Machine:
    """One laptop: its records, its check, and what is on the board after it."""

    def __init__(self, t: bt.TestCaseRun, client, tmp: Path):
        self.t, self.client, self.dir, self.ids = t, client, tmp, {}
        for name, spec in jobs.JOBS.items():
            if not spec.optional:
                self.ran(name, (0.5, "ok", ""))

    def ran(self, name: str, *runs: tuple[float, str, str]) -> None:
        (self.dir / f"{name}.log").write_text(_runs(*runs))
        oks = [h for h, event, _ in runs if event == "ok"]
        if oks:
            (self.dir / f"{name}.ok").write_text(_at(min(oks)) + "\n")

    def rows(self) -> list[dict]:
        return self.client.query({"from": "todos", "where": {}, "orderBy": "todo_id", "limit": 50})["hits"]

    def tidy(self, s: str) -> str:
        for r in self.rows():
            self.ids.setdefault(r["todo_id"], f"<ticket {len(self.ids) + 1}>")
        for k, v in self.ids.items():
            s = s.replace(k, v)
        return s

    def check(self, label: str, tickets: int, now: datetime = NOW, apply: bool = True) -> jobs.Report:
        self.t.h1(label)
        report = jobs.check(self.client, self.dir, now, apply=apply)
        for kind, lines in (("says", report.said), ("problem", report.problems)):
            for line in lines:
                self.t.tln(f"  {kind}: " + self.tidy(line).replace(str(self.dir), "<dir>"))
        for r in self.rows():
            self.t.tln(self.tidy(f"  {r['todo_id']} {r['area']} {r['status']}, owner {r.get('owner')}: {r['title']}"))
        assert self.client.count("todos") == tickets, label
        return report


FAILED = ((32, "ok", ""), (7.9, "fail", LOST))


def test_a_failing_job_gets_one_ticket(t: bt.TestCaseRun) -> None:
    client = _fresh()
    with tempfile.TemporaryDirectory() as d:
        m = _Machine(t, client, Path(d))
        m.ran("backup", *FAILED)
        before = sorted(p.name for p in m.dir.iterdir())
        m.check("A dry run writes nothing, here or on the board", 0, apply=False)
        assert sorted(p.name for p in m.dir.iterdir()) == before
        m.check("The snapshot failed: one ticket", 1)
        ticket = m.rows()[0]["todo_id"]
        for line in todos.one(client, ticket)["detail"].splitlines():
            t.tln("  | " + line)
        m.check("An hour later it still fails: nothing new", 1)
        m.ran("backup", (0.2, "ok", ""))
        m.check("It works again: to review", 1)
        assert todos.one(client, ticket)["status"] == "review"
        m.check("Nothing more to say", 1)
        m.ran("backup", (0.2, "ok", ""), (0.1, "fail", "exit 1, AitoError, HTTP 500"))
        m.check("It fails again before anybody reviewed: back to ready", 1)
        assert todos.one(client, ticket)["status"] == "ready"
        t.h1("The ticket's text at the end")
        for line in todos.one(client, ticket)["detail"].splitlines():
            t.tln("  | " + line)


def test_a_closed_ticket(t: bt.TestCaseRun) -> None:
    for closed, news in (("archived", False), ("done", True)):
        client = _fresh()
        with tempfile.TemporaryDirectory() as d:
            m = _Machine(t, client, Path(d))
            m.ran("backup", *FAILED)
            m.check(f"{closed}: the ticket", 1)
            log.update_todo(client, m.rows()[0]["todo_id"], {"status": closed})
            m.check(f"{closed}: closed while the job fails: quiet", 1)
            later = NOW + timedelta(hours=16)
            m.ran("backup", *FAILED, (-15.9, "fail", LOST))
            m.check(f"{closed}: the next run fails too", 2 if news else 1, later)
            if not news:
                m.ran("backup", (0.2, "ok", ""), (-15.9, "fail", LOST))
                m.check("archived: it worked in between, then failed anew", 2, later)


def test_a_failure_right_after_done(t: bt.TestCaseRun) -> None:
    """Failed at 03:26, seen; done at 11:21, failed again at 11:25; the check comes at 12:20."""
    client = _fresh()
    with tempfile.TemporaryDirectory() as d:
        m = _Machine(t, client, Path(d))
        m.ran("backup", *FAILED)
        m.check("The ticket", 1)
        log.update_todo(client, m.rows()[0]["todo_id"], {"status": "done"})
        m.ran("backup", *FAILED, (-0.1, "fail", LOST))
        m.check("The failure after it was closed is news", 2, NOW + timedelta(hours=1))


def test_the_hourly_job_after_done(t: bt.TestCaseRun) -> None:
    """Closed at 11:21 while it was failing; the run after that shows whether it works."""
    failing = ((6, "ok", ""), (1.3, "fail", LOST), (0.3, "fail", LOST))
    for label, run, tickets in (("The next run works", (-0.7, "ok", ""), 1), ("The next run fails", (-0.7, "fail", LOST), 2)):
        client = _fresh()
        with tempfile.TemporaryDirectory() as d:
            m = _Machine(t, client, Path(d))
            (m.dir / "awake-since").write_text(_at(30) + "\n")
            m.ran("compact", *failing)
            m.check(f"{label}. First the ticket", 1)
            log.update_todo(client, m.rows()[0]["todo_id"], {"status": "done"})
            m.ran("compact", *failing, (-0.1, "fail", LOST))
            m.check("Failed once more, minutes after it was closed: no new ticket yet", 1, NOW + timedelta(minutes=10))
            m.ran("compact", *failing, (-0.1, "fail", LOST), run)
            m.check(label, tickets, NOW + timedelta(hours=1))


def test_a_forgotten_ticket_that_says_it_works(t: bt.TestCaseRun) -> None:
    """The ticket is in review after "works again", this machine has lost its
    files, and the job fails again: the note and both moves still happen."""
    client = _fresh()
    with tempfile.TemporaryDirectory() as d:
        m = _Machine(t, client, Path(d))
        m.ran("backup", *FAILED)
        m.check("The ticket", 1)
        ticket = m.rows()[0]["todo_id"]
        m.ran("backup", (5, "ok", ""))
        m.check("It works again", 1)
        (m.dir / "backup.ticket").unlink()
        m.ran("backup", (5, "ok", ""), (0.2, "fail", LOST))
        m.check("Failing again, and the machine has forgotten the ticket", 1)
        assert todos.one(client, ticket)["status"] == "ready"
        m.ran("backup", (5, "ok", ""), (0.2, "fail", LOST), (0.1, "ok", ""))
        m.check("It works again", 1)
        row = todos.one(client, ticket)
        t.tln("  | " + row["detail"].replace("\n", "\n  | "))
        assert row["status"] == "review" and row["detail"].count("works again.") == 2


def test_a_ticket_taken_while_the_check_runs(t: bt.TestCaseRun) -> None:
    client = _fresh()
    with tempfile.TemporaryDirectory() as d:
        m = _Machine(t, client, Path(d))
        m.ran("backup", *FAILED)
        m.check("The ticket", 1)
        ticket = m.rows()[0]["todo_id"]
        m.ran("backup", (0.2, "ok", ""))
        real = jobs._row

        def then_somebody_claims_it(client, todo_id):
            row = real(client, todo_id)
            log.claim_todo(client, todo_id, "core-a")
            return row
        jobs._row = then_somebody_claims_it
        try:
            m.check("Claimed between the check's read and its write: a note, no move", 1)
        finally:
            jobs._row = real
        row = todos.one(client, ticket)
        t.tln("  | " + row["detail"].split("\n\n")[-1])
        assert (row["status"], row["owner"]) == ("ready", "core-a") and row["detail"].count("works again") == 1

        t.h1("The note was written, but the machine stopped before it remembered")
        known = m.dir / "backup.ticket"
        known.write_text(known.read_text().replace('"works"', '"failing"'))
        m.check("No second note", 1)
        assert todos.one(client, ticket)["detail"] == row["detail"]


def test_a_person_has_the_ticket(t: bt.TestCaseRun) -> None:
    client = _fresh()
    with tempfile.TemporaryDirectory() as d:
        m = _Machine(t, client, Path(d))
        m.ran("backup", *FAILED)
        m.check("The ticket", 1)
        ticket = m.rows()[0]["todo_id"]
        log.update_todo(client, ticket, {"owner": "core-a", "status": "prog", "area": "operations",
                                         "title": "Fix the laptop's name lookup",
                                         "detail": "My own plan.\nMonitor and State lines removed."})
        t.tln("  a person takes it, renames it, moves it and rewrites the text")
        m.check("Still failing: no second ticket", 1)
        m.ran("backup", (0.2, "ok", ""))
        m.check("It works again: a note, nothing else moves", 1)
        row = todos.one(client, ticket)
        for line in row["detail"].splitlines():
            t.tln("  | " + line)
        assert row["status"] == "prog" and row["owner"] == "core-a" and row["detail"].startswith("My own plan.")


def test_trouble_with_one_job_does_not_hide_the_others(t: bt.TestCaseRun) -> None:
    client = _fresh()
    with tempfile.TemporaryDirectory() as d:
        m = _Machine(t, client, Path(d))
        (m.dir / "backup.log").write_text("half a li\x00ne\n")
        (m.dir / "compact.ticket").write_text("{not json")
        (m.dir / "watching-since").write_text("long ago")
        m.ran("week-plan", (200, "ok", ""), (43, "fail", "exit 1, LLMError, HTTP 400"))
        report = m.check("A damaged record, ticket file and start time; the last job is really failing", 1)
        assert len(report.problems) == 3 and "week plan" in report.said[-1]
        report = m.check("The next check: reported once, and kept aside", 1)
        assert not report.problems
        for p in sorted(m.dir.glob("*.bad")):
            t.tln(f"  {p.name}: {p.read_text()!r}")

    t.h1("One good line and two damaged ones")
    with tempfile.TemporaryDirectory() as d:
        m = _Machine(t, client, Path(d))
        good = _runs((7.9, "ok", ""))
        (m.dir / "backup.log").write_text("yesterday it was fine\n" + good + "2026-12-30T10:00:00\tok\t\n")
        (m.dir / "backup.ok").write_text("soon")
        m.check("A dry run leaves them", 1, apply=False)
        assert not list(m.dir.glob("*.bad"))
        m.check("The good line still counts: no ticket", 1)
        t.tln(f"  the record keeps the good line only: {(m.dir / 'backup.log').read_text() == good}")
        assert (m.dir / "backup.log").read_text() == good

    t.h1("A damaged line that can't be moved aside")
    with tempfile.TemporaryDirectory() as d:
        m = _Machine(t, client, Path(d))
        (m.dir / "week-prep.log.bad").mkdir()
        (m.dir / "week-prep.log").write_text("half a line\n" + _runs((180, "ok", ""), (90, "fail", LOST)))
        (m.dir / "week-prep.ok").unlink()
        report = m.check("Its good lines still count", 2)
        assert len(report.problems) == 2 and "week prep" in report.said[-1]

    t.h1("A file the check can't open")
    with tempfile.TemporaryDirectory() as d:
        m = _Machine(t, client, Path(d))
        (m.dir / "last-check").mkdir()
        m.ran("web-pull", *FAILED)
        report = m.check("It is a problem, and the failing web pull is still found", 3)
        assert len(report.problems) == 1 and "web pull" in report.said[-1]

    t.h1("The board can't be written for one job")
    client = _fresh()
    with tempfile.TemporaryDirectory() as d:
        m = _Machine(t, client, Path(d))
        m.ran("backup", *FAILED)
        m.ran("web-pull", *FAILED)
        real = log.add_todo

        def refuses_the_snapshot(client, area, title, *a, **k):
            if "snapshot" in title:
                raise log.AitoError("POST /x -> 500: no")
            return real(client, area, title, *a, **k)
        log.add_todo = refuses_the_snapshot
        try:
            report = m.check("The snapshot's ticket fails, the web pull's is filed", 1)
        finally:
            log.add_todo = real
        assert len(report.problems) == 1
        m.check("The next check files it", 2)

    t.h1("Two open tickets for one job, and a machine that remembers neither")
    client = _fresh()
    with tempfile.TemporaryDirectory() as d:
        m = _Machine(t, client, Path(d))
        for area, title in (("operations", "The first"), ("rnd", "The second")):
            log.add_todo(client, area, title, 2, detail="Monitor: timer backup\n\nby hand")
        m.ran("backup", *FAILED)
        m.check("It takes the older one and files no third", 2)


def test_waking_up_files_no_pile_of_tickets(t: bt.TestCaseRun) -> None:
    """Asleep from 11:40 to 20:50: every missed timer, the check too, fires on waking."""
    client = _fresh()
    at = datetime.fromisoformat
    with tempfile.TemporaryDirectory() as d:
        m = _Machine(t, client, Path(d))
        m.check("Before the sleep", 0, at("2026-12-30T11:20:00+02:00"))
        m.check("On waking, before the compaction has run", 0, at("2026-12-30T20:50:00+02:00"))
        m.ran("compact", (-9.6, "ok", ""))                      # 20:56
        m.check("The next check: it has run", 0, at("2026-12-30T21:20:00+02:00"))
        m.check("Asleep again until 01:10", 0, at("2026-12-31T01:10:00+02:00"))
        m.ran("compact", (-9.6, "ok", ""), (-13.9, "fail", LOST))   # 01:14
        m.check("Its first run found no network: the next one gets its chance", 0, at("2026-12-31T01:20:00+02:00"))
        for hour in (2, 3, 4):
            m.check(f"Still nothing at 0{hour}:20", 0, at(f"2026-12-31T0{hour}:20:00+02:00"))
        m.check("Awake for four hours, and it doesn't come back: one ticket", 1, at("2026-12-31T05:20:00+02:00"))


def test_waking_just_before_the_check(t: bt.TestCaseRun) -> None:
    """Woke at 11:16; the missed check fired at once, and the usual one comes at
    11:20, before the missed snapshot (due 03:30, last one 32 hours ago) has ended."""
    client = _fresh()
    with tempfile.TemporaryDirectory() as d:
        m = _Machine(t, client, Path(d))
        (m.dir / "last-check").write_text(_at(9) + "\n")
        m.ran("backup", (32, "ok", ""))
        m.check("11:16", 0, NOW - timedelta(minutes=4))
        m.check("11:20", 0)
        m.check("12:20, and there is still no snapshot", 1, NOW + timedelta(hours=1))


def test_two_checks_at_once(t: bt.TestCaseRun) -> None:
    with tempfile.TemporaryDirectory() as d:
        with jobs._alone(Path(d), True):
            try:
                jobs.check(None, Path(d), NOW, apply=True)
                raise RuntimeError("a second check ran")
            except SystemExit as e:
                t.tln(str(e))


# ---- where it runs, and showing that it does ----

def test_the_check_is_pinned_and_seen(t: bt.TestCaseRun) -> None:
    client = _fresh()
    client.delete_table("routines")
    client.create_table("routines", schema.TABLES["routines"])
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d) / "jobs"

        def refused(label: str, host: str) -> None:
            try:
                jobs.require_pinned(tmp, host)
            except AssertionError as e:
                t.tln(f"{label}: refused: {e}")
            else:
                raise RuntimeError(f"{label} was accepted")
        refused("before the setup", "ours/db/x")
        for _ in range(2):
            said = jobs.setup(client, tmp, "ours/db/x")
        t.tln(f"set up twice: {said[0]}; routines: {client.count('routines')}")
        assert client.count("routines") == 1
        for p in tmp.iterdir():
            p.unlink()                              # git clean -fdx
        rid = client.query({"from": "routines", "where": {}, "limit": 1})["hits"][0]["routine_id"]
        log.update_routine(client, rid, {"prep": "none"})
        jobs.setup(client, tmp, "ours/db/x")
        kind = client.query({"from": "routines", "where": {}, "limit": 1})["hits"][0]["prep"]
        t.tln(f"set up again after losing its files; routines: {client.count('routines')}, its kind corrected to {kind}")
        assert kind == "machine"
        assert client.count("routines") == 1
        jobs.require_pinned(tmp, "ours/db/x")
        refused("another instance", "theirs/db/y")

        def last() -> str | None:
            return client.query({"from": "routines", "where": {}, "limit": 1})["hits"][0].get("last_done")
        t.tln(f"last checked: {last()}")
        for day in (date(2026, 12, 30), date(2026, 12, 30), date(2026, 12, 31)):
            jobs.show_checked(client, tmp, day)
            t.tln(f"after a good check on {day}: {last()}")
        ticks = client.query({"from": "changelog", "where": {"entity": "routine", "action": "done"}, "limit": 0})["total"]
        t.tln(f"ticks in the change log: {ticks}")
        assert last() == "2026-12-31" and ticks == 2


def test_every_timer_is_watched(t: bt.TestCaseRun) -> None:
    timers = {p.stem.removeprefix("company-ai-") for p in (REPO_ROOT / "ops" / "systemd").glob("*.timer")}
    known = {j.timer for j in jobs.JOBS.values()} | {"jobs-check"}
    t.tln(f"timers nobody watches: {sorted(timers - known)}; watched without a timer: {sorted(known - timers)}")
    assert timers == known
    scripts = "\n".join(p.read_text() for p in (REPO_ROOT / "ops").glob("*.sh"))
    names = set(re.findall(r'ops/job\.sh" ([a-z-]+)', scripts)) | set(re.findall(r"\bname=([a-z-]+)", scripts))
    t.tln(f"watched but never recorded under that name: {sorted(set(jobs.JOBS) - names)}")
    assert set(jobs.JOBS) <= names
