"""Week-prep composer gate: the server-side week-prep run.

The composition is grounded — gather() pulls Aito facts, assemble() builds the
prompt deterministically, and the LLM only writes. The real model is external
and non-deterministic, so here it is a fake composer: we snapshot the *inputs*
the LLM is handed (proving Aito grounding) and check the plumbing. The real
LLM is config-swappable (gpt-5-mini now, high-end later); its absence raises
loudly rather than failing silently.
"""

import json
import tempfile
from datetime import date
from pathlib import Path
from unittest import mock

import booktest as bt

from company_ai import funnels, board, loaders, log, schema
from company_ai.aito import AitoClient
from company_ai.config import SEED_DIR, Config
from dataclasses import replace

from company_ai.llm import AzureOpenAIClient, LLMError, OpenAICompatClient, make_client

AS_OF = date(2026, 6, 17)


def _client() -> AitoClient:
    config = Config.from_env()
    return AitoClient(config.instance_url, config.api_key)


def _load_all(client: AitoClient) -> None:
    loaders.create_schema(client)
    loaders.load_rolodex(client, SEED_DIR)
    loaders.load_touches(client, SEED_DIR)
    loaders.load_sessions(client, SEED_DIR)
    loaders.load_materials(client, SEED_DIR)
    loaders.load_channels(client, SEED_DIR)
    loaders.load_posts(client, SEED_DIR)
    loaders.load_deals(client, SEED_DIR)
    loaders.load_todos(client, SEED_DIR)
    loaders.load_decisions(client, SEED_DIR)
    loaders.load_experiments(client, SEED_DIR)


class FakeLLM:
    """Records what it was handed, returns a fixed line. Stands in for the
    swappable real provider so the pipeline is testable without a key."""
    model = "fake-1"

    def __init__(self):
        self.seen = None

    def complete(self, system: str, user: str, max_tokens: int = 2000) -> str:
        self.seen = {"system": system, "user": user}
        return "COMPOSED (fake)"


def test_week_prep_uses_planning_reads(t: bt.TestCaseRun) -> None:
    client = _client()
    _load_all(client)
    llm = FakeLLM()

    t.h1("Sunday week-prep — composed from the planning read set")
    out = board.run("week-prep.md", "plan", client=client, llm=llm, as_of=AS_OF, save=False)
    t.tln(f"prompt={out['prompt']} mode={out['mode']} model={out['model']} text={out['text']!r}")

    # the composer's system message carries the prompt; the user message carries
    # ONLY Aito facts.
    seen = llm.seen
    t.tln(f"system forbids inventing numbers: {'never invent' in seen['system']}")

    facts = json.loads(seen["user"].split("=== AITO FACTS ===\n", 1)[1])
    t.tln(f"reads gathered: {sorted(facts)}")
    t.tln("grounding samples (numbers Aito produced, the only ones allowed):")
    t.tln(f"  open_deals = {facts['deal_pipeline']['kpis']['open_deals']}")
    t.tln(f"  validated_learning_rate = "
          f"{round(facts['experiment_board']['validated_learning_rate'], 4)}")
    t.tln(f"week's todos present: {'todos_now' in facts and 'todos_area' in facts}")
    # a funnel with an empty table is listed as no data, not dropped and not
    # read as zero conversions; the others still read
    fun = facts["funnel"]
    t.tln(f"funnels: {{{', '.join(f'{k}: ' + ('no data' if 'no_data' in v else 'read') for k, v in sorted(fun.items()))}}}")
    assert set(fun) == set(funnels.FUNNELS)
    assert "no_data" in fun["web"] and "stages" in fun["website"], fun.get("web")


def test_unknown_composer_and_read_raise(t: bt.TestCaseRun) -> None:
    client = _client()
    loaders.create_schema(client)

    t.h1("an unknown composer raises")
    try:
        board.run("quarterly-review.md", "plan", client=client, llm=FakeLLM())
        raise RuntimeError("ran an unknown composer")
    except AssertionError as e:
        t.tln(str(e))

    t.h1("an unknown read raises")
    try:
        board.gather(client, ["deal_pipeline", "crystal_ball"], AS_OF)
        raise RuntimeError("gathered an unknown read")
    except AssertionError as e:
        t.tln(str(e))


