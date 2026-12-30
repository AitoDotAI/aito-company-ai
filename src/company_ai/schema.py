"""Aito table definitions. The contract is docs/02-schema.md.

Two mappings worth noting:
- notes_tags is a whitespace-analyzed Text column: Aito treats each tag as
  a token, which is its idiomatic encoding of a tag array.
- decisions.context is an object in the docs; Aito columns are flat, so it
  is stored as context_* columns, one per documented context key.
"""

# companies — the customer/prospect ENTITY (.ai/tasks/15, the entity graph).
# Promotes `company` from a denormalised string (on contacts/deals/…) to a
# first-class node with an Aito `link`, so relational queries ("contacts at
# companies with a stalled deal") and inference (`_recommend` a company by
# P(win)) traverse the graph instead of a hand-joined string match. Built by the
# loader from the distinct company names across the CSVs; `company_id` is a name
# slug (the link target). Created before contacts/deals (its link dependents).
# The company node carries FACTS, not just a name. Everything below is
# harvested at load time from the rows that already link here (contacts and
# deals) — the same "derive it from the data" move as derive_contact_funnel.
# Without them the hub is unqueryable: "which accounts pay us?" has no column
# to ask about, and every such question has to be answered by hand-joining the
# spokes. With them, one `where` answers it, and a link hop answers it *about
# the spokes* ("contacts at paying customers") — see docs/31-knowledge-graph.md.
COMPANIES = {
    "type": "collection",
    "columns": {
        "company_id": {"type": "String"},          # slug of the name — the link key
        "name": {"type": "String"},
        # harvested facts
        "industry": {"type": "String"},            # modal segment across its contacts/deals
        "relationship": {"type": "String"},        # COMPANY_RELATIONSHIPS, from deal outcomes
        "country": {"type": "String"},             # modal country across its contacts
        "mrr_eur": {"type": "Int"},                # won value / 12, 0 when nothing won
        "open_deals": {"type": "Int"},
        "contact_count": {"type": "Int"},
        # A fact that only exists by walking the link BACKWARDS: do we know a
        # technical buyer at this account? Materialised here because Aito
        # cannot explain a filtered $refs proposition — as a column it is a
        # forward path, so a prediction conditioned on it comes with its $why.
        "technical_contact": {"type": "Boolean"},
    },
}

# What the company is to us, derived from its deals: a won deal makes it a
# customer, an open one a prospect, only-lost deals `lost`, and no deals at all
# `none` (it is in the rolodex but has never been sold to).
COMPANY_RELATIONSHIPS = {"customer", "prospect", "lost", "none"}


def new_company_row(company_id: str, name: str) -> dict:
    """A company entity created LIVE — from the note editor, a contact write or
    an import — before it has any contacts or deals to harvest facts from.

    The harvested columns are not nullable, so every writer has to supply them;
    keeping that here rather than in each caller is what stops a new writer from
    inserting a half-row that only fails at query time. `unknown` matches what
    the loader's harvest emits when a company has nothing to summarise, so a
    live-created account and a loaded one read the same."""
    return {"company_id": company_id, "name": name,
            "industry": "unknown", "relationship": "none", "country": "unknown",
            "mrr_eur": 0, "open_deals": 0, "contact_count": 0,
            "technical_contact": False}

CONTACTS = {
    "type": "collection",
    "columns": {
        "contact_id": {"type": "String"},
        "name": {"type": "String"},
        "company": {"type": "String"},
        # first-class link to the company entity (derived: slug of `company`).
        "company_id": {"type": "String", "link": "companies.company_id"},
        "role": {"type": "String"},
        "phone_present": {"type": "Boolean"},
        "email_present": {"type": "Boolean"},
        "segment": {"type": "String"},
        "tier": {"type": "String"},
        "ai_lifecycle": {"type": "String"},
        "source": {"type": "String"},
        "country": {"type": "String"},
        "notes_tags": {"type": "Text", "analyzer": "whitespace"},
        "created": {"type": "String"},
        # derived at load, for the search view only: v2 unions merge text with
        # `$text`, which needs Text columns, and the identifying fields above
        # are categorical String (predict conditions on them — never retype
        # them). These carry the same words as analysable Text. See docs/23.
        # MUST be non-nullable Text: the search_items union view's `$text` source
        # rejects a nullable column ("must be a Text column, but is NullableType").
        # Consequence (docs/23): these can't be ADDED to a populated table in place
        # — a non-nullable column needs a fill value, a nullable one is refused by
        # the view, and Aito won't promote nullable→non-nullable. Adding them to an
        # instance that predates them requires a RELOAD of the table (export-all →
        # load-rolodex/load-deals), which recreates it with the columns populated.
        "search_title": {"type": "Text", "analyzer": "english"},
        "search_text": {"type": "Text", "analyzer": "english"},
        # derived from touches at load time, never in CSV: the contact's
        # furthest sales-funnel stage. Monotone: meeting => conversation =>
        # reached => touched. Feeds the sales funnel (docs/09-funnels.md).
        "ever_touched": {"type": "Boolean"},
        "ever_reached": {"type": "Boolean"},
        "ever_conversation": {"type": "Boolean"},
        "ever_meeting": {"type": "Boolean"},
    },
}

TOUCHES = {
    "type": "collection",
    "columns": {
        "touch_id": {"type": "String"},
        "contact_id": {"type": "String", "link": "contacts.contact_id"},
        "ts": {"type": "String"},
        "weekday": {"type": "String"},
        "window": {"type": "String"},
        "channel": {"type": "String"},
        "outcome": {"type": "String"},
        # derived at load/log time, never present in CSV: recency state at the
        # moment of the touch, the days_since_last_touch feature of query 1
        "days_since_prev_touch": {"type": "String"},
        # derived KPI labels (deterministic relabelings of outcome) so the
        # 360 dashboard can _predict a clean $p + $why per KPI; see analytics.py
        "good_outcome": {"type": "Boolean"},
        "reached": {"type": "Boolean"},
        "booked": {"type": "Boolean"},
        "next_action": {"type": "Text", "analyzer": "english", "nullable": True},
        "next_action_due": {"type": "String", "nullable": True},
        "notes": {"type": "Text", "analyzer": "english", "nullable": True},
        # --- the engagement (docs/34). All nullable: a touch logged before
        # these existed, or by a caller that does not know them, reads null,
        # and null means "not recorded", never "none". Categoricals are String
        # (exact values, no analyzer) so a value is one feature, not words.
        "deal_id": {"type": "String", "nullable": True, "link": "deals.deal_id"},
        "direction": {"type": "String", "nullable": True},        # DIRECTIONS
        "answered_by": {"type": "String", "nullable": True},      # ANSWERED_BY, calls only
        "linkedin_kind": {"type": "String", "nullable": True},    # LINKEDIN_KINDS
        "meeting_kind": {"type": "String", "nullable": True},     # MEETING_KINDS
        "reply_sentiment": {"type": "String", "nullable": True},  # REPLY_SENTIMENTS
        "source": {"type": "String", "nullable": True},           # SOURCES, per engagement
        "hook": {"type": "String", "nullable": True},             # the opener's angle, short
        "template": {"type": "String", "nullable": True},         # copy-pattern id
        "language": {"type": "String", "nullable": True},         # LANGUAGES
        "gmail_thread_id": {"type": "String", "nullable": True},
        "calendar_event_id": {"type": "String", "nullable": True},
        # derived, never in a CSV: the local hour of `ts`; the company of the
        # contact (so company-level funnels need no join); and `step`, the
        # 1-based position of an outbound engagement in its contact's sequence
        # (recomputed for the whole contact whenever one is added, because a
        # backfill arrives out of order). Inbound rows have no step.
        "hour": {"type": "Int", "nullable": True},
        # false when the source knew only the DATE (a backfill from notes):
        # `ts` is then the bare date, `hour` null and `window` "other", so a
        # timing question can leave the row out while its outcome still counts
        "time_known": {"type": "Boolean", "nullable": True},
        "company_id": {"type": "String", "nullable": True, "link": "companies.company_id"},
        "step": {"type": "Int", "nullable": True},
        # --- an outbound email's features (docs/34 "Email features"), only on
        # channel = email; vocabularies below (EMAIL_CONTEXTS ... LINK_TARGETS)
        "email_context": {"type": "String", "nullable": True},
        "event": {"type": "String", "nullable": True},
        "subject_style": {"type": "String", "nullable": True},
        "opener": {"type": "String", "nullable": True},
        "value_prop": {"type": "Boolean", "nullable": True},
        "proof": {"type": "Text", "analyzer": "whitespace", "nullable": True},
        "cta": {"type": "String", "nullable": True},
        "personalisation": {"type": "Int", "nullable": True},       # 0-3
        "words": {"type": "Int", "nullable": True},
        "paragraphs": {"type": "Int", "nullable": True},
        "links": {"type": "Int", "nullable": True},
        "link_targets": {"type": "Text", "analyzer": "whitespace", "nullable": True},
        "images_inline": {"type": "Int", "nullable": True},
        "attachments": {"type": "Int", "nullable": True},
        "slots_offered": {"type": "Int", "nullable": True},
        "touch_no_in_thread": {"type": "Int", "nullable": True},
        "phone_in_mail": {"type": "Boolean", "nullable": True},
        "first_touch_to_person": {"type": "Boolean", "nullable": True},
        # what came of the mail: known only after it, so never a driver
        # (relations.LEAKS); only on an outbound mail
        "replied": {"type": "Boolean", "nullable": True},
        "meeting_30d": {"type": "Boolean", "nullable": True},
        "reply_latency_h": {"type": "Decimal", "nullable": True},  # hours, fractional
        "followups_before_reply": {"type": "Int", "nullable": True},
    },
}

