"""Email features on touches (docs/34 "Email features", PR #110, approved
21.12.2026).

An outbound email's features (opener, CTA, proof, personalisation, ...) and
what came of it (replied, a meeting within 30 days) sit on its `touches` row,
so "which opener gets replies" is one _relate over touches. Proves, on the
seed with invented rows:
  - an import with the email columns stores them typed, and re-importing it
    changes nothing;
  - a mail matching a hand-logged touch carries that touch's id and updates it
    in place, never a second row;
  - every bad value is refused with its line, and nothing is written;
  - a file with the older header still imports;
  - the outcome labels are never read as drivers of each other;
  - log_touch takes the same fields, and a 0 stays 0 (not "not recorded").
Requires a running Aito instance."""

import json
from datetime import datetime

import booktest as bt

from book.test_engagements import _client, _seed, _tmp, _untouched_contact, _write
from company_ai import engagements, log, relations

OUTCOME_LABELS = ("replied", "meeting_30d", "reply_latency_h", "followups_before_reply")
SHOWN = ("touch_id", "outcome", "email_context", "opener", "cta", "proof", "subject_style",
         "value_prop", "personalisation", "words", "link_targets", "phone_in_mail",
         "replied", "meeting_30d", "reply_latency_h", "followups_before_reply")


def _contacts(client, n: int) -> list[str]:
    touched = {t["contact_id"] for t in engagements._all(client, "touches")}
    return sorted(c["contact_id"] for c in engagements._all(client, "contacts")
                  if c["contact_id"] not in touched)[:n]


def _mail(touch_id: str, contact: str, ts: str, **kw) -> dict:
    """One outbound email row in the import's shape (invented values)."""
    return {"touch_id": touch_id, "contact_id": contact, "ts": ts, "channel": "email",
            "direction": "out", "outcome": "no_reply", "source": "cold", "language": "fi",
            "gmail_thread_id": f"th-{touch_id}", "email_context": "first_touch",
            "subject_style": "question", "opener": "needs_first", "value_prop": "true",
            "proof": "none", "cta": "open_question", "personalisation": "1", "words": "120",
            "paragraphs": "4", "links": "1", "link_targets": "demo", "images_inline": "0",
            "attachments": "0", "slots_offered": "0", "touch_no_in_thread": "1",
            "phone_in_mail": "false", "first_touch_to_person": "true",
            "replied": "false", "meeting_30d": "false", **kw}


def _eight(cs: list[str]) -> list[dict]:
    a, b, c = cs
    return [
        _mail("gm-e1", a, "2026-03-02T09:10:00"),
        _mail("gm-e2", a, "2026-03-09T09:20:00", email_context="follow_up", opener="apology",
              touch_no_in_thread="2", first_touch_to_person="false", outcome="reply",
              replied="true", reply_latency_h="5.5", followups_before_reply="1"),
        _mail("gm-e3", b, "2026-03-03T13:00:00", opener="event_reference", event="slush",
              source="warm", cta="specific_slots", slots_offered="2",
              outcome="meeting_booked", replied="true", meeting_30d="true",
              reply_latency_h="20", followups_before_reply="0"),
        _mail("gm-e4", b, "2026-03-20T10:00:00", email_context="post_meeting", source="warm",
              opener="shared_history", proof="customer_case number", personalisation="3",
              link_targets="demo docs", links="2"),
        _mail("gm-e5", c, "2026-04-01T08:30:00", opener="about_us", value_prop="false",
              personalisation="0", cta="none", proof="none", link_targets="", links="0"),
        # a meeting within 30 days without a reply to this mail (it came another way)
        _mail("gm-e6", c, "2026-04-08T08:30:00", email_context="follow_up", opener="other",
              subject_style="reply_re", touch_no_in_thread="2", first_touch_to_person="false",
              meeting_30d="true", followups_before_reply="1"),
        _mail("gm-e7", c, "2026-04-15T08:30:00", email_context="follow_up", opener="news_hook",
              subject_style="reply_re", touch_no_in_thread="3", first_touch_to_person="false",
              phone_in_mail="true", cta="call_announce"),
        _mail("gm-e8", a, "2026-04-20T14:45:00", email_context="follow_up", opener="referral_name",
              cta="booking_link", link_targets="booking", proof="benchmark",
              outcome="reply", replied="true", reply_latency_h="48", followups_before_reply="2"),
    ]


def _show(t: bt.TestCaseRun, rows: list[dict]) -> None:
    for r in sorted(rows, key=lambda r: r["touch_id"]):
        t.tln("  " + json.dumps({k: r.get(k) for k in SHOWN}, sort_keys=False))


