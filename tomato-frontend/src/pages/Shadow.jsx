import React, { useCallback, useEffect, useState } from "react";
import { api, MODELS } from "../api.js";
import { Button, Empty, ErrorNote, Field, inr, ms, num, pct, useAction } from "../ui.jsx";

const label = (model) => MODELS.find((m) => m.model === model)?.label || model;

/** "30% cheaper" and similar; null when there is nothing to compare. */
function change(live, candidate, less, more) {
  if (!live || candidate == null) return null;
  const diff = ((candidate - live) / live) * 100;
  return Math.abs(diff) < 1 ? null : `${pct(Math.abs(diff))} ${diff < 0 ? less : more}`;
}

function Comparison({ c }) {
  const measured = c.requests - c.candidate_errors;
  const points = [
    change(c.live.average_cost_inr, c.candidate.average_cost_inr, "cheaper", "more expensive"),
    change(c.live.p50_latency_ms, c.candidate.p50_latency_ms, "faster", "slower"),
  ].filter(Boolean);
  const row = (name, side, errors) => (
    <tr>
      <td><b>{label(side.model)}</b> <small>{name}</small></td>
      <td>{ms(side.p50_latency_ms)}</td><td>{ms(side.p95_latency_ms)}</td><td>{inr(side.average_cost_inr)}</td>
      <td>{num(side.average_output_tokens && Math.round(side.average_output_tokens))}</td><td>{errors}</td>
    </tr>
  );
  return (
    <article className="comparison">
      <h3>{measured === 0 ? `${label(c.candidate.model)} failed every request` : points.length ? `${label(c.candidate.model)} is ${points.join(" and ")}` : `${label(c.candidate.model)} performs about the same`}</h3>
      <p>
        {num(c.requests)} {c.requests === 1 ? "request" : "requests"} compared.
        {c.average_similarity != null && ` Answers are ${pct(c.average_similarity * 100)} similar in meaning on average.`}
        {measured < 30 && " This is a small sample, so expect the numbers to move."}
      </p>
      <div className="scroll">
        <table>
          <thead><tr><th>Model</th><th>p50</th><th>p95</th><th>Average cost</th><th>Average length (tokens)</th><th>Failed</th></tr></thead>
          <tbody>
            {row("live", c.live, "–")}
            {row("candidate", c.candidate, `${num(c.candidate_errors)} of ${num(c.requests)}`)}
          </tbody>
        </table>
      </div>
    </article>
  );
}

export default function Shadow({ active, session }) {
  const { key, teamId } = session;
  const [data, setData] = useState(null);
  const [model, setModel] = useState("");
  const [percent, setPercent] = useState(20);
  const [notice, setNotice] = useState("");
  const { busy, error, run } = useAction();

  const load = useCallback(() => run("load", async () => {
    const d = await api("/api/dashboard/shadow", { key });
    setData(d);
    setModel(d.shadow_model || "");
    if (d.shadow_percent) setPercent(d.shadow_percent);
  }), [run, key]);
  useEffect(() => { if (active) load(); }, [active, load]);

  const save = (e) => {
    e.preventDefault();
    run("save", async () => {
      const t = await api(`/api/admin/teams/${teamId}`, { method: "PATCH", body: { shadow_model: model || null, shadow_percent: model ? Number(percent) : 0 } });
      setData((d) => ({ ...d, shadow_model: t.shadow_model, shadow_percent: t.shadow_percent }));
      setNotice(t.shadow_model ? `Copying ${t.shadow_percent}% of new requests to ${label(t.shadow_model.split(":")[1])}.` : "Shadow traffic is off.");
    });
  };

  return (
    <div className="workbench">
      <section>
        <div className="bar"><h2>Live model against candidate, last 7 days</h2><Button kind="quiet" busy={busy === "load"} onClick={load}>Refresh</Button></div>
        <ErrorNote error={error} />
        {data?.comparisons.map((c) => <Comparison key={`${c.live.model}-${c.candidate.model}`} c={c} />)}
        {data && !data.comparisons.length && <Empty title="Nothing compared yet">{data.shadow_model ? "Send some messages in the Playground." : "Choose a candidate model to start."}</Empty>}
      </section>
      <aside className="settings">
        <form onSubmit={save}>
          <h2>Candidate model</h2>
          <Field as="select" label="Send copies to" value={model} onChange={(e) => setModel(e.target.value)}>
            <option value="">Off</option>
            {MODELS.map((m) => <option key={m.model} value={`${m.provider}:${m.model}`}>{m.label}</option>)}
          </Field>
          {model && <Field label="Share of requests (%)" type="number" min={1} max={100} step={1} required value={percent} onChange={(e) => setPercent(e.target.value)} hint="Each copy is an extra paid call and counts towards this team's budget." />}
          <Button type="submit" busy={busy === "save"} disabled={!data || Boolean(busy)}>Save</Button>
          <p className="notice" role="status">{notice}</p>
        </form>
      </aside>
    </div>
  );
}
