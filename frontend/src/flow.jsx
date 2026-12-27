// The R&D flow, a tab on the R&D page (docs/46): one read-only screen. Every number comes from
// /api/flow; this file only words and lays them out.
import React, { useState } from "react";
import { api } from "./api.js";
import { Block, ErrorBox, Loading, useAsync } from "./primitives.jsx";

const WORDS = {
  operator: "the operator", other_ticket: "another ticket", other_lane: "another lane",
  test_run: "a running test", machine: "a machine", condition: "a date or event",
  unpicked: "not picked up", prog: "in work",
};
const word = (w) => WORDS[w] || w.replaceAll("_", " ");

export function howLong(hours) {
  if (hours == null) return "?";
  if (hours < 1) return "< 1 h";
  return hours < 48 ? `${Math.round(hours)} h` : `${Math.round(hours / 24)} d`;
}

// A row; a click shows the ticket's own text under it.
function Ticket({ t }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState(null);
  const toggle = () => {
    setOpen(!open);
    if (!open && text == null) {
      api.todo(t.todo_id).then((r) => setText(r.detail || "No text on this ticket."))
        .catch((e) => setText(`Could not read the ticket: ${e.message}`));
    }
  };
  const ask = "question" in t ? t.question : t.waiting_on;
  return (
    <li className="flow-ticket">
      <button onClick={toggle} aria-expanded={open}>
        <span className="flow-time">{howLong(t.hours)}</span>
        <span className="flow-text">
          <b>{t.title}</b>
          {ask && <span className="flow-ask">{ask}</span>}
          {t.asks && <span className="flow-from">{t.asks}</span>}
        </span>
      </button>
      {open && <pre className="flow-detail">{text ?? "Reading the ticket…"}</pre>}
    </li>
  );
}

function Tickets({ group }) {
  const more = group.count - group.tickets.length;
  return (
    <>
      <ul className="flow-list">{group.tickets.map((t) => <Ticket key={t.todo_id} t={t} />)}</ul>
      {more > 0 && <p className="flow-note">{more} more</p>}
    </>
  );
}

export function Flow() {
  const { data: d, err, loading } = useAsync(() => api.flow("rnd"), []);
  const [picked, setPicked] = useState(null);
  if (loading) return <Loading />;
  if (err) return <ErrorBox msg={err} />;
  const { operator, reasons, problems: p, speed: s } = d;
  const top = Math.max(1, ...reasons.map((r) => r.count));
  return (
    <div className="flow">
      <p className="flow-note">
        {d.log_complete_from
          ? `Status history is complete from ${d.log_complete_from}.`
          : "Status history isn't complete yet: sessions on older code leave gaps, so times are rough."}
      </p>
      <Block title={`Waits for the operator (${operator.count})`} note="longest first">
        {operator.count ? <Tickets group={operator} /> : <p className="flow-note">Nothing waits for the operator.</p>}
      </Block>
      <div className="flow-cols">
        <Block title="Where work waits" note="tickets, and the longest wait">
          {reasons.map((r) => (
            <div key={r.reason}>
              <button className="flow-reason" aria-expanded={picked === r.reason}
                      onClick={() => setPicked(picked === r.reason ? null : r.reason)}>
                <span className="flow-name">{word(r.reason)}</span>
                <span className="flow-bar"><span style={{ width: `${(100 * r.count) / top}%` }} /></span>
                <span className="flow-num">{r.count}</span>
                <span className="flow-old">oldest {howLong(r.oldest_hours)}</span>
              </button>
              {picked === r.reason && <Tickets group={r} />}
            </div>
          ))}
          {!reasons.length && <p className="flow-note">Nothing waits.</p>}
        </Block>
        <div>
          <Block title="Problems by cause" note={`${p.total} filed in ${p.days} days`}>
            {p.few && <p className="flow-note">Too few to read a pattern.</p>}
            {[["Cause", p.causes], ["Came from", p.origins]].map(([label, items]) => items.length > 0 && (
              <dl key={label} className="flow-facts" aria-label={label}>
                {items.map((c) => <div key={c.name}><dt>{word(c.name)}</dt><dd>{c.count} of {p.total}</dd></div>)}
              </dl>
            ))}
            {p.undated > 0 && <p className="flow-note">{p.undated} more have no filing date in the log.</p>}
          </Block>
          <Block title="Speed" note={`last ${s.days} days`}>
            <dl className="flow-facts" aria-label="Speed">
              <div><dt>tickets closed</dt><dd>{s.closed}</dd></div>
              <div><dt>problems that reached our cloud or a customer</dt><dd>{s.reached}</dd></div>
              {s.medians.map((m) => (
                <div key={m.status}><dt>median time {m.status === "prog" ? "in work" : `in ${m.status}`}</dt>
                  <dd>{m.n ? `${howLong(m.median_hours)} (${m.n})` : "none"}</dd></div>
              ))}
            </dl>
            {s.closed_without_time > 0 &&
              <p className="flow-note">Left out: {s.closed_without_time} closed tickets with no closing time in the log.</p>}
          </Block>
        </div>
      </div>
      <p className="flow-note">Not measured: pull request approval (reviews are comments, not approvals) and machine queues.</p>
    </div>
  );
}