def test_an_import_stores_the_email_features_typed(t: bt.TestCaseRun) -> None:
    client = _client()
    _seed(client)
    path = _write(_tmp("mails.csv"), _eight(_contacts(client, 3)))
    plan = engagements.import_csv(client, path)
    t.h1("Dry run")
    t.tln(engagements.render_plan(plan))
    assert not plan["problems"] and len(plan["new"]) == 8 and not plan["applied"]
    assert not client.query({"from": "touches", "where": {"touch_id": "gm-e1"}})["hits"]

    plan = engagements.import_csv(client, path, apply=True)
    assert plan["applied"]
    rows = [r for r in client.query({"from": "touches", "where": {"channel": "email"},
                                     "limit": 1000})["hits"] if r["touch_id"].startswith("gm-e")]
    t.h1("Stored")
    _show(t, rows)
    by = {r["touch_id"]: r for r in rows}
    assert by["gm-e5"]["personalisation"] == 0 and by["gm-e5"]["value_prop"] is False
    assert by["gm-e4"]["proof"] == "customer_case number" and by["gm-e4"]["link_targets"] == "demo docs"
    assert by["gm-e3"]["meeting_30d"] is True and by["gm-e3"]["reply_latency_h"] == 20
    assert by["gm-e3"]["event"] == "slush"
    assert by["gm-e1"].get("reply_latency_h") is None, "no reply, no latency"
    assert by["gm-e2"]["reply_latency_h"] == 5.5, "hours are fractional"
    assert by["gm-e6"]["meeting_30d"] is True and by["gm-e6"]["replied"] is False

    again = engagements.import_csv(client, path, apply=True)
    t.h1("Re-imported")
    t.tln(f"  new {len(again['new'])}, changed {len(again['changed'])}, unchanged {len(again['unchanged'])}")
    assert len(again["unchanged"]) == 8 and not again["new"] and not again["changed"]


def test_a_matched_hand_logged_touch_is_updated_not_duplicated(t: bt.TestCaseRun) -> None:
    client = _client()
    _seed(client)
    cid = _untouched_contact(client)["contact_id"]
    hand = log.log_touch(client, cid, "email", None, "no_reply", ts=datetime(2026, 5, 4, 9, 30),
                         direction="out", gmail_thread_id="th-hand")
    before = client.count("touches")
    t.h1("A hand-logged email")
    t.tln(f"  {hand['touch_id']}: opener={hand.get('opener')}")
    row = _mail(hand["touch_id"], cid, "2026-05-04T09:30:00", gmail_thread_id="th-hand",
                opener="shared_history")
    plan = engagements.import_csv(client, _write(_tmp("match.csv"), [row]), apply=True)
    t.h1("The mail carries the hand-logged touch's id")
    t.tln(engagements.render_plan(plan))
    assert len(plan["changed"]) == 1 and not plan["new"]
    assert client.count("touches") == before, "a second row was written"
    after = client.query({"from": "touches", "where": {"touch_id": hand["touch_id"]}})["hits"][0]
    t.tln(f"  after: opener={after['opener']}, cta={after['cta']}, replied={after['replied']}")
    assert after["opener"] == "shared_history"


def test_every_bad_email_value_is_refused(t: bt.TestCaseRun) -> None:
    client = _client()
    _seed(client)
    cid = _contacts(client, 1)[0]
    before = client.count("touches")
    bad = [
        _mail("x1", cid, "2026-06-01T09:00:00", channel="call", outcome="no_answer",
              gmail_thread_id=""),                                   # an email feature on a call
        _mail("x2", cid, "2026-06-01T10:00:00", opener="flattery"),  # unknown opener
        _mail("x3", cid, "2026-06-01T11:00:00", personalisation="4"),
        _mail("x4", cid, "2026-06-01T12:00:00", replied="true"),     # outcome says no_reply
        _mail("x5", cid, "2026-06-01T13:00:00", reply_latency_h="3"),  # latency without a reply
        _mail("x6", cid, "2026-06-01T14:00:00", value_prop="maybe"),
        _mail("x7", cid, "2026-06-01T15:00:00", link_targets="demo case"),
        _mail("x8", cid, "2026-06-01T16:00:00", proof="none testimonial"),
        _mail("x9", cid, "2026-06-01T17:00:00", words="many"),
        _mail("xa", cid, "2026-06-01T18:00:00", email_context="newsletter"),
        _mail("xb", cid, "2026-06-01T19:00:00", event="slush helsinki"),
        _mail("xc", cid, "2026-06-01T20:00:00", direction="in", outcome="reply",
              reply_sentiment="neutral", replied="true"),               # labels on an inbound mail
        _mail("xd", cid, "2026-06-01T21:00:00", direction=""),            # labels, no direction
        _mail("xe", cid, "2026-06-01T22:00:00", outcome="reply", replied="true",
              reply_latency_h="soon"),
        _mail("xf", cid, "2026-06-01T23:00:00", outcome="reply", replied="true",
              reply_latency_h="inf"),                                 # not finite: not JSON
        _mail("ok", cid, "2026-06-02T09:00:00"),
    ]
    plan = engagements.import_csv(client, _write(_tmp("bad.csv"), bad), apply=True)
    t.h1("The report")
    t.tln(engagements.render_plan(plan))
    # a blank direction is not "inbound": the message says what the row holds (#111 follow-up)
    xd = [m for line, m in plan["problems"] if line == 14]
    assert xd and "direction ''" in xd[0] and "inbound" not in xd[0], xd
    refused = {line for line, _ in plan["problems"]}
    assert refused == set(range(2, 17)) and not plan["applied"], refused   # every bad row, not "ok"
    assert client.count("touches") == before, "a refused import wrote rows"


