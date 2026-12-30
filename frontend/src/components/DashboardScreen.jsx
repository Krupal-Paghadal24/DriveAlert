import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../api.js";
import { formatDeadlineIst, formatTimeLeft } from "../utils/dates.js";
import { companyInitial, safeHttpUrl, statusLabel, summarizeRules } from "../utils/format.js";
import {
  AlertCircleIcon,
  CheckCircleIcon,
  ClockIcon,
  ExternalLinkIcon,
} from "./Icons.jsx";

const TABS = [
  { id: "open", label: "Upcoming" },
  { id: "closed", label: "Closed" },
  { id: "cancelled", label: "Cancelled" },
];

export default function DashboardScreen({ onNavigate }) {
  const [drives, setDrives] = useState([]);
  const [activeTab, setActiveTab] = useState("open");
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [actionError, setActionError] = useState("");
  const [wakingUp, setWakingUp] = useState(false);
  const [busyIds, setBusyIds] = useState(() => new Set());
  const [nowMs, setNowMs] = useState(() => Date.now());
  const inFlightIdsRef = useRef(new Set());

  const loadDrives = useCallback(async () => {
    setLoading(true);
    setLoadError("");
    setActionError("");
    try {
      const data = await api.listDrives({ onSlow: setWakingUp });
      setDrives(Array.isArray(data) ? data : []);
      setNowMs(Date.now());
    } catch (err) {
      setLoadError(err.message);
    } finally {
      setLoading(false);
      setWakingUp(false);
    }
  }, []);

  useEffect(() => {
    loadDrives();
  }, [loadDrives]);

  useEffect(() => {
    const timer = setInterval(() => setNowMs(Date.now()), 30000);
    return () => clearInterval(timer);
  }, []);

  const grouped = useMemo(() => {
    const buckets = { open: [], closed: [], cancelled: [] };
    for (const drive of drives) {
      if (drive.status === "cancelled") buckets.cancelled.push(drive);
      else if (drive.status === "closed") buckets.closed.push(drive);
      else buckets.open.push(drive);
    }
    return buckets;
  }, [drives]);

  const visibleDrives = grouped[activeTab] || [];

  async function toggleApplied(drive) {
    if (inFlightIdsRef.current.has(drive.id)) return;
    inFlightIdsRef.current.add(drive.id);
    setBusyIds((prev) => new Set(prev).add(drive.id));
    setActionError("");

    try {
      const res = drive.applied
        ? await api.unmarkApplied(drive.id, { onSlow: setWakingUp })
        : await api.markApplied(drive.id, { onSlow: setWakingUp });

      setDrives((prev) =>
        prev.map((item) =>
          item.id === drive.id
            ? { ...item, applied: Boolean(res.applied), applied_at: res.applied_at ?? null }
            : item
        )
      );
    } catch (err) {
      setActionError(err.message);
      if (err.status === 404 || err.status === 409) {
        loadDrives();
      }
    } finally {
      inFlightIdsRef.current.delete(drive.id);
      setBusyIds((prev) => {
        const next = new Set(prev);
        next.delete(drive.id);
        return next;
      });
      setWakingUp(false);
    }
  }

  function renderEligibility(drive) {
    const elig = drive.eligibility || { eligible: false, status: "incomplete_profile", reasons: [] };

    if (elig.status === "eligible") {
      return (
        <div className="elig-block">
          <span className="pill pill-eligible">
            <CheckCircleIcon size={14} />
            <span>Eligible</span>
          </span>
          <span className="elig-text">Meets the listed requirements.</span>
        </div>
      );
    }

    if (elig.status === "incomplete_profile") {
      return (
        <div className="elig-block">
          <span className="pill pill-amber">
            <AlertCircleIcon size={14} />
            <span>Complete your profile</span>
          </span>
          <div className="elig-reasons">
            {elig.reasons.map((reason, idx) => (
              <p key={idx} className="elig-reason-line">
                {reason}
              </p>
            ))}
            <button
              type="button"
              className="text-link-btn inline-link"
              onClick={() => onNavigate("/profile")}
            >
              Update profile
            </button>
          </div>
        </div>
      );
    }

    return (
      <div className="elig-block">
        <span className="pill pill-ineligible">
          <AlertCircleIcon size={14} />
          <span>Not eligible</span>
        </span>
        <div className="elig-reasons">
          {elig.reasons.map((reason, idx) => (
            <p key={idx} className="elig-reason-line">
              {reason}
            </p>
          ))}
        </div>
      </div>
    );
  }

  function renderActionButton(drive) {
    const isBusy = busyIds.has(drive.id);
    if (drive.applied) {
      return (
        <button
          type="button"
          className="btn btn-applied btn-sm"
          onClick={() => toggleApplied(drive)}
          disabled={isBusy}
          title="Click to unmark applied"
        >
          <CheckCircleIcon size={15} />
          <span>{isBusy ? "Updating..." : "Applied"}</span>
        </button>
      );
    }

    if (drive.status === "cancelled") {
      return (
        <button type="button" className="btn btn-muted btn-sm" disabled>
          Cancelled
        </button>
      );
    }

    if (drive.eligibility?.status === "ineligible") {
      return (
        <button type="button" className="btn btn-muted btn-sm" disabled>
          Not eligible
        </button>
      );
    }

    return (
      <button
        type="button"
        className="btn btn-secondary btn-sm"
        onClick={() => toggleApplied(drive)}
        disabled={isBusy}
      >
        {isBusy ? "Saving..." : "Mark applied"}
      </button>
    );
  }

  return (
    <section className="page-section" aria-label="Placement drives">
      <div className="page-head">
        <div>
          <p className="eyebrow">STUDENT VIEW</p>
          <h1 className="page-title">Placement drives</h1>
          <p className="page-subtitle">
            Check the deadline, review your eligibility, and keep your applications straight.
          </p>
        </div>
        <div className="sort-pill">
          <ClockIcon size={14} />
          <span>Sorted by nearest deadline</span>
        </div>
      </div>

      <div className="tabs-row" role="tablist" aria-label="Drive status filter">
        {TABS.map((tab) => {
          const count = grouped[tab.id].length;
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={active}
              className={`tab-pill ${active ? "tab-pill-active" : ""}`}
              onClick={() => setActiveTab(tab.id)}
            >
              <span>{tab.label}</span>
              <span className="tab-count">{count}</span>
            </button>
          );
        })}
      </div>

      {wakingUp ? (
        <div className="banner banner-info" role="status">
          <AlertCircleIcon />
          <span>Server is waking up — this can take up to a minute. Please wait.</span>
        </div>
      ) : null}

      {actionError ? (
        <div className="banner banner-error" role="alert">
          <AlertCircleIcon />
          <span>{actionError}</span>
        </div>
      ) : null}

      {loading ? (
        <div className="cards-stack" aria-busy="true" aria-label="Loading drives">
          {[1, 2, 3].map((n) => (
            <div key={n} className="drive-card">
              <div className="drive-top">
                <div className="skeleton skeleton-avatar" />
                <div className="skeleton-col">
                  <div className="skeleton skeleton-title" />
                  <div className="skeleton skeleton-line skeleton-short" />
                </div>
              </div>
              <div className="skeleton skeleton-line" />
              <div className="skeleton skeleton-line skeleton-medium" />
            </div>
          ))}
        </div>
      ) : loadError ? (
        <div className="state-card" role="alert">
          <div className="state-icon state-icon-error">
            <AlertCircleIcon size={20} />
          </div>
          <h2 className="state-title">Unable to load placement drives</h2>
          <p className="state-copy">{loadError}</p>
          <button type="button" className="btn btn-secondary" onClick={loadDrives}>
            Try again
          </button>
        </div>
      ) : visibleDrives.length === 0 ? (
        <div className="state-card">
          <div className="state-icon">
            <ClockIcon size={20} />
          </div>
          <h2 className="state-title">
            {activeTab === "open"
              ? "No upcoming drives right now"
              : activeTab === "closed"
              ? "No closed drives"
              : "No cancelled drives"}
          </h2>
          <p className="state-copy">
            {activeTab === "open"
              ? "New placement drives posted by the SPC will appear here sorted by nearest deadline."
              : activeTab === "closed"
              ? "Drives whose deadlines have passed will be listed here."
              : "Cancelled drives are kept here so you never miss an update."}
          </p>
        </div>
      ) : (
        <div className="cards-stack">
          {visibleDrives.map((drive) => {
            const safeLink = safeHttpUrl(drive.apply_link);
            const rulesSummary = summarizeRules(drive);
            return (
              <article key={drive.id} className="drive-card">
                <div className="drive-top">
                  <div className="drive-company-group">
                    <div className="monogram" aria-hidden="true">
                      {companyInitial(drive.company)}
                    </div>
                    <div className="drive-headings">
                      <div className="drive-title-row">
                        <h2 className="drive-company">{drive.company}</h2>
                        {drive.status !== "open" ? (
                          <span className={`pill pill-status-${drive.status}`}>
                            {statusLabel(drive.status)}
                          </span>
                        ) : null}
                      </div>
                      <p className="drive-role">{drive.role_title}</p>
                    </div>
                  </div>

                  <div className="drive-deadline">
                    <span className={`deadline-left deadline-left-${drive.status}`}>
                      <ClockIcon size={14} />
                      <span>{formatTimeLeft(drive.deadline_at, drive.status, nowMs)}</span>
                    </span>
                    <span className="deadline-ist">{formatDeadlineIst(drive.deadline_at)}</span>
                  </div>
                </div>

                {renderEligibility(drive)}

                <p className="drive-rules">{rulesSummary}</p>

                {drive.description ? <p className="drive-description">{drive.description}</p> : null}

                {safeLink ? (
                  <a
                    href={safeLink}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="apply-link"
                  >
                    <span>Open application link</span>
                    <ExternalLinkIcon />
                  </a>
                ) : null}

                <hr className="divider" />

                <div className="drive-footer">
                  <span className="official-notice">
                    <span className="notice-dot" aria-hidden="true" />
                    Verify with the official notice
                  </span>
                  <div className="drive-actions">{renderActionButton(drive)}</div>
                </div>
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}
