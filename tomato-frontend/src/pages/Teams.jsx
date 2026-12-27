import React, { useCallback, useEffect, useState } from "react";
import { api, post, setAdminKey } from "../api.js";
import { Button, CopyButton, ErrorNote, Field, inr, num, useAction } from "../ui.jsx";

const BLANK = { team_name: "", key_name: "default", rpm_limit: 60, monthly_token_budget: 100000, monthly_budget_inr: 1000 };

function CreateTeam({ onCreated }) {
  const [form, setForm] = useState(BLANK);
  const { busy, error, run } = useAction();
  const set = (name) => ({ value: form[name], onChange: (e) => setForm({ ...form, [name]: e.target.value }) });
  const submit = (e) => {
    e.preventDefault();
    run("create", async () => {
      const team = await post("/api/admin/teams", {
        team_name: form.team_name.trim(), key_name: form.key_name.trim(),
        rpm_limit: Number(form.rpm_limit), monthly_token_budget: Number(form.monthly_token_budget), monthly_budget_inr: Number(form.monthly_budget_inr),
      });
      setForm(BLANK);
      onCreated(team);
    });
  };
  return (
    <form onSubmit={submit}>
      <h2>New team</h2>
      <Field label="Team name" required {...set("team_name")} placeholder="Customer support" />
      <Field label="Key name" required {...set("key_name")} />
      <Field label="Requests per minute" type="number" min={1} step={1} required {...set("rpm_limit")} />
      <Field label="Monthly token budget" type="number" min={1} step={1} required {...set("monthly_token_budget")} />
      <Field label="Monthly spend limit (₹)" type="number" min={1} step={1} required {...set("monthly_budget_inr")} />
      <Button type="submit" busy={busy} disabled={!form.team_name.trim() || !form.key_name.trim()}>Create team</Button>
      <ErrorNote error={error} />
    </form>
  );
}

const words = (s) => s.replaceAll("_", " ");
const sentence = (s) => words(s).replace(/^./, (c) => c.toUpperCase());

function Usage({ label, used, limit, format }) {
  const share = Math.min((used / limit) * 100, 100);
  return (
    <div className="usage">
      <dt>{label}</dt>
      <dd>{format(used)} of {format(limit)}</dd>
      <div className="track"><i className={share >= 90 ? "alert" : ""} style={{ width: `${share}%` }} /></div>
    </div>
  );
}

function Policies({ team, options, onSaved }) {
  const initial = () => ({
    team_name: team.team_name, rpm_limit: team.rpm_limit, monthly_token_budget: team.monthly_token_budget, monthly_budget_inr: team.monthly_budget_inr,
    routing_policy: team.routing_policy, blocked_categories: team.blocked_categories,
  });
  const [form, setForm] = useState(initial);
  const [notice, setNotice] = useState("");
  const { busy, error, run } = useAction();
  const update = (name, value) => { setForm({ ...form, [name]: value }); setNotice(""); };
  const set = (name) => ({ value: form[name], onChange: (e) => update(name, e.target.value) });
  const submit = (e) => {
    e.preventDefault();
    run("save", async () => {
      onSaved(await api(`/api/admin/teams/${encodeURIComponent(team.team_id)}`, { method: "PATCH", body: {
        ...form, team_name: form.team_name.trim(), rpm_limit: Number(form.rpm_limit),
        monthly_token_budget: Number(form.monthly_token_budget), monthly_budget_inr: Number(form.monthly_budget_inr),
      } }));
      setNotice("Saved. New requests use these settings.");
    });
  };
  return (
    <details>
      <summary>Budgets and policies</summary>
      <form onSubmit={submit} className="policies">
        <div className="pair">
          <Field label="Team name" required maxLength={200} {...set("team_name")} />
          <Field label="Requests per minute" type="number" min={1} step={1} required {...set("rpm_limit")} />
          <Field label="Monthly token budget" type="number" min={1} step={1} required {...set("monthly_token_budget")} />
          <Field label="Monthly spend limit (₹)" type="number" min={0.01} step="any" required {...set("monthly_budget_inr")} />
        </div>
        <Field as="select" label="When the model is Automatic, choose the" {...set("routing_policy")}>
          {options.routing_policies.map((p) => <option key={p} value={p}>{sentence(p)}</option>)}
        </Field>
        <fieldset>
          <legend>Blocked topics</legend>
          <div className="topics">
            {options.blocked_categories.map((c) => (
              <label key={c} className="toggle">
                <input type="checkbox" checked={form.blocked_categories.includes(c)} onChange={(e) => update("blocked_categories", e.target.checked ? [...form.blocked_categories, c] : form.blocked_categories.filter((x) => x !== c))} />
                <span>{sentence(c)}</span>
              </label>
            ))}
          </div>
          {form.blocked_categories.filter((c) => !options.blocked_categories.includes(c)).map((c) => (
            <label key={c} className="toggle"><input type="checkbox" checked onChange={() => update("blocked_categories", form.blocked_categories.filter((x) => x !== c))} /><span>{c}</span></label>
          ))}
        </fieldset>
        <Button type="submit" busy={busy} disabled={!form.team_name.trim()}>Save changes</Button>
        <p className="notice" role="status">{notice}</p>
        <ErrorNote error={error} />
      </form>
    </details>
  );
}

