import React, { useCallback, useEffect, useRef, useState } from "react";
import { api, post } from "../api.js";
import { Button, CopyButton, Empty, ErrorNote, Field, useAction } from "../ui.jsx";

const PLACEHOLDER = /\{([A-Za-z_]\w*)\}/g;

/** Templates use Python str.format: {name} is a variable, {{ and }} are literal braces. */
export function readTemplate(template) {
  const bare = template.replace(/\{\{|\}\}/g, "");
  const variables = [...new Set([...bare.matchAll(PLACEHOLDER)].map((m) => m[1]))];
  return { variables, stray: /[{}]/.test(bare.replace(PLACEHOLDER, "")) };
}

/** Versions of a prompt plus the active one (null when none is promoted). */
export async function loadPrompt(id, key) {
  const [{ versions }, active] = await Promise.all([
    api(`/api/prompts/${id}/versions`, { key }),
    api(`/api/prompts/${id}/active`, { key }).catch((e) => { if (e.status === 404) return null; throw e; }),
  ]);
  return { id, versions, activeId: active?.version_id ?? null };
}

function NewPrompt({ apiKey, onCreated }) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const { busy, error, run } = useAction();
  const submit = (e) => {
    e.preventDefault();
    run("create", async () => {
      const p = await post("/api/prompts", { name: name.trim(), description: description.trim() || null }, { key: apiKey });
      setName(""); setDescription("");
      await onCreated(p.prompt_id);
    });
  };
  return (
    <form onSubmit={submit}>
      <h2>New prompt</h2>
      <Field label="Name" maxLength={200} value={name} onChange={(e) => setName(e.target.value)} placeholder="Refund triage" />
      <Field label="Description" value={description} maxLength={500} onChange={(e) => setDescription(e.target.value)} placeholder="Optional" />
      <Button type="submit" busy={busy} disabled={!name.trim()}>Create prompt</Button>
      <ErrorNote error={error} />
    </form>
  );
}

function Editor({ promptId, initialVersion, activeId, name, description, apiKey, reload, unsaved }) {
  const [prompt, setPrompt] = useState(null);
  const [selected, setSelected] = useState(null); // version number
  const [template, setTemplate] = useState("");
  const [values, setValues] = useState({});
  const [rendered, setRendered] = useState(null);
  const [notice, setNotice] = useState("");
  const { busy, error, run } = useAction();

  const load = useCallback(() => run("load", async () => {
    const p = await loadPrompt(promptId, apiKey);
    const version = p.versions.find((v) => v.version === initialVersion) || p.versions.find((v) => v.version_id === p.activeId) || p.versions.at(-1);
    setPrompt(p);
    setSelected(version?.version ?? null);
    setTemplate(version?.template ?? "");
    setRendered(null);
  }), [promptId, initialVersion, apiKey, run]);

  useEffect(() => { load(); }, [load]);

  const savedTemplate = prompt?.versions.find((v) => v.version === selected)?.template ?? "";
  useEffect(() => { unsaved.current = Boolean(prompt) && template !== savedTemplate; });

  if (!prompt) return error ? <ErrorNote error={error} /> : <p className="muted">Loading prompt…</p>;

  const current = prompt.versions.find((v) => v.version === selected);
  const dirty = template !== savedTemplate;
  const { variables, stray } = readTemplate(template);
  const isActive = current && current.version_id === activeId;

  const open = (v) => {
    if (dirty && !confirm("Discard your unsaved changes to this template?")) return;
    setSelected(v.version); setTemplate(v.template); setRendered(null); setNotice("");
  };
  const save = () => run("save", async () => {
    const v = await post(`/api/prompts/${promptId}/versions`, { template, variables }, { key: apiKey });
    setPrompt((p) => ({ ...p, versions: [...p.versions, v] }));
    setSelected(v.version); setRendered(null);
    setNotice(`Saved as version ${v.version}.`);
    reload();
  });
  const promote = () => run("promote", async () => {
    await post(`/api/prompts/${promptId}/promote/${selected}`, undefined, { key: apiKey });
    await reload();
    setNotice(`Version ${selected} is now active.`);
  });
  const render = (e) => {
    e.preventDefault();
    run("render", async () => {
      const wanted = Object.fromEntries((current.variables || []).map((k) => [k, values[k] ?? ""]));
      setRendered((await post(`/api/prompts/${promptId}/render/${selected}`, { values: wanted }, { key: apiKey })).rendered_prompt);
    });
  };

  return (
    <>
      <div className="bar">
        <h2>{name} <small>{description}</small></h2>
      </div>
      {prompt.versions.length > 0 && (
        <div className="segments" role="group" aria-label="Versions">
          {prompt.versions.map((v) => (
            <button type="button" key={v.version_id} aria-pressed={v.version === selected} onClick={() => open(v)}>
              Version {v.version}{v.version_id === activeId && " (active)"}
            </button>
          ))}
        </div>
      )}
      <Field as="textarea" className="code" rows={12} label={prompt.versions.length ? "Template" : "Write the first version"} value={template}
        onChange={(e) => { setTemplate(e.target.value); setNotice(""); }}
        placeholder={"You are a support agent for {company}.\nDecide whether this issue needs a refund or a review:\n{issue}"}
        error={stray ? "There is an unmatched or unsupported brace. Write variables as {name}, and double literal braces, as in {{ and }}." : undefined}
        hint={variables.length ? `Variables found: ${variables.join(", ")}` : "Write variables in single braces, like {customer_name}."} />
      <div className="actions">
        <Button busy={busy === "save"} disabled={busy || !dirty || stray || !template.trim()} onClick={save}>Save as version {prompt.versions.length + 1}</Button>
        <Button kind="quiet" busy={busy === "promote"} disabled={busy || !current || isActive || dirty} onClick={promote}>{isActive ? "This version is active" : "Make active"}</Button>
      </div>
      <p className="notice" role="status">{notice}</p>
      <ErrorNote error={error} />
      {current && !dirty && (
        <form className="try" onSubmit={render}>
          <h2>Preview version {selected}</h2>
          {current.variables?.length
            ? current.variables.map((v) => <Field key={v} as="textarea" rows={2} label={v} value={values[v] ?? ""} onChange={(e) => setValues({ ...values, [v]: e.target.value })} />)
            : <p className="muted">This version has no variables.</p>}
          <Button type="submit" kind="quiet" busy={busy === "render"} disabled={busy}>Fill in template</Button>
          {rendered !== null && <><pre>{rendered}</pre><CopyButton text={rendered} /></>}
        </form>
      )}
    </>
  );
}