DECISIONS = {
    "type": "collection",
    "columns": {
        "decision_id": {"type": "String"},
        "ts": {"type": "String"},
        "decision_type": {"type": "String"},
        "context_window": {"type": "String", "nullable": True},
        "context_weekday": {"type": "String", "nullable": True},
        "context_segment": {"type": "String", "nullable": True},
        "context_tier": {"type": "String", "nullable": True},
        "context_ai_lifecycle": {"type": "String", "nullable": True},
        "chosen": {"type": "String"},
        "agent_confidence": {"type": "Decimal"},
        "human_action": {"type": "String"},
        "human_alternative": {"type": "String", "nullable": True},
        "outcome_after": {"type": "String", "nullable": True},
        # derived: the dogfood predictor's features/target — does the operator
        # accept the agent's recommendation, and is the agent's confidence
        # trustworthy? Nullable so create-schema can add them to an already-
        # populated table (existing rows read null until reloaded).
        "confidence_bucket": {"type": "String", "nullable": True},   # low/medium/high
        "accepted": {"type": "Boolean", "nullable": True},           # human_action == accepted
    },
}

# sessions — the website / acquisition funnel. One row per visitor session.
# Stage booleans are monotone: converted_paid => started_trial => signed_up.
# This is the inbound counterpart to the outbound touches table; `source` and
# `campaign` are the marketing dimensions. See docs/09-funnels.md.
SESSIONS = {
    "type": "collection",
    "columns": {
        "session_id": {"type": "String"},
        "ts": {"type": "String"},
        "source": {"type": "String"},        # organic, paid_search, social, referral, direct
        "campaign": {"type": "String", "nullable": True},
        "landing_page": {"type": "String"},
        "country": {"type": "String"},
        "device": {"type": "String"},         # desktop, mobile, tablet
        "signed_up": {"type": "Boolean"},
        "started_trial": {"type": "Boolean"},
        "converted_paid": {"type": "Boolean"},
    },
}

# materials — the content catalog (a blog post, a demo, a whitepaper). The
# content exists independently of where it's posted; its attributes (topic,
# lane, ai_made, length) belong here. See docs/10-messaging-formula.md.
MATERIALS = {
    "type": "collection",
    "columns": {
        "material_id": {"type": "String"},
        "type": {"type": "String"},          # blog, whitepaper, demo, video, talk, thread, note, other
        "title": {"type": "Text", "analyzer": "english"},
        "topic": {"type": "String"},
        "lane": {"type": "String"},           # warm, cold
        "ai_made": {"type": "String"},        # manual, ai-assisted, ai
        "length_chars": {"type": "Int"},
        "created": {"type": "String"},
    },
}

# channels — the destination catalog (Hacker News, r/programming, LinkedIn,
# the blog). A channel rolls up to a `platform`; the scorer predicts the win
# rate per platform (enough data), sharpening per channel as posts accrue.
CHANNELS = {
    "type": "collection",
    "columns": {
        "channel_id": {"type": "String"},
        "name": {"type": "String"},           # "Hacker News", "r/programming", "LinkedIn"
        "platform": {"type": "String"},       # linkedin, hackernews, reddit, blog (PLATFORMS)
        "created": {"type": "String"},
    },
}

# posts — a material posted (or planned) to a channel: the go/no-go decision,
# the post-level details, and the KPIs. The scorer predicts `won` from the
# feature vector; the per-platform success metric is encoded by how `won` is
# defined (LinkedIn = reach, HN = views — never upvotes). The material's and
# channel's attributes (platform, ai_made, lane, topic, length) are
# denormalized onto the row at load so the prediction stays one query.
# docs/10-messaging-formula.md and .ai/input/operator-ground-truth.md §3.
POSTS = {
    "type": "collection",
    "columns": {
        "post_id": {"type": "String"},
        "material_id": {"type": "String"},
        "channel_id": {"type": "String"},
        "status": {"type": "String"},            # planned, go, no_go, posted (the go/no-go lifecycle)
        "posted_at": {"type": "String", "nullable": True},   # set once posted
        "weekday": {"type": "String", "nullable": True},     # derived from posted_at
        "tone": {"type": "String"},              # narrate, announce, explainer, builder
        "format": {"type": "String"},            # text, link, demo-link, thread, show-hn
        "link_placement": {"type": "String"},    # comment, body, n_a
        "reach_or_views": {"type": "Int", "nullable": True},  # per-platform outcome (set once measured)
        "upvotes": {"type": "Int", "nullable": True},         # logged, NEVER the target
        "trials": {"type": "Int", "nullable": True},          # PLG attribution for cold drops
        # engagement as the platform reports it; recorded, never a scorer feature
        "reactions": {"type": "Int", "nullable": True},
        "comments": {"type": "Int", "nullable": True},
        "reposts": {"type": "Int", "nullable": True},
        "link_clicks": {"type": "Int", "nullable": True},
        "outcome": {"type": "String", "nullable": True},      # flop, modest, win (once measured)
        # the readable slug its links carry as ?utm_campaign= (docs/35), unique
        # when set; an experiment's drop uses the experiment_id
        "utm_campaign": {"type": "String", "nullable": True},
        # the aito.ai page the post links to, in landing_path form (docs/35
        # attribution tier 2: matched by referrer platform + page + days)
        "link_path": {"type": "String", "nullable": True},
        # denormalized from channel/material for a single-query predict:
        "platform": {"type": "String"},          # from the channel
        "ai_made": {"type": "String"},            # from the material
        "lane": {"type": "String"},               # from the material
        "topic": {"type": "String"},              # from the material
        "length_chars": {"type": "Int"},          # from the material
        "length_bucket": {"type": "String"},      # derived: short, medium, long
        "won": {"type": "Boolean", "nullable": True},  # derived: posted & outcome==win (scorer target)
    },
}

# todos — the unified action source (architecture spec rev 3 §2.9). One row
# per action. Both action lenses read from here: action-pipeline ranks by
# priority (Operations / R&D), action-calendar lays out by due_date (Sales /
# Distribution), and Now pulls the most urgent across all areas. `linked_id`
# ties a todo to a contact/asset so completing it can update that record.
# Titles are synthetic in seed (no PII). See docs/12-todos-and-now.md.
TODOS = {
    "type": "collection",
    "columns": {
        "todo_id": {"type": "String"},
        "area": {"type": "String"},          # see TODO_AREA_ORDER
        # analyzed so Aito can _predict area/action_type from the title's words
        # (the auto-assign suggester, classify.py)
        "title": {"type": "Text", "analyzer": "english"},
        "detail": {"type": "Text", "analyzer": "english", "nullable": True},
        "action_type": {"type": "String", "nullable": True},  # call, email, meeting, ... (see ACTION_TYPES)
        "status": {"type": "String"},        # ready, draft, prog, blocked, done, monitor, on_track
        "priority": {"type": "Int"},         # 1 = highest
        "due_date": {"type": "String", "nullable": True},   # ISO date; empty for ranked areas
        "window": {"type": "String", "nullable": True},     # e.g. fri_1430; with due_date
        "slot": {"type": "String", "nullable": True},        # HH:MM clock time; shown in the calendar
        # operator's drag order within a pipeline list; null until dragged, then
        # the list sorts by it (priority stays the importance tag / predictor
        # feature). Set only via reorder_todos, never from CSV.
        "sort_order": {"type": "Int", "nullable": True},
        # the deal/asset/instance/workstream the action advances …
        "linked_id": {"type": "String", "nullable": True},
        "linked_type": {"type": "String", "nullable": True},  # deal, asset, instance, workstream
        # … and the person it concerns (a contact). company is derived from
        # either link for display, never stored (one source of truth).
        "stakeholder_id": {"type": "String", "nullable": True},
        "prep_status": {"type": "String"},   # prep_needed, ready, in_progress, blocked, n_a
        # outcome label for closed todos: did it slip past its intended
        # completion? null while open. The slip-risk predictor learns from
        # the closed rows; the open worklist (status != done) is what the
        # lenses show. See docs/12-todos-and-now.md.
        "slipped": {"type": "Boolean", "nullable": True},
        # --- work routing, for agent lanes (docs/12) ---
        # WHICH LANE the work belongs to: a repo slug, a surface, or `operator`.
        # An agent filters its queue on this. Free-form slug rather than an enum
        # — which lanes exist is deployment-specific, unlike `area`, which is
        # architectural.
        "role": {"type": "String", "nullable": True},
        # WHICH AGENT INSTANCE is meant to do it, when a role has more than one
        # (`core-a`, `core-b`). Assigned by the operator up front: two agents
        # sharing a role must be given disjoint work, because this instance has
        # no way to make a self-service claim safe — see docs/12 and
        # `_modify`-staleness in log.update_todo's docstring. null = the role's
        # shared queue, which only one agent per role may work.
        "owner": {"type": "String", "nullable": True},
        # row version for optimistic writes (log._write_todo): every update is
        # a `_modify` WHERE todo_id AND rev = <the rev it read>, setting a new
        # rev. A concurrent writer that landed first makes the where match
        # nothing, which the read-back sees, so the loser rebuilds on the fresh
        # row instead of overwriting it. Null until a row's first update.
        "rev": {"type": "String", "nullable": True},
        # the last few revs this row has had, space-separated, newest last. A
        # writer whose read-back sees a *different* rev checks here whether its
        # own write landed and was then built upon (success) or never landed
        # (a lost race: rebuild), so a landed write is never applied twice.
        "revs": {"type": "String", "nullable": True},
        # --- why it waits, what caused it, how it was closed (docs/12) ---
        # words from the lists below, checked in code only (log._check_reasons)
        "waiting_for": {"type": "String", "nullable": True},
        "waiting_on": {"type": "String", "nullable": True},  # the date/event, the ticket id, the question
        "found_by": {"type": "String", "nullable": True},    # set = this is a problem ticket
        "caused_by": {"type": "String", "nullable": True},   # ticket id, repo#number, original, unknown
        "cause": {"type": "String", "nullable": True},
        "closed_as": {"type": "String", "nullable": True},
    },
}

