"""Run the week-prep composer inside the app.

The doctrine (CLAUDE.md rule 1 amendment): the composition runs server-side,
but the reasoning is *grounded* — every fact comes from Aito (the READS below,
the same queries the dashboard and MCP use), and the LLM only writes prose from
those facts. No scoring or prediction happens here; that is Aito's, always
(rule 2).

Two seams kept clean for testing:
  - `gather()` collects the Aito facts — deterministic given `as_of`.
  - `assemble()` builds the (system, user) messages — pure given its inputs.
  - the LLM call is the only non-deterministic, external step, injected so a
    booktest can run the whole pipeline with a fake composer.
"""

import json
from datetime import date, timedelta
from pathlib import Path

from . import clock
from . import (analytics, changelog, deals, decisions, documents, experiments, funnels,
               queries, schema, scorer, sheet, todos)
from .aito import AitoClient
from .config import REPO_ROOT, Config
from .llm import make_client

PROMPTS = REPO_ROOT / "prompts"
# throwaway drafts from the week-prep composer (prepare mode) only — gitignored,
# real analysis never enters the repo.
BRIEFS = REPO_ROOT / ".briefs"


def _funnels(client, as_of):
    """Every funnel with data. One whose table is empty on this instance (the
    demo's `sessions` on internal, `web_sessions` before a pull) is listed as
    {"no_data": why}, never dropped and never read as zero conversions."""
    out = {}
    for key in funnels.FUNNELS:
        try:
            out[key] = funnels.funnel(client, key).derived
        except funnels.EmptyFunnel as e:
            out[key] = {"no_data": str(e)}
    return out


# Finnish public holidays on weekdays, and the eves when offices are closed.
# Kept by hand: a year that isn't here is reported as unknown, never as free of
# holidays.
HOLIDAYS = {2027: {
    "2027-01-01": "New Year's Day", "2027-01-06": "Epiphany (loppiainen)",
    "2027-03-26": "Good Friday", "2027-03-29": "Easter Monday",
    "2027-05-06": "Ascension Day (helatorstai)", "2027-06-25": "Midsummer Eve",
    "2027-12-06": "Independence Day", "2027-12-24": "Christmas Eve",
}}
CALL_DAYS = ("tue", "wed")
RULES_TOPIC = "week-rules"


def _week(client, as_of):
    """The working week after `as_of`, with its public holidays."""
    monday = as_of + timedelta(days=7 - as_of.weekday())
    days = [monday + timedelta(days=i) for i in range(5)]
    unknown = sorted({d.year for d in days} - set(HOLIDAYS))
    return {"today": as_of.isoformat(),
            "holidays": f"not known for {', '.join(map(str, unknown))}" if unknown else "known",
            "days": [{"date": d.isoformat(), "weekday": schema.WEEKDAYS[d.weekday()],
                      **({"holiday": name} if (name := HOLIDAYS.get(d.year, {}).get(d.isoformat())) else {})}
                     for d in days]}


def _who(client, as_of):
    """Aito's call queue for the coming week: five per window on each call day.
    Asked for that day, not for the weekend the plan is written on."""
    return [{"date": d["date"], "weekday": d["weekday"], "window": w,
             "hours": f"{w[:2]}:{w[2:]}-{int(w[:2]) + 2:02d}:00",     # as schema.window_for
             "contacts": queries.who_to_call(client, w, top_n=5,
                                             as_of=date.fromisoformat(d["date"])).derived}
            for d in _week(client, as_of)["days"]
            if d["weekday"] in CALL_DAYS and "holiday" not in d
            for w in schema.call_windows()]


def _week_rules(client, as_of):
    """The operator's own rules for the week: the document with the topic
    `week-rules`. It is personal, so it is kept in Aito and not in this repo."""
    docs = documents.feed(client, topic=RULES_TOPIC, fields=["title", "body"]).derived["documents"]
    assert len(docs) <= 1, (f"{len(docs)} documents have the topic {RULES_TOPIC!r}, expected one: "
                            f"{sorted(d['title'] for d in docs)}")
    if not docs:
        return {"text": None, "note": f"no document with the topic {RULES_TOPIC!r}"}
    return {"text": docs[0]["body"], "updated": docs[0].get("updated")}


def _overdue(client, as_of):
    owed = sheet.overdue_commitments(client, today=as_of)
    return {k: owed[k] for k in ("commitments", "count")}