def test_llm_provider_seam(t: bt.TestCaseRun) -> None:
    t.h1("the provider is config-swappable; a missing key raises loudly")
    config = Config.from_env()
    clientless = OpenAICompatClient(api_key="", model="gpt-5-mini")
    try:
        clientless.complete("s", "u")
        raise RuntimeError("composed with no api key")
    except LLMError as e:
        t.tln(str(e))

    t.h1("the provider selects the client — both ways, from explicit config")
    # NOT from the ambient environment. This printed whatever the developer
    # happened to have configured, so it read "openai" only while nobody had
    # Azure credentials in their test dotenv — and flipped to "azure" the day
    # someone did, with no code change. The seam is what is under test, so give
    # it both inputs explicitly.
    from dataclasses import replace
    # a data zone is declared, as every deployment must (test_llm_roles.py)
    as_openai = replace(config, llm_provider="openai", llm_azure_endpoint="", llm_data_zone="any")
    as_azure = replace(config, llm_provider="azure", llm_data_zone="eu",
                       llm_azure_endpoint="https://example.api.cognitive.microsoft.com",
                       llm_azure_deployment="gpt-5-mini")
    for cfg in (as_openai, as_azure):
        built = make_client(cfg)
        t.tln(f"provider={cfg.llm_provider} -> {type(built).__name__} model={built.model}")

    t.h1("Azure OpenAI: deployment URL, api-key auth, missing key raises")
    azure = AzureOpenAIClient(
        api_key="", endpoint="https://swedencentral.api.cognitive.microsoft.com",
        deployment="gpt-5-mini", api_version="2024-08-01-preview", model="gpt-5-mini")
    t.tln(f"url: {azure.url}")
    try:
        azure.complete("s", "u")
        raise RuntimeError("composed with no Azure key")
    except LLMError as e:
        t.tln(str(e))

    t.h1("make_client routes the azure provider")
    azure_cfg = replace(config, llm_provider="azure", llm_data_zone="eu",
                        llm_azure_endpoint="https://swedencentral.api.cognitive.microsoft.com",
                        llm_azure_deployment="gpt-5-mini",
                        llm_azure_api_version="2024-08-01-preview")
    routed = make_client(azure_cfg)
    t.tln(f"provider=azure -> {type(routed).__name__} url={routed.url}")


def _big_board() -> list[dict]:
    """Tickets the size of a real board on 29.12.2026: 2,450 open rnd tickets of
    about 4,000 characters each, on top of the seed (td-20261229150350664989)."""
    blank = {c: None for c in schema.TODOS["columns"]}
    def row(i, area, title, priority=3, due=None, detail="x"):
        return {**blank, "todo_id": f"td-big-{i:05}", "area": area, "title": title, "detail": detail,
                "action_type": "ship", "status": "ready", "priority": priority, "due_date": due,
                "prep_status": "ready"}
    body = "The brief of this ticket, with its notes. " * 95
    rows = [row(i, "rnd", f"rnd ticket {i}", 1 + i % 4, detail=body) for i in range(2450)]
    rows += [row(3000 + i, "marketing", f"marketing ticket {i}", 2, "2026-06-20", body) for i in range(60)]
    # priority 5: no area list would show them, only the operator's own list does
    rows += [row(4000 + i, "rnd", f"[AR] question {i}", 5, detail=body) for i in range(22)]
    rows += [row(3500 + i, "operations", f"operations ticket {i}", 1) for i in range(20)]
    rows += [row(4100, "operations", "an overdue report", 5, "2026-06-01", body),
             row(4101, "experiments", "[AR] an experiment to decide", 5, detail=body),
             row(4102, "rnd", "a title with [AR] inside is not marked", 5, detail=body)]
    return rows


def test_week_prep_fits_a_big_board(t: bt.TestCaseRun) -> None:
    client = _client()
    _load_all(client)
    rows = _big_board()
    for i in range(0, len(rows), 250):
        client.upload_batch("todos", rows[i:i + 250])
    before = client.count("todos")

    t.h1(f"{before} tickets, {sum(len(r['detail']) for r in rows) / 1e6:.1f} M characters of text")
    llm = FakeLLM()
    out = board.run("week-prep.md", "plan", client=client, llm=llm, as_of=AS_OF, save=False)
    sent = len(llm.seen["system"]) + len(llm.seen["user"])
    t.tln(f"the model is sent less than 320000 characters: {sent < 320_000}")
    assert sent < 320_000, f"{sent} characters"

    area = json.loads(llm.seen["user"].split("=== AITO FACTS ===\n", 1)[1])["todos_area"]
    t.h1("what it is told about each area")
    for name, a in area.items():
        longest = max((len(x.get("detail") or "") for x in a["todos"]), default=0)
        t.tln(f"{name}: {a['shown']} of {a['total']}, fields of the first: {sorted(a['todos'][0])}")
        assert a["shown"] == len(a["todos"]) and longest <= 1040, (name, longest)

    t.h1("rnd: by priority, then due date, then the oldest")
    for x in area["rnd"]["todos"][:3]:
        t.tln(f"p{x['priority']} {x['todo_id']} {x['title']}")
    t.h1("for the operator, from every area: overdue or [AR], and not in a list above")
    mine = area["for_operator"]["todos"]
    for x in mine[:4]:
        t.tln(f"{x['area']} p{x['priority']} due {x['due_date']} | {x['title']}")
    assert any(x["title"] == "an overdue report" for x in mine)
    listed = {x["todo_id"] for name, a in area.items() if name != "for_operator" for x in a["todos"]}
    assert not listed & {x["todo_id"] for x in mine}, "a ticket is listed twice"
    assert not any("inside" in x["title"] for x in mine)

    t.h1("the draft names what was left out, whatever the model wrote")
    t.tln(out["text"])


