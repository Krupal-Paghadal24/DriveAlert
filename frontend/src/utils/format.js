export function safeHttpUrl(raw) {
  if (typeof raw !== "string") return null;
  const trimmed = raw.trim();
  if (!trimmed) return null;
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return null;
    if (!parsed.hostname || parsed.username || parsed.password) return null;
    return parsed.href;
  } catch {
    return null;
  }
}

export function trimNumberText(value) {
  if (value === null || value === undefined || value === "") return "";
  const num = Number(value);
  if (!Number.isFinite(num)) return String(value);
  return Number.isInteger(num) ? String(num) : String(num);
}

export function summarizeRules(drive) {
  const parts = [];
  if (drive.min_cgpa !== null && drive.min_cgpa !== undefined) {
    parts.push(`CGPA ${trimNumberText(drive.min_cgpa)}+`);
  }
  if (drive.max_backlogs !== null && drive.max_backlogs !== undefined) {
    const max = Number(drive.max_backlogs);
    if (max === 0) parts.push("No active backlogs");
    else if (max === 1) parts.push("Up to 1 backlog");
    else parts.push(`Up to ${max} backlogs`);
  }
  if (drive.min_tenth_pct !== null && drive.min_tenth_pct !== undefined) {
    parts.push(`10th ${trimNumberText(drive.min_tenth_pct)}%+`);
  }
  if (drive.min_twelfth_pct !== null && drive.min_twelfth_pct !== undefined) {
    parts.push(`12th ${trimNumberText(drive.min_twelfth_pct)}%+`);
  }
  if (drive.min_grad_pct !== null && drive.min_grad_pct !== undefined) {
    parts.push(`Grad ${trimNumberText(drive.min_grad_pct)}%+`);
  }
  return parts.length > 0 ? parts.join(" · ") : "Open to all eligible students";
}

export function companyInitial(company) {
  const cleaned = typeof company === "string" ? company.trim() : "";
  if (!cleaned) return "D";
  return Array.from(cleaned)[0].toUpperCase();
}

export function validateOptionalDecimal(raw, { label, min, max, maxDecimals = 2 }) {
  const trimmed = String(raw ?? "").trim();
  if (!trimmed) return { value: null, error: null };
  if (!/^-?\d+(\.\d+)?$/.test(trimmed)) {
    return { value: null, error: `${label} must be a valid number.` };
  }
  const [, frac = ""] = trimmed.split(".");
  if (frac.length > maxDecimals) {
    return { value: null, error: `${label} can have at most ${maxDecimals} decimal places.` };
  }
  const num = Number(trimmed);
  if (!Number.isFinite(num) || num < min || num > max) {
    return { value: null, error: `${label} must be between ${min} and ${max}.` };
  }
  return { value: trimmed, error: null };
}

export function validateOptionalInt(raw, { label, min, max }) {
  const trimmed = String(raw ?? "").trim();
  if (!trimmed) return { value: null, error: null };
  if (!/^-?\d+$/.test(trimmed)) {
    return { value: null, error: `${label} must be a whole number.` };
  }
  const num = Number(trimmed);
  if (!Number.isSafeInteger(num) || num < min || num > max) {
    return { value: null, error: `${label} must be between ${min} and ${max}.` };
  }
  return { value: num, error: null };
}

export function statusLabel(status) {
  if (status === "open") return "Upcoming";
  if (status === "closed") return "Closed";
  if (status === "cancelled") return "Cancelled";
  return String(status || "");
}