# What week prep reads of the board (the CPO's call, 29.12.2026,
# td-20261229150350664989). It is the operator's week, mostly calls and
# distribution, so rnd and operations are background: their first titles and how
# many there are. Sending every open ticket with its text passed the model's
# limit (12.4 M characters) and no plan was written.
# experiments has its own read (experiment_board).
AREA_LIMITS = {"sales": (50, True), "marketing": (50, True),      # area: (tickets, with their text)
               "operations": (20, False), "rnd": (20, False)}
OPERATOR_LIMIT = 20
OPERATOR_MARK = "[AR]"      # a title that starts with this is a question to the operator
DETAIL_CHARS = 1000
_TITLE_FIELDS = ("todo_id", "area", "title", "priority", "due_date", "overdue")


def _cut(text: str | None) -> str | None:
    if text is None or len(text) <= DETAIL_CHARS:
        return text
    return f"{text[:DETAIL_CHARS]} [cut, {len(text)} characters]"


def _order(todo: dict) -> tuple:
    return todo["priority"], todo["due_date"] or "9999", todo["todo_id"]


def _shown(rows: list[dict], limit: int, detail: bool) -> dict:
    todos_ = ([{**r, "detail": _cut(r["detail"])} for r in rows[:limit]] if detail
              else [{k: r[k] for k in _TITLE_FIELDS} for r in rows[:limit]])
    return {"todos": todos_, "shown": len(todos_), "total": len(rows)}


def _todos_area(client, as_of):
    """Each area's first tickets by priority, then due date, then the oldest,
    plus, from every area, the tickets for the operator that those lists don't
    show: overdue, or marked [AR]."""
    out, mine = {}, []
    for area in schema.TODO_AREA_ORDER:
        limit, detail = AREA_LIMITS.get(area, (0, False))
        rows = todos.pipeline(client, area, as_of=as_of, detail=detail).derived["todos"]
        rows.sort(key=_order)
        if area in AREA_LIMITS:
            out[area] = _shown(rows, limit, detail)
        mine += [r for r in rows[limit:] if r["overdue"] or r["title"].startswith(OPERATOR_MARK)]
    mine.sort(key=_order)
    out["for_operator"] = _shown(mine, OPERATOR_LIMIT, False)
    return out


def _todos_now(client, as_of):
    now = todos.now(client, as_of=as_of).derived
    return {**now, "todos": [{**r, "detail": _cut(r["detail"])} for r in now["todos"]]}


# a read name -> a callable(client, as_of) -> JSON-able Aito facts. The
# predictive logic lives inside each call (in Aito), never here.
READS = {
    "week": _week,
    "week_rules": _week_rules,
    "overdue_commitments": _overdue,
    "deal_pipeline": lambda c, a: deals.pipeline(c, as_of=a).derived,
    "experiment_board": lambda c, a: experiments.board(c).derived,
    "decision_scorecard": lambda c, a: decisions.scorecard(c).derived,
    "segment_360": lambda c, a: analytics.segment_360(c).derived,
    "funnel": _funnels,
    "who_to_call": _who,
    "todos_now": _todos_now,
    "todos_area": _todos_area,
    "score_post": lambda c, a: scorer.score(c, schema.default_platform()).derived,
    "what_changed": lambda c, a: queries.what_changed(c, as_of=a).derived,
    "recent_changes": lambda c, a: changelog.recent(c, limit=50),
    "last_week": lambda c, a: changelog.recent(
        c, limit=200, since=(a - timedelta(days=7)).isoformat()),
}


def gather(client: AitoClient, read_names: list[str], as_of: date) -> dict:
    """The Aito facts for a set of reads. Deterministic given `as_of`. An
    unknown read name raises (never silently skipped — rule 3)."""
    facts = {}
    for name in read_names:
        assert name in READS, f"unknown read {name!r}; have {sorted(READS)}"
        facts[name] = READS[name](client, as_of)
    return facts


# The most characters of facts one run sends. Far above a normal week (about
# 0.1 M) and far below the model's own limit (10.5 M): a read that grows is
# left out and named, instead of the whole plan failing.
MAX_FACT_CHARS = 300_000
MAX_INPUT_CHARS = MAX_FACT_CHARS + 20_000     # with the prompt around them


def _json(value) -> str:
    return json.dumps(value, indent=2, default=str, sort_keys=True)


