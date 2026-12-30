import { useEffect, useRef, useState } from "react";
import { api, extractFieldErrors } from "../api.js";
import {
  defaultIstDeadlineInput,
  formatDeadlineIst,
  isoToIstInputValue,
  istInputToIso,
} from "../utils/dates.js";
import {
  safeHttpUrl,
  trimNumberText,
  validateOptionalDecimal,
  validateOptionalInt,
} from "../utils/format.js";
import { AlertCircleIcon, CloseIcon } from "./Icons.jsx";

function driveToForm(drive) {
  if (!drive) {
    return {
      company: "",
      role_title: "",
      deadline_ist: defaultIstDeadlineInput(48),
      apply_link: "",
      description: "",
      min_cgpa: "",
      max_backlogs: "",
      min_tenth_pct: "",
      min_twelfth_pct: "",
      min_grad_pct: "",
    };
  }
  return {
    company: drive.company ?? "",
    role_title: drive.role_title ?? "",
    deadline_ist: isoToIstInputValue(drive.deadline_at),
    apply_link: drive.apply_link ?? "",
    description: drive.description ?? "",
    min_cgpa: trimNumberText(drive.min_cgpa),
    max_backlogs: trimNumberText(drive.max_backlogs),
    min_tenth_pct: trimNumberText(drive.min_tenth_pct),
    min_twelfth_pct: trimNumberText(drive.min_twelfth_pct),
    min_grad_pct: trimNumberText(drive.min_grad_pct),
  };
}

