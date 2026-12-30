"""MCP server: six tools, each a thin wrapper over one query or one write.

Registration (Claude Code):
  claude mcp add aito-company-ai -- uv --directory <repo path> run company-ai-mcp
"""

from datetime import date

from mcp.server.fastmcp import FastMCP

from . import clock
from . import analytics
from . import deals
from . import engagements
from . import decisions
from . import experiments
from . import funnels
from . import log as logbook
from . import queries
from . import relations
from . import scorer
from . import todos
from .aito import AitoClient
from .config import Config

mcp = FastMCP("aito-company-ai")


def _client() -> AitoClient:
    config = Config.from_env()
    return AitoClient(config.instance_url, config.api_key)


def _embedder():
    """The embeddings callable for semantic search, or None if unconfigured."""
    from . import embed
    return embed.embedder(Config.from_env())


@mcp.tool()
def who_to_call(window: str, top_n: int = 5) -> list:
    """Today's call queue for a window (0800, 1215, 1600), ranked by Aito's
    probability of a good outcome. Weak $p on small data is
    expected and shown as-is."""
    return queries.who_to_call(_client(), window, top_n=top_n, as_of=clock.today()).derived


@mcp.tool()
def opener_context(contact_id: str) -> dict:
    """Evidence for drafting an opener: `evidence`, recent good-outcome
    touches of contacts in this one's segment, with their notes; and
    `account`, the contact's account facts grouped as briefing groups them,
    hold first. Read the facts before asking the account anything: an answer
    may already be there. The caller writes the opener."""
    return queries.opener_context(_client(), contact_id).derived


@mcp.tool()
def company_list() -> dict:
    """Every company (contacts rolled up by company, joined to their deals),
    each with its contact count, furthest sales-funnel stage, deal count, open
    deals, and open pipeline value. Sorted by open pipeline value, then size.
    Each row carries its company_id: pass it to company_detail for the node's
    facts and links, or use graph_search to walk the knowledge graph."""
    from . import companies
    return companies.roster(_client()).derived


@mcp.tool()
def forget_web_visitor(device_id: str | None = None, visitor_key: str | None = None) -> dict:
    """Delete one aito.ai visitor on request (docs/36): its web sessions and
    visitor row, and put it on the suppression list so later pulls skip it.
    Give the Amplitude device_id, or the visitor_key. Operator-only: not on
    the remote MCP surface."""
    from . import webanalytics
    return webanalytics.forget_web_visitor(_client(), device_id=device_id, visitor_key=visitor_key)


@mcp.tool()
def web_paths_to(kpi: str, since: str | None = None, until: str | None = None,
                 platform: str | None = None) -> dict:
    """How aito.ai visits reach one KPI (docs/37), from the step graph, all
    from Aito: top_paths (Aito's $patterns over the steps before the KPI,
    up to three back, with the visits that took each), raises_later (pages
    after which the visit more often goes on to reach it) and drop_off (where
    visits that never reach it end). Each row carries its counts; thin rests
    on too few to claim a lift. platform keeps visits from a post on it
    (linkedin, reddit, hackernews). Window since..until, default 30 days."""
    from . import webanalytics
    return webanalytics.web_paths_to(_client(), kpi=kpi, since=since, until=until,
                                     platform=platform)


@mcp.tool()
def web_digest(as_of: str | None = None) -> dict:
    """The weekly web digest (docs/37): for every KPI, the step-graph signals
    of the rolling 28 days before as_of (default today) that are not thin (at
    least 5 distinct visits) with lift > 1: pages that raise the KPI later in
    the visit, and drop-off pages. `new` marks a signal last week's digest did
    not show. All from Aito; the Monday pull saves it as a document."""
    from datetime import date
    from . import webanalytics
    return webanalytics.web_digest(_client(), as_of=date.fromisoformat(as_of) if as_of else None)


@mcp.tool()
def web_kpis(kpi: str | None = None, event: str | None = None, since: str | None = None,
             until: str | None = None, source: str | None = None, campaign: str | None = None,
             path: str | None = None, device: str | None = None) -> dict:
    """aito.ai visits for one KPI or any event (docs/36). kpi: pricing_page,
    contact_page, login_page, signup, sandbox, data_loaded, first_query or
    api_keys; or event: a token like "demo_search_executed" or
    "page:/pricing/". Window since..until (default the last 30 days) and
    filters source/campaign/path/device. Returns the session counts, the
    pre-visit drivers, the other KPIs and the other events that go with it,
    all from Aito's _relate, each with its counts. A relation flagged thin
    rests on too few sessions to claim a lift. Console-funnel steps that imply
    each other are dropped and named in dropped_as_linked."""
    from . import webanalytics
    return webanalytics.web_kpis(_client(), kpi=kpi, event=event, since=since, until=until,
                                 source=source, campaign=campaign, path=path, device=device)


@mcp.tool()
def company_detail(company_id: str) -> dict:
    """One company node of the knowledge graph: its harvested facts (industry,
    relationship customer/prospect/lost/none, country, mrr_eur, open_deals,
    contact_count, technical_contact) and everything linked to it by
    company_id: contacts (name, role, tier), deals (stage, value, probability)
    and notes (documents); and account_facts, the account's active facts
    grouped as briefing groups them, hold first. company_id is the slug
    company_list and graph_search return."""
    from . import companies
    return companies.detail(_client(), company_id).derived


@mcp.tool()
def add_fact(company: str, kind: str, statement: str, source_kind: str, source_id: str,
             valid_from: str, author: str, slot: str | None = None, state: str | None = None,
             due: str | None = None, stakeholder_id: str | None = None) -> dict:
    """Record one short, sourced fact about ONE account (docs/39). kind:
    role (slot champion|decision_owner|sponsor|signer|other), commitment (slot
    ours|theirs, state sent|drafted, optional due), decision, open_question
    (slot ours|theirs: whose move), contact_info (state current|bounced|
    invalid), hold (state on_hold|released; source_kind must be antti),
    attribute (slot pain|budget_cycle|procurement|deployment|infra|stack|
    data_model|volume|load|billing_model|tooling|headcount|other: a standing
    property of the account, docs/42).
    source_kind mail|doc|call|touch|antti with the source's id; valid_from is
    the day it became true. Write the statement as the source says it; never
    infer one. A value outside the vocabulary raises. Retry-safe. The fact is
    written unconfirmed and reads "unconfirmed (<author>)" until a person
    confirms it: when Antti said yes to it, call confirm_fact(fact_id) next."""
    return logbook.add_fact(_client(), company=company, kind=kind, statement=statement,
                        source_kind=source_kind, source_id=source_id, valid_from=valid_from,
                        author=author, slot=slot, state=state, due=due,
                        stakeholder_id=stakeholder_id)


def confirmer(config: Config) -> str:
    """Who confirms on this server: the configured operator
    (COMPANY_AI_OPERATOR_EMAIL), never a tool argument. None configured raises."""
    if not config.operator_email:
        raise AssertionError("no operator configured (COMPANY_AI_OPERATOR_EMAIL); "
                             "a fact is confirmed only by the local operator")
    return config.operator_email


@mcp.tool()
def confirm_fact(fact_id: str) -> dict:
    """A person's yes to one written fact (docs/43 §3): records the local
    operator and the time, and the fact stops reading "unconfirmed". Call it
    only when Antti confirmed this fact in the conversation, never on your own
    reading. Local only: not on the remote surface. A superseded or already
    confirmed fact raises."""
    return logbook.confirm_fact(_client(), fact_id, by=confirmer(Config.from_env()))


