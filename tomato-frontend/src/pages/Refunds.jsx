import React, { useCallback, useEffect, useRef, useState } from "react";
import { api, MODELS, post } from "../api.js";
import { Button, Empty, ErrorNote, Field, inr, ms, num, useAction } from "../ui.jsx";

const TOOL_LABELS = {
  get_order: "Looked up the order",
  check_refund_eligibility: "Checked the refund policy",
  process_refund: "Tried to issue the refund",
  get_refund_status: "Checked the refund status",
};

function PromptStep({ step }) {
  return <><div className="bar"><b>Loaded instructions</b></div><p>{step.version ? `${step.name}, version ${step.version}` : "Built-in instructions"}</p></>;
}

/** Chooses which prompt instructs the agent. Its active version is read on every message. */
function Instructions({ active, apiKey, reloadLibrary }) {
  const [settings, setSettings] = useState(null);
  const [prompts, setPrompts] = useState([]);
  const { busy, error, run } = useAction();
  const load = useCallback(() => run("load", async () => {
    // Listed separately so a prompt can still be changed when the current one is unusable.
    setPrompts((await api("/api/prompts", { key: apiKey })).prompts);
    setSettings(await api("/api/refund/settings", { key: apiKey }));
  }), [run, apiKey]);
  useEffect(() => { if (active) load(); }, [active, load]);

  const connect = async (id) => setSettings(await api("/api/refund/settings", { method: "PUT", key: apiKey, body: { prompt_id: id } }));
  const createCopy = () => run("create", async () => {
    const name = "Refund agent instructions";
    const { prompt_id } = await post("/api/prompts", { name }, { key: apiKey });
    await post(`/api/prompts/${prompt_id}/versions`, { template: settings.text.replace(/[{}]/g, "$&$&"), variables: [] }, { key: apiKey });
    await post(`/api/prompts/${prompt_id}/promote/1`, undefined, { key: apiKey });
    await connect(prompt_id);
    reloadLibrary();
    setPrompts((await api("/api/prompts", { key: apiKey })).prompts);
  });

  return (
    <div className="instructions">
      <Field as="select" label="Agent instructions" value={settings?.prompt_id ?? ""} disabled={Boolean(busy)} onChange={(e) => run("save", () => connect(Number(e.target.value) || null))}>
        <option value="">Built-in</option>
        {prompts.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
      </Field>
      {settings?.prompt_id && <p>{settings.version ? `Using active version ${settings.version}.` : "No active version, so the built-in instructions are used."} <a href="#prompts">Edit versions</a></p>}
      {settings && !settings.prompt_id && !prompts.some((p) => p.name === "Refund agent instructions") && <Button kind="quiet" busy={busy === "create"} disabled={Boolean(busy)} onClick={createCopy}>Make an editable copy</Button>}
      <ErrorNote error={error} />
    </div>
  );
}

function ModelStep({ step }) {
  const t = step.gateway_trace;
  return (
    <>
      <div className="bar"><b>Model call through the gateway</b><span className="muted">{ms(step.latency_ms)}</span></div>
      <p>{step.status_code >= 400 ? `The gateway returned HTTP ${step.status_code}` : step.requested_tools.length ? <>Asked for <code>{step.requested_tools.join(", ")}</code></> : "Wrote the reply"}</p>
      <p className="muted">
        {t ? `${[t.provider, t.model].filter(Boolean).join(", ") || "No model reached"}${t.fallback_used ? " (fallback)" : ""}, ${num(t.input_tokens)} tokens in, ${num(t.output_tokens)} out, ${inr(t.cost_inr)}`
          : "Gateway trace not recorded yet. Check that the trace worker is running."}
      </p>
      {step.request_id && <small>Gateway trace <code>{step.request_id}</code></small>}
    </>
  );
}

function ToolStep({ step }) {
  return (
    <>
      <div className="bar"><b>{TOOL_LABELS[step.name] || "Used a tool"}</b><span className="muted">{ms(step.latency_ms)}</span></div>
      <p>Tool <code>{step.name}</code></p>
      <details>
        <summary>Input and result</summary>
        <pre>{JSON.stringify(step.arguments, null, 2)}</pre>
        <pre>{JSON.stringify(step.result, null, 2)}</pre>
      </details>
    </>
  );
}

function RunTrace({ runId, apiKey }) {
  const [trace, setTrace] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    let live = true, timer, tries = 0;
    setTrace(null); setError(null);
    const load = () => api(`/api/refund/runs/${runId}`, { key: apiKey }).then((r) => {
      if (!live) return;
      setTrace(r);
      // The worker writes gateway traces shortly after each call.
      if (++tries < 5 && r.steps.some((s) => s.type === "model" && s.request_id && !s.gateway_trace)) timer = setTimeout(load, 1500);
    }, (e) => live && setError(e));
    load();
    return () => { live = false; clearTimeout(timer); };
  }, [runId, apiKey]);

  if (error) return <ErrorNote error={error} />;
  if (!trace) return <p className="muted">Loading trace…</p>;
  const calls = trace.steps.filter((s) => s.gateway_trace).map((s) => s.gateway_trace);
  const sum = (f) => calls.reduce((n, c) => n + (c[f] || 0), 0);
  return (
    <section className="trace">
      <div className="bar">
        <h2>Agent trace</h2>
        <span className={`tag ${trace.status}`}>{trace.status}</span>
      </div>
      <p>{trace.message}</p>
      <dl>
        <div><dt>Total time</dt><dd>{ms(trace.latency_ms)}</dd></div>
        <div><dt>Model calls</dt><dd>{trace.model_calls}</dd></div>
        <div><dt>Tool calls</dt><dd>{trace.tools.length}</dd></div>
        <div><dt>Tokens</dt><dd>{num(sum("input_tokens") + sum("output_tokens"))}</dd></div>
        <div><dt>Cost</dt><dd>{inr(sum("cost_inr"))}</dd></div>
      </dl>
      <ol className="steps">
        {trace.steps.map((s, i) => <li key={i} className={s.type}>{s.type === "model" ? <ModelStep step={s} /> : s.type === "prompt" ? <PromptStep step={s} /> : <ToolStep step={s} />}</li>)}
      </ol>
      {trace.reply && <><h3>Reply</h3><p className="reply">{trace.reply}</p></>}
      {trace.error && <p className="bad">{trace.error}</p>}
    </section>
  );
}

