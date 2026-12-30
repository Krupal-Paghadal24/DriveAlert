import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { formatDeadlineIst, formatTimeLeft } from "../utils/dates.js";
import { statusLabel, summarizeRules } from "../utils/format.js";
import DriveModal from "./DriveModal.jsx";
import {
  AlertCircleIcon,
  BanIcon,
  CheckCircleIcon,
  ClockIcon,
  CloseIcon,
  PencilIcon,
  PlusIcon,
} from "./Icons.jsx";

export default function SpcScreen({ user, onNavigate }) {
  const canManage = user?.role === "spc" || user?.role === "admin";
  const [drives, setDrives] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [notice, setNotice] = useState("");
  const [wakingUp, setWakingUp] = useState(false);
  const [modalState, setModalState] = useState(null); // { mode: "add" | "edit", drive?: object }
  const [cancelTarget, setCancelTarget] = useState(null); // { drive, expectedVersion, conflict, busy, error }
  const [nowMs, setNowMs] = useState(() => Date.now());
  const cancelInFlightRef = useRef(false);

  const loadDrives = useCallback(async () => {
    setLoading(true);
    setLoadError("");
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
    if (canManage) loadDrives();
  }, [canManage, loadDrives]);

  useEffect(() => {
    const timer = setInterval(() => setNowMs(Date.now()), 30000);
    return () => clearInterval(timer);
  }, []);

  if (!canManage) {
    return (
      <section className="page-section" aria-label="Access restricted">
        <div className="state-card">
          <div className="state-icon state-icon-error">
            <AlertCircleIcon size={20} />
          </div>
          <h1 className="state-title">SPC access required</h1>
          <p className="state-copy">
            Only Placement Cell (SPC) and admin accounts can add, edit, or cancel drives.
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

  function handleSaved(savedDrive, action) {
    setDrives((prev) => {
      const exists = prev.some((d) => d.id === savedDrive.id);
      const next = exists
        ? prev.map((d) => (d.id === savedDrive.id ? savedDrive : d))
        : [...prev, savedDrive];
      return next.sort(
        (a, b) => new Date(a.deadline_at).getTime() - new Date(b.deadline_at).getTime() || a.id - b.id
      );
    });
    setModalState(null);
    setNotice(
      action === "created"
        ? `Added ${savedDrive.company} — ${savedDrive.role_title}.`
        : `Updated ${savedDrive.company} (v${savedDrive.version}).`
    );
  }

  function handleLatestLoaded(freshDrive) {
    setDrives((prev) => prev.map((d) => (d.id === freshDrive.id ? freshDrive : d)));
  }

  function openCancelConfirm(drive) {
    setCancelTarget({
      drive,
      expectedVersion: drive.version,
      conflict: "",
      error: "",
      busy: false,
      reloading: false,
    });
  }

  async function reloadCancelTarget() {
    if (!cancelTarget || cancelTarget.reloading) return;
    setCancelTarget((prev) => ({ ...prev, reloading: true, error: "" }));
    try {
      const fresh = await api.getDrive(cancelTarget.drive.id, { onSlow: setWakingUp });
      handleLatestLoaded(fresh);
      setCancelTarget((prev) =>
        prev
          ? {
              ...prev,
              drive: fresh,
              expectedVersion: fresh.version,
              reloading: false,
              conflict:
                fresh.status === "cancelled"
                  ? "This drive has already been cancelled."
                  : `Reloaded latest version (v${fresh.version}). Click Confirm cancel if you still want to cancel it.`,
            }
          : null
      );
    } catch (err) {
      setCancelTarget((prev) =>
        prev ? { ...prev, reloading: false, error: err.message } : null
      );
    } finally {
      setWakingUp(false);
    }
  }

  async function confirmCancel() {
    if (!cancelTarget || cancelInFlightRef.current || cancelTarget.drive.status === "cancelled") {
      return;
    }
    cancelInFlightRef.current = true;
    setCancelTarget((prev) => (prev ? { ...prev, busy: true, error: "" } : null));

    try {
      const cancelled = await api.cancelDrive(cancelTarget.drive.id, cancelTarget.expectedVersion, {
        onSlow: setWakingUp,
      });
      handleLatestLoaded(cancelled);
      setNotice(`Cancelled ${cancelled.company} — ${cancelled.role_title}.`);
      setCancelTarget(null);
    } catch (err) {
      if (err.status === 409) {
        setCancelTarget((prev) =>
          prev
            ? {
                ...prev,
                busy: false,
                conflict:
                  "This drive was modified or cancelled elsewhere. Click Reload latest to see the current status.",
              }
            : null
        );
      } else {
        setCancelTarget((prev) => (prev ? { ...prev, busy: false, error: err.message } : null));
      }
    } finally {
      cancelInFlightRef.current = false;
      setWakingUp(false);
    }
  }

  return (
    <section className="page-section" aria-label="SPC drive management">
      <div className="page-head">
        <div>
          <p className="eyebrow">STUDENT PLACEMENT CELL</p>
          <h1 className="page-title">Drive management</h1>
          <p className="page-subtitle">
            Add, update, or cancel placement drives. Deadlines are stored in UTC and shown in IST.
          </p>
        </div>
        <button
          type="button"
          className="btn btn-primary"
          onClick={() => {
            setNotice("");
            setModalState({ mode: "add" });
          }}
        >
          <PlusIcon />
          <span>Add a drive</span>
        </button>
      </div>

      <div className="banner banner-soft" role="note">
        <AlertCircleIcon />
        <span>Check the official notice before sharing or updating drive details.</span>
      </div>

      {wakingUp ? (
        <div className="banner banner-info" role="status">
          <AlertCircleIcon />
          <span>Server is waking up — this can take up to a minute. Please wait.</span>
        </div>
      ) : null}

      {notice ? (
        <div className="banner banner-success" role="status">
          <CheckCircleIcon />
          <span>{notice}</span>
        </div>
      ) : null}

      {loading ? (
        <div className="cards-stack" aria-busy="true" aria-label="Loading drives">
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
          <h2 className="state-title">Could not load drives</h2>
          <p className="state-copy">{loadError}</p>
          <button type="button" className="btn btn-secondary" onClick={loadDrives}>
            Try again
          </button>
        </div>
      ) : drives.length === 0 ? (
        <div className="state-card">
          <div className="state-icon">
            <PlusIcon size={20} />
          </div>
          <h2 className="state-title">No drives posted yet</h2>
          <p className="state-copy">Add the first placement drive so students can track it here.</p>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => setModalState({ mode: "add" })}
          >
            <PlusIcon />
            <span>Add a drive</span>
          </button>
        </div>
      ) : (
        <div className="cards-stack">
          {drives.map((drive) => (
            <article key={drive.id} className="drive-card spc-card">
              <div className="spc-card-main">
                <div className="drive-title-row">
                  <h2 className="drive-company">{drive.company}</h2>
                  <span className={`pill pill-status-${drive.status}`}>
                    {statusLabel(drive.status)}
                  </span>
                  <span className="version-tag">v{drive.version}</span>
                </div>
                <p className="drive-role">{drive.role_title}</p>
                <p className="spc-meta">
                  <span className="spc-meta-inline">
                    <ClockIcon size={14} />
                    <span>
                      {formatTimeLeft(drive.deadline_at, drive.status, nowMs)} ·{" "}
                      {formatDeadlineIst(drive.deadline_at)}
                    </span>
                  </span>
                  <span>· {summarizeRules(drive)}</span>
                </p>
                <span className="official-notice spc-notice">Verify with the official notice</span>
              </div>

              <div className="spc-actions">
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => {
                    setNotice("");
                    setModalState({ mode: "edit", drive });
                  }}
                  disabled={drive.status === "cancelled"}
                  title={
                    drive.status === "cancelled"
                      ? "Cancelled drives cannot be edited"
                      : "Edit drive"
                  }
                >
                  <PencilIcon />
                  <span>Edit</span>
                </button>
                <button
                  type="button"
                  className="btn btn-danger-outline btn-sm"
                  onClick={() => openCancelConfirm(drive)}
                  disabled={drive.status === "cancelled"}
                  title={drive.status === "cancelled" ? "Already cancelled" : "Cancel drive"}
                >
                  <BanIcon />
                  <span>Cancel</span>
                </button>
              </div>
            </article>
          ))}
        </div>
      )}

      {modalState ? (
        <DriveModal
          mode={modalState.mode}
          drive={modalState.drive}
          onClose={() => setModalState(null)}
          onSaved={handleSaved}
          onLatestLoaded={handleLatestLoaded}
        />
      ) : null}

      {cancelTarget ? (
        <div
          className="modal-backdrop"
          role="dialog"
          aria-modal="true"
          aria-labelledby="cancel-drive-title"
          onClick={(e) => {
            if (e.target === e.currentTarget && !cancelTarget.busy && !cancelTarget.reloading) {
              setCancelTarget(null);
            }
          }}
        >
          <div className="modal-card modal-card-sm">
            <div className="modal-head">
              <div>
                <h2 id="cancel-drive-title" className="modal-title">
                  Cancel this drive?
                </h2>
                <p className="modal-subtitle">
                  This marks <strong>{cancelTarget.drive.company}</strong> —{" "}
                  {cancelTarget.drive.role_title} as Cancelled instead of deleting it.
                </p>
              </div>
              <button
                type="button"
                className="icon-close-btn"
                onClick={() => setCancelTarget(null)}
                disabled={cancelTarget.busy || cancelTarget.reloading}
                aria-label="Close confirmation"
              >
                <CloseIcon />
              </button>
            </div>

            {cancelTarget.conflict ? (
              <div className="banner banner-amber banner-stack" role="alert">
                <div className="banner-line">
                  <AlertCircleIcon />
                  <span>{cancelTarget.conflict}</span>
                </div>
                <div className="banner-actions">
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={reloadCancelTarget}
                    disabled={cancelTarget.reloading || cancelTarget.busy}
                  >
                    {cancelTarget.reloading ? "Reloading..." : "Reload latest"}
                  </button>
                </div>
              </div>
            ) : null}

            {cancelTarget.error ? (
              <div className="banner banner-error" role="alert">
                <AlertCircleIcon />
                <span>{cancelTarget.error}</span>
              </div>
            ) : null}

            <p className="confirm-note">
              Students will keep seeing this drive under the <strong>Cancelled</strong> tab and will
              no longer be able to mark applied.
            </p>

            <div className="modal-footer">
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => setCancelTarget(null)}
                disabled={cancelTarget.busy || cancelTarget.reloading}
              >
                Keep drive
              </button>
              <button
                type="button"
                className="btn btn-danger"
                onClick={confirmCancel}
                disabled={
                  cancelTarget.busy ||
                  cancelTarget.reloading ||
                  cancelTarget.drive.status === "cancelled"
                }
              >
                {cancelTarget.busy ? "Cancelling..." : "Confirm cancel"}
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </section>
  );
}
