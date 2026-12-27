import React, { useEffect, useRef, useState } from "react";
import { MODELS, post, streamChat } from "../api.js";
import { Button, CopyButton, Empty, ErrorNote, Field, ms, num, parseJson, Toggle, useAction } from "../ui.jsx";

const SCHEMA = JSON.stringify({
  type: "object",
  properties: { sentiment: { type: "string", enum: ["positive", "neutral", "negative"] }, summary: { type: "string" } },
  required: ["sentiment", "summary"],
  additionalProperties: false,
}, null, 2);

const pretty = (text) => { const { value } = parseJson(text); return value && typeof value === "object" ? JSON.stringify(value, null, 2) : text; };

export default function Playground({ session }) {
  const [model, setModel] = useState("auto");
  const [system, setSystem] = useState("");
  const [stream, setStream] = useState(true);
  const [useSchema, setUseSchema] = useState(false);
  const [schema, setSchema] = useState(SCHEMA);
  const [chaos, setChaos] = useState("");
  const [messages, setMessages] = useState([]);
  const [draft, setDraft] = useState("");
  const { busy, error, setError, run } = useAction();
  const abort = useRef(null);
  const end = useRef(null);

  useEffect(() => () => abort.current?.abort(), []);
  useEffect(() => { if (messages.length) end.current?.scrollIntoView({ block: "nearest" }); }, [messages]);

  const schemaResult = parseJson(schema);
  const schemaError = useSchema && (schemaResult.error || (typeof schemaResult.value !== "object" || !schemaResult.value || Array.isArray(schemaResult.value) ? "The schema must be a JSON object." : null));

  const sendMessage = () => {
    const text = draft.trim();
    if (!text || busy || schemaError) return;
    const history = [...messages, { role: "user", content: text }];
    const body = {
      model,
      messages: [...(system.trim() ? [{ role: "system", content: system.trim() }] : []), ...history.map(({ role, content }) => ({ role, content }))],
      stream: stream && !useSchema,
      ...(useSchema && { response_format: { type: "json_schema", json_schema: { name: "response", schema: schemaResult.value } } }),
    };
    abort.current = new AbortController();
    const options = { key: session.key, signal: abort.current.signal, headers: chaos ? { "X-Tomato-Chaos": `fail-provider=${chaos}` } : {} };
    const started = performance.now();
    setMessages(history);
    setDraft("");

    run("send", async () => {
      const reply = { role: "assistant", content: "", model: null, usage: null };
      const show = () => setMessages([...history, { ...reply }]);
      try {
        if (body.stream) {
          await streamChat(body, {
            ...options,
            onChunk: (chunk) => {
              reply.content += chunk.choices?.[0]?.delta?.content || "";
              reply.model = chunk.model || reply.model;
              reply.usage = chunk.usage || reply.usage;
              if (reply.content) show();
            },
          });
        } else {
          const data = await post("/v1/chat/completions", body, options);
          reply.content = data.choices?.[0]?.message?.content || "";
          reply.model = data.model;
          reply.usage = data.usage;
        }
        reply.elapsed = performance.now() - started;
        reply.json = useSchema;
        if (!reply.content) reply.content = "(The model returned an empty reply.)";
        show();
      } catch (e) {
        if (reply.content) { reply.partial = true; show(); }
        else { setMessages(messages); setDraft(text); }
        throw e;
      }
    });
  };

  return (
    <div className="workbench">
      <section className="chat">
        <div className="thread" aria-live="polite">
          {messages.length === 0 && (
            <Empty title="Send a message to start" />
          )}
          {messages.map((m, i) => (
            <article key={i} className={m.role}>
              {m.json ? <pre>{pretty(m.content)}</pre> : <p>{m.content}</p>}
              {m.role === "assistant" && (
                <footer>
                  {m.partial && <span>Incomplete</span>}
                  {m.model && <span>{m.model}</span>}
                  {m.elapsed && <span>{ms(m.elapsed)}</span>}
                  {m.usage && <span>{num(m.usage.prompt_tokens)} tokens in, {num(m.usage.completion_tokens)} out</span>}
                  {(m.elapsed || m.partial) && <CopyButton text={m.content} />}
                </footer>
              )}
            </article>
          ))}
          {busy && messages.at(-1)?.role === "user" && <p className="muted">Waiting for the model…</p>}
          <ErrorNote error={error} />
          <div ref={end} />
        </div>
        <form className="composer" onSubmit={(e) => { e.preventDefault(); sendMessage(); }}>
          <textarea aria-label="Message" rows={3} placeholder="Write a message. Enter sends, Shift+Enter adds a line." value={draft} onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); sendMessage(); } }} />
          <div className="actions">
            {busy
              ? <Button kind="quiet" onClick={() => abort.current.abort()}>Stop</Button>
              : <Button type="submit" disabled={!draft.trim() || Boolean(schemaError)}>Send</Button>}
            <Button kind="quiet" disabled={!messages.length || busy} onClick={() => { setMessages([]); setError(null); }}>Clear chat</Button>
          </div>
        </form>
      </section>
      <aside className="settings">
        <h2>Request settings</h2>
        <Field as="select" label="Model" value={model} onChange={(e) => setModel(e.target.value)}>
          <option value="auto">Automatic</option>
          {MODELS.map((m) => <option key={m.model} value={`${m.provider}:${m.model}`}>{m.label}</option>)}
        </Field>
        <Field as="textarea" rows={4} label="System prompt" placeholder="Optional" value={system} onChange={(e) => setSystem(e.target.value)} />
        <Toggle label="Stream the reply" hint={useSchema ? "Not available with a JSON schema." : undefined} checked={stream && !useSchema} disabled={useSchema} onChange={(e) => setStream(e.target.checked)} />
        <Toggle label="Require a JSON schema" checked={useSchema} onChange={(e) => setUseSchema(e.target.checked)} />
        {useSchema && <Field as="textarea" className="code" rows={12} spellCheck={false} label="JSON schema" value={schema} onChange={(e) => setSchema(e.target.value)} error={schemaError} />}
        <Field as="select" label="Simulate an outage" value={chaos} onChange={(e) => setChaos(e.target.value)}>
          <option value="">None</option>
          <option value="openai">OpenAI is down</option>
          <option value="gemini">Gemini is down</option>
        </Field>
      </aside>
    </div>
  );
}