# deals — the sales pipeline (architecture spec §2.1). One row per
# opportunity. Open deals are the current pipeline; closed deals (won/lost)
# are the substrate the close-likelihood / risk predictor learns from. A
# todo can link to a deal (linked_type=deal), so resolving an action can
# advance its deal. Synthetic seed (no PII). See docs/13-deals.md.
DEALS = {
    "type": "collection",
    "columns": {
        "deal_id": {"type": "String"},
        "company": {"type": "String"},
        # first-class link to the company entity (derived: slug of `company`).
        "company_id": {"type": "String", "link": "companies.company_id"},
        "segment": {"type": "String"},        # the offer segment (mirrors contacts.segment)
        "stage": {"type": "String"},          # lead..negotiation, closed_won/lost, parked
        "value_eur": {"type": "Int"},
        "probability": {"type": "Int"},       # 0-100, operator's own estimate
        "champion_present": {"type": "Boolean"},
        "blocker": {"type": "String"},        # none, consultant_lock, timing_mismatch, ...
        "last_touch_date": {"type": "String"},
        "created": {"type": "String"},
        # derived at load: terminal state of the deal, the predictor target.
        # true=closed_won, false=closed_lost, null=still open.
        "won": {"type": "Boolean", "nullable": True},
        # where the deal came from (SOURCES), when its first meeting was, and —
        # once closed_lost — why (DEAL_BLOCKERS: the same vocabulary as
        # `blocker`, which is what stops an OPEN deal now, so stalls and losses
        # count in one set). Nullable: unknown for older deals.
        "source": {"type": "String", "nullable": True},
        "first_meeting_date": {"type": "String", "nullable": True},
        "lost_reason": {"type": "String", "nullable": True},
        # derived at load, for the search view only — see CONTACTS.search_text.
        # Non-nullable (the $text view rejects nullable); adding to a populated
        # instance needs a reload, not create-schema. See CONTACTS + docs/23.
        "search_title": {"type": "Text", "analyzer": "english"},
        "search_text": {"type": "Text", "analyzer": "english"},
    },
}

# deal_events — a deal's path through the stages (docs/34): one row each time
# its stage or blocker changes, written by add_deal / log_deal_update. The
# deals row holds only where a deal IS; this holds how it got there, so "where
# do deals stall, and on what" is a query over rows, not a reading of the
# changelog's prose. App-state, like the changelog: no CSV, starts empty.
DEAL_EVENTS = {
    "type": "collection",
    "columns": {
        "event_id": {"type": "String"},
        "deal_id": {"type": "String", "link": "deals.deal_id"},
        "date": {"type": "String"},                       # ISO date of the change
        "stage": {"type": "String"},                      # the stage it moved INTO
        "prev_stage": {"type": "String", "nullable": True},   # null for a new deal
        "blocker": {"type": "String"},                    # DEAL_BLOCKERS at that moment
        "segment": {"type": "String"},                    # denormalised for slicing
    },
}

EXPERIMENTS = {
    "type": "collection",
    "columns": {
        "experiment_id": {"type": "String"},
        "created": {"type": "String"},
        "area": {"type": "String"},        # AARRR: acquisition/activation/revenue/...
        "type": {"type": "String"},        # landing_page/pricing/onboarding/outreach/...
        "hypothesis": {"type": "Text", "analyzer": "english"},
        "metric": {"type": "String"},      # the one metric being moved
        "baseline": {"type": "Decimal"},   # its value now
        "target": {"type": "Decimal"},     # the value that would validate the bet
        "result": {"type": "Decimal", "nullable": True},   # observed once measured
        "effort": {"type": "String"},      # small/medium/large (the build cost)
        "status": {"type": "String"},      # running/validated/invalidated/...
        "learning": {"type": "Text", "analyzer": "english", "nullable": True},
        "started": {"type": "String"},
        "decided": {"type": "String", "nullable": True},
        # derived at load: the predictor target — did the bet pay off? true if
        # status==validated, false if invalidated, null while running/abandoned.
        "validated": {"type": "Boolean", "nullable": True},
    },
}

# events to attend (conferences, meetups, webinars), each with a go/no-go
# decision: a candidate becomes go or no_go, and a go you actually went to
# becomes attended (with an outcome). Same lifecycle shape as posts.
EVENTS = {
    "type": "collection",
    "columns": {
        "event_id": {"type": "String"},
        "name": {"type": "Text", "analyzer": "english"},
        "type": {"type": "String"},          # conference, meetup, webinar, talk, demo, sponsor, other
        "starts": {"type": "String"},         # ISO date the event happens
        "location": {"type": "String", "nullable": True},   # "online" or a city
        "cost_eur": {"type": "Int", "nullable": True},      # cost to attend (informs go/no-go)
        "status": {"type": "String"},         # candidate, go, no_go, attended
        "decided": {"type": "String", "nullable": True},    # when the go/no-go was made
        "outcome": {"type": "String", "nullable": True},    # worthwhile, neutral, waste (after attending)
        "notes": {"type": "Text", "analyzer": "english", "nullable": True},
        "created": {"type": "String"},
    },
}

# routines — recurring agentic tasks (prepare the week, Monday outreach prep,
# monthly bookkeeping). A routine has a cadence and a `prep` recipe; "preparing"
# it pulls Aito-grounded data and fills a Claude-Desktop prompt (the app
# prepares, Claude runs — rule 1). Due-ness is computed from cadence +
# last_done; no scheduler in the repo. See docs/18-routines.md.
ROUTINES = {
    "type": "collection",
    "columns": {
        "routine_id": {"type": "String"},
        "title": {"type": "Text", "analyzer": "english"},
        "area": {"type": "String"},           # sales/marketing/operations/rnd/experiments
        "cadence": {"type": "String"},        # daily, weekly, monthly
        "weekday": {"type": "String", "nullable": True},     # mon..sun, for weekly
        "day_of_month": {"type": "Int", "nullable": True},   # 1..28, for monthly
        "prep": {"type": "String"},           # prospects, brief, none (the agentic recipe)
        "prompt": {"type": "Text", "analyzer": "english", "nullable": True},  # Claude-Desktop template
        "last_done": {"type": "String", "nullable": True},   # ISO date last ticked
        "active": {"type": "Boolean"},
        "notes": {"type": "Text", "analyzer": "english", "nullable": True},
        "created": {"type": "String"},
    },
}

# The journal (dated rolling-memory diary) was retired into the documents store
# (docs/25, `noted_on` = the diary axis); see .ai/tasks/15 Phase 2d.

# chat_messages — the assistant's conversations, one row per message (docs/16).
# App state, not prediction: stored in Aito so history is durable across
# devices/restarts without a container filesystem. Append/replace per
# conversation via _delete + batch (no full-table rewrite). title/updated are
# denormalized onto each row so listing needs one query.
CHAT_MESSAGES = {
    "type": "collection",
    "columns": {
        "message_id": {"type": "String"},
        "conversation_id": {"type": "String"},
        "seq": {"type": "Int"},                              # order within the conversation
        "role": {"type": "String"},                          # user | assistant
        "content": {"type": "Text", "analyzer": "english"},
        "trace": {"type": "Text", "nullable": True},         # JSON tool-trace (assistant turns)
        "title": {"type": "Text", "analyzer": "english"},    # conversation title (denormalized)
        "updated": {"type": "String"},                       # conversation updated epoch-ms (denormalized; string avoids Int range)
        "created": {"type": "String"},
    },
}

# changelog — an append-only audit of what changed: items created and updated
# (a todo done, a deal won/lost). One row per event. App
# state, so excluded from the CSV load/export machinery. Feeds "what changed"
# and, later, auto-generated notes for the assistant. See docs/22.
CHANGELOG = {
    "type": "collection",
    "columns": {
        "change_id": {"type": "String"},
        "at": {"type": "String"},                             # ISO datetime, UTC
        "entity": {"type": "String"},                         # todo|deal|touch|routine|…
        "entity_id": {"type": "String"},
        "action": {"type": "String"},                         # created|updated|done|archived|won|lost|logged|…
        "summary": {"type": "Text", "analyzer": "english"},   # one human line
        "detail": {"type": "Text", "analyzer": "english", "nullable": True},  # JSON of what changed
    },
}

