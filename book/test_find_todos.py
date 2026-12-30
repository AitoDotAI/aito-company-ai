"""Finding a ticket by its words, closed ones too (docs/12): the lanes nearly
filed a known fault again, because the area list is ordered by priority and
leaves closed tickets out, and `search` has no tickets. Aito does the matching
and the ordering. Requires a running Aito instance."""

from unittest import mock

import booktest as bt

from company_ai import loaders, log, search, server
from company_ai.aito import AitoClient
from company_ai.config import SEED_DIR, Config

TICKETS = (  # title, detail, area, what then happens to it
    ("The nightly export stops halfway", "The disk of the export machine fills up.", "rnd", None),
    ("Export button missing for a viewer", None, "rnd", "done"),
    ("Login page is slow", "The first request after the nightly restart takes 20 seconds.", "rnd", "archived"),
    ("It crashes on an empty file", "Seen in jobs.py", "rnd", None),
    ("Lost edits", "Two calls of update_todo() at once.", "rnd", None),
    ("Since the upgrade", "Works before 2.14.3", "rnd", None),
    ("Order new export brochures", "For the fair.", "operations", None),
)


def _loaded() -> AitoClient:
    config = Config.from_env()
    client = AitoClient(config.instance_url, config.api_key)
    loaders.create_schema(client)
    loaders.load_rolodex(client, SEED_DIR)
    loaders.load_deals(client, SEED_DIR)
    loaders.load_todos(client, SEED_DIR)
    for title, detail, area, then in TICKETS:
        todo_id = log.add_todo(client, area=area, title=title, detail=detail, priority=2,
                               status="ready")["todo_id"]
        if then == "done":
            log.complete_todo(client, todo_id)
        elif then == "archived":
            log.archive_todo(client, todo_id)
    return client


def test_find_a_ticket_by_its_words(t: bt.TestCaseRun) -> None:
    client = _loaded()
    total = client.count("todos")
    titles = {title for title, *_ in TICKETS}

    def show(label: str, *args, **kw) -> list[dict]:
        t.h1(label)
        out = server.find_todos(*args, **kw)
        t.tln(f"{len(out['todos'])} shown of {out['total']} with any of the words")
        for h in out["todos"]:
            t.tln(f"  {h['status']:9} {h['title']}" + ("" if h["title"] in titles else "   (seed)"))
            assert set(h) == {"todo_id", "title", "status", "owner"}, h
        return out["todos"]

    with mock.patch.object(server, "_client", lambda: client):
        hits = show("The words of the title come first", "nightly export stops", top_n=3)
        assert hits[0]["title"] == TICKETS[0][0]
        hits = show("Words that are only in the detail", "disk fills up", top_n=3)
        assert hits[0]["title"] == TICKETS[0][0]
        hits = show("A done ticket without a detail text", "viewer export button", top_n=3)
        assert (hits[0]["title"], hits[0]["status"]) == (TICKETS[1][0], "done")
        hits = show("An archived one", "slow login page", top_n=3)
        assert (hits[0]["title"], hits[0]["status"]) == (TICKETS[2][0], "archived")
        hits = show("One area", "export", area="operations")
        assert [h["title"] for h in hits] == [TICKETS[-1][0]]
        hits = show("One status", "export", status="done")
        assert [h["title"] for h in hits] == [TICKETS[1][0]]
        for text, n in (("jobs.py", 3), ("src/company_ai/jobs.py:250", 3), ("`jobs.py`, again", 3),
                        ("update_todo", 4), ("2.14.3", 5)):
            hits = show(f"A name with a dot or an underscore: {text}", text, top_n=3)
            assert TICKETS[n][0] in [h["title"] for h in hits]
        assert show("No such word", "zeppelin") == []
        assert show("The same thing in Finnish isn't found", "yöllinen vienti pysähtyy") == []

        t.h1("What it refuses")
        for args, kw in ((("  ",), {}), (("?!",), {}), (("export",), {"area": "exports"}),
                         (("export",), {"status": "open"}), (("export",), {"top_n": 0}),
                         ((" ".join(f"w{i}" for i in range(41)),), {}), (("x" * 1001,), {})):
            try:
                server.find_todos(*args, **kw)
                raise RuntimeError("accepted")
            except AssertionError as e:
                t.tln(f"  {e}")
    assert client.count("todos") == total


def test_search_names_the_tool_for_tickets(t: bt.TestCaseRun) -> None:
    try:
        search.search(None, "nightly export", kind="todo")
        raise RuntimeError("accepted")
    except AssertionError as e:
        t.tln(str(e))
        assert "find_todos" in str(e)