@mcp.tool()
def supersede_fact(old_id: str, new_id: str) -> dict:
    """Mark fact old_id as replaced by new_id: same account, same kind, old
    still active. The old fact stays (list_facts active_only=False shows it);
    briefing shows only the new one. Releasing a hold is a hold fact with
    state released, from antti, superseding the on_hold one. Only on an
    explicit instruction: never to tidy up."""
    return logbook.supersede_fact(_client(), old_id, new_id)


@mcp.tool()
def harvest_queue(company: str) -> dict:
    """An account's notes for proposing facts from (docs/42). For each note,
    newest first: its body, `thin`, and `cited_by`, the active facts already
    sourced to it. Also the account's other active facts, so you don't restate
    one. Read the notes, propose facts to the person you're working with, and
    only on their yes call add_fact(source_kind="doc", source_id=<doc_id>);
    check its supersede_candidates and warnings. Never write a fact unconfirmed.
    A held account (hold HOLD, unclear included) returns the hold and no notes:
    don't harvest it."""
    from . import facts
    return facts.harvest_queue(_client(), company)


@mcp.tool()
def list_facts(company: str, active_only: bool = True) -> list:
    """One account's facts (company_id or exact name), newest valid_from
    first; active_only=False includes the superseded ones."""
    from . import facts
    return facts.list_facts(_client(), company, active_only=active_only)


@mcp.tool()
def tech_tree() -> dict:
    """The tech tree of product and research lines (docs/45): every node with
    node_id, title, branch, era (0..4, index into `eras`), row, status
    (done|active|open|decision|locked; `statuses` maps each to its label),
    metric, what, state, next, owner, requires (a list of node ids), doc_id
    (the article, a documents row) and updated_on. A stored tree with an
    unknown prerequisite or a cycle raises rather than reading wrong."""
    from . import techtree
    return techtree.tech_tree(_client())


@mcp.tool()
def upsert_tech_node(node_id: str, fields: dict) -> dict:
    """Write one tech-tree node by its id, so a lane updates its own node as
    results land. An existing node changes only the fields given (e.g.
    {"status": "done", "state": "...", "next": "..."}); a new id needs title,
    branch, era, row, status, what, state and next. requires is a list of
    existing node ids; ids are [a-z0-9-]. Refused with nothing written on an
    unknown field, id or prerequisite, a cycle, a status outside
    done|active|open|decision|locked, an era outside 0..4, two nodes on one
    era+row, or a doc_id that isn't a document. updated_on is stamped today.
    Returns {action, node, request}."""
    from . import techtree
    return techtree.upsert_tech_node(_client(), node_id, fields)


@mcp.tool()
def fact_ledger(company: str = "", kind: str = "", slot: str = "", source_id: str = "",
                status: str = "") -> dict:
    """Every fact matching the filters, across accounts, each with its source
    resolved (linked / external / dangling) and its status computed now:
    active, superseded, "review: source missing" or "review: source changed"
    (the cited note was edited after the fact was attached). source_id finds
    the facts that cite one record, e.g. a doc_id. All filters are optional
    and exact; an unknown kind, slot or status raises. Returns
    {facts, count, requests}.

    Customer status is listed too, as read-only rows of kind "derived", slot
    "customer_status", status "derived": one per account with a won deal,
    citing every won deal in `sources`; filtered to an account with none,
    "No won deal on record" (never "not a customer"). Direct deals only.
    These rows are read from the deals, never written; add_fact can't make one."""
    from . import facts
    return facts.ledger(_client(), company=company or None, kind=kind or None,
                        slot=slot or None, source_id=source_id or None, status=status or None)


@mcp.tool()
def account_sheet(company: str) -> dict:
    """One account's sheet in one read (docs/43 §7a): its facts grouped by kind
    and slot, each with its status and source, superseded ones under
    `earlier`; "touched since <date>" on a fact older than the latest touch (a
    pointer, never a review status); the latest touch and the unanswered
    streak; and the derived customer status, direct deals only (its
    `qualifier` says so: "no won deal on record" is never "not a customer").
    `company` is a company_id or the exact name."""
    from . import sheet
    return sheet.account_sheet(_client(), company)


@mcp.tool()
def overdue_commitments() -> dict:
    """The commitments we owe that are past due (docs/43 §7b): current
    commitment/ours facts whose due date is before today in Europe/Helsinki,
    oldest first, each with its account, source and days overdue."""
    from . import sheet
    return sheet.overdue_commitments(_client())


@mcp.tool()
def unanswered_accounts(min_streak: int = 3) -> dict:
    """The stop-chasing list (docs/43 §7b-c): accounts whose latest touches are
    at least `min_streak` outbound touches with no answer, longest first. An
    inbound touch, or an outcome of conversation, meeting_booked, reply,
    callback_requested or declined, ends a streak whatever its direction; a
    touch with no recorded direction stops the count (`unknown_before`). Log
    an auto-reply or bounce as the out touch's outcome, never as an in touch."""
    from . import sheet
    return sheet.unanswered_accounts(_client(), min_streak=min_streak)


@mcp.tool()
def briefing(company: str) -> dict:
    """The current state of one account in one read, for call prep: the
    company row; its open deals with stage, value, blocker, the recorded next
    step (the latest touch on the deal with a next_action) and their open
    todos; the stakeholders with each one's last touch; the latest 10 touches
    and 10 notes (documents by noted_on); and the open todos linked to the
    account's deals or people. Every fact carries `source` {kind, id, date}
    so you can open it; nothing is inferred or summarised. Works for an
    account with no deal row. `company` is a company_id or the exact name; an
    unknown one raises."""
    from . import companies
    return companies.briefing(_client(), company).derived


@mcp.tool()
def graph_search(query: str | None = None, kinds: list[str] | None = None,
                 industry: str | None = None, relationship: str | None = None,
                 country: str | None = None, focus: str | None = None) -> dict:
    """The knowledge graph as nodes and links. Nodes are companies (with their
    facts), contacts, deals and documents; links are works_at
    (contact→company), deal_with (deal→company), about (document→company) and
    mentions (document→contact). `kinds` picks the node kinds (default
    company, contact, deal; add "document" for notes). `industry`,
    `relationship` and `country` filter companies, and the rest through the
    link, in Aito. `query` finds nodes by name, title or role and keeps their
    direct neighbours. `facets` lists the filter values present. `requests`
    are the Aito queries that built it.

    `focus` (a company_id) unfolds ONE account instead: its contacts, deals,
    documents, touches and active account facts. Each fact carries `source`
    {kind, id, status: linked|external|dangling}, and a `said_in` link to the
    stored record when there is one. The company node carries `basis`, the
    rows each harvested fact (industry, country, relationship, mrr_eur) was
    derived from, with `matches` false when live writes have moved them, and
    `hold`."""
    from . import graph
    return graph.network(_client(), query=query, kinds=kinds, industry=industry,
                         relationship=relationship, country=country, focus=focus)


@mcp.tool()
def graph_questions() -> dict:
    """The knowledge graph's showcase questions, each answered by one Aito
    query over the links (for example: what kind of company is this, judged
    by who works there; the odds of a deal given account facts). Each answer
    carries its question, the exact request and the hits, plus the base rate."""
    from . import graph
    return graph.board(_client())


@mcp.tool()
def search(query: str, kind: str | None = None, top_n: int = 10,
           company_id: str | None = None) -> dict:
    """Smart search over content — a unified index of docs, contacts, and deals,
    ranked by Aito relevance and trained by clicks. Optionally restrict to one
    kind (doc/contact/deal). Grounds RAG: find the items, then read the source.
    Returns a `context_id`; pass it to record_click when a result proves useful,
    so the ranking learns. Builds the index if empty. Facts are kind `fact`;
    superseded ones never appear. A doc hit carries `thin` (a body under 500
    characters). `company_id` records which account a call-prep search was
    for."""
    from . import search as search_mod
    client = _client()
    return search_mod.serve(client, query, kind=kind, top_n=top_n, source="mcp",
                            embed=_embedder(), company_id=company_id)


