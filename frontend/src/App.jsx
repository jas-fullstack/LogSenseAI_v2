import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useAuth } from "react-oidc-context";
import { analyzeLog, listLogGroups, readLogs, setAccessToken, simulateError } from "./api.js";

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

// The AI's answer, shown inside the popup.
function AnalysisResult({ analysis }) {
  return (
    <>
      <section>
        <h3>
          Summary <span className={`severity ${analysis.severity}`}>{analysis.severity}</span>
          {analysis.cached && <span className="muted cached-note">saved answer · no AI cost</span>}
        </h3>
        <p>{analysis.summary}</p>
        {analysis.errorType && (
          <p className="muted">
            Error type: <code>{analysis.errorType}</code>
          </p>
        )}
      </section>
      <section>
        <h3>Root cause</h3>
        <p>{analysis.rootCause}</p>
      </section>
      <section>
        <h3>How to fix it</h3>
        <ol>
          {analysis.solution.map((step, i) => (
            <li key={i}>{step}</li>
          ))}
        </ol>
      </section>
      {analysis.codeFix && (
        <section>
          <h3>Suggested code</h3>
          <pre className="modal-code">{analysis.codeFix}</pre>
        </section>
      )}
      {analysis.codeSnippet && (
        <details>
          <summary>Source code the AI looked at</summary>
          <pre className="modal-code">{analysis.codeSnippet}</pre>
        </details>
      )}
    </>
  );
}

// Popup that sends one log event to POST /analyze and shows the result.
function AnalysisModal({ logGroup, event, onClose }) {
  const [state, setState] = useState({ loading: true });
  const started = useRef(false);

  // Call the AI once when the popup opens. (The ref stops React's development
  // mode, which runs effects twice, from paying for two AI calls.)
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    analyzeLog({ logGroup, timestamp: event.timestamp, message: event.message })
      .then((analysis) => setState({ analysis }))
      .catch((e) => setState({ error: e.message }));
  }, [logGroup, event]);

  // Close with the Escape key.
  useEffect(() => {
    const onKey = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div
        className="modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="analysis-title"
        onClick={(e) => e.stopPropagation()}
      >
        <header className="modal-header">
          <h2 id="analysis-title">AI analysis</h2>
          <button onClick={onClose} aria-label="Close">
            ✕
          </button>
        </header>
        <div className="modal-body">
          <section>
            <h3>Log event</h3>
            <p className="muted">
              {new Date(event.timestamp).toLocaleString()} · {logGroup}
            </p>
            <pre className="modal-log">{event.message}</pre>
          </section>
          {state.loading && <p className="muted">Analysing with Claude… this takes a few seconds.</p>}
          {state.error && <p className="error">{state.error}</p>}
          {state.analysis && <AnalysisResult analysis={state.analysis} />}
        </div>
      </div>
    </div>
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
  const [analyzing, setAnalyzing] = useState(null); // the log event shown in the AI popup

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
            <button
              type="button"
              className="analyze-btn"
              title="Analyze this log event with AI"
              onClick={() => setAnalyzing(e)}
            >
              Analyze with AI
            </button>
          </div>
        ))}
      </div>

      {analyzing && <AnalysisModal logGroup={logGroup} event={analyzing} onClose={() => setAnalyzing(null)} />}
    </section>
  );
}

const SIMULATOR_LOG_GROUP = "/aws/lambda/logsenseai-simulate-errors";

// The error buttons, fixed in the UI. `type` must match a type in
// functions/simulate_errors/app.py (ERROR_TYPES).
const ERROR_BUTTONS = [
  {
    type: "handled",
    name: "ZeroDivisionError",
    label: "Handled exception",
    description: "Catches a divide-by-zero, logs it as ERROR and returns HTTP 500.",
    expect: "HTTP 500 · [ERROR] + traceback",
  },
  {
    type: "unhandled",
    name: "ValueError",
    label: "Unhandled crash",
    description: "Raises an exception that nothing catches, so the Lambda crashes.",
    expect: "HTTP 500 · Lambda logs the traceback",
  },
  {
    type: "validation",
    name: "ValidationError",
    label: "Bad input",
    description: "Rejects an invalid quantity with HTTP 400 and logs a WARNING.",
    expect: "HTTP 400 · [WARNING]",
  },
  {
    type: "permission",
    name: "AccessDenied",
    label: "Missing IAM permission",
    description: "Calls S3, which the Lambda's role is not allowed to use.",
    expect: "HTTP 500 · [ERROR] AccessDenied",
  },
  {
    type: "timeout",
    name: "Task timed out",
    label: "Lambda timeout",
    description: "Runs longer than the function's 10-second time limit.",
    expect: "Fails after ~10 s · 'Task timed out'",
  },
  {
    type: "warning",
    name: "Warning",
    label: "Warning only",
    description: "Succeeds, but logs a WARNING about disk usage.",
    expect: "HTTP 200 · [WARNING]",
  },
];

