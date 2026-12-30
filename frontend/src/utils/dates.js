const IST_TZ = "Asia/Kolkata";

const istDisplayFormatter = new Intl.DateTimeFormat("en-IN", {
  timeZone: IST_TZ,
  day: "numeric",
  month: "short",
  year: "numeric",
  hour: "numeric",
  minute: "2-digit",
  hour12: true,
});

const istPartsFormatter = new Intl.DateTimeFormat("en-GB", {
  timeZone: IST_TZ,
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

export function formatDeadlineIst(isoString) {
  if (!isoString) return "";
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return "";
  return `${istDisplayFormatter.format(date)} IST`;
}

export function isoToIstInputValue(isoString) {
  if (!isoString) return "";
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return "";
  const parts = {};
  for (const part of istPartsFormatter.formatToParts(date)) {
    parts[part.type] = part.value;
  }
  const hour = parts.hour === "24" ? "00" : parts.hour;
  return `${parts.year}-${parts.month}-${parts.day}T${hour}:${parts.minute}`;
}

export function defaultIstDeadlineInput(hoursAhead = 48) {
  const future = new Date(Date.now() + hoursAhead * 60 * 60 * 1000);
  return isoToIstInputValue(future.toISOString());
}

export function istInputToIso(inputValue) {
  if (typeof inputValue !== "string") return null;
  const trimmed = inputValue.trim();
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(trimmed);
  if (!match) return null;
  const withOffset = `${trimmed}:00+05:30`;
  const parsed = new Date(withOffset);
  if (Number.isNaN(parsed.getTime())) return null;
  return withOffset;
}

export function formatTimeLeft(isoString, status, nowMs = Date.now()) {
  if (status === "cancelled") return "Cancelled";
  if (status === "closed") return "Closed";
  const deadlineMs = new Date(isoString).getTime();
  if (Number.isNaN(deadlineMs)) return "";
  const diffMs = deadlineMs - nowMs;
  if (diffMs <= 0) return "Closed";

  const totalMinutes = Math.floor(diffMs / 60000);
  if (totalMinutes < 1) return "Closes in under a minute";
  if (totalMinutes < 60) {
    return totalMinutes === 1 ? "Closes in 1 minute" : `Closes in ${totalMinutes} minutes`;
  }

  const totalHours = Math.floor(totalMinutes / 60);
  if (totalHours < 48) {
    return totalHours === 1 ? "Closes in 1 hour" : `Closes in ${totalHours} hours`;
  }

  const totalDays = Math.floor(totalHours / 24);
  return totalDays === 1 ? "Closes in 1 day" : `Closes in ${totalDays} days`;
}
