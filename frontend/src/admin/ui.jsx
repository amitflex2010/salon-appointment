// Small shared pieces: line icons, initials and status badges.

const PATHS = {
  dashboard: "M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z",
  calendar: "M5 5h14a1 1 0 0 1 1 1v13a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1zM4 10h16M8 3v4M16 3v4",
  clients: "M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM2 21a7 7 0 0 1 14 0M17 4a4 4 0 0 1 0 7M18 14a7 7 0 0 1 4 7",
  scissors: "M6 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM20 4L8 16M14 14l6 6M8 8l4 4",
  services: "M12 3l2.5 5.5L20 9.5l-4 4 1 6-5-3-5 3 1-6-4-4 5.500-1z",
  holidays: "M12 3v2M12 19v2M3 12h2M19 12h2M6 6l1.5 1.5M16.5 16.5L18 18M6 18l1.500-1.500M16.500 7.500L18 6M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8z",
  reports: "M4 20V4M4 20h16M8 16v-5M12 16V8M16 16v-8",
  activity: "M3 12h4l3-8 4 16 3-8h4",
  settings: "M4 7h10M18 7h2M4 17h2M10 17h10M16 5v4M8 15v4",
};

export function Icon({ name, size = 18 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
         strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={PATHS[name]} />
    </svg>
  );
}

export function Avatar({ name, blue }) {
  const initials = name.trim().split(/\s+/).slice(0, 2).map((word) => word[0]).join("").toUpperCase();
  return <span className={blue ? "avatar blue" : "avatar"} aria-hidden="true">{initials}</span>;
}

const LABELS = { CONFIRMED: "Booked", COMPLETED: "Completed", CANCELLED: "Cancelled", NO_SHOW: "No-show", PENDING: "Pending" };

export function Status({ value }) {
  return <span className={`badge ${value.toLowerCase()}`}>{LABELS[value] || value}</span>;
}