// One card per error. Clicking "Generate error" calls the simulate_errors Lambda, which fails
// on purpose, so there are real errors in CloudWatch to look at.
function ErrorSimulator({ onViewLogs, onGenerated }) {
  const [running, setRunning] = useState("");
  const [lastResult, setLastResult] = useState({}); // type -> { ok, text, seconds, at }

  const generate = async (type) => {
    setRunning(type);
    const started = Date.now();
    let outcome;
    try {
      const body = await simulateError(type);
      outcome = { ok: true, text: body.message ?? JSON.stringify(body) };
    } catch (e) {
      outcome = { ok: false, text: e.message };
    }
    const seconds = ((Date.now() - started) / 1000).toFixed(1);
    setLastResult((prev) => ({ ...prev, [type]: { ...outcome, seconds, at: new Date().toLocaleTimeString() } }));
    setRunning("");
    onGenerated(); // refresh the sidebar so the log group shows up
  };

  return (
    <section className="simulator">
      <header className="simulator-header">
        <div>
          <h1>Error simulator</h1>
          <p className="muted">
            Each card makes the <code>simulate_errors</code> Lambda fail in a different way. The errors are written
            to the log group <code>{SIMULATOR_LOG_GROUP}</code>, which appears in the sidebar within about 10
            seconds.
          </p>
        </div>
        <button onClick={() => onViewLogs(SIMULATOR_LOG_GROUP)}>View its logs →</button>
      </header>

      <div className="error-cards">
        {ERROR_BUTTONS.map(({ type, name, label, description, expect }) => {
          const result = lastResult[type];
          return (
            <article key={type} className="error-card">
              <h3 className="error-name">{name}</h3>
              <p className="error-label">
                {label} <code>type={type}</code>
              </p>
              <p className="muted">{description}</p>
              <p className="error-expect">Expect: {expect}</p>
              <button className="primary" onClick={() => generate(type)} disabled={running !== ""}>
                {running === type ? "Generating…" : "Generate error"}
              </button>
              {result && (
                <p className={result.ok ? "card-result ok" : "card-result fail"}>
                  {result.at} · {result.seconds}s · {result.text}
                </p>
              )}
            </article>
          );
        })}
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
  const [tab, setTab] = useState("logs"); // "logs" | "simulator"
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

  // After an error is generated, reload the log groups a few times: CloudWatch needs a few
  // seconds to create a new log group and to receive the log lines.
  const refreshTimers = useRef([]);
  const refreshGroupsSoon = useCallback(() => {
    refreshTimers.current.forEach(clearTimeout);
    refreshTimers.current = [3_000, 10_000].map((ms) => setTimeout(loadGroups, ms));
  }, [loadGroups]);
  useEffect(() => () => refreshTimers.current.forEach(clearTimeout), []);

  // Picking a log group (sidebar or "View its logs") always shows the Logs tab.
  const showLogGroup = (name) => {
    setSelected(name);
    setTab("logs");
  };

  return (
    <div className="app">
      <LogGroupList
        groups={groups}
        selected={selected}
        onSelect={showLogGroup}
        loading={loading}
        error={error}
        onRefresh={loadGroups}
        footer={<UserBar email={email} onSignOut={onSignOut} />}
      />
      <main>
        <nav className="tabs">
          <button className={tab === "logs" ? "tab active" : "tab"} onClick={() => setTab("logs")}>
            Logs
          </button>
          <button className={tab === "simulator" ? "tab active" : "tab"} onClick={() => setTab("simulator")}>
            Error simulator
          </button>
        </nav>
        <div className="tab-content">
          {tab === "simulator" ? (
            <ErrorSimulator onViewLogs={showLogGroup} onGenerated={refreshGroupsSoon} />
          ) : selected ? (
            // key resets filters and results when switching groups
            <LogViewer key={selected} logGroup={selected} />
          ) : (
            <div className="placeholder">
              <h1>LogSenseAI</h1>
              <p className="muted">
                Select a log group on the left to see its logs, or open the <strong>Error simulator</strong> tab to
                create some errors.
              </p>
            </div>
          )}
        </div>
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
