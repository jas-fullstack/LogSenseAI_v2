// Thin wrappers around the LogSenseAI API (see functions/ and terraform/).
// Requests go to /api/*, which vite.config.js forwards to the real API.

async function getJson(path, params) {
  const query = new URLSearchParams(
    Object.entries(params).filter(([, value]) => value !== undefined && value !== ""),
  );
  const response = await fetch(`/api${path}?${query}`);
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
