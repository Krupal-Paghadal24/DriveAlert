import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { formatDeadlineIst } from "../utils/dates.js";
import { statusLabel } from "../utils/format.js";
import { AlertCircleIcon, ClockIcon, UserIcon } from "./Icons.jsx";

const LIST_TABS = [
  { id: "eligible_students", label: "Eligible" },
  { id: "applied_students", label: "Applied (self-reported)" },
  { id: "not_applied_students", label: "Not applied" },
  { id: "incomplete_profile_students", label: "Incomplete profile" },
];

export default function SpcOverviewScreen({ user, onNavigate }) {
  const canManage = user?.role === "spc" || user?.role === "admin";
  const [items, setItems] = useState([]);
  const [wildcardMode, setWildcardMode] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [wakingUp, setWakingUp] = useState(false);
  const [openTabsByDrive, setOpenTabsByDrive] = useState({});

  const loadOverview = useCallback(async () => {
    setLoading(true);
    setLoadError("");
    try {
      const data = await api.getDrivesOverview({ onSlow: setWakingUp });
      setItems(Array.isArray(data?.items) ? data.items : []);
      setWildcardMode(Boolean(data?.uses_wildcard_student_list));
    } catch (err) {
      setLoadError(err.message);
    } finally {
      setLoading(false);
      setWakingUp(false);
    }
  }, []);

  useEffect(() => {
    if (canManage) loadOverview();
  }, [canManage, loadOverview]);

  if (!canManage) {
    return (
      <section className="page-section" aria-label="Access restricted">
        <div className="state-card">
          <div className="state-icon state-icon-error">
            <AlertCircleIcon size={20} />
          </div>
          <h1 className="state-title">SPC access required</h1>
          <p className="state-copy">
            Only Placement Cell (SPC) and admin accounts can view the drive overview.
          </p>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => onNavigate("/drives")}
          >
            Back to drives
          </button>
        </div>
      </section>
    );
  }

  function toggleTab(driveId, tabId) {
    setOpenTabsByDrive((prev) => ({
      ...prev,
      [driveId]: prev[driveId] === tabId ? null : tabId,
    }));
  }

  return (
    <section className="page-section" aria-label="Drive overview">
      <div className="page-head">
        <div>
          <p className="eyebrow">STUDENT PLACEMENT CELL</p>
          <h1 className="page-title">Drive overview</h1>
          <p className="page-subtitle">
            Counts cover approved students (including those who have never logged in). Student marks
            are never shown.
          </p>
        </div>
        <button type="button" className="btn btn-secondary btn-sm" onClick={loadOverview}>
          Refresh
        </button>
      </div>

      <div className="banner banner-soft" role="note">
        <AlertCircleIcon />
        <span>
          <strong>Applied counts are self-reported</strong> by students in DriveAlert — verify final
          submissions against the official portal.
          {wildcardMode
            ? " Wildcard mode (*) is active, so counts include signed-in student accounts only."
            : ""}
        </span>
      </div>

      {wakingUp ? (
        <div className="banner banner-info" role="status">
          <AlertCircleIcon />
          <span>Server is waking up — this can take up to a minute. Please wait.</span>
        </div>
      ) : null}

      {loading ? (
        <div className="cards-stack" aria-busy="true" aria-label="Loading overview">
          {[1, 2].map((n) => (
            <div key={n} className="drive-card">
              <div className="skeleton skeleton-title" />
              <div className="skeleton skeleton-line skeleton-short" />
              <div className="skeleton skeleton-line" />
            </div>
          ))}
        </div>
      ) : loadError ? (
        <div className="state-card" role="alert">
          <div className="state-icon state-icon-error">
            <AlertCircleIcon size={20} />
          </div>
          <h2 className="state-title">Could not load overview</h2>
          <p className="state-copy">{loadError}</p>
          <button type="button" className="btn btn-secondary" onClick={loadOverview}>
            Try again
          </button>
        </div>
      ) : items.length === 0 ? (
        <div className="state-card">
          <div className="state-icon">
            <UserIcon size={20} />
          </div>
          <h2 className="state-title">No drives posted yet</h2>
          <p className="state-copy">Add a drive in Manage Drives to see student counts here.</p>
          <button type="button" className="btn btn-primary" onClick={() => onNavigate("/spc")}>
            Go to Manage Drives
          </button>
        </div>
      ) : (
        <div className="cards-stack">
          {items.map((item) => {
            const activeTab = openTabsByDrive[item.drive_id] || null;
            const activeStudents = activeTab ? item[activeTab] || [] : [];
            const activeTabLabel =
              LIST_TABS.find((t) => t.id === activeTab)?.label || "";

            return (
              <article key={item.drive_id} className="drive-card">
                <div className="drive-top">
                  <div className="drive-headings">
                    <div className="drive-title-row">
                      <h2 className="drive-company">{item.company}</h2>
                      <span className={`pill pill-status-${item.status}`}>
                        {statusLabel(item.status)}
                      </span>
                    </div>
                    <p className="drive-role">{item.role_title}</p>
                  </div>
                  <div className="drive-deadline">
                    <span className="deadline-left">
                      <ClockIcon size={14} />
                      <span>{formatDeadlineIst(item.deadline_at)}</span>
                    </span>
                    <span className="deadline-ist">
                      {item.total_approved_students} approved student
                      {item.total_approved_students === 1 ? "" : "s"}
                    </span>
                  </div>
                </div>

                <div className="overview-grid">
                  <button
                    type="button"
                    className={`overview-stat ${activeTab === "eligible_students" ? "overview-stat-active" : ""}`}
                    onClick={() => toggleTab(item.drive_id, "eligible_students")}
                  >
                    <span className="overview-stat-value">{item.eligible_count}</span>
                    <span className="overview-stat-label">Eligible</span>
                  </button>

                  <button
                    type="button"
                    className={`overview-stat ${activeTab === "applied_students" ? "overview-stat-active" : ""}`}
                    onClick={() => toggleTab(item.drive_id, "applied_students")}
                  >
                    <span className="overview-stat-value">{item.applied_count}</span>
                    <span className="overview-stat-label">Applied (self-reported)</span>
                  </button>

                  <button
                    type="button"
                    className={`overview-stat ${activeTab === "not_applied_students" ? "overview-stat-active" : ""}`}
                    onClick={() => toggleTab(item.drive_id, "not_applied_students")}
                  >
                    <span className="overview-stat-value">{item.not_applied_count}</span>
                    <span className="overview-stat-label">Not applied</span>
                  </button>

                  <button
                    type="button"
                    className={`overview-stat ${activeTab === "incomplete_profile_students" ? "overview-stat-active" : ""}`}
                    onClick={() => toggleTab(item.drive_id, "incomplete_profile_students")}
                  >
                    <span className="overview-stat-value">{item.incomplete_profile_count}</span>
                    <span className="overview-stat-label">Incomplete profile</span>
                  </button>
                </div>

                {activeTab ? (
                  <div className="overview-list-panel">
                    <div className="overview-list-head">
                      <span className="overview-list-title">
                        {activeTabLabel} ({activeStudents.length})
                      </span>
                      <button
                        type="button"
                        className="text-link-btn"
                        onClick={() => toggleTab(item.drive_id, activeTab)}
                      >
                        Hide list
                      </button>
                    </div>
                    {activeStudents.length === 0 ? (
                      <p className="muted-note">No students in this group.</p>
                    ) : (
                      <ul className="overview-student-list">
                        {activeStudents.map((student) => (
                          <li key={student.email} className="overview-student-row">
                            <span className="overview-student-name">
                              {student.name || "Name not set"}
                            </span>
                            <span className="overview-student-email">{student.email}</span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                ) : (
                  <p className="overview-hint">Click any count above to view names and emails.</p>
                )}
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}