# documents — the knowledge store (docs/25): the operator's own writing,
# tagged and linked, kept in the tool. A first-class collection (the read-only
# file "Library" it replaces staged files into `search_docs`; documents are
# real rows, so search unions them directly). Writes are row-addressed:
# add_document inserts one row, update/delete change only their own row
# (log._write_row, v2 `_modify`). The full-table rewrite they replaced lost
# edits under concurrent writers (td-20261012114045038839).
DOCUMENTS = {
    "type": "collection",
    "columns": {
        "doc_id": {"type": "String"},
        "title": {"type": "Text", "analyzer": "english"},
        "body": {"type": "Text", "analyzer": "english"},        # markdown
        "kind": {"type": "String"},                             # DOC_KINDS
        "area": {"type": "String", "nullable": True},           # DOCUMENT_AREAS (fixed enum), optional
        # free-form ';'-joined topics — the arbitrary-topic axis `area` can't
        # cover (.ai/tasks/15 Phase 2); mirrors journal.tags' encoding.
        "topics": {"type": "String", "nullable": True},
        # the date the note is ABOUT — the diary / browse-by-day axis (distinct
        # from `created`, the row's write time). Null for a durable note that
        # isn't tied to a day; set for a daily-diary entry (.ai/tasks/15 Phase 2).
        "noted_on": {"type": "String", "nullable": True},
        "company": {"type": "String", "nullable": True},        # display string (kept)
        # first-class link to the company entity (derived: slug of `company`);
        # nullable because a document need not be about a company. So notes hang
        # off the same company node as its contacts/deals/touches (.ai/tasks/15).
        "company_id": {"type": "String", "nullable": True, "link": "companies.company_id"},
        "stakeholder_id": {"type": "String", "nullable": True},  # optional contact link
        "source": {"type": "String", "nullable": True},         # provenance (imported file path)
        "created": {"type": "String"},
        "updated": {"type": "String"},
    },
}

# account facts (docs/39): one short, sourced statement per row, linked to its
# company and optionally a person. Never deleted: a newer fact supersedes it.
FACTS = {
    "type": "collection",
    "columns": {
        "fact_id": {"type": "String"},
        "company": {"type": "String"},                          # display name
        "company_id": {"type": "String", "link": "companies.company_id"},
        "stakeholder_id": {"type": "String", "nullable": True, "link": "contacts.contact_id"},
        "kind": {"type": "String"},                             # FACT_KINDS
        "slot": {"type": "String", "nullable": True},           # FACT_SLOTS[kind]
        "state": {"type": "String", "nullable": True},          # FACT_STATES[kind]
        "statement": {"type": "Text", "analyzer": "english"},   # as written, never generated
        "due": {"type": "String", "nullable": True},            # a commitment's date
        "source_kind": {"type": "String"},                      # FACT_SOURCES
        "source_id": {"type": "String"},
        "valid_from": {"type": "String"},                       # YYYY-MM-DD
        "superseded_by": {"type": "String", "nullable": True},  # null while active
        "author": {"type": "String"},
        "created_at": {"type": "String"},
        # null until a person confirms it with confirm_fact (docs/43 §3);
        # add_fact never sets them, so a writer can't certify its own fact
        "confirmed_by": {"type": "String", "nullable": True},
        "confirmed_at": {"type": "String", "nullable": True},
    },
}

# tech_nodes — the tech tree (docs/45): product and research lines as nodes
# with prerequisites. `requires` is the prerequisite ids, space-separated; ids
# are [a-z0-9-] (techtree.ID) and a String is never tokenised, so an id can't
# split or merge. A collection, so one node is updated by its id (_modify).
TECH_NODES = {
    "type": "collection",
    "columns": {
        "node_id": {"type": "String"},
        "title": {"type": "String"},
        "branch": {"type": "String"},                           # a band of rows
        "era": {"type": "Int"},                                 # 0..len(techtree.ERAS)-1
        "row": {"type": "Int"},
        "status": {"type": "String"},                           # techtree.STATUSES
        "metric": {"type": "String", "nullable": True},         # the short line on the card
        "what": {"type": "Text", "analyzer": "english"},
        "state": {"type": "Text", "analyzer": "english"},
        "next": {"type": "Text", "analyzer": "english"},
        "owner": {"type": "String", "nullable": True},
        "requires": {"type": "String", "nullable": True},
        "doc_id": {"type": "String", "nullable": True},         # the article, a documents row
        "recommendation": {"type": "Text", "analyzer": "english", "nullable": True},  # what to do next
        "reasons": {"type": "Text", "analyzer": "english", "nullable": True},         # why
        "updated_on": {"type": "String"},                       # YYYY-MM-DD
    },
}

# users — the people using the app (docs/27). From a one-person company to a
# small team: the operator plus, e.g., an SDR. `assignee` on contacts/todos/
# deals points here (a plain String, validated on write). Auth is NOT here — the
# app reads the signed-in identity from Entra Easy Auth; this table maps that
# email to a name + role.
USERS = {
    "type": "collection",
    "columns": {
        "user_id": {"type": "String"},
        "name": {"type": "Text", "analyzer": "english"},
        "email": {"type": "String"},        # matches the Easy Auth identity (lowercased)
        "role": {"type": "String"},          # USER_ROLES
        "active": {"type": "Boolean"},
        "created": {"type": "String"},
    },
}

# assignments — who owns which work item (docs/27). A join table, NOT a column
# on contacts/deals/todos: on this v2 build an in-place `_modify` update is
# unreliable and `contacts` can't be rewritten (touches links into it), so
# owning the assignment in its own small collection keeps the big/linked CRM
# tables untouched. It is written by the proven full-rewrite (the table is
# small); "my work" joins it back onto the entities. App-state (env-snapshot
# backed up), so it is outside the CSV seed/export machinery like search_*.
ASSIGNMENTS = {
    "type": "collection",
    "columns": {
        "assignment_id": {"type": "String"},
        "entity": {"type": "String"},       # ASSIGNABLE_ENTITIES
        "entity_id": {"type": "String"},
        "user_id": {"type": "String"},
        "created": {"type": "String"},
    },
}

ASSIGNABLE_ENTITIES = {"contacts", "todos", "deals"}

# tokens — named bearer tokens for the remote MCP (docs/26, docs/28). We store
# only a SHA-256 of the secret (never the plaintext) plus a short prefix for
# display; the secret is shown once at creation and never again. App-state, so
# outside the CSV seed/export machinery — and never in the repo (real secrets).
TOKENS = {
    "type": "collection",
    "columns": {
        "token_id": {"type": "String"},
        "label": {"type": "Text", "analyzer": "english"},
        "token_hash": {"type": "String"},   # sha256 hex of the secret
        "prefix": {"type": "String"},        # first 8 chars, for identification
        "created": {"type": "String"},
        "active": {"type": "Boolean"},
    },
}

# search_items is a v2 union VIEW (not a table) that merges contacts/deals/
# journal/documents behind one searchable `content` column — search.py declares
# and refreshes it (docs/24). No materialised rows to maintain, so it's not in
# TABLES and the `_modify` write bugs never touch it. Documents are a real
# collection now, so the view unions them directly (no staging table).
SEARCH_KINDS = {"doc", "contact", "deal", "fact"}
# a document whose body is shorter is flagged thin (docs/40; Antti, 6.11.2026):
# formatting only, never hidden or re-ranked
THIN_DOC_CHARS = 500

# search_contexts — one row per search served: the query, an optional anchor
# item (the selected item, "more like this"), and where it came from. The
# context half of the impressions loop (docs/23). App state, built at serve time.
SEARCH_CONTEXTS = {
    "type": "collection",
    "columns": {
        "context_id": {"type": "String"},
        "query": {"type": "Text", "analyzer": "english"},
        # plain strings, not links: search_items is rebuilt wholesale (the index),
        # and Aito refuses to drop a table that's linked *into*. The ranking needs
        # only the impression→context link (for the query text), so items stay
        # rebuildable.
        "anchor_item_id": {"type": "String", "nullable": True},
        "source": {"type": "String"},                          # dashboard|assistant|mcp
        "at": {"type": "String"},                              # ISO datetime, UTC
        "company_id": {"type": "String", "nullable": True},  # the account a call-prep search was for (docs/40); not a link
    },
}

# search_impressions — the event/training table: one row per item shown for a
# context, with whether it was clicked (and room for more KPIs). Aito learns the
# ranking from these — `$p(clicked | context, item, match)` — the learning half
# of the loop (docs/23, A+C). Links let the ranking read context_id.query and
# item_id.text. App state; impressions are logged server-side on serve, clicks
# recorded by the dashboard + MCP (the in-app assistant never writes).
SEARCH_IMPRESSIONS = {
    "type": "collection",
    "columns": {
        "impression_id": {"type": "String"},
        # context_id is a plain string, NOT a link: a v2 `_modify` update no-ops
        # on a collection that has a link (engine bug, docs/24), and record_click
        # updates `clicked` in place. So the query is denormalised onto the
        # impression (`query`) — the learned ranking reads it directly, no link
        # needed. search_contexts still keeps the anchor/source record.
        "context_id": {"type": "String"},
        "query": {"type": "Text", "analyzer": "english"},      # denormalised from the context
        "item_id": {"type": "String"},
        "position": {"type": "Int"},                           # 0-based rank when shown
        "clicked": {"type": "Boolean"},
        "at": {"type": "String"},                              # ISO datetime, UTC
        # marks (docs/40): logging only; the ranking still trains on clicked
        "used": {"type": "Boolean", "nullable": True},
        "flagged_wrong": {"type": "Boolean", "nullable": True},
    },
}

