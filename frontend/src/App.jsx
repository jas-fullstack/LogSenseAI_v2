import { useCallback, useEffect, useMemo, useState } from "react";
import { useAuth } from "react-oidc-context";
import { listLogGroups, readLogs, setAccessToken } from "./api.js";

const TIME_RANGES = [
  { label: "Last 15 minutes", minutes: 15 },
  { label: "Last 1 hour", minutes: 60 },
  { label: "Last 6 hours", minutes: 360 },
  { label: "Last 24 hours", minutes: 1440 },
];
const LIMITS = [100, 500, 1000];
const AUTO_REFRESH_MS = 10_000;

function formatBytes(bytes) {
  if (bytes == null) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
}

// Guess a level from the message so errors stand out.
function levelOf(message) {
  if (/\b(ERROR|CRITICAL|FATAL|Traceback|Exception)\b/i.test(message)) return "error";
  if (/\bWARN(ING)?\b/i.test(message)) return "warn";
  if (/^(START|END|REPORT|INIT_START)\b/.test(message)) return "system";
  return "info";
}

function LogGroupList({ groups, selected, onSelect, loading, error, onRefresh, footer }) {
  const [search, setSearch] = useState("");
  const visible = useMemo(
    () => groups.filter((g) => g.name.toLowerCase().includes(search.toLowerCase())),
    [groups, search],
  );

  return (
    <aside className="sidebar">
      <div className="sidebar-header">
        <h2>Log groups</h2>
        <button onClick={onRefresh} disabled={loading} title="Reload log groups">
          ↻
        </button>
      </div>
      <input
        className="search"
        placeholder="Search log groups…"
        value={search}
        onChange={(e) => setSearch(e.target.value)}
      />
      {error && <p className="error">{error}</p>}
      {loading && groups.length === 0 && <p className="muted">Loading…</p>}
      {!loading && !error && visible.length === 0 && <p className="muted">No log groups found.</p>}
      <ul className="group-list">
        {visible.map((g) => (
          <li key={g.name}>
            <button
              className={g.name === selected ? "group active" : "group"}
              onClick={() => onSelect(g.name)}
              title={g.arn}
            >
              <span className="group-name">{g.name}</span>
              <span className="group-meta">
                {formatBytes(g.storedBytes)}
                {g.retentionInDays ? ` · ${g.retentionInDays}d retention` : " · never expires"}
              </span>
            </button>
          </li>
        ))}
      </ul>
      {footer}
    </aside>
  );
}

