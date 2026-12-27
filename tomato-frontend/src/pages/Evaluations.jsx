import React, { useEffect, useState } from "react";
import { api, MODELS, post } from "../api.js";
import { Button, Empty, ErrorNote, Field, inr, ms, parseJson, pct, useAction } from "../ui.jsx";
import { loadPrompt } from "./Prompts.jsx";

const EXAMPLE = [{ input_data: { issue: "The headphones arrived broken." }, expected_output: { decision: "refund" } }];
const isObject = (x) => x && typeof x === "object" && !Array.isArray(x);

function checkCases(text) {
  const { value, error } = parseJson(text);
  if (error) return { error };
  if (!Array.isArray(value) || !value.length) return { error: "Enter a list with at least one case." };
  const bad = value.findIndex((c) => !isObject(c?.input_data) || !isObject(c?.expected_output));
  if (bad >= 0) return { error: `Case ${bad + 1} needs input_data and expected_output, both as objects.` };
  return { cases: value };
}

const status = (s) => <span className={`tag ${s}`}>{s.replaceAll("_", " ")}</span>;

function Dataset({ apiKey, datasets, datasetId, setDatasetId, reload, variables }) {
  const [name, setName] = useState("");
  const [text, setText] = useState(JSON.stringify(EXAMPLE, null, 2));
  const [notice, setNotice] = useState("");
  const { busy, error, run } = useAction();
  const parsed = checkCases(text);

  const create = (e) => {
    e.preventDefault();
    run("create", async () => {
      const d = await post("/api/evals/datasets", { name: name.trim() }, { key: apiKey });
      await reload();
      setDatasetId(d.dataset_id); setName("");
      setNotice(`Created ${d.name}. Add its cases below.`);
    });
  };
  const add = () => run("add", async () => {
    const r = await post(`/api/evals/datasets/${datasetId}/cases`, { cases: parsed.cases }, { key: apiKey });
    await reload();
    setNotice(`Added ${r.total_cases_added} ${r.total_cases_added === 1 ? "case" : "cases"}.`);
  });
  const template = () => setText(JSON.stringify([{ input_data: Object.fromEntries(variables.map((v) => [v, ""])), expected_output: { decision: "refund" } }], null, 2));

  return (
    <section>
      <h2>Dataset</h2>
      <Field as="select" label="Use dataset" value={datasetId ?? ""} onChange={(e) => { setDatasetId(Number(e.target.value) || null); setNotice(""); }}>
        <option value="">Choose a dataset</option>
        {datasets.map((d) => <option key={d.id} value={d.id}>{d.name} ({d.case_count} {d.case_count === 1 ? "case" : "cases"})</option>)}
      </Field>
      <form className="inline" onSubmit={create}>
        <Field label="New dataset name" maxLength={200} value={name} onChange={(e) => setName(e.target.value)} />
        <Button type="submit" kind="quiet" busy={busy === "create"} disabled={busy || !name.trim()}>Create</Button>
      </form>
      {datasetId && (
        <details>
          <summary>Add cases to this dataset</summary>
          <Field as="textarea" className="code" rows={12} spellCheck={false} label="Cases as JSON" value={text} onChange={(e) => setText(e.target.value)} error={parsed.error}
            hint="input_data must hold exactly the prompt's variables. Decisions are scored as refund, review or reject." />
          <div className="actions">
            <Button busy={busy === "add"} disabled={busy || Boolean(parsed.error)} onClick={add}>Add {parsed.cases?.length ?? 0} {parsed.cases?.length === 1 ? "case" : "cases"}</Button>
            {variables.length > 0 && <Button kind="quiet" onClick={template}>Start from prompt variables</Button>}
          </div>
        </details>
      )}
      <p className="notice" role="status">{notice}</p>
      <ErrorNote error={error} />
    </section>
  );
}