# search_vectors — one embedding per search_items row, for semantic / cross-
# lingual retrieval (docs/23). Built (embedded) at *reindex* time by
# search.build_index, NOT in TABLES and NOT on every write — embedding every
# item on each source write would be far too costly for the view-refresh model.
# `$nearest` over `vec` retrieves by cosine; Aito owns the ranking (rule 2). The
# dimension is 1000: text-embedding-3-large's native 3072 is requested down to
# 1000 via the API `dimensions` param (Matryoshka — quality is retained), because
# this Aito build caps a Vector column at 1017 dimensions (probed 2026-08-15;
# 1018 fails "buffer begin"). Changing the model/dim means changing this and
# reindexing.
EMBED_DIM = 1000
SEARCH_VECTORS = {
    "type": "collection",
    "columns": {
        "item_id": {"type": "String"},                         # "kind:source_id"
        "kind": {"type": "String"},                            # SEARCH_KINDS (post-filter)
        "source_id": {"type": "String"},
        "title": {"type": "String"},                           # denormalised, for vector-only hits
        "vec": {"type": "Vector", "dimensions": EMBED_DIM, "similarity": "cosine"},
    },
}

# Creation order matters: touches links to contacts; posts denormalize from
# materials + channels (load those first).
# The front page's profile questions (aito.ai consultative/profile.mjs; plan
# C2, docs/44 decision 2). Fixed sets: a value outside them raises.
CONSULTATIVE_INTERESTS = ("ai", "tech", "usecases")
CONSULTATIVE_DOMAINS = ("accounting", "erp", "ecommerce", "service", "agents", "other")
CONSULTATIVE_STAGES = ("exploring", "building", "need", "partner")
# the intro's events; `skip` is an outcome, not a step further along
INTRO_STEPS = ("shown", "interest", "domain", "skip", "submit")
# in the order a visitor gets through them; `intro_reached` is the furthest
INTRO_PROGRESS = ("shown", "interest", "domain", "submit")

# web_sessions — one row per aito.ai visit, pulled daily from Amplitude
# (docs/35-web-analytics.md). Aggregated to the session: no user ids, device
# ids, IPs or query strings. session_key is per session, pseudonymous.
WEB_SESSIONS = {
    "type": "collection",
    "columns": {
        "session_key": {"type": "String"},
        # HMAC(salt, device_id): one browser (docs/36). Nullable only so
        # create-schema can add it to a live table; every row the pull writes
        # carries it (test_keys_are_salted_hmacs asserts that)
        "visitor_key": {"type": "String", "nullable": True},
        # docs/36 phase 1: every event of the visit as tokens, its mirror for
        # co-occurrence relations, and one flag per preselected KPI.
        # Nullable so create-schema can add them to the live table.
        "events": {"type": "Text", "analyzer": "whitespace", "nullable": True},
        "co_events": {"type": "Text", "analyzer": "whitespace", "nullable": True},
        "kpi_pricing_page": {"type": "Boolean", "nullable": True},
        "kpi_contact_page": {"type": "Boolean", "nullable": True},
        "kpi_login_page": {"type": "Boolean", "nullable": True},
        "kpi_signup": {"type": "Boolean", "nullable": True},
        "kpi_sandbox": {"type": "Boolean", "nullable": True},
        "kpi_data_loaded": {"type": "Boolean", "nullable": True},
        "kpi_first_query": {"type": "Boolean", "nullable": True},
        "kpi_api_keys": {"type": "Boolean", "nullable": True},
        "day": {"type": "String"},                 # YYYY-MM-DD UTC of the session's first event
        "hour": {"type": "Int"},                   # 0-23 UTC
        "weekday": {"type": "String"},
        "week": {"type": "String"},                # ISO YYYY-Www
        "landing_path": {"type": "String"},        # other hosts host-first: ecommerce.aito.ai/cart
        "next_path": {"type": "String", "nullable": True},
        "pages": {"type": "Text", "analyzer": "whitespace"},  # visit order, repeats kept
        "views": {"type": "Int"},
        # what the pages are about, from aito.ai's content map (plan C1, docs/44):
        # whitespace Text, once each in visit order; null before the map was applied
        "items": {"type": "Text", "analyzer": "whitespace", "nullable": True},
        "categories": {"type": "Text", "analyzer": "whitespace", "nullable": True},
        "subcategories": {"type": "Text", "analyzer": "whitespace", "nullable": True},
        "verticals": {"type": "Text", "analyzer": "whitespace", "nullable": True},
        "domains": {"type": "Text", "analyzer": "whitespace", "nullable": True},
        # pages of the visit the map doesn't name (repeats counted); null = not applied
        "unmapped_pages": {"type": "Int", "nullable": True},
        # the visit's answers to the front page's questions (plan C2): its last
        # interests and domain, its last stage, the furthest intro step; null
        # when it never saw them. Never the visitor's own sentence.
        "interests": {"type": "Text", "analyzer": "whitespace", "nullable": True},
        "domain": {"type": "String", "nullable": True},
        "stage": {"type": "String", "nullable": True},
        "intro_reached": {"type": "String", "nullable": True},
        "intro_skipped": {"type": "Boolean", "nullable": True},
        "engaged_seconds": {"type": "Int"},
        "onward_click": {"type": "Boolean"},
        "signup_cta": {"type": "Boolean"},
        "referrer_domain": {"type": "String", "nullable": True},
        "source": {"type": "String"},              # WEB_SESSION_SOURCES
        "utm_source": {"type": "String", "nullable": True},
        "utm_medium": {"type": "String", "nullable": True},
        "utm_campaign": {"type": "String", "nullable": True},
        "device_class": {"type": "String"},        # DEVICE_CLASSES
        "country": {"type": "String"},
        "likely_bot": {"type": "Boolean"},
        # Antti's own visits (aito.ai's internal: true tag, from 18.11.2026);
        # nullable: rows stored before the column have no value (docs/35)
        "likely_internal": {"type": "Boolean", "nullable": True},
        "post_id": {"type": "String", "nullable": True, "link": "posts.post_id"},       # exact
        "candidate_post_id": {"type": "String", "nullable": True, "link": "posts.post_id"},  # referrer_day
        # referrer platform + the post's link_path + MATCH_DAYS (docs/35 tier 2)
        "matched_post_id": {"type": "String", "nullable": True, "link": "posts.post_id"},
        "experiment_id": {"type": "String", "nullable": True, "link": "experiments.experiment_id"},
        "link_basis": {"type": "String", "nullable": True},  # utm_campaign, referrer_day
        "pull_run": {"type": "String"},            # the pull that wrote the row (replace-by-run)
    },
}

# web_visitors (docs/36 phase 2): one row per browser, rebuilt from the human
# web_sessions after each pull (replace-by-run). First touch is the first
# session's context; journeys stay per browser, never joined across an
# account's browsers (Antti, 6.11.2026).
WEB_VISITORS = {
    "type": "collection",
    "columns": {
        "visitor_key": {"type": "String"},      # HMAC(salt, device_id), as on web_sessions
        "first_day": {"type": "String"},
        "last_day": {"type": "String"},
        "sessions": {"type": "Int"},
        "first_source": {"type": "String"},
        "first_referrer_domain": {"type": "String", "nullable": True},
        "first_utm_source": {"type": "String", "nullable": True},
        "first_utm_medium": {"type": "String", "nullable": True},
        "first_utm_campaign": {"type": "String", "nullable": True},
        "first_landing_path": {"type": "String"},
        "first_device_class": {"type": "String"},
        "first_country": {"type": "String"},
        "first_post_id": {"type": "String", "nullable": True, "link": "posts.post_id"},
        # event tokens from the sessions before the first one with any KPI
        "seen_before_first_kpi": {"type": "Text", "analyzer": "whitespace", "nullable": True},
        "kpi_pricing_page": {"type": "Boolean"},
        "kpi_contact_page": {"type": "Boolean"},
        "kpi_login_page": {"type": "Boolean"},
        "kpi_signup": {"type": "Boolean"},
        "kpi_sandbox": {"type": "Boolean"},
        "kpi_data_loaded": {"type": "Boolean"},
        "kpi_first_query": {"type": "Boolean"},
        "kpi_api_keys": {"type": "Boolean"},
        "first_kpi_day_pricing_page": {"type": "String", "nullable": True},
        "first_kpi_day_contact_page": {"type": "String", "nullable": True},
        "first_kpi_day_login_page": {"type": "String", "nullable": True},
        "first_kpi_day_signup": {"type": "String", "nullable": True},
        "first_kpi_day_sandbox": {"type": "String", "nullable": True},
        "first_kpi_day_data_loaded": {"type": "String", "nullable": True},
        "first_kpi_day_first_query": {"type": "String", "nullable": True},
        "first_kpi_day_api_keys": {"type": "String", "nullable": True},
        "pull_run": {"type": "String"},
    },
}


