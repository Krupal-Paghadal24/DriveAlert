const API_BASE = (import.meta.env.VITE_API_URL || "/api").replace(/\/+$/, "");

const DEFAULT_TIMEOUT_MS = 70000; // Allow Render free-tier cold start (~50-60s).
const SLOW_THRESHOLD_MS = 4000; // Show "server is waking up" notice after 4s.

export class ApiError extends Error {
  constructor(message, { status = 0, code = "error", detail = null, isNetwork = false, isTimeout = false } = {}) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.detail = detail;
    this.isNetwork = isNetwork;
    this.isTimeout = isTimeout;
  }
}

let unauthorizedHandler = null;

export function setUnauthorizedHandler(fn) {
  unauthorizedHandler = fn;
}

function extractErrorMessage(payload, status) {
  if (typeof payload?.detail === "string" && payload.detail.trim()) {
    return payload.detail;
  }
  if (Array.isArray(payload?.detail) && payload.detail.length > 0) {
    const first = payload.detail[0];
    const msg = typeof first?.msg === "string" ? first.msg : "Please check your input.";
    return msg.replace(/^Value error,\s*/i, "");
  }
  if (status === 401) return "Your session expired. Please sign in again.";
  if (status === 403) return "You do not have permission to perform this action.";
  if (status === 404) return "The requested item could not be found.";
  if (status === 409) return "This item was modified by someone else. Please reload and try again.";
  if (status === 502 || status === 503 || status === 504) {
    return "The server is waking up or temporarily unavailable. Please try again in a moment.";
  }
  return "Something went wrong. Please try again.";
}

export function extractFieldErrors(detail) {
  const map = {};
  if (!Array.isArray(detail)) return map;
  for (const item of detail) {
    if (!item || typeof item !== "object") continue;
    const loc = Array.isArray(item.loc) ? item.loc : [];
    const field = loc[loc.length - 1];
    if (typeof field === "string" && typeof item.msg === "string") {
      map[field] = item.msg.replace(/^Value error,\s*/i, "");
    }
  }
  return map;
}

export async function apiRequest(
  path,
  {
    method = "GET",
    body = undefined,
    timeoutMs = DEFAULT_TIMEOUT_MS,
    onSlow = null,
    skipAuthRedirect = false,
  } = {}
) {
  if (typeof navigator !== "undefined" && navigator.onLine === false) {
    throw new ApiError("No internet connection. Check your network and try again.", {
      code: "offline",
      isNetwork: true,
    });
  }

  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), timeoutMs);
  let slowId = null;

  if (typeof onSlow === "function") {
    slowId = setTimeout(() => onSlow(true), SLOW_THRESHOLD_MS);
  }

  const headers = { Accept: "application/json" };
  let encodedBody = undefined;
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    encodedBody = JSON.stringify(body);
  }

  try {
    const response = await fetch(`${API_BASE}${path}`, {
      method,
      headers,
      body: encodedBody,
      credentials: "include",
      signal: controller.signal,
    });

    let payload = null;
    const contentType = response.headers.get("content-type") || "";
    if (contentType.includes("application/json")) {
      try {
        payload = await response.json();
      } catch {
        payload = null;
      }
    }

    if (!response.ok) {
      const message = extractErrorMessage(payload, response.status);
      if (response.status === 401 && !skipAuthRedirect && typeof unauthorizedHandler === "function") {
        unauthorizedHandler(message);
      }
      throw new ApiError(message, {
        status: response.status,
        code: response.status === 409 ? "conflict" : response.status === 401 ? "unauthorized" : "http",
        detail: payload?.detail ?? null,
      });
    }

    return payload;
  } catch (err) {
    if (err instanceof ApiError) {
      throw err;
    }
    if (err?.name === "AbortError") {
      throw new ApiError(
        "The server took too long to respond. It may still be waking up — please try again.",
        { code: "timeout", isTimeout: true }
      );
    }
    throw new ApiError("Could not reach the server. Check your internet connection and try again.", {
      code: "network",
      isNetwork: true,
    });
  } finally {
    clearTimeout(timeoutId);
    if (slowId !== null) clearTimeout(slowId);
    if (typeof onSlow === "function") onSlow(false);
  }
}

export const api = {
  me: (opts) => apiRequest("/auth/me", opts),
  requestCode: (email, opts) =>
    apiRequest("/auth/request-code", {
      method: "POST",
      body: { email },
      skipAuthRedirect: true,
      ...opts,
    }),
  verifyCode: (email, code, opts) =>
    apiRequest("/auth/verify-code", {
      method: "POST",
      body: { email, code },
      skipAuthRedirect: true,
      ...opts,
    }),
  logout: (opts) =>
    apiRequest("/auth/logout", {
      method: "POST",
      skipAuthRedirect: true,
      ...opts,
    }),
  getProfile: (opts) => apiRequest("/profile", opts),
  updateProfile: (payload, opts) =>
    apiRequest("/profile", {
      method: "PATCH",
      body: payload,
      ...opts,
    }),
  listDrives: (opts) => apiRequest("/drives", opts),
  getDrivesOverview: (opts) => apiRequest("/drives/overview", opts),
  getDrive: (driveId, opts) => apiRequest(`/drives/${driveId}`, opts),
  createDrive: (payload, opts) =>
    apiRequest("/drives", {
      method: "POST",
      body: payload,
      ...opts,
    }),
  updateDrive: (driveId, payload, opts) =>
    apiRequest(`/drives/${driveId}`, {
      method: "PATCH",
      body: payload,
      ...opts,
    }),
  cancelDrive: (driveId, expectedVersion, opts) =>
    apiRequest(`/drives/${driveId}/cancel`, {
      method: "POST",
      body: { expected_version: expectedVersion },
      ...opts,
    }),
  markApplied: (driveId, opts) =>
    apiRequest(`/drives/${driveId}/apply`, {
      method: "POST",
      ...opts,
    }),
  unmarkApplied: (driveId, opts) =>
    apiRequest(`/drives/${driveId}/apply`, {
      method: "DELETE",
      ...opts,
    }),
};
