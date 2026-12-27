const BASE = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");

// Mirrors MODEL_CATALOGUE in app/gateway/router.py; the API has no endpoint that lists models.
export const MODELS = [
  { provider: "openai", model: "gpt-4o-mini", label: "GPT-4o mini" },
  { provider: "gemini", model: "gemini-3.5-flash-lite", label: "Gemini 3.5 Flash Lite" },
];

export class ApiError extends Error {
  constructor(message, { status, code, notes = [] } = {}) {
    super(message);
    this.status = status;
    this.code = code;
    this.notes = notes;
  }
}

async function toError(response) {
  const text = await response.text().catch(() => "");
  let detail;
  try { detail = JSON.parse(text).detail; } catch { /* not a JSON body */ }

  // The refund agent wraps the gateway's own error body as a string.
  if (typeof detail?.gateway_error === "string") {
    try { detail = JSON.parse(detail.gateway_error).detail ?? detail; } catch { detail = detail.gateway_error; }
  }

  const { status } = response;
  // FastAPI request validation errors arrive as a list.
  if (Array.isArray(detail)) {
    return new ApiError("The request was not valid.", {
      status, code: "validation_error",
      notes: detail.map((d) => `${(d.loc || []).filter((x) => x !== "body").join(".")}: ${d.msg}`),
    });
  }
  if (detail && typeof detail === "object") {
    const notes = [];
    if (detail.category) notes.push(`Category: ${detail.category.replaceAll("_", " ")}`);
    if (detail.validation_error) notes.push(detail.validation_error);
    const wait = response.headers.get("Retry-After");
    if (wait) notes.push(`Try again in ${wait} seconds.`);
    return new ApiError(detail.message || "The request failed.", { status, code: detail.error, notes });
  }
  return new ApiError(detail || `The server returned an error (HTTP ${status}). Check the backend log for details.`, { status });
}

// The admin key stays in memory only. In development the Vite server adds it instead.
let adminKey = "";
export const setAdminKey = (key) => { adminKey = key; };

async function send(path, { method = "GET", key, headers = {}, body, signal } = {}) {
  let response;
  try {
    response = await fetch(BASE + path, {
      method,
      signal,
      headers: {
        ...(adminKey && path.startsWith("/api/admin/") && { "X-Admin-Key": adminKey }),
        ...(key && { Authorization: `Bearer ${key}` }),
        ...(body !== undefined && { "Content-Type": "application/json" }),
        ...headers,
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new ApiError("Could not reach the API. Check that the backend is running.", { code: "network_error" });
  }
  if (!response.ok) throw await toError(response);
  return response;
}

export const api = async (path, options) => (await send(path, options)).json();
export const post = (path, body, options) => api(path, { ...options, method: "POST", body });

/** Chat completions with stream: true. Calls onChunk with each OpenAI-style chunk. */
export async function streamChat(body, { onChunk, ...options }) {
  const response = await send("/v1/chat/completions", { ...options, method: "POST", body });
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let finished = false;

  const readLine = (line) => {
    if (!line.startsWith("data:")) return;
    const data = line.slice(5).trim();
    if (data === "[DONE]") finished = true;
    else if (data) onChunk(JSON.parse(data));
  };

  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop();
      lines.forEach(readLine);
    }
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new ApiError("The stream was interrupted before the reply finished.", { code: "stream_interrupted" });
  }
  readLine(buffer);
  if (!finished) throw new ApiError("The stream ended before the reply finished.", { code: "stream_interrupted" });
}
