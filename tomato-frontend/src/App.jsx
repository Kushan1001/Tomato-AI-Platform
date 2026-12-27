import React, { useCallback, useEffect, useRef, useState } from "react";
import { ChartNoAxesColumn, Copy, FileText, FlaskConical, KeyRound, MessageSquare, ReceiptIndianRupee } from "lucide-react";
import { api, post } from "./api.js";
import { Button, ErrorNote, Field, useAction } from "./ui.jsx";
import Overview from "./pages/Overview.jsx";
import Playground from "./pages/Playground.jsx";
import Prompts from "./pages/Prompts.jsx";
import Evaluations from "./pages/Evaluations.jsx";
import Refunds from "./pages/Refunds.jsx";
import Shadow from "./pages/Shadow.jsx";
import Teams from "./pages/Teams.jsx";

const PAGES = [
  { id: "overview", label: "Overview", icon: ChartNoAxesColumn, view: Overview, needsKey: true },
  { id: "playground", label: "Playground", icon: MessageSquare, view: Playground, needsKey: true },
  { id: "prompts", label: "Prompts", icon: FileText, view: Prompts, needsKey: true, needsLibrary: true },
  { id: "evaluations", label: "Evaluations", icon: FlaskConical, view: Evaluations, needsKey: true, needsLibrary: true },
  { id: "refunds", label: "Refund agent", icon: ReceiptIndianRupee, view: Refunds, needsKey: true },
  { id: "shadow", label: "Shadow test", icon: Copy, view: Shadow, needsKey: true },
  { id: "teams", label: "Teams and keys", icon: KeyRound, view: Teams },
];

const pageFromHash = () => PAGES.find((p) => p.id === location.hash.slice(1))?.id || "overview";

function useHealth() {
  const [healthy, setHealthy] = useState(null);
  useEffect(() => {
    let live = true;
    const check = () => api("/health").then(() => live && setHealthy(true), () => live && setHealthy(false));
    check();
    const timer = setInterval(check, 15000);
    return () => { live = false; clearInterval(timer); };
  }, []);
  return healthy;
}

/** Prompts, datasets and recent runs, shared by the Prompts and Evaluations pages. */
function useLibrary(key) {
  const [state, setState] = useState({});
  const current = useRef(key);
  current.current = key;
  const reload = useCallback(async () => {
    if (!key) return;
    try {
      const [{ prompts }, { datasets }, { runs }] = await Promise.all(
        ["/api/prompts", "/api/evals/datasets", "/api/evals/runs"].map((path) => api(path, { key })));
      if (current.current === key) setState({ key, library: { prompts, datasets, runs } });
    } catch (error) {
      // Keep showing the last good lists if a refresh fails.
      if (current.current === key) setState((s) => (s.key === key && s.library ? s : { key, error }));
    }
  }, [key]);
  useEffect(() => { reload(); }, [reload]);
  return { ...(state.key === key ? state : {}), reload };
}

function Connect({ connect }) {
  const [key, setKey] = useState("");
  const { busy, error, run } = useAction();
  const submit = (e) => { e.preventDefault(); run("connect", () => connect(key.trim())); };
  // Only offered when the server allows self-service teams (ENABLE_EVAL_HOOKS).
  const [quick, setQuick] = useState(false);
  useEffect(() => { api("/api/eval/providers").then((r) => setQuick(Array.isArray(r.providers)), () => {}); }, []);
  const quickLogin = () => run("quick", async () => connect((await post("/api/eval/team", {})).api_key));
  return (
    <section className="connect">
      <div>
        <h2>Connect a team to begin</h2>
        <div className="quick">
          {quick && <Button busy={busy === "quick"} disabled={busy} onClick={quickLogin}>Quick login</Button>}
          <a href="#teams">Create an API key</a>
        </div>
      </div>
      <form onSubmit={submit}>
        <Field label="Team API key" type="password" autoComplete="off" placeholder="tomato_…" value={key} onChange={(e) => setKey(e.target.value)} />
        <Button type="submit" busy={busy === "connect"} disabled={busy || !key.trim()}>Connect</Button>
        <ErrorNote error={error} />
      </form>
    </section>
  );
}

export default function App() {
  const [page, setPage] = useState(pageFromHash);
  const [visited, setVisited] = useState(() => new Set([pageFromHash()]));
  const [session, setSession] = useState(null); // { key, teamId }, memory only
  const { library, error: libraryError, reload } = useLibrary(session?.key);
  const healthy = useHealth();

  useEffect(() => {
    const onHash = () => {
      const next = pageFromHash();
      setPage(next);
      setVisited((v) => new Set(v).add(next));
      scrollTo(0, 0);
    };
    addEventListener("hashchange", onHash);
    return () => removeEventListener("hashchange", onHash);
  }, []);

  const connect = useCallback(async (key) => {
    const { team_id } = await api("/api/dashboard/metrics?hours=1", { key });
    setSession({ key, teamId: team_id });
  }, []);

  const status = healthy === null ? "Checking API" : healthy ? "API online" : "API offline";

  return (
    <div className="shell">
      <header className="side">
        <a className="brand" href="#overview">
          <svg viewBox="0 0 32 32" width="34" height="34" aria-hidden="true">
            <ellipse cx="16" cy="18.5" rx="13" ry="11.5" fill="#fff" />
            <path d="M16 10 8 7l5.500-.5L16 2l2.500 4.500L24 7z" fill="#8fd08a" />
          </svg>
          Tomato AI
        </a>
        <nav aria-label="Main">
          {PAGES.map(({ id, label, icon: Icon }) => (
            <a key={id} href={`#${id}`} aria-current={page === id ? "page" : undefined}><Icon size={18} aria-hidden /> {label}</a>
          ))}
        </nav>
        <div className="session">
          <span className={`health ${healthy === false ? "off" : healthy ? "on" : ""}`} role="status">{status}</span>
          {session && (
            <>
              <span className="team">Connected as <b>{session.teamId}</b></span>
              <button type="button" onClick={() => setSession(null)}>Disconnect</button>
            </>
          )}
        </div>
      </header>
      <main>
        {PAGES.filter((p) => visited.has(p.id)).map(({ id, label, view: View, needsKey, needsLibrary }) => (
          <div key={id} hidden={page !== id} className="page">
            <h1>{label}</h1>
            {needsKey && !session
              ? <Connect connect={connect} />
              : needsLibrary && !library
                ? libraryError
                  ? <><ErrorNote error={libraryError} /><Button kind="quiet" onClick={reload}>Try again</Button></>
                  : <p className="muted">Loading…</p>
                : <View key={needsKey ? session.key : id} active={page === id} session={session} connect={connect} library={library} reload={reload} />}
          </div>
        ))}
      </main>
    </div>
  );
}