# web_suppressed (docs/36): browsers deleted on request. The pull skips any
# session whose visitor_key is listed, so a deleted visitor never comes back.
WEB_SUPPRESSED = {
    "type": "collection",
    "columns": {
        "visitor_key": {"type": "String"},
        "at": {"type": "String"},             # when it was forgotten (ISO date)
    },
}


# web_steps (docs/37): one row per event of a human visit, in order, as a rep2
# COLLECTION, because Aito's graph features (multi-hop paths, self-links,
# $refs) are rep2-only and a link can't cross rep1/rep2. So the visit's
# arrival is copied on rather than linked to the rep1 web_sessions/posts.
WEB_STEPS = {
    "type": "collection",
    "columns": {
        "step_id": {"type": "String"},           # <session_key>:<n>
        "prev": {"type": "String", "nullable": True, "link": "web_steps.step_id"},
        "token": {"type": "String"},             # page:<page> or an event name (docs/36)
        # what the pages are about, from aito.ai's content map (plan C1, docs/44):
        # whitespace Text, the step's page; null on an event step; null before the map was applied
        "items": {"type": "Text", "analyzer": "whitespace", "nullable": True},
        "categories": {"type": "Text", "analyzer": "whitespace", "nullable": True},
        "subcategories": {"type": "Text", "analyzer": "whitespace", "nullable": True},
        "verticals": {"type": "Text", "analyzer": "whitespace", "nullable": True},
        "domains": {"type": "Text", "analyzer": "whitespace", "nullable": True},
        "n": {"type": "Int"},                    # position in the visit, 0 = landing
        "is_kpi": {"type": "Boolean"},
        "kpi": {"type": "String", "nullable": True},
        "kpi_after_pricing_page": {"type": "Boolean"},
        "kpi_after_contact_page": {"type": "Boolean"},
        "kpi_after_login_page": {"type": "Boolean"},
        "kpi_after_signup": {"type": "Boolean"},
        "kpi_after_sandbox": {"type": "Boolean"},
        "kpi_after_data_loaded": {"type": "Boolean"},
        "kpi_after_first_query": {"type": "Boolean"},
        "kpi_after_api_keys": {"type": "Boolean"},
        "is_exit": {"type": "Boolean"},
        "source": {"type": "String"},
        "utm_campaign": {"type": "String", "nullable": True},
        "referrer_domain": {"type": "String", "nullable": True},
        "post_platform": {"type": "String", "nullable": True},
        "post_id": {"type": "String", "nullable": True},
        "visitor_key": {"type": "String"},
        "day": {"type": "String"},
        "pull_run": {"type": "String"},
    },
}


TABLES = {
    "users": USERS, "assignments": ASSIGNMENTS, "tokens": TOKENS,
    # companies before contacts/deals — it is their `company_id` link target.
    "companies": COMPANIES,
    "contacts": CONTACTS, "touches": TOUCHES, "decisions": DECISIONS,
    "sessions": SESSIONS, "materials": MATERIALS, "channels": CHANNELS,
    "posts": POSTS, "todos": TODOS, "deals": DEALS, "deal_events": DEAL_EVENTS,
    "experiments": EXPERIMENTS,
    "events": EVENTS, "routines": ROUTINES, "documents": DOCUMENTS, "facts": FACTS,
    "tech_nodes": TECH_NODES,
    "chat_messages": CHAT_MESSAGES,
    "changelog": CHANGELOG,
    "search_contexts": SEARCH_CONTEXTS, "search_impressions": SEARCH_IMPRESSIONS,
    "web_sessions": WEB_SESSIONS,
    "web_visitors": WEB_VISITORS,
    "web_suppressed": WEB_SUPPRESSED,
    "web_steps": WEB_STEPS,
}

SEGMENTS = {"accounting", "erp", "ecommerce", "analytics", "consultancy", "other"}
TIERS = {"A", "B", "C"}
LIFECYCLES = {"none", "announced", "shipped", "operating"}
SOURCES = {"warm", "trigger", "cold", "referral"}
WINDOWS = {"0800", "1215", "1600", "other"}
TOUCH_CHANNELS = {"call", "email", "linkedin", "meeting", "sms"}
# the engagement's details (docs/34). Fixed: the KPIs and the import's
# consistency checks read these values ("a call is answered_by", "a linkedin
# touch has a kind"). LANGUAGES is a deployment's own.
DIRECTIONS = {"out", "in"}
ANSWERED_BY = {"person", "voicemail", "switchboard", "gatekeeper", "none"}
LINKEDIN_KINDS = {"connect", "dm", "comment", "post_engagement"}
MEETING_KINDS = {"first", "follow_up", "demo", "technical", "pilot", "negotiation"}
REPLY_SENTIMENTS = {"positive", "neutral", "polite_no", "negative"}
LANGUAGES = {"fi", "en", "sv"}
HOOK_MAX = 120   # a hook is an angle, not a message; longer is a notes field
# an outbound email's features (docs/34 "Email features"): fixed, from the CRO
# lane's 2026 outbound mails; a new value is added here first
EMAIL_CONTEXTS = {"first_touch", "follow_up", "post_meeting", "inbound_reply"}
SUBJECT_STYLES = {"reply_re", "benefit", "question", "personal", "meeting_logistics", "other"}
OPENERS = {"needs_first", "shared_history", "referral_name", "event_reference", "about_us",
           "news_hook", "apology", "other"}
PROOFS = {"none", "customer_case", "number", "screenshot", "demo_link", "benchmark"}
CTAS = {"specific_slots", "open_question", "call_announce", "yes_no", "booking_link", "none"}
LINK_TARGETS = {"demo", "docs", "benchmark", "blog", "github", "site", "pricing", "console",
                "booking", "file"}
PERSONALISATION_MAX = 3
OUTCOMES = {
    "no_answer",
    "callback_requested",
    "conversation",
    "meeting_booked",
    "declined",
    "bounced",
    "reply",
    "no_reply",
}
# web_sessions' own; the sessions table's WEB_SOURCES (below) is a different,
# configurable vocabulary, and sharing the name let it shadow this one
WEB_SESSION_SOURCES = {"organic", "social", "referral", "direct", "paid", "email", "other"}
DEVICE_CLASSES = {"desktop", "mobile", "tablet", "unknown"}
WEB_LINK_BASES = {"utm_campaign", "referrer_day", "referrer_landing"}
WEEKDAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

# The operator's week. These defaults are THIS repository's operator
# (operator-ground-truth.md §1): Thursdays away, Wednesday mornings protected.
# They used to be hardcoded in schedule.py and brief.py, which made one
# person's calendar part of the product. They apply only when no vocabulary
# file is configured; any deployment that brings one starts from an empty week
# and sets its own (docs/32).
#
# Call windows are named by their start time as HHMM; "other" is the catch-all
# bucket for touches outside any window and is always present.
UNAVAILABLE = {    # weekday -> windows the brief must not queue calls into
    "thu": {"windows": "all", "reason": "Thursday — unavailable (Sisua), no calls today"},
    "wed": {"windows": ["0800"],
            "reason": "Wednesday morning — protected (Aito deep work), no calls before noon"},
}
WEEKDAY_NOTES = {  # soft context shown in the brief, never enforced
    "mon": "Monday — historically the weakest call day",
    "tue": "Tuesday — booking day",
    "fri": "Friday — conversation day",
}


def call_windows() -> list[str]:
    """The call windows in time order: WINDOWS without the catch-all."""
    return sorted(w for w in WINDOWS if w != "other")


def window_minutes(window: str) -> int:
    """'1215' -> 735. Call windows are named by their start time."""
    return int(window[:2]) * 60 + int(window[2:])


def window_for(hour: int) -> str:
    """The call window an hour falls in, for a touch that arrives without one
    (an import, docs/34): a window covers the two clock hours from its start
    hour, so 0800 is 08-09, 1215 is 12-13; anything else is "other". This is
    the convention the hand-logged touches follow."""
    for w in call_windows():
        if int(w[:2]) <= hour < int(w[:2]) + 2:
            return w
    return "other"
DECISION_TYPES = {"call_priority", "opener_choice", "followup_timing"}
HUMAN_ACTIONS = {"accepted", "overridden", "ignored"}

# Experiments (the Build-Measure-Learn loop). Areas follow the startup-funnel
# canon (AARRR) so an experiment ties to the funnel metric it means to move.
EXPERIMENT_AREAS = {"acquisition", "activation", "revenue", "retention", "referral"}
EXPERIMENT_TYPES = {"landing_page", "pricing", "onboarding", "outreach", "content", "feature"}
EXPERIMENT_EFFORTS = {"small", "medium", "large"}
# terminal = validated/invalidated/inconclusive (a real verdict); running =
# in flight; abandoned = killed before a verdict (no validated learning).
EXPERIMENT_STATUS = {"running", "validated", "invalidated", "inconclusive", "abandoned"}
EXPERIMENT_TERMINAL = {"validated", "invalidated", "inconclusive"}