export default function DriveModal({ mode, drive, onClose, onSaved, onLatestLoaded }) {
  const isEdit = mode === "edit";
  const [form, setForm] = useState(() => driveToForm(isEdit ? drive : null));
  const [expectedVersion, setExpectedVersion] = useState(isEdit ? drive.version : null);
  const [fieldErrors, setFieldErrors] = useState({});
  const [submitError, setSubmitError] = useState("");
  const [conflictMessage, setConflictMessage] = useState("");
  const [latestDrive, setLatestDrive] = useState(null);
  const [saving, setSaving] = useState(false);
  const [reloading, setReloading] = useState(false);
  const [wakingUp, setWakingUp] = useState(false);
  const inFlightRef = useRef(false);

  useEffect(() => {
    function onKeyDown(event) {
      if (event.key === "Escape" && !saving && !reloading) {
        onClose();
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [onClose, saving, reloading]);

  function updateField(field, value) {
    setForm((prev) => ({ ...prev, [field]: value }));
    setFieldErrors((prev) => {
      if (!prev[field]) return prev;
      const next = { ...prev };
      delete next[field];
      return next;
    });
    if (submitError) setSubmitError("");
  }

  async function handleReloadLatest() {
    if (!isEdit || reloading) return;
    setReloading(true);
    setSubmitError("");
    try {
      const fresh = await api.getDrive(drive.id, { onSlow: setWakingUp });
      // Keep the user's typed form text untouched; update expectedVersion so retry works!
      setLatestDrive(fresh);
      setExpectedVersion(fresh.version);
      onLatestLoaded(fresh);
      if (fresh.status === "cancelled") {
        setConflictMessage(
          "This drive was cancelled elsewhere and can no longer be edited. Your typed text is kept below if you need to copy it."
        );
      } else {
        setConflictMessage(
          `Loaded latest version (v${fresh.version}). Your typed text is still intact — review below, then click Save changes to apply your edits.`
        );
      }
    } catch (err) {
      setSubmitError(err.message);
    } finally {
      setReloading(false);
      setWakingUp(false);
    }
  }

  function applyLatestToForm() {
    if (!latestDrive) return;
    setForm(driveToForm(latestDrive));
    setExpectedVersion(latestDrive.version);
    setFieldErrors({});
    setConflictMessage("");
    setSubmitError("");
  }

  async function handleSubmit(event) {
    event.preventDefault();
    if (inFlightRef.current || reloading) return;

    const errors = {};
    const company = form.company.trim();
    const roleTitle = form.role_title.trim();
    const description = form.description.trim();
    const applyLink = form.apply_link.trim();

    if (!company) errors.company = "Company name is required.";
    else if (company.length > 150) errors.company = "Company must be at most 150 characters.";
    else if (/[\x00-\x1f\x7f]/.test(form.company)) {
      errors.company = "Company must not contain control characters.";
    }

    if (!roleTitle) errors.role_title = "Role title is required.";
    else if (roleTitle.length > 150) errors.role_title = "Role title must be at most 150 characters.";
    else if (/[\x00-\x1f\x7f]/.test(form.role_title)) {
      errors.role_title = "Role title must not contain control characters.";
    }

    if (description.length > 5000) {
      errors.description = "Description must be at most 5000 characters.";
    }

    if (applyLink) {
      if (applyLink.length > 1000) {
        errors.apply_link = "Apply link must be at most 1000 characters.";
      } else if (!safeHttpUrl(applyLink)) {
        errors.apply_link = "Apply link must be a valid http:// or https:// URL.";
      }
    }

    const deadlineIso = istInputToIso(form.deadline_ist);
    if (!deadlineIso) {
      errors.deadline_at = "Choose a valid deadline date and time (IST).";
    } else if (new Date(deadlineIso).getTime() <= Date.now()) {
      errors.deadline_at = "Deadline must be in the future (IST).";
    }

    const minCgpa = validateOptionalDecimal(form.min_cgpa, {
      label: "Minimum CGPA",
      min: 0,
      max: 10,
      maxDecimals: 2,
    });
    if (minCgpa.error) errors.min_cgpa = minCgpa.error;

    const maxBacklogs = validateOptionalInt(form.max_backlogs, {
      label: "Maximum active backlogs",
      min: 0,
      max: 100,
    });
    if (maxBacklogs.error) errors.max_backlogs = maxBacklogs.error;

    const minTenth = validateOptionalDecimal(form.min_tenth_pct, {
      label: "Minimum 10th %",
      min: 0,
      max: 100,
      maxDecimals: 2,
    });
    if (minTenth.error) errors.min_tenth_pct = minTenth.error;

    const minTwelfth = validateOptionalDecimal(form.min_twelfth_pct, {
      label: "Minimum 12th %",
      min: 0,
      max: 100,
      maxDecimals: 2,
    });
    if (minTwelfth.error) errors.min_twelfth_pct = minTwelfth.error;

    const minGrad = validateOptionalDecimal(form.min_grad_pct, {
      label: "Minimum graduation %",
      min: 0,
      max: 100,
      maxDecimals: 2,
    });
    if (minGrad.error) errors.min_grad_pct = minGrad.error;

    setFieldErrors(errors);
    if (Object.keys(errors).length > 0) {
      setSubmitError("Please fix the highlighted fields and try again.");
      return;
    }

    const payload = {
      company,
      role_title: roleTitle,
      deadline_at: deadlineIso,
      description: description ? description : null,
      apply_link: applyLink ? applyLink : null,
      min_cgpa: minCgpa.value,
      max_backlogs: maxBacklogs.value,
      min_tenth_pct: minTenth.value,
      min_twelfth_pct: minTwelfth.value,
      min_grad_pct: minGrad.value,
    };

    if (isEdit) {
      payload.expected_version = expectedVersion;
    }

    inFlightRef.current = true;
    setSaving(true);
    setSubmitError("");

    try {
      const saved = isEdit
        ? await api.updateDrive(drive.id, payload, { onSlow: setWakingUp })
        : await api.createDrive(payload, { onSlow: setWakingUp });
      onSaved(saved, isEdit ? "updated" : "created");
    } catch (err) {
      if (err.status === 409) {
        // Keep typed text completely intact and ask user to reload latest version.
        setConflictMessage(
          "This drive was updated or cancelled elsewhere. Your typed text is still here — click Reload latest before saving again."
        );
      } else {
        if (err.status === 422) {
          const mapped = extractFieldErrors(err.detail);
          if (Object.keys(mapped).length > 0) setFieldErrors(mapped);
        }
        setSubmitError(err.message);
      }
    } finally {
      inFlightRef.current = false;
      setSaving(false);
      setWakingUp(false);
    }
  }

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-labelledby="drive-modal-title"
      onClick={(e) => {
        if (e.target === e.currentTarget && !saving && !reloading) onClose();
      }}
    >
      <div className="modal-card">
        <div className="modal-head">
          <div>
            <h2 id="drive-modal-title" className="modal-title">
              {isEdit ? "Edit drive" : "Add a drive"}
            </h2>
            <p className="modal-subtitle">
              Enter the details students will see. Verify them against the official notice.
            </p>
          </div>
          <button
            type="button"
            className="icon-close-btn"
            onClick={onClose}
            disabled={saving || reloading}
            aria-label="Close modal"
          >
            <CloseIcon />
          </button>
        </div>

        {wakingUp ? (
          <div className="banner banner-info" role="status">
            <AlertCircleIcon />
            <span>Server is waking up — this can take up to a minute. Please wait.</span>
          </div>
        ) : null}

        {conflictMessage ? (
          <div className="banner banner-amber banner-stack" role="alert">
            <div className="banner-line">
              <AlertCircleIcon />
              <span>{conflictMessage}</span>
            </div>
            {latestDrive ? (
              <p className="conflict-summary">
                Latest saved: <strong>{latestDrive.company}</strong> — {latestDrive.role_title} ·{" "}
                {formatDeadlineIst(latestDrive.deadline_at)} (v{latestDrive.version},{" "}
                {latestDrive.status})
              </p>
            ) : null}
            <div className="banner-actions">
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={handleReloadLatest}
                disabled={reloading || saving}
              >
                {reloading ? "Reloading..." : "Reload latest"}
              </button>
              {latestDrive && latestDrive.status !== "cancelled" ? (
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={applyLatestToForm}
                  disabled={reloading || saving}
                >
                  Use server values
                </button>
              ) : null}
            </div>
          </div>
        ) : null}

        {submitError ? (
          <div className="banner banner-error" role="alert">
            <AlertCircleIcon />
            <span>{submitError}</span>
          </div>
        ) : null}

        <form onSubmit={handleSubmit} className="modal-form" noValidate>
          <div className="form-grid">
            <label className="field form-span-2">
              <span className="field-label">Company</span>
              <input
                type="text"
                maxLength={150}
                placeholder="Company name"
                value={form.company}
                onChange={(e) => updateField("company", e.target.value)}
                disabled={saving}
                autoFocus
                required
              />
              {fieldErrors.company ? <span className="field-error">{fieldErrors.company}</span> : null}
            </label>

            <label className="field form-span-2">
              <span className="field-label">Role</span>
              <input
                type="text"
                maxLength={150}
                placeholder="Graduate Software Engineer"
                value={form.role_title}
                onChange={(e) => updateField("role_title", e.target.value)}
                disabled={saving}
                required
              />
              {fieldErrors.role_title ? (
                <span className="field-error">{fieldErrors.role_title}</span>
              ) : null}
            </label>

            <label className="field">
              <span className="field-label-row">
                <span className="field-label">Deadline (IST)</span>
                <span className="field-hint">UTC+05:30</span>
              </span>
              <input
                type="datetime-local"
                value={form.deadline_ist}
                onChange={(e) => updateField("deadline_ist", e.target.value)}
                disabled={saving}
                required
              />
              {fieldErrors.deadline_at ? (
                <span className="field-error">{fieldErrors.deadline_at}</span>
              ) : null}
            </label>

            <label className="field">
              <span className="field-label-row">
                <span className="field-label">Minimum CGPA</span>
                <span className="field-hint">Blank = none</span>
              </span>
              <input
                type="text"
                inputMode="decimal"
                placeholder="e.g. 7.0"
                value={form.min_cgpa}
                onChange={(e) => updateField("min_cgpa", e.target.value)}
                disabled={saving}
              />
              {fieldErrors.min_cgpa ? (
                <span className="field-error">{fieldErrors.min_cgpa}</span>
              ) : null}
            </label>

            <label className="field">
              <span className="field-label-row">
                <span className="field-label">Maximum active backlogs</span>
                <span className="field-hint">Blank = none</span>
              </span>
              <input
                type="text"
                inputMode="numeric"
                placeholder="e.g. 0"
                value={form.max_backlogs}
                onChange={(e) => updateField("max_backlogs", e.target.value)}
                disabled={saving}
              />
              {fieldErrors.max_backlogs ? (
                <span className="field-error">{fieldErrors.max_backlogs}</span>
              ) : null}
            </label>

            <label className="field">
              <span className="field-label-row">
                <span className="field-label">Minimum 10th %</span>
                <span className="field-hint">Blank = none</span>
              </span>
              <input
                type="text"
                inputMode="decimal"
                placeholder="e.g. 60"
                value={form.min_tenth_pct}
                onChange={(e) => updateField("min_tenth_pct", e.target.value)}
                disabled={saving}
              />
              {fieldErrors.min_tenth_pct ? (
                <span className="field-error">{fieldErrors.min_tenth_pct}</span>
              ) : null}
            </label>

            <label className="field">
              <span className="field-label-row">
                <span className="field-label">Minimum 12th %</span>
                <span className="field-hint">Blank = none</span>
              </span>
              <input
                type="text"
                inputMode="decimal"
                placeholder="e.g. 60"
                value={form.min_twelfth_pct}
                onChange={(e) => updateField("min_twelfth_pct", e.target.value)}
                disabled={saving}
              />
              {fieldErrors.min_twelfth_pct ? (
                <span className="field-error">{fieldErrors.min_twelfth_pct}</span>
              ) : null}
            </label>

            <label className="field">
              <span className="field-label-row">
                <span className="field-label">Minimum graduation %</span>
                <span className="field-hint">Blank = none</span>
              </span>
              <input
                type="text"
                inputMode="decimal"
                placeholder="e.g. 65"
                value={form.min_grad_pct}
                onChange={(e) => updateField("min_grad_pct", e.target.value)}
                disabled={saving}
              />
              {fieldErrors.min_grad_pct ? (
                <span className="field-error">{fieldErrors.min_grad_pct}</span>
              ) : null}
            </label>

            <label className="field form-span-2">
              <span className="field-label-row">
                <span className="field-label">Apply link</span>
                <span className="field-hint">http or https only</span>
              </span>
              <input
                type="url"
                maxLength={1000}
                placeholder="https://careers.company.com/apply"
                value={form.apply_link}
                onChange={(e) => updateField("apply_link", e.target.value)}
                disabled={saving}
              />
              {fieldErrors.apply_link ? (
                <span className="field-error">{fieldErrors.apply_link}</span>
              ) : null}
            </label>

            <label className="field form-span-2">
              <span className="field-label-row">
                <span className="field-label">Description</span>
                <span className="field-hint">Optional</span>
              </span>
              <textarea
                rows={3}
                maxLength={5000}
                placeholder="Location, CTC, selection process, or instructions from the official notice."
                value={form.description}
                onChange={(e) => updateField("description", e.target.value)}
                disabled={saving}
              />
              {fieldErrors.description ? (
                <span className="field-error">{fieldErrors.description}</span>
              ) : null}
            </label>
          </div>

          <div className="modal-footer">
            <button
              type="button"
              className="btn btn-secondary"
              onClick={onClose}
              disabled={saving || reloading}
            >
              Keep editing later
            </button>
            <button
              type="submit"
              className="btn btn-primary"
              disabled={saving || reloading || latestDrive?.status === "cancelled"}
            >
              {saving ? "Saving..." : isEdit ? "Save changes" : "Add drive"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