function Checks({ legend, options, value, onChange }) {
  return (
    <fieldset>
      <legend>{legend}</legend>
      {options.map((o) => (
        <label key={o.value} className="toggle">
          <input type="checkbox" checked={value.includes(o.value)} onChange={(e) => onChange(e.target.checked ? [...value, o.value] : value.filter((v) => v !== o.value))} />
          <span>{o.label}</span>
        </label>
      ))}
    </fieldset>
  );
}

function Results({ rows, versionName, openRun, openId }) {
  const best = (field) => Math.max(...rows.map((r) => r[field] ?? -1));
  const cell = (r, field) => <td className={rows.length > 1 && r[field] != null && r[field] === best(field) ? "best" : ""}>{pct(r[field])}</td>;
  return (
    <section>
      <h2>Results</h2>
      <div className="scroll">
        <table>
          <thead><tr><th>Version</th><th>Model</th><th>Decision</th><th>Meaning</th><th>Exact</th><th>Latency</th><th>Cost</th><th>Status</th><th><span className="sr">Details</span></th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.run_id} className={r.run_id === openId ? "on" : ""}>
                <td>{versionName(r.prompt_version_id)}</td><td>{r.model}</td>
                {cell(r, "decision_accuracy")}{cell(r, "semantic_accuracy")}{cell(r, "accuracy")}
                <td>{ms(r.average_latency_ms)}</td><td>{inr(r.total_cost_inr)}</td><td>{status(r.status)}</td>
                <td><button type="button" className="link" onClick={() => openRun(r.run_id)}>See cases</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="muted">Decision checks refund, review or reject. Meaning is scored by a judge model. Exact needs an identical answer.{rows.length > 1 && " The best score in each column is highlighted."}</p>
    </section>
  );
}

function RunDetail({ run }) {
  return (
    <section>
      <h2>Run {run.run_id} <small>{run.model}, dataset {run.dataset_id}, {run.total_cases} {run.total_cases === 1 ? "case" : "cases"}</small></h2>
      <ul className="cases">
        {run.results.map((c) => (
          <li key={c.case_id}>
            <div className="bar">
              <b>Case {c.case_id}</b>
              <span className={`tag ${c.error ? "failed" : c.decision_correct ? "completed" : "partially_completed"}`}>{c.error ? "error" : c.decision_correct ? "decision correct" : "decision wrong"}</span>
              <span className="muted">Meaning {pct(c.semantic_score)}, {ms(c.latency_ms)}, {inr(c.cost_inr)}</span>
            </div>
            {c.error ? <p className="bad">{c.error}</p> : <pre>{JSON.stringify(c.generated_output, null, 2)}</pre>}
            {c.semantic_reason && <p>{c.semantic_reason}</p>}
          </li>
        ))}
      </ul>
    </section>
  );
}