# routines enums (recurring agentic tasks)
ROUTINE_CADENCE = {"daily", "weekly", "monthly"}
# the agentic prep recipe; "machine" = a program does it and ticks it (the check
# of the scheduled jobs, docs/21), so the assistant never runs it
ROUTINE_PREP = {"prospects", "brief", "none", "machine"}

# users (docs/27): the operator has the run of the place; an sdr gets the
# read + safe-writes surface once role enforcement lands (parked Phase 2).
USER_ROLES = {"operator", "sdr"}

# documents (docs/25): kind is the top-level split (shareable reference vs
# private thinking); area is the optional, shared taxonomy.
DOC_KINDS = {"docs", "internal"}

# account facts (docs/39): the per-kind vocabulary for slot and state. A kind
# missing from FACT_SLOTS / FACT_STATES takes no value there; a kind present
# requires one.
FACT_KINDS = {"role", "commitment", "decision", "open_question", "contact_info", "hold", "attribute"}
FACT_SOURCES = {"mail", "doc", "call", "touch", "antti"}
FACT_SLOTS = {
    # signer: who signs; not a conflict slot, an account can need two (CRO, docs/42)
    "role": {"champion", "decision_owner", "sponsor", "signer", "other"},
    "commitment": {"ours", "theirs"},
    "open_question": {"ours", "theirs"},     # whose move
    # a standing property of the account, harvested from notes (docs/42; the
    # vocabulary is the CRO's, 6.11.2026). Several per slot are not a conflict.
    # volume..stack are the CRO's technical topics (18.11.2026); tooling and
    # deployment stay, nothing is renamed
    "attribute": {"budget_cycle", "procurement", "billing_model", "tooling", "headcount",
                  "deployment", "pain", "volume", "data_model", "load", "infra", "stack",
                  "other"},
}
FACT_STATES = {
    "commitment": {"sent", "drafted"},
    "contact_info": {"current", "bounced", "invalid"},
    "hold": {"on_hold", "released"},
}
# a hold or its release is recorded only on Antti's word (CRO, PR #75)
HOLD_SOURCE = "antti"
assert set(FACT_SLOTS) <= FACT_KINDS and set(FACT_STATES) <= FACT_KINDS
DOCUMENT_AREAS = {"sales", "marketing", "operations", "rnd"}


# events-to-attend enums (the go/no-go lifecycle)
EVENT_TYPES = {"conference", "meetup", "webinar", "talk", "demo", "sponsor", "other"}
EVENT_STATUS = {"candidate", "go", "no_go", "attended"}
EVENT_TERMINAL = {"no_go", "attended"}      # a settled decision
EVENT_OUTCOMES = {"worthwhile", "neutral", "waste"}  # graded after attending


def experiment_validated(status: str) -> bool | None:
    if status == "validated":
        return True
    if status == "invalidated":
        return False
    return None  # running / inconclusive / abandoned — no clean bit yet


def confidence_bucket(confidence: float) -> str:
    if confidence < 0.4:
        return "low"
    if confidence <= 0.7:
        return "medium"
    return "high"

# sessions enums (website funnel)
WEB_SOURCES = {"organic", "paid_search", "social", "referral", "direct"}
DEVICES = {"desktop", "mobile", "tablet"}
LANDING_PAGES = {"/", "/pricing", "/docs", "/blog", "/demo"}

# deals enums (the sales pipeline)
DEAL_OPEN_STAGES = {"lead", "qualified", "demo", "pilot", "negotiation"}
DEAL_CLOSED_STAGES = {"closed_won", "closed_lost"}
DEAL_STAGES = DEAL_OPEN_STAGES | DEAL_CLOSED_STAGES | {"parked"}
# What stops an open deal now (`blocker`) and why a closed one was lost
# (`lost_reason`): ONE vocabulary, so stalls and losses count together. The
# second line came from the sales lane's review of real stalls (12.10.2026);
# its "timing" and "price" are the existing timing_mismatch and budget.
DEAL_BLOCKERS = {
    "none", "consultant_lock", "timing_mismatch", "demo_readiness",
    "budget", "parked_intent", "no_champion",
    "no_decider", "group_owned", "build_in_house", "no_burning_need", "capacity",
    "competitor", "gone_silent",
}


def deal_won(stage: str) -> bool | None:
    """The predictor target: won/lost/open from the stage."""
    assert stage in DEAL_STAGES, f"unknown deal stage {stage!r}"
    if stage == "closed_won":
        return True
    if stage == "closed_lost":
        return False
    return None  # still open (or parked)


# todos enums (the action source)
# one action table; `area` routes a todo to its view. operations is the
# catch-all for work that doesn't belong to a named area.
TODO_AREAS = {"sales", "marketing", "operations", "rnd", "experiments"}
# the same areas in display order — the ONE place that orders them, so a
# surface cannot drift to a name the instance rejects (it did: "distribution"
# was renamed to "marketing" and board/assistant kept querying the old name,
# which silently returned nothing).
TODO_AREA_ORDER = ("sales", "marketing", "operations", "rnd", "experiments")
assert set(TODO_AREA_ORDER) == TODO_AREAS
TODO_DEFAULT_AREA = "operations"
TODO_STATUS = {"ready", "draft", "prog", "blocked", "done", "monitor", "on_track",
               "review", "archived"}
# "review" = an agent finished and handed the work back for a human check. NOT
# terminal: agent-completed work stays on the worklist until a person closes it,
# so nothing self-certifies as done on work nobody looked at.
# `role` and `owner` are slugs, not enums — which lanes and which agent
# instances exist is deployment-specific. The shape is still validated (rule 3):
# lowercase alphanumerics, dots, dashes, underscores.
SLUG_PATTERN = r"[a-z0-9][a-z0-9._-]*"
# terminal states: excluded from the open worklist and exempt from the open-todo
# invariants. "done" is completed history; "archived" is abandoned (dropped, not
# finished, and — unlike done — it advances nothing). See docs/12.
TERMINAL_STATUSES = {"done", "archived"}
# `review` carries a promise: that a reviewer can check the work without mining
# the whole `detail` for it. The agent brief makes a HANDOFF block mandatory for
# exactly that reason, and on 2026-08-31 only 4 of 83 review items had one — the
# queue had grown to 266,000 characters with no summary layer, which is what made
# it unreviewable. A convention 95% ignore is a wish, so it is now checked.
# R&D only: `review` in the other areas is not the agent-lane handoff.
HANDOFF_MARKER = "=== HANDOFF ==="
HANDOFF_FIELDS = ("CLAIM:", "VERIFY:", "SCOPE:", "RISK:", "PUSHED:")
HANDOFF_AREAS = {"rnd"}


def handoff_problem(area: str, status: str, detail: str | None) -> str | None:
    """Why this row may not enter `review`, or None if it may.

    Checked on the RESULTING row, so one call may set `detail` and `status`
    together. Requires all five fields, not just the marker: a block with the
    header and nothing under it is the gesture, not the summary."""
    if status != "review" or area not in HANDOFF_AREAS:
        return None
    text = detail or ""
    if HANDOFF_MARKER not in text:
        return (f"status='review' needs a {HANDOFF_MARKER} block at the end of `detail` "
                f"(fields: {', '.join(HANDOFF_FIELDS)}). See strategy/v2-agent-brief.md. "
                f"If you cannot write the CLAIM line, the work is not finished.")
    body = text.split(HANDOFF_MARKER, 1)[1]
    missing = [f for f in HANDOFF_FIELDS if f not in body]
    if missing:
        return (f"the {HANDOFF_MARKER} block is missing {', '.join(missing)}. "
                f"All of {', '.join(HANDOFF_FIELDS)} are required — RISK especially: "
                f"the most useful lines in this queue have been the ones admitting "
                f"what was left unanswered.")
    return None


# What a ticket waits for. The agent sets one word; the last two the system works
# out when it reads (todos.waits_for), so they can't be set by hand.
WAITING_FOR = ("operator", "condition", "other_ticket", "other_lane", "test_run", "machine", "unknown")
WAITING_SYSTEM = ("review", "unpicked")
WAITING_NEEDS_ON = {"condition": "a date or an event", "other_ticket": "a ticket id"}
FOUND_BY = ("test", "review", "full_gate", "our_cloud", "customer")
# Sorted by hand over 25 real problems of December 2026 before it was fixed.
CAUSES = ("missed_case", "side_effect", "not_tested_at_scale", "fragile_test",
          "config_or_deploy", "dependency", "unknown")
ARCHIVED_AS = ("overtaken", "duplicate", "dropped")   # "done" is set by completing
PREP_STATUS = {"prep_needed", "ready", "in_progress", "blocked", "n_a"}
LINKED_TYPES = {"contact", "deal", "asset", "instance", "workstream"}
# the kind of action, independent of area (what you physically do). "none" for
# items with no specific verb (a workstream, a standing item).
ACTION_TYPES = {"call", "email", "meeting", "message", "research", "admin",
                "post", "ship", "none"}
# areas whose work is time-driven (calendar lens) vs priority-driven (pipeline)
CALENDAR_AREAS = {"sales", "marketing"}
PIPELINE_AREAS = {"operations", "rnd", "experiments"}
# areas where a due_date is OPTIONAL (allowed, not required): operations work
# often has deadlines (renewals, reports), but plenty is just ongoing. Sales/
# marketing require a date; rnd/experiments forbid one; operations is in
# between — priority-ranked by default, datable when there's a deadline.
DEADLINE_AREAS = {"operations"}

