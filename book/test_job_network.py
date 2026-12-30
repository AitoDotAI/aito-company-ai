"""A scheduled job waits out a lost network (docs/21, "When the network is
gone"; td-20261229150350384950). The network here is a closed port on this
machine, and the clock is a stand-in."""

import os
import re
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import booktest as bt
import requests

from company_ai import net
from company_ai.aito import AitoClient
from company_ai.config import REPO_ROOT


class _Clock:
    """Stands in for time.sleep and time.monotonic, and can bring the server up."""
    def __init__(self, up_after: float | None = None, port: int | None = None):
        self.now, self.slept, self.up_after, self.port, self.got, self.server = 0.0, [], up_after, port, [], None

    def monotonic(self) -> float:
        return self.now

    def sleep(self, s: float) -> None:
        self.now += s
        self.slept.append(s)
        if self.up_after is not None and self.now >= self.up_after and self.server is None:
            got = self.got

            class Handler(BaseHTTPRequestHandler):
                def do_POST(self):
                    got.append(self.path)
                    self.rfile.read(int(self.headers["content-length"]))
                    self.send_response(200); self.end_headers(); self.wfile.write(b"{}")

                def log_message(self, *a):
                    pass
            self.server = HTTPServer(("127.0.0.1", self.port), Handler)
            threading.Thread(target=self.server.serve_forever, daemon=True).start()


def _closed_port() -> int:
    server = HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)
    server.server_close()
    return server.server_port


def _with(clock: _Clock, wait: str | None, call):
    real, before, budget = net.time, os.environ.pop(net.WAIT_ENV, None), net._BUDGET
    net.time, net._BUDGET = clock, net._Budget()
    if wait is not None:
        os.environ[net.WAIT_ENV] = wait
    try:
        return call()
    except requests.RequestException as e:
        return type(e).__name__
    finally:
        net.time, net._BUDGET = real, budget
        os.environ.pop(net.WAIT_ENV, None)
        if before is not None:
            os.environ[net.WAIT_ENV] = before
        if clock.server:
            clock.server.shutdown()
            clock.server.server_close()


def test_a_job_waits_out_a_lost_network(t: bt.TestCaseRun) -> None:
    t.h1("The instance can't be reached at first: an insert waits and is sent once")
    port = _closed_port()
    clock = _Clock(up_after=30, port=port)
    client = AitoClient(f"http://127.0.0.1:{port}", "any", 5)
    got = _with(clock, "300", lambda: client.upload_batch("todos", [{"a": 1}]))
    t.tln(f"answer: {got}; waited {clock.slept} s; the server got {clock.got}")
    assert got == {} and clock.got == ["/api/v2/data/todos/batch"]

    t.h1("It never comes back: the job gives up in time")
    clock = _Clock()
    got = _with(clock, "300", lambda: client.upload_batch("todos", [{"a": 1}]))
    t.tln(f"error: {got}; waited {sum(clock.slept):.0f} s in {len(clock.slept)} tries")
    assert got == "ConnectionError" and sum(clock.slept) <= 300

    t.h1("The budget is the whole job's: twenty requests don't wait twenty times")
    clock = _Clock()

    def twenty() -> str:
        for _ in range(20):
            try:
                client.count("todos")
            except requests.ConnectionError:
                pass
        return "every request failed"
    got = _with(clock, "300", twenty)
    t.tln(f"{got}; waited {sum(clock.slept):.0f} s in all")
    assert 0 < sum(clock.slept) <= 300

    t.h1("Two threads waiting out the same outage spend it once")
    clock = _Clock()

    def overlapping() -> float:
        b = net._BUDGET
        b.enter(); clock.sleep(10); b.enter(); clock.sleep(20); b.leave(); clock.sleep(5); b.leave()
        clock.sleep(1000)   # connected again: costs nothing
        return b.spent()
    got = _with(clock, "300", overlapping)
    t.tln(f"spent {got:.0f} s")
    assert got == 35

    t.h1("A name that doesn't resolve is waited for too")
    clock = _Clock()
    lost = AitoClient("http://no-such-host.invalid", "any", 5)
    got = _with(clock, "20", lambda: lost.count("todos"))
    t.tln(f"error: {got}; waited {sum(clock.slept):.0f} s")
    assert got == "ConnectionError" and clock.slept

    t.h1("Nothing waits outside a job: the app fails at once, as before")
    clock = _Clock()
    got = _with(clock, None, lambda: client.count("todos"))
    t.tln(f"error: {got}; waited {clock.slept}")
    assert got == "ConnectionError" and not clock.slept

    t.h1("A request that may have arrived is never repeated")
    for error in (requests.ReadTimeout("read timed out"), requests.ConnectionError("Connection aborted.")):
        calls, clock = [], _Clock()

        def send():
            calls.append(1)
            raise error
        got = _with(clock, "300", lambda: net.patiently(send))
        t.tln(f"{error}: {got}, sent {len(calls)} time(s)")
        assert len(calls) == 1


def test_every_job_gets_the_budget(t: bt.TestCaseRun) -> None:
    with tempfile.TemporaryDirectory() as tmp:       # not the machine's own record
        env = {**{k: v for k, v in os.environ.items() if k != net.WAIT_ENV}, "COMPANY_AI_JOBS_DIR": tmp}
        done = subprocess.run([str(REPO_ROOT / "ops" / "job.sh"), "stub", "bash", "-c",
                               f"echo ${net.WAIT_ENV}; exit 3"], env=env, capture_output=True, text=True)
    t.tln(f"a job may wait {done.stdout.strip()} s; its exit code comes through: {done.returncode}")
    assert (done.stdout.strip(), done.returncode) == ("300", 3)
    for unit in sorted((REPO_ROOT / "ops" / "systemd").glob("*.service")):
        script = re.search(r"^ExecStart=\S*/ops/(\S+)", unit.read_text(), re.M)[1]
        through = '"$REPO/ops/job.sh"' in (REPO_ROOT / "ops" / script).read_text()
        t.tln(f"{unit.stem}: {script}, through job.sh: {through}")
        assert through, unit.name