function LogViewer({ logGroup }) {
  const [minutes, setMinutes] = useState(60);
  const [limit, setLimit] = useState(500);
  const [filterInput, setFilterInput] = useState("");
  const [filter, setFilter] = useState("");
  const [autoRefresh, setAutoRefresh] = useState(false);
  const [newestFirst, setNewestFirst] = useState(true);
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      setResult(await readLogs({ logGroup, minutes, limit, filter }));
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }, [logGroup, minutes, limit, filter]);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    if (!autoRefresh) return undefined;
    const id = setInterval(load, AUTO_REFRESH_MS);
    return () => clearInterval(id);
  }, [autoRefresh, load]);

  const events = useMemo(() => {
    const list = result?.events ?? [];
    return newestFirst ? [...list].reverse() : list;
  }, [result, newestFirst]);

  return (
    <section className="viewer">
      <header className="viewer-header">
        <h1>{logGroup}</h1>
        <div className="controls">
          <select value={minutes} onChange={(e) => setMinutes(Number(e.target.value))}>
            {TIME_RANGES.map((r) => (
              <option key={r.minutes} value={r.minutes}>
                {r.label}
              </option>
            ))}
          </select>
          <select value={limit} onChange={(e) => setLimit(Number(e.target.value))}>
            {LIMITS.map((n) => (
              <option key={n} value={n}>
                Up to {n} events
              </option>
            ))}
          </select>
          <form
            className="filter-form"
            onSubmit={(e) => {
              e.preventDefault();
              setFilter(filterInput.trim());
            }}
          >
            <input
              placeholder='Filter pattern, e.g. ERROR or "hello invoked"'
              value={filterInput}
              onChange={(e) => setFilterInput(e.target.value)}
            />
            <button type="submit">Apply</button>
          </form>
          <label className="toggle">
            <input type="checkbox" checked={newestFirst} onChange={(e) => setNewestFirst(e.target.checked)} />
            Newest first
          </label>
          <label className="toggle">
            <input type="checkbox" checked={autoRefresh} onChange={(e) => setAutoRefresh(e.target.checked)} />
            Auto-refresh (10s)
          </label>
          <button onClick={load} disabled={loading}>
            {loading ? "Loading…" : "Refresh"}
          </button>
        </div>
      </header>

      {error && <p className="error">{error}</p>}
      {result && (
        <p className="muted summary">
          {result.count} event{result.count === 1 ? "" : "s"} in the last {result.minutes} minutes
          {filter && <> matching <code>{filter}</code></>}
          {result.count >= limit && (
            <span className="warn-text">
              {" "}
              · limit reached: showing the earliest {limit} events of this time range. Narrow the range or raise
              the limit to see the latest ones.
            </span>
          )}
        </p>
      )}

      <div className="log-table">
        {events.length === 0 && !loading && !error && <p className="muted empty">No log events in this time range.</p>}
        {events.map((e, i) => (
          <div key={`${e.timestamp}-${i}`} className={`log-row ${levelOf(e.message)}`}>
            <time title={`${e.timestamp}\n${e.logStream ?? ""}`}>{new Date(e.timestamp).toLocaleString()}</time>
            <pre>{e.message}</pre>
            <button type="button" className="analyze-btn" title="Analyze this log event with AI">
              Analyze with AI
            </button>
          </div>
          
        ))}
      </div>
    </section>
  );
}

function UserBar({ email, onSignOut }) {
  return (
    <div className="user-bar">
      <span className="user-email" title={email}>
        {email}
      </span>
      <button onClick={onSignOut}>Sign out</button>
    </div>
  );
}

function Dashboard({ email, onSignOut }) {
  const [groups, setGroups] = useState([]);
  const [selected, setSelected] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const loadGroups = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const data = await listLogGroups();
      setGroups(data.logGroups);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadGroups();
  }, [loadGroups]);

  return (
    <div className="app">
      <LogGroupList
        groups={groups}
        selected={selected}
        onSelect={setSelected}
        loading={loading}
        error={error}
        onRefresh={loadGroups}
        footer={<UserBar email={email} onSignOut={onSignOut} />}
      />
      <main>
        {selected ? (
          // key resets filters and results when switching groups
          <LogViewer key={selected} logGroup={selected} />
        ) : (
          <div className="placeholder">
            <h1>LogSenseAI</h1>
            <p className="muted">Select a log group on the left to see its logs.</p>
          </div>
        )}
      </main>
    </div>
  );
}

// Sign-in gate: only signed-in users see the dashboard.
export default function App() {
  const auth = useAuth();

  // Keep the API client's token in step with the current (possibly renewed) login.
  setAccessToken(auth.user?.access_token);

  const signOut = () => {
    const domain = import.meta.env.VITE_COGNITO_DOMAIN;
    const clientId = import.meta.env.VITE_COGNITO_CLIENT_ID;
    // Forget the tokens here, then end the Cognito session so the next sign-in asks for a password.
    auth.removeUser();
    window.location.href =
      `${domain}/logout?client_id=${encodeURIComponent(clientId)}` +
      `&logout_uri=${encodeURIComponent(window.location.origin)}`;
  };

  if (auth.isLoading || auth.activeNavigator) {
    return <div className="center-screen muted">Signing in…</div>;
  }

  if (auth.isAuthenticated) {
    return <Dashboard email={auth.user?.profile?.email ?? ""} onSignOut={signOut} />;
  }

  return (
    <div className="center-screen">
      <h1>LogSenseAI</h1>
      <p className="muted">Sign in to view your CloudWatch logs.</p>
      {auth.error && <p className="error">Sign-in failed: {auth.error.message}</p>}
      <button className="primary" onClick={() => auth.signinRedirect()}>
        Sign in
      </button>
    </div>
  );
}