@mcp.tool()
def record_click(context_id: str, item_id: str) -> dict:
    """Record that a search result was useful — the training signal for the
    ranking. `context_id` comes from a prior `search` call, `item_id` from one of
    its hits. Clicks lift that item for similar queries next time (docs/23)."""
    from . import search as search_mod
    return search_mod.record_click(_client(), context_id, item_id)


@mcp.tool()
def mark_item(context_id: str, item_id: str, used: bool | None = None,
              flagged_wrong: bool | None = None) -> dict:
    """Mark a search hit you actually used (used=true), or one that was wrong
    (flagged_wrong=true), for the context it was shown in. Logging only: the
    ranking still learns from record_click (docs/40)."""
    from . import search as search_mod
    return search_mod.mark_item(_client(), context_id, item_id, used=used,
                                flagged_wrong=flagged_wrong)


@mcp.tool()
def reindex_search() -> dict:
    """Rebuild the smart-search index from the current data (docs, contacts,
    deals). Run after loading or changing data so search reflects it."""
    from . import search as search_mod
    return search_mod.build_index(_client(), embed=_embedder())


@mcp.tool()
def what_changed() -> dict:
    """Touches since yesterday plus open follow-ups due within 72h,
    due-first. Follow-ups go at the top of the brief."""
    return queries.what_changed(_client(), as_of=clock.today()).derived


@mcp.tool()
def add_contact(
    name: str, company: str, role: str, segment: str, tier: str,
    ai_lifecycle: str, source: str, country: str,
    phone_present: bool, email_present: bool, notes_tags: list[str] | None = None,
) -> dict:
    """Add a new person to the rolodex (writes to the live Aito instance).
    segment: accounting/erp/ecommerce/analytics/consultancy/other. tier: A/B/C.
    ai_lifecycle: none/announced/shipped/operating. source: warm/trigger/cold/
    referral. phone_present/email_present are booleans (the numbers themselves
    stay out of the data). Validated like a CSV load — bad enum values raise."""
    return logbook.add_contact(
        _client(), name=name, company=company, role=role, segment=segment,
        tier=tier, ai_lifecycle=ai_lifecycle, source=source, country=country,
        phone_present=phone_present, email_present=email_present, notes_tags=notes_tags)


@mcp.tool()
def add_deal(
    company: str, segment: str, stage: str, value_eur: int, probability: int,
    champion_present: bool, blocker: str = "none",
    source: str | None = None, first_meeting_date: str | None = None,
) -> dict:
    """Add a new opportunity to the pipeline (writes to the live Aito
    instance). stage: lead/qualified/demo/pilot/negotiation/closed_won/
    closed_lost/parked. probability is the operator's own 0–100 estimate.
    blocker: see log_deal_update. source: warm/trigger/cold/referral.
    `won` is derived from the stage."""
    return logbook.add_deal(
        _client(), company=company, segment=segment, stage=stage,
        value_eur=value_eur, probability=probability,
        champion_present=champion_present, blocker=blocker, source=source,
        first_meeting_date=first_meeting_date)


@mcp.tool()
def add_todo(
    area: str, title: str, priority: int, status: str = "ready",
    prep_status: str = "ready", action_type: str | None = None,
    due_date: str | None = None, window: str | None = None,
    slot: str | None = None,
    linked_id: str | None = None, linked_type: str | None = None,
    stakeholder_id: str | None = None, detail: str | None = None,
    role: str | None = None, owner: str | None = None,
    waiting_for: str | None = None, waiting_on: str | None = None,
    found_by: str | None = None, caused_by: str | None = None, cause: str | None = None,
) -> dict:
    """Add an action to the todos table (live Aito). area: sales/marketing/
    operations/rnd/experiments (operations is the catch-all). priority
    1=highest. Sales/marketing need a due_date (ISO) + window; the others
    must not. action_type: call/email/meeting/message/research/admin/post/ship.
    A todo may link a deal (linked_type='deal', linked_id=<deal_id>) and a
    stakeholder (stakeholder_id=<contact_id>); both are validated live.
    `role` routes the work to a lane (a repo slug such as 'aito-core', a
    surface, or 'operator') — it is what an agent filters its queue on, so set
    it on anything an agent should pick up. `owner` names ONE agent instance
    inside that lane ('core-a'), for a role run by several agents: assignment
    is up front, because there is no safe self-service claim on this instance
    (see docs/12). Leave it null for a lane worked by a single agent.

    `detail` is the body of the ticket: the title is the headline, the detail is
    the brief that lets another agent pick the work up cold. Set it HERE — it
    used to be reachable only through update_todo, which cost two calls for
    every ticket and left briefs unwritten.

    A PROBLEM ticket: set found_by (test/review/full_gate/our_cloud/customer) and
    caused_by (the ticket id or repo#number whose change caused it, `original`
    if it was always there, else `unknown`; never guess). Name the case in the
    title: deletes waiting, an empty value, a list, a link, many segments, size.
    waiting_for/waiting_on and cause: see update_todo.

    When an agent finishes, it sets status='review', not 'done' — a person
    closes the todo, so agent work does not self-certify."""
    return logbook.add_todo(
        _client(), area=area, title=title, priority=priority, status=status,
        prep_status=prep_status, action_type=action_type, due_date=due_date,
        window=window, slot=slot, linked_id=linked_id, linked_type=linked_type,
        stakeholder_id=stakeholder_id, detail=detail, role=role, owner=owner,
        waiting_for=waiting_for, waiting_on=waiting_on, found_by=found_by,
        caused_by=caused_by, cause=cause)


@mcp.tool()
def routines_board() -> dict:
    """The recurring routines with their due-state (which are due/overdue now).
    Computed from each routine's cadence and last_done."""
    from . import routines
    return routines.board(_client()).derived


@mcp.tool()
def prepare_routine(routine_id: str) -> dict:
    """Run a routine's prep: returns Aito-grounded data + a prompt to run here.
    e.g. a `prospects` routine (Monday outreach prep) returns the ranked
    candidate contacts and a prompt to draft openers and build the batch. The
    prep gathers; you (this session) execute via the MCP tools."""
    from . import routines
    match = [r for r in _client().query({"from": "routines", "limit": 10000})["hits"]
             if r["routine_id"] == routine_id]
    assert match, f"unknown routine_id {routine_id!r}"
    return routines.prepare(_client(), match[0]).derived


@mcp.tool()
def tick_routine(routine_id: str) -> dict:
    """Mark a routine done for the current period (stamps last_done)."""
    return logbook.tick_routine(_client(), routine_id)


@mcp.tool()
def run_routine(routine_id: str, force: bool = True) -> dict:
    """Run a routine now: execute its prepared prompt through the assistant's
    bounded, read-only tool loop, record the narration as a dated document (the
    diary lane, docs/25), and tick the routine. This is the auto-run executor
    (docs/18) fired on demand rather than by the OS timer. `force=True` (default)
    runs it even if it isn't due; `force=False` skips a not-due routine (returns
    ran=None). It narrates and records — it does not act (no outbound; parked)."""
    from . import routines
    return routines.run_routine(_client(), routine_id, force=force)


@mcp.tool()
def add_event(name: str, type: str, starts: str, location: str | None = None,
              cost_eur: int | None = None, notes: str | None = None) -> dict:
    """Record an event to attend as a candidate (live Aito). type: conference/
    meetup/webinar/talk/demo/sponsor/other; starts is an ISO date. The go/no-go
    decision is made later via decide_event."""
    return logbook.add_event(_client(), name=name, type=type, starts=starts,
                             location=location, cost_eur=cost_eur, notes=notes)


