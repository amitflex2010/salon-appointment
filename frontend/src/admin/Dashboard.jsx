import { useState } from "react";
import { formatPrice, formatTime, salonDate } from "../format.js";
import { api } from "./api.js";
import { Area, Bars, Donut } from "./charts.jsx";
import { addDays, Problem, useData } from "./shared.jsx";
import { Avatar, Icon, Status } from "./ui.jsx";

const utc = (day) => new Date(`${day}T00:00:00Z`);
const part = (day, options) => new Intl.DateTimeFormat("en-IN", { timeZone: "UTC", ...options }).format(utc(day));
const money = (value) => formatPrice(value) || "₹0";

/** First and last day of the chosen period, in the salon's calendar. */
export function period(name, today = salonDate()) {
  if (name === "month") {
    const next = utc(`${today.slice(0, 7)}-01`);
    next.setUTCMonth(next.getUTCMonth() + 1);
    return [`${today.slice(0, 7)}-01`, addDays(next.toISOString().slice(0, 10), -1)];
  }
  if (name === "30") return [addDays(today, -29), today];
  const monday = addDays(today, -((utc(today).getUTCDay() + 6) % 7));
  return [monday, addDays(monday, 6)];
}

function Tile({ icon, label, value }) {
  return (
    <section className="card tile">
      <span className="icon"><Icon name={icon} size={24} /></span>
      <div>
        <small>{label}</small>
        <b>{value ?? "–"}</b>
      </div>
    </section>
  );
}

function Upcoming() {
  const [first, setFirst] = useState(salonDate());
  const [day, setDay] = useState(salonDate());
  const { data, error } = useData(() => api(`/appointments?from=${day}&to=${day}`), [day]);
  const move = (days) => {
    setFirst(addDays(first, days));
    setDay(addDays(day, days));
  };
  const rows = data?.filter((a) => a.status !== "CANCELLED");
  return (
    <section className="card">
      <h2>Upcoming appointments</h2>
      <div className="month">
        <strong>{part(day, { month: "long", year: "numeric" })}</strong>
        <span className="actions">
          <button type="button" className="chip" aria-label="Previous week" onClick={() => move(-7)}>‹</button>
          <button type="button" className="chip" aria-label="Next week" onClick={() => move(7)}>›</button>
        </span>
      </div>
      <div className="days">
        {Array.from({ length: 7 }, (_, i) => addDays(first, i)).map((d) => (
          <button type="button" key={d} aria-pressed={d === day} aria-label={part(d, { dateStyle: "full" })}
                  onClick={() => setDay(d)}>
            {part(d, { weekday: "short" })}
            <b>{part(d, { day: "numeric" })}</b>
          </button>
        ))}
      </div>
      <Problem text={error} />
      {rows?.length === 0 && <p className="hint">No bookings on this day.</p>}
      <ul className="people">
        {rows?.map((a, i) => (
          <li key={a.id}>
            <Avatar name={a.customer_name} blue={i % 2 === 1} />
            <div className="text">
              <strong>{a.customer_name}</strong>
              <span>{a.services.join(", ")}</span>
              <span>{formatTime(a.start_at)} – {formatTime(a.end_at)} · {a.stylist_name}</span>
            </div>
            <div className="end">
              {money(a.total_amount)}
              {a.status !== "CONFIRMED" && <><br /><Status value={a.status} /></>}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Stylists({ stylists, services, utilisation, onOpen }) {
  const names = Object.fromEntries(services.map((s) => [s.id, s.name]));
  const used = Object.fromEntries(utilisation.map((u) => [u.stylist, u.percent]));
  return (
    <section className="card">
      <h2>Stylists</h2>
      <ul className="people">
        {stylists.filter((s) => s.is_active).map((s, i) => (
          <li key={s.id}>
            <Avatar name={s.name} blue={i % 2 === 0} />
            <div className="text">
              <strong>{s.name}</strong>
              <span>{s.service_ids.map((id) => names[id]).filter(Boolean).join(", ") || "No skills set"}</span>
              <span>{s.shifts.length} shifts a week</span>
            </div>
            <div className="end">
              {used[s.name] == null ? "–" : `${used[s.name]}%`}<br /><small>booked</small>
            </div>
          </li>
        ))}
      </ul>
      <div className="actions"><button type="button" className="link" onClick={onOpen}>Manage stylists</button></div>
    </section>
  );
}

export default function Dashboard({ range, onOpen }) {
  const [from, to] = period(range);
  const { data, error } = useData(async () => {
    const [report, stylists, services] = await Promise.all([
      api(`/reports?from=${from}&to=${to}`), api("/stylists"), api("/services")]);
    return { report, stylists, services };
  }, [from, to]);
  const report = data?.report;

  const hours = report?.by_hour.length
    ? Array.from({ length: Math.max(18, ...report.by_hour.map((h) => h.hour + 1)) - Math.min(9, ...report.by_hour.map((h) => h.hour)) },
        (_, i) => Math.min(9, ...report.by_hour.map((h) => h.hour)) + i)
    : [];
  const count = Object.fromEntries((report?.by_hour || []).map((h) => [h.hour, h.count]));
  let total = 0;
  const revenue = (report?.by_day || []).map((d) => {
    total += d.revenue;
    return { label: part(d.day, { day: "numeric", month: "short" }), value: total };
  });

  return (
    <div className="dash">
      <div className="stack">
        <Problem text={error} />
        <div className="top">
          <div className="tiles">
            <Tile icon="clients" label="Clients" value={report?.clients_total} />
            <Tile icon="calendar" label="Appointments" value={report?.bookings} />
            <Tile icon="services" label="Services" value={report?.active_services} />
            <Tile icon="scissors" label="Stylists" value={report?.active_stylists} />
          </div>
          <section className="card">
            <h2>Booking status</h2>
            {report && <Donut slices={[
              { label: "Booked", value: report.by_status.CONFIRMED + report.by_status.PENDING, color: "#3a45b8" },
              { label: "Cancelled", value: report.by_status.CANCELLED, color: "#e66a55" },
              { label: "Completed", value: report.by_status.COMPLETED, color: "#1f9d8a" },
              { label: "No-show", value: report.by_status.NO_SHOW, color: "#d9a300" },
            ]} />}
          </section>
        </div>
        <section className="card">
          <h2>Appointments by time of day</h2>
          <Bars empty="No appointments in this period."
                data={hours.map((hour) => ({ label: `${String(hour).padStart(2, "0")}:00`, value: count[hour] || 0 }))} />
        </section>
        <div className="pair">
          {data && <Stylists stylists={data.stylists} services={data.services} utilisation={report.utilisation}
                             onOpen={() => onOpen("Stylists")} />}
          <section className="card">
            <h2>Revenue</h2>
            {report && <p>
              <strong>{money(report.revenue_completed)}</strong> earned ·{" "}
              <strong>{money(report.revenue_expected)}</strong> still booked
            </p>}
            <Area empty="No revenue in this period." data={total ? revenue : []} format={money} />
            <small>Running total of booked and completed visits, by appointment day.</small>
          </section>
        </div>
      </div>
      <Upcoming />
    </div>
  );
}