function AllPrompts({ prompts, apiKey, reload, onOpen }) {
  const { busy, error, run } = useAction();
  const change = (p, v, active) => run(v.version_id, async () => {
    await post(active ? `/api/prompts/${p.id}/promote/${v.version}` : `/api/prompts/${p.id}/deactivate`, undefined, { key: apiKey });
    await reload();
  });
  return (
    <section className="all-prompts">
      <h2>All prompts</h2>
      <ErrorNote error={error} />
      {prompts.map((p) => (
        <article key={p.id}>
          <h3>{p.name} {p.active_version_id === null && <span className="tag">no active version</span>}</h3>
          {p.versions.length === 0 && <p className="muted">No versions saved yet. <button type="button" className="link" onClick={() => onOpen(p.id)}>Write the first one</button></p>}
          <ul>
            {p.versions.map((v) => {
              const active = v.version_id === p.active_version_id;
              return (
                <li key={v.version_id}>
                  <b>Version {v.version}</b>
                  <span className={`tag ${active ? "completed" : ""}`}>{active ? "active" : "not active"}</span>
                  <span className="snippet">{v.template}</span>
                  <button type="button" className="link" aria-label={`Open ${p.name} version ${v.version}`} onClick={() => onOpen(p.id, v.version)}>Open</button>
                  <Button kind="quiet" busy={busy === v.version_id} disabled={Boolean(busy)} aria-label={`${active ? "Deactivate" : "Make active"}: ${p.name} version ${v.version}`} onClick={() => change(p, v, !active)}>{active ? "Deactivate" : "Make active"}</Button>
                </li>
              );
            })}
          </ul>
        </article>
      ))}
    </section>
  );
}

export default function Prompts({ session, library, reload }) {
  const [open, setOpen] = useState({ id: library.prompts[0]?.id ?? null, version: null, visit: 0 });
  const unsaved = useRef(false);
  const editor = useRef(null);
  const item = library.prompts.find((p) => p.id === open.id);

  const openPrompt = (id, version = null) => {
    if (unsaved.current && !confirm("Discard your unsaved changes to this template?")) return;
    unsaved.current = false;
    setOpen((o) => ({ id, version, visit: o.visit + 1 }));
    editor.current?.scrollIntoView({ block: "start" });
  };

  return (
    <>
      {library.prompts.length > 0 && <AllPrompts prompts={library.prompts} apiKey={session.key} reload={reload} onOpen={openPrompt} />}
      <div className="workbench reverse" ref={editor}>
        <aside className="settings">
          <NewPrompt apiKey={session.key} onCreated={async (id) => { await reload(); openPrompt(id); }} />
        </aside>
        <section>
          {item
            ? <Editor key={`${open.id}-${open.visit}`} promptId={open.id} initialVersion={open.version} activeId={item.active_version_id} name={item.name} description={item.description} apiKey={session.key} reload={reload} unsaved={unsaved} />
            : <Empty title="No prompt open" />}
        </section>
      </div>
    </>
  );
}
