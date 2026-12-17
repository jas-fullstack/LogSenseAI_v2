// Thin wrappers around the LogSenseAI API (see functions/ and terraform/).
// Requests go to /api/*, which vite.config.js forwards to the real API.
// Every request carries the Cognito access token; API Gateway rejects requests without one.

let accessToken;

// Called by App.jsx whenever the signed-in user (or their renewed token) changes.
export function setAccessToken(token) {
  accessToken = token;
}

// Sends a request and returns the JSON reply. `method` is "GET" or "POST";
// `params` go in the query string (?a=1&b=2); `jsonBody` (optional) is sent as JSON.
async function requestJson(method, path, params, jsonBody) {
  const query = new URLSearchParams(
    Object.entries(params).filter(([, value]) => value !== undefined && value !== ""),
  );
  const headers = accessToken ? { Authorization: `Bearer ${accessToken}` } : {};
  if (jsonBody !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch(`/api${path}?${query}`, {
    method,
    headers,
    body: jsonBody === undefined ? undefined : JSON.stringify(jsonBody),
  });
  if (response.status === 401) {
    throw new Error("Your session has expired. Sign out and sign in again.");
  }
  let body;
  try {
    body = await response.json();
  } catch {
    throw new Error(`API returned HTTP ${response.status} without JSON. Is the API running?`);
  }
  if (!response.ok) {
    throw new Error(body.error || body.message || `HTTP ${response.status}`);
  }
  return body;
}

const getJson = (path, params) => requestJson("GET", path, params);
const postJson = (path, params) => requestJson("POST", path, params);

// GET /log-groups -> { count, logGroups: [{ name, arn, createdAt, retentionInDays, storedBytes }] }
export function listLogGroups({ prefix, limit = 1000 } = {}) {
  return getJson("/log-groups", { prefix, limit });
}

// GET /logs -> { logGroup, minutes, count, events: [{ timestamp, logStream, message }] }
export function readLogs({ logGroup, minutes, limit, filter }) {
  return getJson("/logs", { log_group: logGroup, minutes, limit, filter });
}

// POST /simulate-errors (no type) -> { types: { handled: "description", ... } }
export function listErrorTypes() {
  return postJson("/simulate-errors", {});
}

// POST /simulate-errors?type=handled -> the function's reply (throws if it returned an error)
export function simulateError(type) {
  return postJson("/simulate-errors", { type });
}

// POST /analyze  body: { logGroup, timestamp, message }
// -> { summary, severity, errorType, rootCause, solution: [...], codeFix, codeSnippet, cached }
export function analyzeLog({ logGroup, timestamp, message }) {
  return requestJson("POST", "/analyze", {}, { logGroup, timestamp, message });
}

// POST /save-logs  body: { logGroup, timestamp, logStream, message, analysis (optional) } -> { id, saved }
// Stores the log event (and the AI's analysis of it) in the vector knowledge base.
export function saveLog({ logGroup, timestamp, logStream, message, analysis }) {
  return requestJson("POST", "/save-logs", {}, { logGroup, timestamp, logStream, message, analysis });
}

// POST /ask-logs  body: { question, logGroup (optional) }
// -> { answer, aiError, matches: [{ id, score, logGroup, timestamp, severity, errorType, message, analysis }] }
export function askLogs({ question, logGroup }) {
  return requestJson("POST", "/ask-logs", {}, { question, logGroup: logGroup || undefined });
}