def test_a_file_with_the_older_header_still_imports(t: bt.TestCaseRun) -> None:
    client = _client()
    _seed(client)
    cid = _contacts(client, 1)[0]
    path = _tmp("legacy.csv")
    with open(path, "w", newline="", encoding="utf-8") as f:
        f.write(",".join(engagements.LEGACY_IMPORT_COLUMNS) + "\n")
        row = {"touch_id": "legacy-1", "contact_id": cid, "ts": "2026-06-03T09:00:00",
               "channel": "call", "direction": "out", "outcome": "no_answer"}
        f.write(",".join(row.get(c, "") for c in engagements.LEGACY_IMPORT_COLUMNS) + "\n")
    plan = engagements.import_csv(client, path)
    t.h1("The docs/34 header from before the email features")
    t.tln(engagements.render_plan(plan))
    assert not plan["problems"] and len(plan["new"]) == 1


def test_the_outcome_labels_are_never_drivers(t: bt.TestCaseRun) -> None:
    client = _client()
    _seed(client)
    engagements.import_csv(client, _write(_tmp("mails.csv"), _eight(_contacts(client, 3))), apply=True)
    t.h1("What a relation over replied leaves out")
    for label in OUTCOME_LABELS[:2]:
        out = set(relations.excluded_fields("touches", label))
        t.tln(f"  {label}: excludes {sorted(out & {*OUTCOME_LABELS, 'outcome', 'booked', 'reply_sentiment'})}")
        assert {*OUTCOME_LABELS, "outcome", "booked", "reply_sentiment"} <= out
    t.h1("Which opener goes with a reply: one _relate")
    rel = relations.relate(client, "touches", {"replied": True}, where={"channel": "email"},
                           keep=["proof", "link_targets"], top_n=100)
    fields = {r["field"] for r in rel["relations"]}
    for r in rel["relations"]:
        if r["field"] in ("opener", "cta", "proof"):
            t.tln(f"  {r['field']}={r['value']}: {r['rows_with']} mails, rate {r['rate_with']}, thin {r['thin']}")
    assert not fields & {*OUTCOME_LABELS, "outcome", "good_outcome", "reached", "booked"}
    assert all(r["thin"] for r in rel["relations"]), "8 mails: every relation is thin"


def test_log_touch_takes_the_email_fields(t: bt.TestCaseRun) -> None:
    client = _client()
    _seed(client)
    cid = _contacts(client, 1)[0]
    row = log.log_touch(client, cid, "email", None, "no_reply", ts=datetime(2026, 6, 5, 10, 15),
                        direction="out", email_context="first_touch", opener="news_hook",
                        cta="yes_no", proof="number", personalisation=0, words=80,
                        value_prop=True, phone_in_mail=False, replied=False)
    t.h1("An outbound email logged with its features")
    t.tln("  " + json.dumps({k: row.get(k) for k in SHOWN}))
    assert row["personalisation"] == 0 and row["value_prop"] is True and row["phone_in_mail"] is False
    try:
        log.log_touch(client, cid, "call", None, "no_answer", opener="news_hook")
    except AssertionError as e:
        t.tln(f"\nan email feature on a call is refused: {str(e).split(';')[0]}")
    else:
        raise AssertionError("opener on a call was accepted")


