import { useCallback, useEffect, useRef, useState } from "react";
import { api, extractFieldErrors } from "../api.js";
import {
  trimNumberText,
  validateOptionalDecimal,
  validateOptionalInt,
} from "../utils/format.js";
import { AlertCircleIcon, CapIcon, CheckCircleIcon, ChevronRightIcon } from "./Icons.jsx";

function userToForm(user) {
  return {
    name: user?.name ?? "",
    cgpa: trimNumberText(user?.cgpa),
    active_backlogs: trimNumberText(user?.active_backlogs),
    tenth_pct: trimNumberText(user?.tenth_pct),
    twelfth_pct: trimNumberText(user?.twelfth_pct),
    grad_pct: trimNumberText(user?.grad_pct),
  };
}

export default function ProfileScreen({ user, onProfileSaved }) {
  const [form, setForm] = useState(() => userToForm(user));
  const [fieldErrors, setFieldErrors] = useState({});
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [wakingUp, setWakingUp] = useState(false);
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState("");
  const [saveSuccess, setSaveSuccess] = useState("");
  const inFlightRef = useRef(false);

  const loadProfile = useCallback(async () => {
    setLoading(true);
    setLoadError("");
    try {
      const fresh = await api.getProfile({ onSlow: setWakingUp });
      setForm(userToForm(fresh));
      onProfileSaved(fresh);
    } catch (err) {
      setLoadError(err.message);
    } finally {
      setLoading(false);
      setWakingUp(false);
    }
  }, [onProfileSaved]);

  useEffect(() => {
    loadProfile();
  }, [loadProfile]);

  function updateField(field, value) {
    setForm((prev) => ({ ...prev, [field]: value }));
    setFieldErrors((prev) => {
      if (!prev[field]) return prev;
      const next = { ...prev };
      delete next[field];
      return next;
    });
    if (saveSuccess) setSaveSuccess("");
    if (saveError) setSaveError("");
  }

  async function handleSubmit(event) {
    event.preventDefault();
    if (inFlightRef.current) return;

    const errors = {};
    const nameTrimmed = form.name.trim();
    if (nameTrimmed.length > 120) {
      errors.name = "Name must be at most 120 characters.";
    } else if (/[\x00-\x1f\x7f]/.test(form.name)) {
      errors.name = "Name must not contain control characters.";
    }

    const cgpa = validateOptionalDecimal(form.cgpa, {
      label: "CGPA",
      min: 0,
      max: 10,
      maxDecimals: 2,
    });
    if (cgpa.error) errors.cgpa = cgpa.error;

    const backlogs = validateOptionalInt(form.active_backlogs, {
      label: "Active backlogs",
      min: 0,
      max: 100,
    });
    if (backlogs.error) errors.active_backlogs = backlogs.error;

    const tenth = validateOptionalDecimal(form.tenth_pct, {
      label: "10th percentage",
      min: 0,
      max: 100,
      maxDecimals: 2,
    });
    if (tenth.error) errors.tenth_pct = tenth.error;

    const twelfth = validateOptionalDecimal(form.twelfth_pct, {
      label: "12th percentage",
      min: 0,
      max: 100,
      maxDecimals: 2,
    });
    if (twelfth.error) errors.twelfth_pct = twelfth.error;

    const grad = validateOptionalDecimal(form.grad_pct, {
      label: "Graduation percentage",
      min: 0,
      max: 100,
      maxDecimals: 2,
    });
    if (grad.error) errors.grad_pct = grad.error;

    setFieldErrors(errors);
    if (Object.keys(errors).length > 0) {
      setSaveError("Please fix the highlighted fields and try again.");
      return;
    }

    const payload = {
      name: nameTrimmed ? nameTrimmed : null,
      cgpa: cgpa.value,
      active_backlogs: backlogs.value,
      tenth_pct: tenth.value,
      twelfth_pct: twelfth.value,
      grad_pct: grad.value,
    };

    inFlightRef.current = true;
    setSaving(true);
    setSaveError("");
    setSaveSuccess("");

    try {
      const updated = await api.updateProfile(payload, { onSlow: setWakingUp });
      setForm(userToForm(updated));
      onProfileSaved(updated);
      setSaveSuccess("Profile saved. Drive eligibility now reflects these details.");
    } catch (err) {
      if (err.status === 422) {
        const mapped = extractFieldErrors(err.detail);
        if (Object.keys(mapped).length > 0) setFieldErrors(mapped);
      }
      setSaveError(err.message);
    } finally {
      inFlightRef.current = false;
      setSaving(false);
      setWakingUp(false);
    }
  }

  return (
    <section className="page-section" aria-label="Your profile">
      <div className="page-head">
        <div>
          <p className="eyebrow">STUDENT VIEW</p>
          <h1 className="page-title">Your profile</h1>
          <p className="page-subtitle">
            Keep your academic details current to check drive eligibility.
          </p>
        </div>
      </div>

      {wakingUp ? (
        <div className="banner banner-info" role="status">
          <AlertCircleIcon />
          <span>Server is waking up — this can take up to a minute. Please wait.</span>
        </div>
      ) : null}

      {loading ? (
        <div className="panel-card">
          <div className="skeleton skeleton-title" />
          <div className="skeleton skeleton-line" />
          <div className="form-grid">
            <div className="skeleton skeleton-input" />
            <div className="skeleton skeleton-input" />
            <div className="skeleton skeleton-input" />
            <div className="skeleton skeleton-input" />
          </div>
        </div>
      ) : loadError ? (
        <div className="state-card" role="alert">
          <div className="state-icon state-icon-error">
            <AlertCircleIcon size={20} />
          </div>
          <h2 className="state-title">Could not load your profile</h2>
          <p className="state-copy">{loadError}</p>
          <button type="button" className="btn btn-secondary" onClick={loadProfile}>
            Try again
          </button>
        </div>
      ) : (
        <form className="panel-card" onSubmit={handleSubmit} noValidate>
          <div className="panel-head">
            <div className="icon-badge icon-badge-sm">
              <CapIcon size={20} />
            </div>
            <div>
              <h2 className="panel-title">Academic details</h2>
              <p className="panel-subtitle">
                Leave any field blank if you have not received the score yet.
              </p>
            </div>
          </div>

          <hr className="divider" />

          {saveError ? (
            <div className="banner banner-error" role="alert">
              <AlertCircleIcon />
              <span>{saveError}</span>
            </div>
          ) : null}

          {saveSuccess ? (
            <div className="banner banner-success" role="status">
              <CheckCircleIcon />
              <span>{saveSuccess}</span>
            </div>
          ) : null}

          <div className="form-grid">
            <label className="field form-span-2">
              <span className="field-label-row">
                <span className="field-label">Full name</span>
                <span className="field-hint">Optional</span>
              </span>
              <input
                type="text"
                maxLength={120}
                placeholder="Your name"
                value={form.name}
                onChange={(e) => updateField("name", e.target.value)}
                disabled={saving}
                aria-invalid={Boolean(fieldErrors.name)}
              />
              {fieldErrors.name ? <span className="field-error">{fieldErrors.name}</span> : null}
            </label>

            <label className="field">
              <span className="field-label-row">
                <span className="field-label">CGPA</span>
                <span className="field-hint">Out of 10</span>
              </span>
              <input
                type="text"
                inputMode="decimal"
                placeholder="e.g. 8.1"
                value={form.cgpa}
                onChange={(e) => updateField("cgpa", e.target.value)}
                disabled={saving}
                aria-invalid={Boolean(fieldErrors.cgpa)}
              />
              {fieldErrors.cgpa ? <span className="field-error">{fieldErrors.cgpa}</span> : null}
            </label>

            <label className="field">
              <span className="field-label-row">
                <span className="field-label">Active backlogs</span>
                <span className="field-hint">Whole number</span>
              </span>
              <input
                type="text"
                inputMode="numeric"
                placeholder="e.g. 0"
                value={form.active_backlogs}
                onChange={(e) => updateField("active_backlogs", e.target.value)}
                disabled={saving}
                aria-invalid={Boolean(fieldErrors.active_backlogs)}
              />
              {fieldErrors.active_backlogs ? (
                <span className="field-error">{fieldErrors.active_backlogs}</span>
              ) : null}
            </label>

            <label className="field">
              <span className="field-label-row">
                <span className="field-label">10th percentage</span>
                <span className="field-hint">Percentage</span>
              </span>
              <input
                type="text"
                inputMode="decimal"
                placeholder="e.g. 88"
                value={form.tenth_pct}
                onChange={(e) => updateField("tenth_pct", e.target.value)}
                disabled={saving}
                aria-invalid={Boolean(fieldErrors.tenth_pct)}
              />
              {fieldErrors.tenth_pct ? (
                <span className="field-error">{fieldErrors.tenth_pct}</span>
              ) : null}
            </label>

            <label className="field">
              <span className="field-label-row">
                <span className="field-label">12th percentage</span>
                <span className="field-hint">Percentage</span>
              </span>
              <input
                type="text"
                inputMode="decimal"
                placeholder="e.g. 91"
                value={form.twelfth_pct}
                onChange={(e) => updateField("twelfth_pct", e.target.value)}
                disabled={saving}
                aria-invalid={Boolean(fieldErrors.twelfth_pct)}
              />
              {fieldErrors.twelfth_pct ? (
                <span className="field-error">{fieldErrors.twelfth_pct}</span>
              ) : null}
            </label>

            <label className="field">
              <span className="field-label-row">
                <span className="field-label">Graduation percentage</span>
                <span className="field-hint">Percentage</span>
              </span>
              <input
                type="text"
                inputMode="decimal"
                placeholder="e.g. 79"
                value={form.grad_pct}
                onChange={(e) => updateField("grad_pct", e.target.value)}
                disabled={saving}
                aria-invalid={Boolean(fieldErrors.grad_pct)}
              />
              {fieldErrors.grad_pct ? (
                <span className="field-error">{fieldErrors.grad_pct}</span>
              ) : null}
            </label>
          </div>

          <div className="panel-footer">
            <p className="muted-note">
              Signed in as <strong className="strong-text">{user?.email}</strong>. Only you can view
              or change your profile.
            </p>
            <button type="submit" className="btn btn-primary" disabled={saving}>
              <span>{saving ? "Saving..." : "Save profile"}</span>
              {!saving ? <ChevronRightIcon /> : null}
            </button>
          </div>
        </form>
      )}
    </section>
  );
}
