// Thin wrappers around the LogSenseAI API (see functions/ and terraform/).
// Requests go to /api/*, which vite.config.js forwards to the real API.
// Every request carries the Cognito access token; API Gateway rejects requests without one.

let accessToken;

// Called by App.jsx whenever the signed-in user (or their renewed token) changes.
export function setAccessToken(token) {
  accessToken = token;
}

async function getJson(path, params) {
  const query = new URLSearchParams(
    Object.entries(params).filter(([, value]) => value !== undefined && value !== ""),
  );
  const headers = accessToken ? { Authorization: `Bearer ${accessToken}` } : {};
  const response = await fetch(`/api${path}?${query}`, { headers });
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

// GET /log-groups -> { count, logGroups: [{ name, arn, createdAt, retentionInDays, storedBytes }] }
export function listLogGroups({ prefix, limit = 1000 } = {}) {
  return getJson("/log-groups", { prefix, limit });
}

// GET /logs -> { logGroup, minutes, count, events: [{ timestamp, logStream, message }] }
export function readLogs({ logGroup, minutes, limit, filter }) {
  return getJson("/logs", { log_group: logGroup, minutes, limit, filter });
}
