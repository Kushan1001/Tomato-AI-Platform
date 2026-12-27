import React, { useCallback, useId, useRef, useState } from "react";
import { Check, Copy, LoaderCircle } from "lucide-react";

export const inr = (n) =>
  n == null ? "–" : new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: n !== 0 && Math.abs(n) < 1 ? 4 : 2 }).format(n);
export const num = (n) => (n == null ? "–" : new Intl.NumberFormat("en-IN").format(n));
export const pct = (n) => (n == null ? "–" : `${Number(n.toFixed(1))}%`);
export const ms = (n) => (n == null ? "–" : n >= 1000 ? `${(n / 1000).toFixed(2)} s` : `${Math.round(n)} ms`);

/** Runs one async action at a time and keeps its busy and error state. */
export function useAction() {
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);
  const latest = useRef(0);
  const run = useCallback(async (name, fn) => {
    const id = ++latest.current;
    setBusy(name);
    setError(null);
    try {
      return await fn();
    } catch (e) {
      if (e.name !== "AbortError" && id === latest.current) setError(e);
    } finally {
      if (id === latest.current) setBusy(null);
    }
  }, []);
  return { busy, error, setError, run };
}

export function Field({ label, hint, error, as: Tag = "input", children, ...props }) {
  const id = useId();
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <Tag id={id} aria-invalid={error ? true : undefined} aria-describedby={error || hint ? `${id}-h` : undefined} {...props}>{children}</Tag>
      {(error || hint) && <small id={`${id}-h`} className={error ? "bad" : ""}>{error || hint}</small>}
    </div>
  );
}

export function Toggle({ label, hint, ...props }) {
  return (
    <label className="toggle">
      <input type="checkbox" {...props} />
      <span>{label}{hint && <small>{hint}</small>}</span>
    </label>
  );
}

export function Button({ busy, kind = "primary", children, disabled, ...props }) {
  return (
    <button type="button" className={`btn ${kind}`} disabled={disabled || busy} {...props}>
      {busy && <LoaderCircle className="spin" size={16} aria-hidden />}
      {children}
    </button>
  );
}

export function ErrorNote({ error }) {
  if (!error) return null;
  return (
    <div className="note error" role="alert">
      <b>{error.message}</b>
      {error.notes?.map((n, i) => <span key={i}>{n}</span>)}
      {(error.status || error.code) && <small>{[error.status && `HTTP ${error.status}`, error.code].filter(Boolean).join(", ")}</small>}
    </div>
  );
}

export function CopyButton({ text, label = "Copy" }) {
  const [state, setState] = useState("idle");
  const copy = async () => {
    try { await navigator.clipboard.writeText(text); setState("done"); } catch { setState("failed"); }
    setTimeout(() => setState("idle"), 1800);
  };
  return (
    <Button kind="quiet" onClick={copy}>
      {state === "done" ? <Check size={16} aria-hidden /> : <Copy size={16} aria-hidden />}
      <span aria-live="polite">{state === "done" ? "Copied" : state === "failed" ? "Select and copy by hand" : label}</span>
    </Button>
  );
}

export const Empty = ({ title, children }) => (
  <div className="empty"><b>{title}</b>{children && <p>{children}</p>}</div>
);

export function parseJson(text) {
  try { return { value: JSON.parse(text) }; } catch (e) { return { error: `Not valid JSON: ${e.message}` }; }
}
