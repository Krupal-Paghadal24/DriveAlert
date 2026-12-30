import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { AlertCircleIcon, ArrowLeftIcon, CapIcon, ChevronRightIcon, CheckCircleIcon } from "./Icons.jsx";

export default function LoginScreen({ sessionMessage, onSignedIn }) {
  const [step, setStep] = useState("email");
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [infoMessage, setInfoMessage] = useState("");
  const [errorMessage, setErrorMessage] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [wakingUp, setWakingUp] = useState(false);
  const [cooldownSeconds, setCooldownSeconds] = useState(0);
  const inFlightRef = useRef(false);

  useEffect(() => {
    if (cooldownSeconds <= 0) return;
    const timer = setInterval(() => {
      setCooldownSeconds((prev) => (prev > 0 ? prev - 1 : 0));
    }, 1000);
    return () => clearInterval(timer);
  }, [cooldownSeconds]);

  async function sendCode(targetEmail) {
    if (inFlightRef.current) return;
    const cleaned = targetEmail.trim();
    if (!cleaned || !cleaned.includes("@")) {
      setErrorMessage("Please enter your college email address.");
      return;
    }

    inFlightRef.current = true;
    setSubmitting(true);
    setErrorMessage("");
    setInfoMessage("");

    try {
      const res = await api.requestCode(cleaned, { onSlow: setWakingUp });
      setEmail(cleaned);
      setCode("");
      setInfoMessage(
        res?.message || "If this email is eligible, a 6-digit login code has been sent."
      );
      setStep("code");
      setCooldownSeconds(60);
    } catch (err) {
      setErrorMessage(err.message);
    } finally {
      inFlightRef.current = false;
      setSubmitting(false);
      setWakingUp(false);
    }
  }

  function handleEmailSubmit(event) {
    event.preventDefault();
    sendCode(email);
  }

  async function handleVerifySubmit(event) {
    event.preventDefault();
    if (inFlightRef.current) return;

    const digits = code.replace(/\D/g, "").slice(0, 6);
    if (digits.length !== 6) {
      setErrorMessage("Enter the 6-digit code from your email.");
      return;
    }

    inFlightRef.current = true;
    setSubmitting(true);
    setErrorMessage("");

    try {
      const user = await api.verifyCode(email.trim(), digits, { onSlow: setWakingUp });
      onSignedIn(user);
    } catch (err) {
      setErrorMessage(err.message);
    } finally {
      inFlightRef.current = false;
      setSubmitting(false);
      setWakingUp(false);
    }
  }

  function handleCodeChange(event) {
    const onlyDigits = event.target.value.replace(/\D/g, "").slice(0, 6);
    setCode(onlyDigits);
    if (errorMessage) setErrorMessage("");
  }

  function handleChangeEmail() {
    if (submitting) return;
    setStep("email");
    setCode("");
    setErrorMessage("");
    setInfoMessage("");
  }

  return (
    <section className="auth-wrapper" aria-label="Sign in">
      <div className="auth-card">
        <div className="icon-badge">
          <CapIcon size={22} />
        </div>

        {step === "code" ? (
          <button
            type="button"
            className="text-link-btn auth-back"
            onClick={handleChangeEmail}
            disabled={submitting}
          >
            <ArrowLeftIcon size={15} />
            <span>Change email</span>
          </button>
        ) : null}

        {step === "email" ? (
          <>
            <p className="eyebrow">WELCOME BACK</p>
            <h1 className="auth-title">Sign in to your campus portal</h1>
            <p className="auth-subtitle">
              Use your college email to continue to placement drives.
            </p>

            {sessionMessage ? (
              <div className="banner banner-amber" role="alert">
                <AlertCircleIcon />
                <span>{sessionMessage}</span>
              </div>
            ) : null}

            {wakingUp ? (
              <div className="banner banner-info" role="status">
                <AlertCircleIcon />
                <span>Server is waking up — this can take up to a minute. Please wait.</span>
              </div>
            ) : null}

            {errorMessage ? (
              <div className="banner banner-error" role="alert">
                <AlertCircleIcon />
                <span>{errorMessage}</span>
              </div>
            ) : null}

            <form onSubmit={handleEmailSubmit} className="auth-form" noValidate>
              <label className="field">
                <span className="field-label">College email</span>
                <input
                  type="email"
                  name="email"
                  autoComplete="email"
                  placeholder="202512001@dau.ac.in"
                  value={email}
                  onChange={(e) => {
                    setEmail(e.target.value);
                    if (errorMessage) setErrorMessage("");
                  }}
                  disabled={submitting}
                  required
                />
              </label>

              <button type="submit" className="btn btn-primary btn-block" disabled={submitting}>
                <span>{submitting ? "Sending code..." : "Continue"}</span>
                {!submitting ? <ChevronRightIcon /> : null}
              </button>
            </form>
          </>
        ) : (
          <>
            <p className="eyebrow">CHECK YOUR INBOX</p>
            <h1 className="auth-title">Enter your 6-digit code</h1>
            <p className="auth-subtitle">
              If <strong className="strong-text">{email}</strong> is eligible, a sign-in code was
              sent. Codes expire after 10 minutes.
            </p>

            {infoMessage && !errorMessage ? (
              <div className="banner banner-success" role="status">
                <CheckCircleIcon />
                <span>{infoMessage}</span>
              </div>
            ) : null}

            {wakingUp ? (
              <div className="banner banner-info" role="status">
                <AlertCircleIcon />
                <span>Server is waking up — this can take up to a minute. Please wait.</span>
              </div>
            ) : null}

            {errorMessage ? (
              <div className="banner banner-error" role="alert">
                <AlertCircleIcon />
                <span>{errorMessage}</span>
              </div>
            ) : null}

            <form onSubmit={handleVerifySubmit} className="auth-form" noValidate>
              <label className="field">
                <span className="field-label">Verification code</span>
                <input
                  type="text"
                  name="code"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  placeholder="000000"
                  maxLength={6}
                  className="code-input"
                  value={code}
                  onChange={handleCodeChange}
                  disabled={submitting}
                  autoFocus
                  required
                />
              </label>

              <button
                type="submit"
                className="btn btn-primary btn-block"
                disabled={submitting || code.length !== 6}
              >
                <span>{submitting ? "Verifying..." : "Verify code"}</span>
                {!submitting ? <ChevronRightIcon /> : null}
              </button>
            </form>

            <div className="resend-row">
              <button
                type="button"
                className="text-link-btn"
                onClick={() => sendCode(email)}
                disabled={submitting || cooldownSeconds > 0}
              >
                {cooldownSeconds > 0 ? `Resend code in ${cooldownSeconds}s` : "Resend code"}
              </button>
            </div>
          </>
        )}

        <div className="auth-note">
          <p className="auth-note-title">BATCH-ONLY ACCESS</p>
          <p className="auth-note-copy">
            No passwords are used. Codes are single-use, lock after 5 wrong tries, and are rate
            limited to protect delivery.
          </p>
        </div>
      </div>
    </section>
  );
}
