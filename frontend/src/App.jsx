import { useCallback, useEffect, useState } from "react";

const API_BASE = (import.meta.env.VITE_API_URL || "/api").replace(/\/+$/, "");

export default function App() {
  const [status, setStatus] = useState("checking");

  const checkHealth = useCallback(async () => {
    setStatus("checking");
    try {
      const response = await fetch(`${API_BASE}/health`);
      if (!response.ok) {
        setStatus("degraded");
        return;
      }
      const data = await response.json();
      setStatus(data.status === "ok" && data.database === "ok" ? "ok" : "degraded");
    } catch {
      setStatus("unreachable");
    }
  }, []);

  useEffect(() => {
    checkHealth();
  }, [checkHealth]);

  const badge = {
    checking: { label: "Checking...", className: "badge badge-pending" },
    ok: { label: "Connected", className: "badge badge-ok" },
    degraded: { label: "Database unavailable", className: "badge badge-error" },
    unreachable: { label: "API unreachable", className: "badge badge-error" },
  }[status];

  return (
    <main className="page">
      <section className="card" aria-label="DriveAlert setup status">
        <h1 className="title">DriveAlert</h1>
        <p className="subtitle">DAU MSc IT 202512 placement drive tracker</p>

        <div className="status-row">
          <span>Backend &amp; database</span>
          <span className={badge.className}>{badge.label}</span>
        </div>

        <button className="retry-btn" type="button" onClick={checkHealth}>
          Recheck status
        </button>
      </section>
    </main>
  );
}