export default function Evaluations({ active, session, library, reload }) {
  const [promptId, setPromptId] = useState(library.prompts[0]?.id ?? null);
  const [prompt, setPrompt] = useState(null);
  const [datasetId, setDatasetId] = useState(library.datasets[0]?.id ?? null);
  const [versionIds, setVersionIds] = useState([]);
  const [models, setModels] = useState([MODELS[0].model]);
  const [rows, setRows] = useState([]);
  const [detail, setDetail] = useState(null);
  const [loadError, setLoadError] = useState(null);
  const { busy, error, run } = useAction();

  // Reload whenever the page is shown, so versions saved on the Prompts page appear here.
  useEffect(() => {
    if (!active || !promptId) return;
    let live = true;
    loadPrompt(promptId, session.key).then((p) => {
      if (!live) return;
      setPrompt(p); setLoadError(null);
      setVersionIds((old) => {
        const kept = old.filter((id) => p.versions.some((v) => v.version_id === id));
        return kept.length ? kept : [p.activeId ?? p.versions.at(-1)?.version_id].filter(Boolean);
      });
    }, (e) => { if (live) { setPrompt(null); setVersionIds([]); setLoadError(e); } });
    return () => { live = false; };
  }, [active, promptId, session.key]);

  const versions = prompt?.id === promptId ? prompt.versions : [];
  const variables = [...new Set(versions.filter((v) => versionIds.includes(v.version_id)).flatMap((v) => v.variables || []))];
  const versionName = (id) => { const v = versions.find((x) => x.version_id === id); return v ? `Version ${v.version}` : `Version ID ${id}`; };

  const single = versionIds.length === 1 && models.length === 1;
  const total = versionIds.length * models.length;
  const compare = total >= 2;

  const datasetEmpty = library.datasets.find((d) => d.id === datasetId)?.case_count === 0;
  const start = () => run("run", async () => {
    setDetail(null);
    const results = single
      ? [await post("/api/evals/run", { prompt_version_id: versionIds[0], dataset_id: datasetId, model: models[0] }, { key: session.key })]
      : (await post("/api/evals/compare", { prompt_version_ids: versionIds, dataset_id: datasetId, models }, { key: session.key })).results;
    // The runs are queued. Follow them until the worker has finished.
    let current = results.map((r) => ({ ...r }));
    setRows(current);
    while (current.some((r) => ["pending", "running"].includes(r.status))) {
      await new Promise((done) => setTimeout(done, 1500));
      current = await Promise.all(current.map((r) => (["pending", "running"].includes(r.status) ? api(`/api/evals/runs/${r.run_id}`, { key: session.key }) : r)));
      setRows(current);
    }
    reload();
  });
  const openRun = (id) => run("open", async () => {
    setDetail(await api(`/api/evals/runs/${id}`, { key: session.key }));
  });

  return (
    <>
      <div className="split">
        <section>
          <h2>Prompt and models</h2>
          <Field as="select" label="Prompt" value={promptId ?? ""} onChange={(e) => { setPromptId(Number(e.target.value) || null); setVersionIds([]); }}>
            <option value="">Choose a prompt</option>
            {library.prompts.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </Field>
          {library.prompts.length === 0 && <p className="muted">Create a prompt on the <a href="#prompts">Prompts page</a> first.</p>}
          <ErrorNote error={loadError} />
          {promptId && prompt?.id === promptId && versions.length === 0 && <p className="muted">This prompt has no saved versions yet.</p>}
          {versions.length > 0 && <Checks legend="Versions" value={versionIds} onChange={setVersionIds} options={versions.map((v) => ({ value: v.version_id, label: `Version ${v.version}${v.version_id === prompt.activeId ? " (active)" : ""}` }))} />}
          <Checks legend="Models" value={models} onChange={setModels} options={MODELS.map((m) => ({ value: m.model, label: m.label }))} />
        </section>
        <Dataset apiKey={session.key} datasets={library.datasets} datasetId={datasetId} setDatasetId={setDatasetId} reload={reload} variables={variables} />
      </div>
      <div className="runbar">
        <div>
          <Button busy={busy === "run"} disabled={busy || !datasetId || datasetEmpty || !(single || compare)} onClick={start}>{compare ? `Compare ${total} combinations` : "Run evaluation"}</Button>
          <p>{busy === "run" ? "Running in the background. You can leave this page and open the run later under past runs."
            : !datasetId ? "Choose a dataset to continue."
            : datasetEmpty ? "Add at least one case to this dataset first."
            : single || compare ? "This calls paid models for every case, plus one judge call each."
            : "Pick at least one version and one model."}</p>
        </div>
        {library.runs.length > 0 && (
          <Field as="select" label="Open a past run" disabled={Boolean(busy)} value={detail?.run_id ?? ""} onChange={(e) => e.target.value && openRun(Number(e.target.value))}>
            <option value="">Choose a run</option>
            {library.runs.map((r) => <option key={r.id} value={r.id}>Run {r.id}: {r.prompt_name} v{r.version}, {r.model}, {new Date(r.created_at).toLocaleDateString()}</option>)}
          </Field>
        )}
      </div>
      <ErrorNote error={error} />
      {rows.length > 0 && <Results rows={rows} versionName={versionName} openRun={openRun} openId={detail?.run_id} />}
      {detail && <RunDetail run={detail} />}
      {!rows.length && !detail && <Empty title="No results yet" />}
    </>
  );
}