@mcp.tool()
def decide_event(event_id: str, status: str, outcome: str | None = None,
                 notes: str | None = None) -> dict:
    """The go/no-go on an event (live Aito). status: go / no_go / attended (or
    back to candidate). An attended event may carry an outcome
    (worthwhile/neutral/waste)."""
    return logbook.decide_event(_client(), event_id, status, outcome=outcome, notes=notes)


@mcp.tool()
def update_todo(todo_id: str, changes: dict | None = None,
                append_detail: str | None = None,
                return_detail: bool = False) -> dict:
    """Edit an existing todo (live Aito). `changes` maps field→value for any of
    area, title, action_type, status, priority, due_date, window, linked_id,
    linked_type, stakeholder_id, prep_status, detail, role, owner, waiting_for,
    waiting_on, found_by, caused_by, cause. Each is validated; the
    calendar/pipeline due-date invariant is re-checked.

    WHEN YOU HAVE TO WAIT, say for what, in one word: {"waiting_for": "operator"}.
    Words: operator (the person who decides), other_lane, test_run (running now),
    machine (in a queue), unknown; condition (+ waiting_on: a date or event) and
    other_ticket (+ waiting_on: its id). For operator, waiting_on can hold your
    question, which waiting_list shows. A status change clears it; "" clears it by hand.

    A problem ticket's `cause`, when you close it: missed_case, side_effect,
    not_tested_at_scale, fragile_test, config_or_deploy, dependency, unknown.

    `changes["detail"]` REPLACES the whole detail. To add a section without
    rewriting it, pass `append_detail` instead: it is appended after a blank
    line, and concurrent appends from several agents all land.

    `owner`: `{"owner": ""}` RELEASES a claim; another agent can then
    claim_todo it. Release is NOT guarded: it clears whoever holds the todo.
    So release only your own claim, or one confirmed abandoned (its agent is
    gone, or a human said so); releasing a live agent's claim lets two agents
    work the same todo. Setting a DIFFERENT owner over a live claim raises
    ClaimTaken: a takeover is release-then-claim, two deliberate steps.

    Safe to call from several agents at once: only the changed fields of this
    one row are written, version-checked, so concurrent edits compose.

    RETURNS `{todo_id, rev, status}` — deliberately small. A long ticket's
    `detail` runs to thousands of words, and echoing it back on every append
    cost the agent lanes 3-6k tokens per call for a response they only needed
    in order to confirm. `rev` is the version the write landed on, so a
    non-error return still proves it persisted; a failed write RAISES and
    never returns. Pass `return_detail=True` for the full row when you
    actually want to read the todo back."""
    row = logbook.update_todo(_client(), todo_id, changes or {},
                              append_detail=append_detail)
    if return_detail:
        return row
    return {"todo_id": row["todo_id"], "rev": row["rev"], "status": row["status"]}


@mcp.tool()
def classify_todo(title: str, given: dict | None = None) -> dict:
    """Suggest a new todo's blank fields from its title: Aito predicts `area`
    and `action_type` (with its $p) from the title's words, and a
    literal scan offers candidate stakeholders (contacts named/companied in
    the title). Advisory — confirm before add_todo; weak on thin data."""
    from . import classify
    return classify.classify_todo(_client(), title, given).derived


@mcp.tool()
def add_material(type: str, title: str, topic: str, lane: str, ai_made: str,
                 length_chars: int) -> dict:
    """Add a content artifact to the materials catalog (live Aito). type:
    blog/whitepaper/demo/video/talk/thread/note/other; lane: warm/cold;
    ai_made: manual/ai-assisted/ai."""
    return logbook.add_material(_client(), type=type, title=title, topic=topic,
                                lane=lane, ai_made=ai_made, length_chars=length_chars)


@mcp.tool()
def add_channel(name: str, platform: str) -> dict:
    """Add a destination to the channels catalog (live Aito). name e.g.
    'r/programming'; platform: linkedin/hackernews/reddit/blog."""
    return logbook.add_channel(_client(), name=name, platform=platform)


@mcp.tool()
def add_post(material_id: str, channel_id: str, tone: str, format: str,
             link_placement: str, status: str = "planned",
             utm_campaign: str | None = None, link_path: str | None = None) -> dict:
    """Plan a post: a material posted to a channel, with a go/no-go status
    (planned/go/no_go/posted). KPIs arrive via log_post_result once posted.
    tone: narrate/announce/explainer/builder; link_placement: comment/body/n_a.
    The material's/channel's attributes denormalize in (validated live).
    utm_campaign: the readable slug the post's links carry (?utm_campaign=),
    unique across posts, so its aito.ai visits link to it exactly (docs/35);
    for an experiment's drop, use the experiment_id. utm_campaign is unique per
    platform. link_path: the aito.ai page the post links to (a URL or a path);
    visits from the post's platform landing on it soon after posting are
    matched to it even without a tag (docs/35)."""
    return logbook.add_post(
        _client(), material_id=material_id, channel_id=channel_id, tone=tone,
        format=format, link_placement=link_placement, status=status,
        utm_campaign=utm_campaign, link_path=link_path)


@mcp.tool()
def set_post_link_path(post_id: str, link_path: str) -> dict:
    """Record the aito.ai page a post links to (a URL or a path), for a post
    logged without one, so its visits can be matched (docs/35)."""
    return logbook.set_post_link_path(_client(), post_id, link_path)


@mcp.tool()
def log_post_result(post_id: str, outcome: str, reach_or_views: int,
                    upvotes: int | None = None, trials: int | None = None,
                    posted_at: str | None = None, reactions: int | None = None,
                    comments: int | None = None, reposts: int | None = None,
                    link_clicks: int | None = None) -> dict:
    """Mark a planned post posted and record its KPIs (the measure step).
    outcome: flop/modest/win; the per-platform metric is reach/views, never
    upvotes. posted_at: the YYYY-MM-DD it went out (default today); pass it
    when backfilling, since the weekday derived from it is a scorer feature.
    upvotes/trials and reactions/comments/reposts/link_clicks: recorded as
    given. Omit what you don't have: an omitted count keeps its stored value
    (null on a first result), so a re-log never wipes it. The engagement
    counts are never a scorer feature.
    Re-derives `won` and `weekday`."""
    return logbook.log_post_result(
        _client(), post_id=post_id, outcome=outcome, reach_or_views=reach_or_views,
        upvotes=upvotes, trials=trials, posted_at=posted_at, reactions=reactions,
        comments=comments, reposts=reposts, link_clicks=link_clicks)


@mcp.tool()
def list_materials(title: str | None = None, type: str | None = None,
                   topic: str | None = None, lane: str | None = None) -> dict:
    """The materials catalog, newest first. `title` finds materials by words
    of their title; type/topic/lane filter exactly. Check here before
    add_material, so a material is not added twice."""
    from . import catalog
    return {"materials": catalog.list_materials(_client(), title=title, type=type,
                                                topic=topic, lane=lane)}


@mcp.tool()
def list_channels(platform: str | None = None, name: str | None = None) -> dict:
    """The channels catalog (platform: linkedin/hackernews/reddit/blog), by
    platform then name. Check here before add_channel."""
    from . import catalog
    return {"channels": catalog.list_channels(_client(), platform=platform, name=name)}


@mcp.tool()
def list_posts(material_id: str | None = None, channel_id: str | None = None,
               status: str | None = None, platform: str | None = None) -> dict:
    """Posts with their status, posted_at, KPIs and engagement: newest posted
    first, then the unposted. status: planned/go/no_go/posted. Check here
    before add_post or a backfill, so a post is not logged twice."""
    from . import catalog
    return {"posts": catalog.list_posts(_client(), material_id=material_id,
                                        channel_id=channel_id, status=status,
                                        platform=platform)}


