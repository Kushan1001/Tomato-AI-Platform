import React, { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { Button, Empty, ErrorNote, inr, ms, num, pct, useAction } from "../ui.jsx";

const PERIODS = [
  { hours: 1, label: "Last hour" },
  { hours: 24, label: "Last 24 hours" },
  { hours: 168, label: "Last 7 days" },
  { hours: 720, label: "Last 30 days" },
];

function Share({ label, count, total, tone }) {
  const share = total ? (count / total) * 100 : 0;
  return (
    <div className="share">
      <span>{label}</span>
      <b>{pct(share)}</b>
      <div className="track"><i className={tone} style={{ width: `${share}%` }} /></div>
      <small>{num(count)} of {num(total)} requests</small>
    </div>
  );
}

function Latency({ m }) {
  const rows = [["Median (p50)", m.p50_latency_ms], ["Average", m.average_latency_ms], ["Slowest 5% (p95)", m.p95_latency_ms]];
  const max = Math.max(...rows.map((r) => r[1]), 1);
  return (
    <div className="bars">
      {rows.map(([label, v]) => (
        <div key={label}><span>{label}</span><div className="track"><i style={{ width: `${(v / max) * 100}%` }} /></div><b>{ms(v)}</b></div>
      ))}
    </div>
  );
}

function SpendByTeam({ teams, error, teamId }) {
  const max = Math.max(...(teams || []).map((t) => t.spend_inr), 0);
  return (
    <section>
      <h2>Spend by team</h2>
      <ErrorNote error={error} />
      {teams && (
        <div className="scroll">
          <table>
            <thead><tr><th>Team</th><th className="wide">Spend</th><th>Requests</th><th>Errors</th><th>p50</th><th>p95</th></tr></thead>
            <tbody>
              {teams.map((t) => (
                <tr key={t.team_id} className={t.team_id === teamId ? "on" : ""}>
                  <td>{t.team_name}</td>
                  <td>{inr(t.spend_inr)}<div className="track"><i style={{ width: `${max ? (t.spend_inr / max) * 100 : 0}%` }} /></div></td>
                  <td>{num(t.requests)}</td><td>{pct(t.error_rate_percent)}</td><td>{ms(t.p50_latency_ms)}</td><td>{ms(t.p95_latency_ms)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

function Traces({ traces }) {
  if (!traces.length) return null;
  return (
    <section>
      <h2>Request traces</h2>
      <div className="scroll">
        <table>
          <thead><tr><th>Time</th><th>Route</th><th>Asked for</th><th>Answered by</th><th>Tokens in / out</th><th>Cost</th><th>Latency</th><th>Cache</th><th>Fallback</th><th>Status</th></tr></thead>
          <tbody>
            {traces.map((t) => (
              <tr key={t.request_id} title={`Trace ${t.request_id}`}>
                <td>{new Date(t.created_at).toLocaleString([], { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit" })}</td>
                <td>{t.route || "–"}</td><td>{t.requested_model || "–"}</td>
                <td>{t.provider ? `${t.provider}, ${t.model}` : "No model reached"}</td>
                <td>{num(t.input_tokens)} / {num(t.output_tokens)}</td><td>{inr(t.cost_inr)}</td><td>{ms(t.latency_ms)}</td>
                <td>{t.cache_hit ? "Hit" : "No"}</td><td>{t.fallback_used ? "Yes" : "No"}</td>
                <td><span className={`tag ${t.status_code >= 400 ? "failed" : "completed"}`}>{t.status_code}</span></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {traces.length === 50 && <p className="muted">Showing the latest 50 requests.</p>}
    </section>
  );
}

export default function Overview({ active, session }) {
  const [data, setData] = useState(null);
  const [hours, setHours] = useState(24);
  const [traces, setTraces] = useState([]);
  const [teams, setTeams] = useState(null);
  const [teamsError, setTeamsError] = useState(null);
  const { busy, error, run } = useAction();

  const load = useCallback(() => run("load", async () => {
    const { key } = session;
    // Spend across teams needs admin access, so its failure must not hide the team's own metrics.
    const byTeam = api(`/api/admin/spend-by-team?hours=${hours}`, { key }).then((r) => ({ teams: r.teams }), (e) => ({ error: e }));
    const [metrics, recent, spend] = await Promise.all([
      Promise.all(PERIODS.map((p) => api(`/api/dashboard/metrics?hours=${p.hours}`, { key }))),
      api(`/api/dashboard/traces?hours=${hours}`, { key }),
      byTeam,
    ]);
    setData(metrics); setTraces(recent.traces); setTeams(spend.teams ?? null); setTeamsError(spend.error ?? null);
  }), [run, session, hours]);

  useEffect(() => { if (active) load(); }, [active, load]);

  const m = data?.[PERIODS.findIndex((p) => p.hours === hours)];

  return (
    <>
      <div className="bar">
        <div className="segments" role="group" aria-label="Period">
          {PERIODS.map((p) => <button type="button" key={p.hours} aria-pressed={hours === p.hours} onClick={() => setHours(p.hours)}>{p.label}</button>)}
        </div>
        <Button kind="quiet" busy={busy} onClick={load}>Refresh</Button>
      </div>
      <ErrorNote error={error} />
      {!m && !error && <p className="muted">Loading metrics…</p>}
      {m && (
        <>
          <section className="headline">
            <div><strong>{num(m.total_requests)}</strong><span>requests</span></div>
            <div><strong>{inr(m.total_spend_inr)}</strong><span>spent on models</span></div>
          </section>
          {m.total_requests === 0 ? (
            <Empty title="No requests in this period">
              Send one from the <a href="#playground">playground</a>. If requests you already sent are missing, start the trace worker, which writes them to the database: <code>python -m app.workers.trace_worker</code>
            </Empty>
          ) : (
            <div className="split">
              <section>
                <h2>How requests were served</h2>
                <Share label="Answered from cache" count={m.cache_hits} total={m.total_requests} tone="good" />
                <Share label="Moved to the fallback provider" count={m.fallback_requests} total={m.total_requests} />
                <Share label="Failed" count={m.error_requests} total={m.total_requests} tone="alert" />
              </section>
              <section>
                <h2>Response time</h2>
                <Latency m={m} />
              </section>
            </div>
          )}
          <SpendByTeam teams={teams} error={teamsError} teamId={session.teamId} />
          <Traces traces={traces} />
          <section>
            <h2>All periods</h2>
            <div className="scroll">
              <table>
                <thead><tr><th>Period</th><th>Requests</th><th>Spend</th><th>Errors</th><th>Cache hits</th><th>p95</th></tr></thead>
                <tbody>
                  {PERIODS.map((p, i) => (
                    <tr key={p.hours} className={p.hours === hours ? "on" : ""}>
                      <td>{p.label}</td><td>{num(data[i].total_requests)}</td><td>{inr(data[i].total_spend_inr)}</td>
                      <td>{pct(data[i].error_rate_percent)}</td><td>{pct(data[i].cache_hit_rate_percent)}</td><td>{ms(data[i].p95_latency_ms)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </>
      )}
    </>
  );
}
