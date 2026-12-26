"""Export gate: a table dumps to a CSV that loads straight back (Aito →
files → Aito, the backup/round-trip half of Plane B). Requires a running
Aito instance.
"""

import tempfile
from pathlib import Path

import booktest as bt

from company_ai import loaders, schema
from company_ai.aito import AitoClient
from company_ai.config import SEED_DIR, Config


def _client() -> AitoClient:
    config = Config.from_env()
    return AitoClient(config.instance_url, config.api_key)


def test_export_round_trips(t: bt.TestCaseRun) -> None:
    client = _client()
    loaders.create_schema(client)
    loaders.load_rolodex(client, SEED_DIR)
    before = client.count("contacts")

    t.h1("export contacts → CSV → re-load")
    with tempfile.TemporaryDirectory() as tmp:
        path, n = loaders.export_table(client, "contacts", Path(tmp))
        t.tln(f"exported {n} rows to {path.name}")
        t.tln(f"header (loader input columns, no derived): {path.read_text().splitlines()[0]}")
        client.delete_table("contacts")
        client.create_table("contacts", schema.CONTACTS)
        reloaded = loaders.load_rolodex(client, Path(tmp))
        t.tln(f"round-trip counts: before={before} exported={n} reloaded={reloaded}")
        assert before == n == reloaded, "export→load did not round-trip"


def test_export_unknown_table_asserts(t: bt.TestCaseRun) -> None:
    t.h1("Exporting an unknown table raises")
    with tempfile.TemporaryDirectory() as tmp:
        try:
            loaders.export_table(_client(), "invoices", Path(tmp))
            raise RuntimeError("exported an unknown table")
        except AssertionError as e:
            t.tln(str(e))


def test_export_notices_a_swap_mid_read(t: bt.TestCaseRun) -> None:
    """One row deleted and another added between two pages leaves the count as it
    was, but shifts the pages: one row is read twice and one never. A backup
    must not be written from that."""
    class Swapped:
        """1000 rows in two pages. Between them the last row is deleted and one
        that sorts first is added, so the second page starts one row early."""

        def count(self, table):
            return 1000

        def query(self, body):
            ids = [f"c{i:04d}" for i in range(1000)]
            if body.get("offset"):
                ids = ["b0000", *ids[:-1]]
            at = body.get("offset", 0)
            return {"hits": [{"contact_id": i} for i in ids[at:at + body["limit"]]], "total": 1000}

    with tempfile.TemporaryDirectory() as tmp:
        try:
            _, n = loaders.export_table(Swapped(), "contacts", Path(tmp))
            t.tln(f"wrote {n} rows, one of them twice (WRONG)")
        except AssertionError as e:
            t.tln(f"raised: {e}")
        t.tln(f"file written: {any(Path(tmp).iterdir())}")