# marketing enums (materials, channels, posts / messaging formula)
POST_ENGAGEMENT = ("reactions", "comments", "reposts", "link_clicks")
MATERIAL_TYPES = {"blog", "whitepaper", "demo", "video", "talk", "thread", "note", "other"}
# a channel rolls up to one of these platforms; the scorer predicts per platform.
PLATFORMS = {"linkedin", "hackernews", "reddit", "blog"}
POST_CHANNELS = PLATFORMS  # back-compat alias (some call sites/tests still say channel)
POST_STATUS = {"planned", "go", "no_go", "posted"}  # the go/no-go lifecycle
TONES = {"narrate", "announce", "explainer", "builder"}
AI_MADE = {"manual", "ai-assisted", "ai"}
POST_FORMATS = {"text", "link", "demo-link", "thread", "show-hn"}
LINK_PLACEMENTS = {"comment", "body", "n_a"}
LANES = {"warm", "cold"}
POST_TOPICS = {
    "agent_inference", "positioning", "product", "customer_proof",
    "oss_tool", "core_product",
}
POST_OUTCOMES = {"flop", "modest", "win"}


def post_length_bucket(length_chars: int) -> str:
    if length_chars < 250:
        return "short"
    if length_chars <= 450:
        return "medium"
    return "long"


def post_won(status: str, outcome: str | None) -> bool | None:
    """The scorer target: a posted post that won. Null while planned/go/no_go
    or before the outcome is measured."""
    if status != "posted" or not outcome:
        return None
    return outcome == "win"

# KPI label definitions: each maps an outcome to a boolean. Deterministic
# relabelings of the outcome enum (data prep, not inference); the rates,
# causes, and levers built on them all come from Aito. analytics.py reads
# these.
GOOD_OUTCOMES = {"conversation", "meeting_booked", "callback_requested"}
NOT_REACHED = {"no_answer", "no_reply", "bounced"}


def kpi_flags(outcome: str) -> dict[str, bool]:
    assert outcome in OUTCOMES, f"unknown outcome {outcome!r}"
    return {
        "good_outcome": outcome in GOOD_OUTCOMES,
        "reached": outcome not in NOT_REACHED,
        "booked": outcome == "meeting_booked",
    }


def contact_funnel_flags(outcomes: list[str]) -> dict[str, bool]:
    """The furthest sales-funnel stage a contact reached, from all of its
    touch outcomes. Monotone by construction (a meeting implies it was
    reached and touched). Empty list = an untouched contact."""
    flags = [kpi_flags(o) for o in outcomes]  # kpi_flags asserts each outcome
    return {
        "ever_touched": len(outcomes) > 0,
        "ever_reached": any(f["reached"] for f in flags),
        "ever_conversation": any(f["good_outcome"] for f in flags),
        "ever_meeting": any(f["booked"] for f in flags),
    }


# ---- deployment vocabulary (docs/32) -------------------------------------
#
# Everything above is this repository's own business written down. Another
# company's customers are not segmented into {accounting, erp, ecommerce,
# analytics, consultancy}, and their losses are not blocked by
# `consultant_lock`. Rule 3 makes every one of those a hard gate, so without
# this their first CSV row raises and the product is unusable on their data.
#
# The gate stays strict — it is the vocabulary that moves. Point
# COMPANY_AI_VOCABULARY at a JSON file naming the sets you want replaced:
#
#     {"SEGMENTS": ["public", "retail", "industry"], "TIERS": ["1", "2"]}
#
# Only the sets listed in OVERRIDABLE may be replaced. The rest are STRUCTURAL:
# code branches on their values (a deal is `won` because its stage is
# "closed_won"; the views are keyed on todo areas), so replacing them would not
# configure the product, it would break it. Naming one of those — or a set that does not exist — raises, rather
# than being quietly ignored and leaving an operator to wonder why their
# vocabulary did not take.
# The contact roles that make an account's `technical_contact` fact true — the
# fact the knowledge graph's headline card conditions on. Job titles are the
# most local vocabulary there is ("CTO" here, "IT-johtaja" or "Head of
# Technology" elsewhere), so it is a deployment's to set.
TECHNICAL_ROLES = {"CTO"}

OVERRIDABLE = {
    # who you sell to, and how you grade them
    "SEGMENTS", "TIERS", "SOURCES", "LIFECYCLES", "TECHNICAL_ROLES",
    # how you reach them, and why deals stall
    "TOUCH_CHANNELS", "DEAL_BLOCKERS", "LANGUAGES",
    # what you publish, and where
    "MATERIAL_TYPES", "PLATFORMS", "TONES", "POST_FORMATS", "POST_TOPICS",
    # the rest of the descriptive vocabulary
    "DECISION_TYPES", "EVENT_TYPES", "WEB_SOURCES", "DEVICES", "LANDING_PAGES",
    # the operator's call windows (HHMM start times; "other" is added for you)
    "WINDOWS",
}
# structured, not sets: validated separately below
OVERRIDABLE_SCHEDULE = {"UNAVAILABLE", "WEEKDAY_NOTES"}


def default_platform() -> str:
    """The platform a surface scores when the caller names none. Derived, because
    a deployment may not publish to LinkedIn at all; stable, so snapshots do not
    wobble between runs."""
    return "linkedin" if "linkedin" in PLATFORMS else sorted(PLATFORMS)[0]


def _apply_vocabulary() -> None:
    import json
    import os
    from pathlib import Path

    path = (os.environ.get("COMPANY_AI_VOCABULARY") or "").strip()
    if not path:
        return
    file = Path(path)
    assert file.is_file(), f"COMPANY_AI_VOCABULARY={path!r} is not a file"
    try:
        spec = json.loads(file.read_text())
    except json.JSONDecodeError as e:
        raise AssertionError(f"{path} is not valid JSON: {e}") from e
    assert isinstance(spec, dict), f"{path} must be a JSON object of SET -> [values]"

    g = globals()
    schedule = {k: spec.pop(k) for k in list(spec) if k in OVERRIDABLE_SCHEDULE}
    for name, values in spec.items():
        assert name in OVERRIDABLE, (
            f"{path}: {name!r} cannot be overridden. "
            f"Overridable: {', '.join(sorted(OVERRIDABLE))}"
            + ("" if name in g else f" ({name!r} is not a vocabulary set at all)"))
        assert isinstance(values, list) and values and all(
            isinstance(v, str) and v.strip() for v in values), \
            f"{path}: {name} must be a non-empty list of non-empty strings"
        g[name] = set(values)

    # PLATFORMS has an alias some call sites still use; keep them the same set.
    g["POST_CHANNELS"] = g["PLATFORMS"]

    # windows are times: the brief picks one by the clock, so a name that is not
    # an HHMM start time would break it, not configure it.
    import re
    g["WINDOWS"] = set(g["WINDOWS"]) | {"other"}
    assert g["WINDOWS"] - {"other"}, \
        f"{path}: WINDOWS needs at least one call window; 'other' is only the catch-all"
    for w in g["WINDOWS"] - {"other"}:
        assert re.fullmatch(r"([01]\d|2[0-3])[0-5]\d", w), \
            f"{path}: WINDOWS entry {w!r} must be a start time as HHMM, e.g. '0830'"

    # The operator's week is PERSONAL — the defaults are this repository's own
    # operator ("Thursday — unavailable (Sisua)"). A deployment that brings a
    # vocabulary file is someone else, so it starts from no blocked days and no
    # notes unless it says otherwise. Inheriting ours was not a cosmetic slip: a
    # company that only renamed its segments had its Thursday call queue
    # suppressed by our calendar.
    g["UNAVAILABLE"], g["WEEKDAY_NOTES"] = {}, {}
    # the schedule, after WINDOWS so its references can be checked
    if "UNAVAILABLE" in schedule:
        rules = schedule["UNAVAILABLE"]
        assert isinstance(rules, dict), f"{path}: UNAVAILABLE must map weekday -> rule"
        for day, rule in rules.items():
            assert day in WEEKDAYS, f"{path}: UNAVAILABLE weekday {day!r} is not one of {WEEKDAYS}"
            assert isinstance(rule, dict) and isinstance(rule.get("reason"), str) \
                and rule["reason"].strip(), \
                f"{path}: UNAVAILABLE.{day} needs a non-empty 'reason'"
            wins = rule.get("windows")
            assert wins == "all" or (isinstance(wins, list) and wins and
                                     all(w in g["WINDOWS"] - {"other"} for w in wins)), \
                (f"{path}: UNAVAILABLE.{day}.windows must be \"all\" or a list of your "
                 f"call windows {sorted(g['WINDOWS'] - {'other'})}")
        g["UNAVAILABLE"] = rules
    if "WEEKDAY_NOTES" in schedule:
        notes = schedule["WEEKDAY_NOTES"]
        assert isinstance(notes, dict) and all(
            d in WEEKDAYS and isinstance(n, str) for d, n in notes.items()), \
            f"{path}: WEEKDAY_NOTES must map weekday -> text"
        g["WEEKDAY_NOTES"] = notes


_apply_vocabulary()