function Keys({ team, onCreated }) {
  const [keys, setKeys] = useState(null);
  const [name, setName] = useState("");
  const { busy, error, run } = useAction();
  const load = () => run("load", async () => setKeys(await api(`/api/admin/teams/${encodeURIComponent(team.team_id)}/keys`)));
  const add = (e) => {
    e.preventDefault();
    run("add", async () => {
      const k = await post(`/api/admin/teams/${encodeURIComponent(team.team_id)}/keys`, { key_name: name.trim() });
      setKeys((all) => [...(all || []), k]);
      setName("");
      onCreated({ team_name: team.team_name, api_key: k.api_key });
    });
  };
  const revoke = (k) => {
    if (!confirm(`Revoke the key "${k.key_name}" for ${team.team_name}? Anything using it stops working, and this page cannot restore it.`)) return;
    run(k.id, async () => {
      await post(`/api/admin/keys/${k.id}/revoke`);
      setKeys((all) => all.map((x) => (x.id === k.id ? { ...x, is_active: false } : x)));
    });
  };
  return (
    <details onToggle={(e) => { if (e.currentTarget.open && !keys) load(); }}>
      <summary>API keys</summary>
      {!keys && busy && <p className="muted">Loading keys…</p>}
      {keys?.length === 0 && <p className="muted">This team has no keys.</p>}
      {keys?.map((k) => (
        <div className="bar" key={k.id}>
          <span>{k.key_name}</span>
          <span className={`tag ${k.is_active ? "completed" : "failed"}`}>{k.is_active ? "active" : "revoked"}</span>
          {k.is_active && <Button kind="danger" busy={busy === k.id} disabled={busy} onClick={() => revoke(k)}>Revoke</Button>}
        </div>
      ))}
      {keys && (
        <form className="inline" onSubmit={add}>
          <Field label="New key name" maxLength={200} value={name} onChange={(e) => setName(e.target.value)} />
          <Button type="submit" kind="quiet" busy={busy === "add"} disabled={busy || !name.trim()}>Create key</Button>
        </form>
      )}
      <ErrorNote error={error} />
    </details>
  );
}

function AdminSignIn({ onSignedIn }) {
  const [key, setKey] = useState("");
  const { busy, error, run } = useAction();
  const submit = (e) => {
    e.preventDefault();
    run("sign-in", async () => {
      setAdminKey(key.trim());
      try { await api("/api/admin/policies"); } catch (problem) { setAdminKey(""); throw problem; }
      onSignedIn();
    });
  };
  return (
    <section className="connect">
      <div><h2>Admin sign-in</h2></div>
      <form onSubmit={submit}>
        <Field label="Admin key" type="password" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} />
        <Button type="submit" busy={busy} disabled={!key.trim()}>Sign in</Button>
        <ErrorNote error={error} />
      </form>
    </section>
  );
}

export default function Teams({ active, connect }) {
  const [teams, setTeams] = useState(null);
  const [options, setOptions] = useState(null);
  const [created, setCreated] = useState(null);
  const { busy, error, run } = useAction();

  const load = useCallback(() => run("load", async () => {
    const [list, choices] = await Promise.all([api("/api/admin/teams"), api("/api/admin/policies")]);
    setTeams(list); setOptions(choices);
  }), [run]);
  useEffect(() => { if (active) load(); }, [active, load]);

  if (error?.status === 401 && !teams) return <AdminSignIn onSignedIn={load} />;

  return (
    <div className="workbench reverse">
      <aside className="settings">
        <CreateTeam onCreated={(t) => { setCreated(t); setTeams((all) => [...(all || []), t]); }} />
      </aside>
      <section>
        {created && (
          <div className="note secret" role="status">
            <b>Copy the API key for {created.team_name} now. It is shown only once.</b>
            <code>{created.api_key}</code>
            <div className="actions">
              <CopyButton text={created.api_key} label="Copy key" />
              <Button kind="quiet" busy={busy === "use"} onClick={() => run("use", async () => { await connect(created.api_key); location.hash = "playground"; })}>Use this team here</Button>
              <Button kind="quiet" onClick={() => setCreated(null)}>I have saved it</Button>
            </div>
          </div>
        )}
        <ErrorNote error={error} />
        {!teams && !error && <p className="muted">Loading teams…</p>}
        {teams && <h2>{teams.length === 0 ? "No teams yet" : teams.length === 1 ? "1 team" : `${teams.length} teams`}</h2>}
        <ul className="teams">
          {teams?.map((t) => (
            <li key={t.team_id}>
              <h3>{t.team_name} <small>{t.team_id}</small></h3>
              <dl>
                <div><dt>Requests per minute</dt><dd>{num(t.rpm_limit)}</dd></div>
                <div><dt>Automatic model</dt><dd>{sentence(t.routing_policy)}</dd></div>
                <Usage label="Tokens this month" used={t.used_tokens} limit={t.monthly_token_budget} format={num} />
                <Usage label="Spend this month" used={t.used_inr} limit={t.monthly_budget_inr} format={inr} />
              </dl>
              {options && <Policies team={t} options={options} onSaved={(saved) => setTeams((all) => all.map((x) => (x.team_id === saved.team_id ? saved : x)))} />}
              <Keys team={t} onCreated={(c) => { setCreated(c); scrollTo(0, 0); }} />
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
