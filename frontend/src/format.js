// Dates and prices are shown the chosen salon's way. setLocale is called before its screens render.
let zone = "Asia/Kolkata";
let currencyCode = "INR";

export function setLocale({ timezone, currency } = {}) {
  zone = timezone || "Asia/Kolkata";
  currencyCode = currency || "INR";
}

export const currency = () => currencyCode;

const format = (value, options, timeZone = zone) =>
  new Intl.DateTimeFormat("en-IN", { timeZone, ...options }).format(new Date(value));

export const formatDateTime = (value) =>
  value ? format(value, { dateStyle: "full", timeStyle: "short" }) : "";
export const formatDate = (value) => format(value, { dateStyle: "full" });
export const formatTime = (value) => format(value, { timeStyle: "short" });
/** A calendar date (YYYY-MM-DD) has no time zone, so none may shift it. */
export const formatDay = (isoDate) => format(`${isoDate}T00:00:00Z`, { dateStyle: "full" }, "UTC");

export const formatMoney = (value) =>
  new Intl.NumberFormat("en-IN", {
    style: "currency", currency: currencyCode, minimumFractionDigits: 0, maximumFractionDigits: 2,
  }).format(Number(value));
export const formatPrice = (value) => (value ? formatMoney(value) : "");

/** YYYY-MM-DD in the salon's time zone, whatever the browser's zone is. */
export function salonDate(daysFromToday = 0) {
  const day = new Date(Date.now() + daysFromToday * 86_400_000);
  return new Intl.DateTimeFormat("en-CA", { timeZone: zone }).format(day);
}

/** The instant meant by a wall-clock time (YYYY-MM-DDTHH:MM) at the salon. */
export function salonInstant(local) {
  const wanted = Date.parse(`${local}:00Z`);
  const offsetAt = (instant) => {
    const parts = Object.fromEntries(new Intl.DateTimeFormat("en-CA", {
      timeZone: zone, hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", second: "2-digit",
    }).formatToParts(new Date(instant)).map((p) => [p.type, p.value]));
    return Date.parse(`${parts.year}-${parts.month}-${parts.day}T${parts.hour}:${parts.minute}:${parts.second}Z`) - instant;
  };
  // Looked up twice, so times near a daylight-saving change come out right.
  return new Date(wanted - offsetAt(wanted - offsetAt(wanted))).toISOString();
}

export const spokenDate = (isoDate) => `${formatDay(isoDate)} (${isoDate})`;