@mcp.tool()
def log_session(
    source: str, landing_page: str, country: str, device: str,
    signed_up: bool, started_trial: bool, converted_paid: bool,
    campaign: str | None = None,
) -> dict:
    """Log a website session to the acquisition funnel (live Aito). source:
    organic/paid_search/social/referral/direct; device: desktop/mobile/tablet.
    Stages are monotone: converted_paid implies started_trial implies
    signed_up (enforced)."""
    return logbook.log_session(
        _client(), source=source, landing_page=landing_page, country=country,
        device=device, signed_up=signed_up, started_trial=started_trial,
        converted_paid=converted_paid, campaign=campaign)


@mcp.tool()
def log_touch(
    contact_id: str,
    channel: str,
    outcome: str,
    window: str | None = None,
    next_action: str | None = None,
    next_action_due: str | None = None,
    notes: str | None = None,
    ts: str | None = None,
    deal_id: str | None = None,
    direction: str | None = None,
    answered_by: str | None = None,
    linkedin_kind: str | None = None,
    meeting_kind: str | None = None,
    reply_sentiment: str | None = None,
    source: str | None = None,
    hook: str | None = None,
    template: str | None = None,
    language: str | None = None,
    gmail_thread_id: str | None = None,
    calendar_event_id: str | None = None,
    email_context: str | None = None,
    event: str | None = None,
    subject_style: str | None = None,
    opener: str | None = None,
    value_prop: bool | None = None,
    proof: str | None = None,
    cta: str | None = None,
    personalisation: int | None = None,
    words: int | None = None,
    paragraphs: int | None = None,
    links: int | None = None,
    link_targets: str | None = None,
    images_inline: int | None = None,
    attachments: int | None = None,
    slots_offered: int | None = None,
    touch_no_in_thread: int | None = None,
    phone_in_mail: bool | None = None,
    first_touch_to_person: bool | None = None,
    replied: bool | None = None,
    meeting_30d: bool | None = None,
    reply_latency_h: int | None = None,
    followups_before_reply: int | None = None,
) -> dict:
    """Log one engagement (docs/34). channel: call, email, linkedin, meeting,
    sms. outcome: no_answer, callback_requested, conversation, meeting_booked,
    declined, bounced, reply, no_reply. `ts` is local ISO time (default now);
    `window` defaults to the call window ts falls in.

    The details are optional but are what the funnel learns from — set what
    you know: deal_id (the case), direction (out/in), answered_by on a call
    (person/voicemail/switchboard/gatekeeper/none), linkedin_kind
    (connect/dm/comment/post_engagement), meeting_kind (first/follow_up/demo/
    technical/pilot/negotiation), reply_sentiment on a reply (positive/neutral/
    polite_no/negative), source (warm/trigger/cold/referral), hook (the angle,
    ≤120 chars), template, language (fi/en/sv), gmail_thread_id,
    calendar_event_id. A detail on the wrong channel is refused.

    On an email, its features (docs/34 "Email features"): email_context
    (first_touch/follow_up/post_meeting/inbound_reply), event (one token),
    subject_style (reply_re/benefit/question/personal/meeting_logistics/other),
    opener (needs_first/shared_history/referral_name/event_reference/about_us/
    news_hook/apology/other), value_prop (bool), proof (space-separated from
    none/customer_case/number/screenshot/demo_link/benchmark), cta
    (specific_slots/open_question/call_announce/yes_no/booking_link/none),
    personalisation 0-3, counts (words, paragraphs, links, images_inline,
    attachments, slots_offered, touch_no_in_thread), link_targets
    (space-separated from demo/docs/benchmark/blog/github/site/pricing/console/
    booking/file), phone_in_mail, first_touch_to_person. On an outbound mail,
    what came of it: replied (must agree with outcome), meeting_30d,
    reply_latency_h, followups_before_reply.

    The touch moves the contact's funnel flags and step numbers at once, and a
    touch with a deal_id refreshes that deal's last-touch date.

    Log calls and texts too: the unanswered streak (unanswered_accounts) only
    sees logged touches. An auto-reply, out-of-office or bounce is NOT an
    answer: record it as the out touch's outcome (bounced / no_reply), never
    as an `in` touch, or it resets the streak."""
    from datetime import datetime
    return logbook.log_touch(
        _client(), contact_id, channel, window, outcome,
        next_action=next_action, next_action_due=next_action_due, notes=notes,
        ts=datetime.fromisoformat(ts) if ts else None,
        deal_id=deal_id, direction=direction, answered_by=answered_by,
        linkedin_kind=linkedin_kind, meeting_kind=meeting_kind,
        reply_sentiment=reply_sentiment, source=source, hook=hook, template=template,
        language=language, gmail_thread_id=gmail_thread_id,
        calendar_event_id=calendar_event_id,
        **{k: v for k, v in {
            "email_context": email_context, "event": event, "subject_style": subject_style,
            "opener": opener, "value_prop": value_prop, "proof": proof, "cta": cta,
            "personalisation": personalisation, "words": words, "paragraphs": paragraphs,
            "links": links, "link_targets": link_targets, "images_inline": images_inline,
            "attachments": attachments, "slots_offered": slots_offered,
            "touch_no_in_thread": touch_no_in_thread, "phone_in_mail": phone_in_mail,
            "first_touch_to_person": first_touch_to_person, "replied": replied,
            "meeting_30d": meeting_30d, "reply_latency_h": reply_latency_h,
            "followups_before_reply": followups_before_reply}.items() if v is not None},
    )


@mcp.tool()
def engagement_kpis(weeks: int = 8) -> dict:
    """The weekly engagement KPIs (docs/34), the last `weeks` ISO weeks: volume
    by channel, inbound, new contacts touched, calls answered by a person,
    email replies, meetings booked and held, meetings per 10 first touches;
    plus open deals by blocker and lost deals by reason. A rate over nothing
    is null, never 0."""
    return engagements.weekly(_client(), as_of=clock.today(), weeks=weeks)


@mcp.tool()
def web_traffic(since: str, until: str | None = None, path: str | None = None,
                campaign: str | None = None, source: str | None = None) -> dict:
    """aito.ai visits from the daily Amplitude pull (docs/35), ISO days
    since..until (default today): per-day sessions, views, onward clicks and
    sign-up CTAs, the top landing pages and sources, the posts the visits link
    to exactly (by utm_campaign), and candidate posts apart (referrer_day). Bots
    are excluded and counted apart. Narrow by landing path, utm_campaign or
    source (organic/social/referral/direct/paid/email/other). Also returns
    Aito's onward-click drivers in the same window: which arrival context
    (source, referrer, utm, landing page, device, country, weekday, hour)
    goes with a visitor clicking on (_relate)."""
    from . import webanalytics
    client = _client()
    out = webanalytics.web_traffic(client, since=since, until=until or clock.today().isoformat(),
                                   path=path, campaign=campaign, source=source)
    out["onward_drivers"] = webanalytics.onward_drivers(
        client, since=since, until=until or clock.today().isoformat(), path=path)
    return out


@mcp.tool()
def web_paths(since: str, until: str | None = None, landing_path: str | None = None,
              source: str | None = None, device_class: str | None = None) -> dict:
    """Where aito.ai visitors went next (docs/35): landing -> next path counts
    by source and device class, per ISO week, bots excluded. With a
    landing_path, also Aito's prediction of the next page given how the
    visitor arrived (P(next_path | landing, source, device), with $why): thin
    data shows as low $p."""
    from . import webanalytics
    client = _client()
    out = webanalytics.web_paths(client, since=since, until=until or clock.today().isoformat(),
                                 landing_path=landing_path, source=source,
                                 device_class=device_class)
    if landing_path:
        _, response = webanalytics.predict_next_path(client, landing_path, source, device_class)
        out["next_path_prediction"] = response.get("hits", [])
    return out