export default function Refunds({ active, session, reload: reloadLibrary }) {
  const { key } = session;
  const [model, setModel] = useState("auto");
  const [draft, setDraft] = useState("");
  const [turns, setTurns] = useState([]);
  const [orders, setOrders] = useState([]);
  const [runs, setRuns] = useState([]);
  const [openRun, setOpenRun] = useState(null);
  const [listError, setListError] = useState(null);
  const { busy, error, run } = useAction();
  const end = useRef(null);

  const reload = useCallback(async () => {
    try {
      const [o, r] = await Promise.all([api("/api/refund/orders", { key }), api("/api/refund/runs", { key })]);
      setOrders(o.orders); setRuns(r.runs); setListError(null);
    } catch (e) { setListError(e); }
  }, [key]);

  useEffect(() => { if (active) reload(); }, [active, reload]);
  useEffect(() => { if (turns.length) end.current?.scrollIntoView({ block: "nearest" }); }, [turns]);

  const sendMessage = () => {
    const message = draft.trim();
    if (message.length < 2 || busy) return;
    setTurns([...turns, { role: "user", content: message }]);
    setDraft("");
    run("send", async () => {
      try {
        const r = await post("/api/refund/chat", { message, model }, { key });
        setTurns((t) => [...t, { role: "assistant", content: r.reply, runId: r.run_id }]);
        setOpenRun(r.run_id);
      } catch (e) {
        setTurns(turns); setDraft(message);
        throw e;
      } finally {
        reload();
      }
    });
  };

  return (
    <>
      <div className="workbench">
        <section className="chat">
          <div className="thread" aria-live="polite">
            {!turns.length && <Empty title="Ask about an order">Eligible refunds are issued immediately.</Empty>}
            {turns.map((t, i) => (
              <article key={i} className={t.role}>
                <p>{t.content}</p>
                {t.runId && <footer><button type="button" className="link" onClick={() => setOpenRun(t.runId)}>View trace</button></footer>}
              </article>
            ))}
            {busy && <p className="muted">The agent is working…</p>}
            <ErrorNote error={error} />
            <div ref={end} />
          </div>
          <form className="composer" onSubmit={(e) => { e.preventDefault(); sendMessage(); }}>
            <textarea aria-label="Customer message" rows={3} maxLength={4000} placeholder="Write a customer message with an order ID" value={draft} onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); sendMessage(); } }} />
            <div className="actions">
              <Button type="submit" busy={busy} disabled={draft.trim().length < 2}>Send</Button>
              <Button kind="quiet" disabled={busy || !turns.length} onClick={() => setTurns([])}>Clear</Button>
            </div>
          </form>
        </section>
        <aside className="settings">
          <Instructions active={active} apiKey={key} reloadLibrary={reloadLibrary} />
          <h2>Orders</h2>
          <ErrorNote error={listError} />
          {!orders.length && !listError && <p className="muted">No orders in the database.</p>}
          <ul className="orders">
            {orders.map((o) => (
              <li key={o.order_id}>
                <div className="bar"><b>{o.order_id}</b><span className={`tag ${o.eligible ? "completed" : o.refund_id ? "partially_completed" : ""}`}>{o.eligible ? "can be refunded" : o.refund_id ? "refunded" : "not eligible"}</span></div>
                <p>{o.product_name}, {inr(o.amount)}</p>
                {!o.eligible && <small>{o.reason}</small>}
                <button type="button" className="link" onClick={() => setDraft(`I want a refund for order ${o.order_id}.`)}>Ask for a refund</button>
              </li>
            ))}
          </ul>
          <Field as="select" label="Model" value={model} onChange={(e) => setModel(e.target.value)}>
            <option value="auto">Automatic</option>
            {MODELS.map((m) => <option key={m.model} value={`${m.provider}:${m.model}`}>{m.label}</option>)}
          </Field>
        </aside>
      </div>
      {openRun && <RunTrace key={openRun} runId={openRun} apiKey={key} />}
      {runs.length > 0 && (
        <section>
          <h2>Recent agent runs</h2>
          <div className="scroll">
            <table>
              <thead><tr><th>Request</th><th>Tools used</th><th>Time</th><th>Status</th><th><span className="sr">Trace</span></th></tr></thead>
              <tbody>
                {runs.map((r) => (
                  <tr key={r.run_id} className={r.run_id === openRun ? "on" : ""}>
                    <td className="clip">{r.message}</td><td>{r.tools.length ? r.tools.length : "None"}</td><td>{ms(r.latency_ms)}</td>
                    <td><span className={`tag ${r.status}`}>{r.status}</span></td>
                    <td><button type="button" className="link" onClick={() => setOpenRun(r.run_id)}>View trace</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </>
  );
}
