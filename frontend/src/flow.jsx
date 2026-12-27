// The R&D flow, a tab on the R&D page (docs/46): one read-only screen. Every number comes from
// /api/flow; this file only words and lays them out.
import React, { useState } from "react";
import { api } from "./api.js";
import { Block, ErrorBox, Loading, useAsync } from "./primitives.jsx";

const WORDS = {
  operator: "the operator", other_ticket: "another ticket", other_lane: "another lane",
  test_run: "a running test", machine: "a machine", condition: "a date or event",
  unpicked: "not picked up", prog: "in work", in_work: "in work", review: "waits for review",
  queued: "in an agent's queue",
};
const STAGES = { taken: "Taken, not completed", assigned: "Assigned, not started", review: "In review", not_taken: "Not taken" };
const word = (w) => WORDS[w] || w.replaceAll("_", " ");

export function howLong(hours) {
  if (hours == null) return "?";
  if (hours < 1) return "< 1 h";
  return hours < 48 ? `${Math.round(hours)} h` : `${Math.round(hours / 24)} d`;
}

// A measured duration: finer than howLong, which words a wait.
export function took(hours) {
  if (hours == null) return "–";
  if (hours < 1) return `${Math.round(hours * 60)} min`;
  if (hours < 10) return `${Math.round(hours * 10) / 10} h`;
  return hours < 48 ? `${Math.round(hours)} h` : `${Math.round((hours / 24) * 10) / 10} d`;
}

const day = (iso) => new Date(iso + "T00:00:00").toLocaleDateString("en-GB", { day: "numeric", month: "short" });

// The key figure (docs/46): from an agent taking a ticket to completing it.
function Lead({ lead: l, weeks }) {
  return (
    <Block title="Taken to completed" note="handed to review, or done">
      {l.n ? (
        <>
          <div className="flow-lead">{took(l.median_hours)}</div>
          <p className="flow-note">
            Median of {l.n} tickets completed in {l.days} days
            {l.p25_hours != null && `; the middle half took ${took(l.p25_hours)} to ${took(l.p75_hours)}`}.
          </p>
        </>
      ) : <p className="flow-note">No ticket was completed in {l.days} days.</p>}
      {l.quick > 0 && <p className="flow-note">{l.quick} of them were taken under 2 minutes before, so probably claimed afterwards.</p>}
      {l.untimed > 0 && <p className="flow-note">{l.untimed} more were completed with no start in the log.</p>}
      {weeks.length > 0 && (
        <table className="flow-weeks">
          <thead><tr><th>week to</th><th title="of the tickets taken that week">done in 7 d</th><th>completed</th><th>median</th><th>inventory</th></tr></thead>
          <tbody>{[...weeks].reverse().map((w) => (
            <tr key={w.to}><td>{day(w.to)}</td><td>{w.within_7_days ?? "–"} of {w.taken}</td><td>{w.completed}</td>
              <td>{took(w.median_hours)}</td><td>{w.inventory}</td></tr>
          ))}</tbody>
        </table>
      )}
    </Block>
  );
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
  const { operator, inventory, problems: p, speed: s } = d;
  const stages = inventory.filter((g) => g.count);
  const top = Math.max(1, ...stages.flatMap((g) => g.reasons.map((r) => r.count)));
  return (
    <div className="flow">
      <p className="flow-note">
        {d.log_complete_from
          ? `Status history is complete from ${d.log_complete_from}.`
          : "Status history isn't complete yet: sessions on older code leave gaps, so times are rough."}
      </p>
      <div className="flow-cols">
        <Lead lead={d.lead} weeks={d.weeks} />
        <Block title="Inventory" note="what holds it, and the oldest">
          {stages.map((g) => (
            <section key={g.stage}>
              <h3 className="flow-stage">{STAGES[g.stage]} ({g.count})</h3>
              {g.reasons.map((r) => {
                const id = `${g.stage}:${r.reason}`;
                return (
                  <div key={id}>
                    <button className="flow-reason" aria-expanded={picked === id}
                            onClick={() => setPicked(picked === id ? null : id)}>
                      <span className="flow-name">{r.reason === "not stated" ? "no reason given" : word(r.reason)}</span>
                      <span className="flow-bar"><span style={{ width: `${(100 * r.count) / top}%` }} /></span>
                      <span className="flow-num">{r.count}</span>
                      <span className="flow-old">oldest {howLong(r.oldest_hours)}</span>
                    </button>
                    {picked === id && <Tickets group={r} />}
                  </div>
                );
              })}
            </section>
          ))}
          {!stages.length && <p className="flow-note">No open tickets.</p>}
        </Block>
      </div>
      <Block title={`Waits for the operator (${operator.count})`} note="longest first">
        {operator.count ? <Tickets group={operator} /> : <p className="flow-note">Nothing waits for the operator.</p>}
      </Block>
      <div className="flow-cols">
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
      <p className="flow-note">Not measured: pull request approval (reviews are comments, not approvals) and machine queues.</p>
    </div>
  );
}