@mcp.tool()
def deal_pipeline() -> dict:
    """The open sales pipeline ranked by weighted value (value × the
    operator's probability), with KPIs (weighted pipeline, open value,
    stalled count) and, per deal, Aito's close-likelihood
    (P(won) learned from closed-deal history) with its $why, plus a
    stalled flag. Where Aito's p_win diverges from the operator's own
    probability is the signal to look at."""
    return deals.pipeline(_client()).derived


@mcp.tool()
def who_to_reach(top_n: int = 10) -> dict:
    """Who to reach at companies with a STALLED deal, the deals ranked by Aito's
    close-likelihood — a close-able deal gone quiet is the priority to unstick,
    and this returns the people to call at each. Traverses the company entity
    graph (contacts → companies ← deals) in one relational pass, so it answers a
    question that used to be a hand-joined three-read: 'who do I call to move the
    deals most worth saving?'"""
    return deals.who_to_reach(_client(), top_n=top_n).derived


@mcp.tool()
def complete_todo(
    todo_id: str,
    deal_stage: str | None = None,
    deal_probability: int | None = None,
    deal_blocker: str | None = None,
    champion_present: bool | None = None,
) -> dict:
    """Mark a todo done and, if it links to a deal, advance that deal in one
    step — the closed loop. After a sales call resolves, complete its todo
    and pass the deal changes the call implies (deal_stage moved, blocker
    cleared); the pipeline re-ranks immediately. Omit the deal_* args to
    just close the todo. Returns the updated todo and deal."""
    return logbook.complete_todo(
        _client(), todo_id, deal_stage=deal_stage, deal_probability=deal_probability,
        deal_blocker=deal_blocker, champion_present=champion_present)


@mcp.tool()
def claim_todo(todo_id: str, agent: str) -> dict:
    """Claim a todo for yourself BEFORE working it, so two agents never pick the
    same one. `agent` is your instance id — a lowercase slug that becomes the
    todo's `owner` (e.g. 'core-a'). RAISES if another agent already owns it; catch
    that and move to the next candidate. Idempotent if you already own it.

    Eager-claim loop for a lane's shared queue (docs/12): list your lane with
    todos_area(area, role=your lane, status='ready'), take one with an empty `owner`,
    claim the top one with this, and on a failure try the next — no polling, no
    coordinating. Claiming only sets the owner; it does not start or finish the
    work. When you finish, set status='review' (a human closes it with
    complete_todo — agents don't self-certify).

    To give a todo up, release it with update_todo(todo_id, {"owner": ""}); it
    is then claimable again. Freeing ANOTHER agent's claim the same way is for
    a claim confirmed abandoned, not a busy one (see update_todo)."""
    return logbook.claim_todo(_client(), todo_id, agent)


@mcp.tool()
def waiting_list(reason: str = "operator", area: str | None = None) -> dict:
    """What waits for `reason`, longest wait first, with the questions for
    the operator (the person who decides), plus how many open todos wait for each
    reason. `asks` is the session or lane to answer. Reasons: operator, condition, other_ticket, other_lane, test_run, machine, unknown, and from
    the system review and unpicked (ready, nobody on it)."""
    return todos.waiting(_client(), reason, area=area).derived


@mcp.tool()
def flow_board(area: str = "rnd") -> dict:
    """The R&D flow page's numbers (docs/46). `lead` is the key figure: hours from
    an agent taking a ticket (claimed, or set to prog) to completing it (handed
    to review, or done), last 7 days; `weeks` the same week by week, with how
    many of the week's taken tickets were completed within 7 days and the
    inventory (taken, not completed) at each end. `inventory` splits the open
    tickets by stage (taken, assigned but not started, review, not taken) and by
    the reason each is held. Then what waits for the operator with the
    questions, problems by cause, and time per status. Read-only."""
    from . import flow
    return flow.board(_client(), area).derived


@mcp.tool()
def archive_todo(todo_id: str, reason: str | None = None) -> dict:
    """Archive (abandon) a todo: a terminal state separate from done. Use it to
    drop an action you're no longer going to do — it disappears from the open
    lenses but, unlike complete_todo, advances nothing (no deal move, no
    outcome). reason: overtaken (the plan changed), duplicate or dropped.
    Returns the updated todo."""
    return logbook.archive_todo(_client(), todo_id, reason)


@mcp.tool()
def recent_changes(limit: int = 50, entity: str | None = None) -> dict:
    """The change log: items created/updated across the system (a todo done, a
    deal won/lost), newest first. Optionally filter to one
    entity kind (todo/deal/routine/…). Read-only — the raw material for
    daily/weekly note roll-ups."""
    from . import changelog
    return changelog.recent(_client(), limit=limit, entity=entity)


@mcp.tool()
def create_backup(kind: str = "tx") -> dict:
    """Snapshot the database before a risky change — a copy-on-write Aito env
    (milliseconds, ~no disk; docs/21). Use kind='tx' before a bulk edit (keeps
    the last 16); 'daily' keeps 7. Restoring is deliberately operator-only
    (`company-ai restore`), never from here. Returns the snapshot created and
    any rotated out."""
    import time
    from datetime import date
    from . import backups
    stamp = date.today().isoformat() if kind == backups.DAILY else str(int(time.time()))
    return backups.backup(_client(), kind, stamp)


@mcp.tool()
def log_deal_update(
    deal_id: str,
    stage: str | None = None,
    probability: int | None = None,
    blocker: str | None = None,
    champion_present: bool | None = None,
    source: str | None = None,
    first_meeting_date: str | None = None,
    lost_reason: str | None = None,
) -> dict:
    """Advance a deal — the closed loop from the action surface. After a
    call resolves (meeting booked, stage moved, blocker cleared, deal
    closed_won/closed_lost), update it here; the pipeline re-ranks and the
    risk model re-derives immediately. stage: lead/qualified/demo/pilot/
    negotiation/closed_won/closed_lost/parked. blocker (what stops it now) and
    lost_reason (closed_lost only) share one vocabulary: none, consultant_lock,
    timing_mismatch, demo_readiness, budget, parked_intent, no_champion,
    no_decider, group_owned, build_in_house, no_burning_need, capacity,
    competitor, gone_silent. source: warm/trigger/cold/referral;
    first_meeting_date: ISO date. A stage or blocker change is recorded in the
    deal's stage history."""
    return logbook.log_deal_update(
        _client(), deal_id, stage=stage, probability=probability,
        blocker=blocker, champion_present=champion_present, source=source,
        first_meeting_date=first_meeting_date, lost_reason=lost_reason)


@mcp.tool()
def log_decision(
    decision_type: str,
    context: dict,
    chosen: str,
    agent_confidence: float,
    human_action: str,
    human_alternative: str | None = None,
) -> dict:
    """Record what the agent recommended and what the human did.
    decision_type: call_priority, opener_choice, followup_timing.
    human_action: accepted, overridden, ignored. Log an override whenever
    the operator reorders or skips the recommended queue."""
    return logbook.log_decision(
        _client(), decision_type, context, chosen, agent_confidence,
        human_action, human_alternative=human_alternative,
    )