def fit(facts: dict, limit: int = MAX_FACT_CHARS) -> tuple[dict, list[str]]:
    """The facts that fit in `limit` characters, and a line per read left out,
    largest first. The model reads the gap in place of the facts."""
    facts, left = dict(facts), []
    sizes = {name: len(_json(value)) for name, value in facts.items()}
    for name in sorted(sizes, key=lambda n: (-sizes[n], n)):
        if len(_json(facts)) <= limit:
            break
        facts[name] = {"left_out": f"{sizes[name]} characters, too large to send"}
        left.append(f"{name}: all of it ({sizes[name]} characters, over the limit of {limit} together)")
    return facts, left


def _not_shown(facts: dict) -> list[str]:
    return [f"{area}: {a['total'] - a['shown']} of {a['total']} tickets"
            for area, a in facts.get("todos_area", {}).items()
            if isinstance(a, dict) and a.get("total", 0) > a.get("shown", 0)]


def assemble(prompt_name: str, mode: str, facts: dict) -> tuple[str, str]:
    """Build (system, user) for the composer. Pure given its inputs."""
    prompt_text = (PROMPTS / prompt_name).read_text()
    system = (
        "You are the composer specified in the PROMPT below; follow it exactly. "
        "You may use ONLY the Aito facts supplied in this message — never invent "
        "or round a number, and prefer weak-and-honest to confident-and-"
        "fabricated. You do not rank, score, or predict; Aito already did, and "
        "its numbers are the only ones you may cite.\n\n=== PROMPT ===\n"
        + prompt_text)
    user = "\n".join([f"MODE: {mode}", "", "=== AITO FACTS ===",
                      _json(facts)])
    return system, user


WEEK_PREP_READS = ["week", "week_rules", "overdue_commitments", "who_to_call", "todos_now", "todos_area", "deal_pipeline", "experiment_board",
                   "funnel", "score_post", "what_changed"]

COMPOSERS = {
    "week-prep.md": WEEK_PREP_READS,
}

# Generous cap: on a reasoning model the hidden reasoning tokens count against
# the budget, so a small cap is eaten by reasoning and the model returns EMPTY.
COMPOSE_TOKENS = 8192


def _draft_path(prompt_name: str, mode: str, as_of: date) -> Path:
    # every run leaves an artifact so a scheduled (cron) run is readable;
    # the mode is in the name (prepare draft vs the live plan).
    BRIEFS.mkdir(parents=True, exist_ok=True)
    return BRIEFS / f"{Path(prompt_name).stem}-{mode}-{as_of.isoformat()}.md"


_FAILED = "# FAILED: no "


def _save_failure(path: Path, prompt_name: str, mode: str, error: Exception) -> None:
    """The week's draft says that the run failed, so a missing plan is seen.
    A good draft of the same day is kept; the note then goes beside it."""
    if path.exists() and not path.read_text().startswith(_FAILED):
        path = path.with_name(f"{path.stem}-failed.md")
    path.write_text(f"{_FAILED}{Path(prompt_name).stem} ({mode}) was written\n\n"
                    f"{type(error).__name__}: {str(error)[:500]}\n")


def run(prompt_name: str, mode: str, *, client: AitoClient | None = None,
        llm=None, as_of: date | None = None, save: bool = True) -> dict:
    """Gather Aito facts, assemble the prompt, compose with the LLM. The draft
    is written to .briefs/ (gitignored); when the run fails, a note that says
    so is written there instead and the error is raised."""
    assert prompt_name in COMPOSERS, f"unknown composer {prompt_name!r}; have {sorted(COMPOSERS)}"
    as_of = as_of or clock.today()
    path = _draft_path(prompt_name, mode, as_of) if save else None
    try:
        config = Config.from_env()
        client = client or AitoClient(config.instance_url, config.api_key)
        facts, left = fit(gather(client, COMPOSERS[prompt_name], as_of))
        left += _not_shown(facts)
        system, user = assemble(prompt_name, mode, facts)
        llm = llm or make_client(config, "composer")
        text = llm.complete(system, user, max_tokens=COMPOSE_TOKENS)
    except Exception as error:
        if path:
            _save_failure(path, prompt_name, mode, error)
        raise
    if left:      # by the code, not the model, so it is always there
        text += "\n\nNot shown to the writer:\n" + "\n".join(f"- {line}" for line in left)
    if path:
        path.write_text(text)
    return {"prompt": prompt_name, "mode": mode, "model": getattr(llm, "model", "?"),
            "text": text, "saved": str(path) if path else None}