def test_week_prep_hard_limit(t: bt.TestCaseRun) -> None:
    t.h1("a read that grows past the limit is left out, largest first, and named")
    facts = {"small": {"n": 1}, "grown": ["y" * 60] * 5000, "also_big": ["z" * 60] * 1000}
    kept, left = board.fit(facts, limit=100_000)
    t.tln(f"kept: {sorted(k for k in kept if 'left_out' not in kept[k])}")
    t.tln(f"told to the model: {kept['grown']}")
    for line in left:
        t.tln(f"told to the reader: {line}")
    assert facts["grown"][0] == "y" * 60, "the caller's facts were changed"

    t.h1("within the limit nothing changes")
    kept, left = board.fit({"small": {"n": 1}}, limit=100_000)
    t.tln(f"{kept} {left}")


def test_week_prep_failure_leaves_a_draft(t: bt.TestCaseRun) -> None:
    client = _client()
    _load_all(client)

    class Refuses(FakeLLM):
        def complete(self, system, user, max_tokens=2000):
            raise LLMError("LLM fake-1 -> 400: string too long")

    with tempfile.TemporaryDirectory() as tmp, mock.patch.object(board, "BRIEFS", Path(tmp)):
        def go(llm):
            try:
                board.run("week-prep.md", "plan", client=client, llm=llm, as_of=AS_OF)
                return "ok"
            except LLMError as e:
                return f"raised {e}"
        shown = lambda: [f"{p.name}: {p.read_text()!r}" for p in sorted(Path(tmp).iterdir())]

        t.h1("the run fails: it still raises, and the week's draft says so")
        t.tln(go(Refuses()))
        for line in shown():
            t.tln(line)
        t.h1("a later good run replaces the note")
        t.tln(go(FakeLLM()))
        first = [p.name for p in sorted(Path(tmp).iterdir())]
        t.tln(f"{first}, failed: {'FAILED' in (Path(tmp) / first[0]).read_text()}")
        t.h1("a failed rerun doesn't overwrite a good draft")
        t.tln(go(Refuses()))
        for p in sorted(Path(tmp).iterdir()):
            t.tln(f"{p.name}: failed={'FAILED' in p.read_text()}")


def test_week_prep_plans_the_operators_real_week(t: bt.TestCaseRun) -> None:
    """The draft of 29.12.2026 planned a public holiday as a work day, had no
    one to call and followed an old calendar (td-20261229150350664989)."""
    client = _client()
    _load_all(client)
    loaders.load_companies(client, SEED_DIR)
    loaders.load_facts(client, SEED_DIR)
    client.delete_entries("documents", {"topics": board.RULES_TOPIC})
    saturday = date(2027, 1, 2)
    reads = ["week", "week_rules", "who_to_call", "overdue_commitments"]
    assert set(reads) <= set(board.WEEK_PREP_READS)

    t.h1("run on Saturday 2.1.2027: the week it plans, with its holiday")
    facts = board.gather(client, reads, saturday)
    for day in facts["week"]["days"]:
        t.tln(f"{day['date']} {day['weekday']} {day.get('holiday', '')}")
    t.h1("a year without a holiday table is said, not planned as if it had none")
    t.tln(board.gather(client, ["week"], date(2028, 1, 1))["week"]["holidays"])

    t.h1("who to call: the call days of that week, five per window, no holiday")
    for call in facts["who_to_call"]:
        t.tln(f"{call['date']} {call['weekday']} {call['window']} ({call['hours']}): {len(call['contacts'])}, "
              f"asked for {call['contacts'][0]['why']['weekday']}")
        assert call["date"] != "2027-01-06" and len(call["contacts"]) <= 5

    t.h1("our overdue promises, oldest first")
    for p in facts["overdue_commitments"]["commitments"][:3]:
        t.tln(f"due {p['due']} {p['company']}")
    assert facts["overdue_commitments"]["count"] > 0

    t.h1("the operator's own rules: none stored, then one document")
    t.tln(str(facts["week_rules"]))
    log.add_document(client, title="My week", body="Calls on Tuesday.", kind="internal",
                     area="operations", topics=board.RULES_TOPIC)
    t.tln(str(board.gather(client, ["week_rules"], saturday)["week_rules"]["text"]))
    t.h1("two such documents: refused, which one counts isn't ours to guess")
    log.add_document(client, title="My other week", body="Calls on Friday.", kind="internal",
                     area="operations", topics=board.RULES_TOPIC)
    try:
        board.gather(client, ["week_rules"], saturday)
        raise RuntimeError("took one of two rule documents")
    except AssertionError as e:
        t.tln(str(e))
    client.delete_entries("documents", {"topics": board.RULES_TOPIC})    # leave none for other tests
    assert board.gather(client, ["week_rules"], saturday)["week_rules"]["text"] is None

    t.h1("the public prompt names nobody's calendar")
    prompt = (board.PROMPTS / "week-prep.md").read_text().lower()
    t.tln(str([w for w in ("sisua", "no calls on a thursday", "conversation day") if w in prompt]))
    assert "sisua" not in prompt