@mcp.tool()
def segment_360(
    segment: str | None = None,
    tier: str | None = None,
    ai_lifecycle: str | None = None,
    source: str | None = None,
) -> dict:
    """The 360 analysis for a segment slice: per KPI (conversion, reach,
    meetings) the rate with its $why, the within-segment root causes
    (_relate), and the lever that most moves it (_recommend). All
    dimensions optional; omit for the whole pipeline. The same data the
    dashboard renders."""
    slice_ = {"segment": segment, "tier": tier,
              "ai_lifecycle": ai_lifecycle, "source": source}
    return analytics.segment_360(_client(), slice_).derived


@mcp.tool()
def funnel(name: str, slice: dict | None = None) -> dict:
    """A predictive funnel. name is 'web' (aito.ai's REAL traffic: human
    sessions → onward click / pricing page / sign-up click, each its reach,
    unordered, with no step conversion; over web_sessions), 'website' (the
    DEMO's synthetic acquisition funnel: visitor → signup → trial → paid, over
    sessions; never our numbers) or 'sales' (contact → touched → reached →
    conversation → meeting). web slices: source/utm_campaign/device_class/
    country/landing_path. `slice` filters by the funnel's dimensions
    (website: source/campaign/device/country/landing_page; sales: segment/
    tier/ai_lifecycle/source). Returns stage counts and step conversion, the
    biggest-drop leak, Aito's outlook for the deepest stage, the
    causes of the leak (_relate), and the lever that moves it (_recommend)."""
    return funnels.funnel(_client(), name, slice or {}).derived


@mcp.tool()
def documents_list(kind: str | None = None, area: str | None = None,
                   company: str | None = None, contact: str | None = None,
                   topic: str | None = None) -> dict:
    """List the Documents (the knowledge store, docs/25) — the operator's
    strategy/plans/notes/reference the agent grounds on. Filter by kind
    (docs/internal), area (sales/marketing/operations/rnd), company, contact, or
    a free-form topic. Returns each document's id, title, kind, area, topics,
    noted_on (the day it's about, if any), and links (not the body)."""
    from . import documents
    docs = documents.feed(_client(), kind=kind, area=area, company=company,
                          contact=contact, topic=topic).derived["documents"]
    return {"documents": [{k: d.get(k) for k in
                           ("doc_id", "title", "kind", "area", "topics", "noted_on",
                            "company", "stakeholder_id", "contact_name", "updated")} for d in docs]}


@mcp.tool()
def document_diary(company: str | None = None, topic: str | None = None,
                   since: str | None = None, until: str | None = None) -> dict:
    """The diary (docs/25): Documents dated to a day (`noted_on`), newest day
    first and grouped by day — the operator's daily notes. Optionally narrow to a
    company, a topic, or an ISO `[since, until]` date window. Returns days, each
    with its documents (id/title/topics/company/links, not the body)."""
    from . import documents
    days = documents.diary(_client(), company=company, topic=topic,
                           since=since, until=until).derived["days"]
    return {"days": [{"day": g["day"],
                      "documents": [{k: d.get(k) for k in
                                     ("doc_id", "title", "topics", "company",
                                      "contact_name")} for d in g["documents"]]}
                     for g in days]}


@mcp.tool()
def document_topics() -> dict:
    """The free-form topics across the Documents store, each with its document
    count (docs/25) — the browse-by-topic index. Feed a topic back to
    documents_list(topic=…) or document_diary(topic=…)."""
    from . import documents
    return documents.topics(_client()).derived


@mcp.tool()
def document_read(doc_id: str) -> dict:
    """Read one Document by its id (from documents_list). Returns its title,
    full markdown body, tags, and links — for grounding."""
    from . import documents
    return documents.read(_client(), doc_id)


@mcp.tool()
def add_document(title: str, body: str, kind: str = "internal",
                 area: str | None = None, company: str | None = None,
                 stakeholder_id: str | None = None,
                 topics: str | None = None, noted_on: str | None = None) -> dict:
    """Write a Document to the knowledge store — content to keep and read back.
    kind is docs|internal; area optional (sales/marketing/operations/rnd);
    company/stakeholder_id optional links; topics a ';'-joined free-form list;
    noted_on the diary day (ISO) that files it in the diary. An unknown kind/area
    or a dangling contact raises (rule 3)."""
    return logbook.add_document(_client(), title=title, body=body, kind=kind,
                                area=area, company=company, stakeholder_id=stakeholder_id,
                                topics=topics, noted_on=noted_on)


@mcp.tool()
def update_document(doc_id: str, changes: dict) -> dict:
    """Edit a Document. `changes` may set title/body/kind/area/company/
    stakeholder_id/topics/noted_on; stamps `updated`, and keeps the company entity
    link in step with `company`. Validated like a write (rule 3)."""
    return logbook.update_document(_client(), doc_id, changes)


@mcp.tool()
def remove_document(doc_id: str) -> dict:
    """Delete a Document from the knowledge store."""
    return logbook.delete_document(_client(), doc_id)


@mcp.tool()
def list_users() -> dict:
    """The team roster (docs/27): each user's id, name, email, role, active. Use
    the ids to `assign` work or read someone's `my_work`."""
    from . import users
    return {"users": users.list_users(_client(), active_only=False)}


@mcp.tool()
def assign(entity: str, entity_id: str, user_id: str | None = None) -> dict:
    """Assign a work item to a USER (docs/27). `entity` is contacts|todos|deals;
    `user_id` from list_users, or omit/null to unassign. Ownership lives in a
    join table, so the CRM tables are untouched. Validated (rule 3).

    NOT the same thing as a todo's `owner`, and this tool never touches it.
    Two separate concepts, deliberately:
      * `assign` / `my_work`  — which PERSON a work item belongs to (join table)
      * `claim_todo` / `owner` — which AGENT INSTANCE is working it (row column)
    So `assign(..., None)` does NOT release an agent's claim. To release a
    claim use `update_todo(todo_id, {"owner": ""})`; to hand work to a lane
    rather than an instance, set `role`."""
    return logbook.set_assignment(_client(), entity, entity_id, user_id)


@mcp.tool()
def my_work(user_id: str) -> dict:
    """The contacts, todos, and deals assigned to a user (docs/27) — their
    focused lane over the shared CRM. An id that isn't a user is read as an
    agent instance id: its open todos, the ones claim_todo gave it (lens "owner")."""
    from . import users
    return users.my_work(_client(), user_id).derived


@mcp.tool()
def todos_now(top_n: int = 8) -> dict:
    """The cross-area action surface: the most urgent open todos right now,
    ranked by overdue-ness, then priority, then due-date proximity. This is
    the 'Now' view and the action core of the morning brief — what to do
    next across sales, marketing, operations, and R&D."""
    return todos.now(_client(), top_n=top_n).derived


@mcp.tool()
def todos_area(area: str, role: str | None = None, owner: str | None = None,
               status: str | None = None, detail: bool = False,
               limit: int | None = 50, offset: int = 0) -> dict:
    """Todos for one area. Sales and marketing come back laid out by date
    (the calendar lens); operations and R&D come back ranked by priority
    (the pipeline lens). area: sales, marketing, operations, rnd, experiments.

    Shows 50 at a time WITHOUT the detail text: `total` counts every match,
    `next_offset` is the offset of the next page (null on the last) and `more`
    says how to get the rest. Narrow with role= (the lane), owner= (the agent
    instance id claim_todo wrote) and status=. Read one ticket's detail with
    todo_read(todo_id), never by its position: the order changes as others
    write. detail=True adds the detail to every row shown; limit=None returns everything, which with detail is megabytes for a big lane."""
    from . import schema
    client = _client()
    lens = todos.calendar if area in schema.CALENDAR_AREAS else todos.pipeline
    out = lens(client, area, role=role, owner=owner, status=status, detail=detail,
               limit=limit, offset=offset).derived
    end = offset + len(out["todos"])
    out["next_offset"] = end if out["todos"] and end < out["total"] else None
    shown = (f"Showing {offset + 1}-{end} of {out['total']}." if out["todos"]
             else f"Nothing at offset {offset}; {out['total']} in all.")
    out["more"] = " ".join(
        [shown]
        + ([f"Next page: the same call with offset={end}."] if out["next_offset"] else [])
        + (["One ticket's detail: todo_read(todo_id)."] if not detail else []))
    # first, so that a page can't be read as the whole list
    head = ("total", "more", "next_offset")
    return {k: out[k] for k in head} | {k: v for k, v in out.items() if k not in head}