def test_email_only_fills_an_existing_touch_and_keeps_its_hand_logged_fields(t: bt.TestCaseRun) -> None:
    """CRO, 21.12: 141 of the real mails are touches already held, some logged
    by hand with notes, a hook and a next action. In email-only mode a row for
    a touch already held writes only the email columns; the rest stays as it
    was. Its labels are checked against the STORED outcome. A new touch_id in
    the same file is inserted whole."""
    client = _client()
    _seed(client)
    a, b = _contacts(client, 2)
    hand = log.log_touch(client, a, "email", None, "reply", ts=datetime(2026, 5, 6, 9, 0),
                         direction="out", gmail_thread_id="th-h2", hook="their ERP move",
                         notes="asked for pricing", next_action="send pricing",
                         next_action_due="2026-05-08", source="warm")
    other = log.log_touch(client, b, "email", None, "no_reply", ts=datetime(2026, 5, 7, 9, 0),
                          direction="out", notes="no answer yet")
    before = client.count("touches")
    rows = [
        # the CRO's file has its own idea of the legacy fields: blank notes, another hook
        _mail(hand["touch_id"], a, "2026-05-06T09:00:00", gmail_thread_id="th-h2",
              outcome="reply", replied="true", reply_latency_h="3", opener="news_hook",
              source="cold", hook="", notes=""),
        _mail("gm-new1", b, "2026-05-10T09:00:00"),
    ]
    path = _write(_tmp("email-only.csv"), rows)
    plan = engagements.import_csv(client, path, apply=True, email_only=True)
    t.h1("Email-only: a held touch gets its email columns, nothing else")
    t.tln(engagements.render_plan(plan))
    assert not plan["problems"] and len(plan["new"]) == 1 and len(plan["changed"]) == 1
    changed = set(plan["changed"][0][1])
    assert changed <= set(engagements.loaders.EMAIL_COLUMNS), changed - set(engagements.loaders.EMAIL_COLUMNS)
    after = client.query({"from": "touches", "where": {"touch_id": hand["touch_id"]}})["hits"][0]
    kept = {k: after.get(k) for k in ("hook", "notes", "next_action", "next_action_due", "source", "outcome")}
    t.tln(f"  kept: {json.dumps(kept)}")
    t.tln(f"  filled: opener={after['opener']}, replied={after['replied']}, reply_latency_h={after['reply_latency_h']}")
    assert kept == {"hook": "their ERP move", "notes": "asked for pricing", "next_action": "send pricing",
                    "next_action_due": "2026-05-08", "source": "warm", "outcome": "reply"}
    assert client.count("touches") == before + 1

    t.h1("A label that contradicts the STORED outcome is refused")
    bad = _write(_tmp("email-only-bad.csv"), [
        _mail(other["touch_id"], b, "2026-05-07T09:00:00", outcome="reply", replied="true")])
    plan = engagements.import_csv(client, bad, apply=True, email_only=True)
    t.tln(engagements.render_plan(plan))
    assert plan["problems"] and not plan["applied"]
    assert "stored outcome" in plan["problems"][0][1]


def test_an_old_header_reimport_keeps_the_features_and_cannot_move_the_outcome(t: bt.TestCaseRun) -> None:
    """CPO review of #111: a file with the older header over a touch that has
    email features leaves them as they are, and may not change the outcome
    they were checked against (that would leave replied=true on a no_reply)."""
    client = _client()
    _seed(client)
    cid = _contacts(client, 1)[0]
    mail = _mail("gm-k1", cid, "2026-07-01T09:00:00", outcome="reply", replied="true",
                 reply_latency_h="2.5", opener="news_hook", notes="first version")
    engagements.import_csv(client, _write(_tmp("k1.csv"), [mail]), apply=True)

    def legacy(path, **kw):
        row = {**{c: mail.get(c, "") for c in engagements.LEGACY_IMPORT_COLUMNS}, **kw}
        with open(path, "w", newline="", encoding="utf-8") as f:
            f.write(",".join(engagements.LEGACY_IMPORT_COLUMNS) + "\n")
            f.write(",".join(row[c] for c in engagements.LEGACY_IMPORT_COLUMNS) + "\n")
        return path

    plan = engagements.import_csv(client, legacy(_tmp("k2.csv"), notes="second version"), apply=True)
    t.h1("The older header, a new note: the note changes, the features stay")
    t.tln(engagements.render_plan(plan))
    assert [sorted(d) for _, d in plan["changed"]] == [["notes"]]
    after = client.query({"from": "touches", "where": {"touch_id": "gm-k1"}})["hits"][0]
    t.tln(f"  notes={after['notes']}, opener={after['opener']}, replied={after['replied']}, "
          f"reply_latency_h={after['reply_latency_h']}")
    assert (after["opener"], after["replied"], after["reply_latency_h"]) == ("news_hook", True, 2.5)

    plan = engagements.import_csv(client, legacy(_tmp("k3.csv"), outcome="no_reply"), apply=True)
    t.h1("The older header may not move the outcome under the labels")
    t.tln(engagements.render_plan(plan))
    assert plan["problems"] and not plan["applied"]
    assert client.query({"from": "touches", "where": {"touch_id": "gm-k1"}})["hits"][0]["outcome"] == "reply"
