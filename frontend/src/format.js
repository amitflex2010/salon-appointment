const TIME_ZONE = "Asia/Kolkata";

const format = (value, options) =>
  new Intl.DateTimeFormat("en-IN", { timeZone: TIME_ZONE, ...options }).format(new Date(value));

export const formatDateTime = (value) =>
  value ? format(value, { dateStyle: "full", timeStyle: "short" }) : "";
export const formatDate = (value) => format(value, { dateStyle: "full" });
export const formatTime = (value) => format(value, { timeStyle: "short" });
export const formatPrice = (value) => (value ? `₹${Number(value).toLocaleString("en-IN")}` : "");

/** YYYY-MM-DD in the salon's time zone, whatever the browser's zone is. */
export function salonDate(daysFromToday = 0) {
  const day = new Date(Date.now() + daysFromToday * 86_400_000);
  return new Intl.DateTimeFormat("en-CA", { timeZone: TIME_ZONE }).format(day);
}

export const spokenDate = (isoDate) => `${formatDate(`${isoDate}T12:00:00+05:30`)} (${isoDate})`;