@mcp.tool()
def todo_read(todo_id: str) -> dict:
    """Read one todo by its id, with its full detail text, whatever its area or
    status (closed ones too). An unknown id raises (rule 3)."""
    return todos.one(_client(), todo_id)


@mcp.tool()
def find_todos(text: str, area: str | None = None, status: str | None = None,
               top_n: int = 10) -> dict:
    """Find todos by their words, best match first: use it before filing a fault,
    to see whether it is known. Looks in the title and the detail of every todo,
    done and archived ones included; area= and status= narrow it. Returns
    todo_id, title, status and owner; read one with todo_read(todo_id).
    `total` counts every todo with ANY of the words, so it is usually large.

    No hit doesn't prove that a fault is new: it may be described in other
    words, so try a second wording. Finnish and English words don't match each
    other: search in both languages."""
    return todos.find(_client(), text, area=area, status=status, top_n=top_n).derived


@mcp.tool()
def score_post(platform: str, features: dict | None = None) -> dict:
    """Score a marketing draft before posting. platform is linkedin /
    hackernews / reddit / blog. `features` may include tone (narrate/
    announce/explainer/builder), ai_made (manual/ai-assisted/ai), format,
    link_placement (comment/body/n_a), lane, topic, length_bucket, weekday.
    Returns the predicted P(win) for the platform (LinkedIn=reach, HN=views,
    never upvotes), the platform base rate, the per-feature contribution
    ($why), and the lever switches that most raise the win probability."""
    return scorer.score(_client(), platform, features or {}).derived


@mcp.tool()
def experiment_board() -> dict:
    """The Build-Measure-Learn board: the validated-learning rate, the status
    mix, the running bets, and — from Aito — which kinds of experiment tend to
    pay off (P(validated) by effort; small/cheap bets should validate more).
    Honest-weak with few decided experiments."""
    return experiments.board(_client()).derived


@mcp.tool()
def add_experiment(area: str, type: str, hypothesis: str, metric: str,
                   baseline: float, target: float, effort: str) -> dict:
    """Start an experiment (the Build step; status=running). area is an AARRR
    stage (acquisition/activation/revenue/retention/referral); type is
    landing_page/pricing/onboarding/outreach/content/feature; effort is
    small/medium/large; target is the metric value that would validate it."""
    return logbook.add_experiment(
        _client(), area=area, type=type, hypothesis=hypothesis, metric=metric,
        baseline=baseline, target=target, effort=effort)


@mcp.tool()
def log_experiment_result(experiment_id: str, status: str, result: float,
                          learning: str | None = None) -> dict:
    """Resolve a running experiment (the Learn step): record the measured
    result + the verdict (validated/invalidated/inconclusive) + the learning.
    Re-derives `validated` and re-ranks the board."""
    return logbook.log_experiment_result(
        _client(), experiment_id=experiment_id, status=status, result=result,
        learning=learning)


@mcp.tool()
def decision_scorecard() -> dict:
    """The dogfood loop: how often the operator accepts the agent's
    recommendations (overall and by decision_type), and — the key question —
    whether the agent's confidence is trustworthy (Aito's P(accepted) by
    confidence bucket; it should climb low→high). Thin real data means weak,
    honest early numbers."""
    return decisions.scorecard(_client()).derived


@mcp.tool()
def predict(table: str, where: dict, predict_field: str) -> dict:
    """Generic escape hatch: ask Aito for the distribution of any field
    given any conditions, e.g. predict('touches', {'window': '0800'},
    'outcome'). Use linked fields like 'contact_id.segment' in where."""
    return _client().predict(
        {"from": table, "where": where, "predict": predict_field, "limit": 10}
    )


@mcp.tool()
def relate(table: str, outcome: dict, where: dict | None = None, top_n: int = 10,
           exclude: list[str] | None = None) -> dict:
    """Generic statistical connections (the sibling of `predict`): which field
    values go together with an outcome, ranked by Aito's _relate. `outcome` is
    one field: value, e.g. relate('touches', {'reached': True}) or
    relate('deals', {'won': False}). `where` restricts the population first
    (e.g. {'channel': 'call'}). Each relation has its lift, the outcome rate
    with and without the value, and rows_with; `thin` marks fewer than 10 rows,
    a hint rather than a finding. Fields that restate the outcome, ids, times
    and free text are excluded and listed; add more with `exclude`."""
    return relations.relate(_client(), table, outcome, where=where, top_n=top_n,
                            exclude=exclude)


@mcp.prompt()
def populate() -> str:
    """How to populate the pipeline by talking to the agent."""
    return (
        "You are populating a one-person company's sales pipeline in Aito by "
        "turning what the operator tells you into tool calls. Rules:\n\n"
        "1. Every write goes to the live Aito instance, never to the repo's "
        "seed CSVs. Real names, companies, and numbers are fine here — they "
        "live in Aito, not in version control.\n"
        "2. Create the record, then log activity against it:\n"
        "   - a new person  -> add_contact (segment, tier A/B/C, ai_lifecycle, "
        "source, phone_present/email_present as booleans)\n"
        "   - a new opportunity -> add_deal (stage, value_eur, the operator's "
        "own probability 0-100, champion_present, blocker)\n"
        "   - an action to track -> add_todo (area routes it to a view, "
        "operations is the catch-all; action_type + a stakeholder contact and/"
        "or a deal; sales/marketing need a due_date); edit one -> update_todo\n"
        "   - a shipped post -> add_post (channel, tone, reach_or_views, "
        "outcome); a website session -> log_session\n"
        "   - a call/email/meeting that happened -> log_touch\n"
        "   - a deal moved (stage/probability/blocker) -> log_deal_update; a "
        "todo finished -> complete_todo (advances its linked deal)\n"
        "   - a Build-Measure-Learn bet -> add_experiment (running); when it "
        "resolves -> log_experiment_result (the verdict + the learning)\n"
        "   - the operator overrode the agent's suggestion -> log_decision\n"
        "3. Don't invent fields. If the operator hasn't said a contact's tier "
        "or a deal's blocker, ask — or use the honest default (blocker=none). "
        "Validation is strict: an unknown enum value will be rejected loudly, "
        "which is the system working, not a failure to paper over.\n"
        "4. After adding, you can immediately read it back: who_to_call, "
        "deal_pipeline, segment_360, funnel. Early predictions on thin data "
        "are weak and shown weak — that is honest, not broken.\n"
        "5. Phone numbers and email addresses are never stored — only the "
        "phone_present / email_present booleans."
    )


# every tool call logs its time and Aito round trips (timing.py)
from . import timing as _timing  # noqa: E402
_timing.wrap_mcp_tools(mcp)


def main() -> None:
    # echo the target instance to stderr (never stdout — that's the MCP
    # stdio channel) so the agent's db is legible, not silent (findings 03).
    import sys
    from .config import Config, instance_host
    try:
        print(f"aito-company-ai MCP → {instance_host(Config.from_env().instance_url)}",
              file=sys.stderr)
    except Exception as exc:  # never block startup on config echo
        print(f"aito-company-ai MCP: config not loaded ({exc})", file=sys.stderr)
    mcp.run()


if __name__ == "__main__":
    main()
