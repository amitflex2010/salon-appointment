import { useEffect, useState } from "react";
import { formatDate, formatDateTime, formatPrice, formatTime, salonDate } from "../format.js";
import { api, saveToken, savedToken } from "./api.js";
import Dashboard from "./Dashboard.jsx";
import { addDays, Problem, useData } from "./shared.jsx";
import { Avatar, Icon, Status } from "./ui.jsx";

const USER = "salon.admin.user";
const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const atSalon = (local) => `${local}:00+05:30`; // <input type="datetime-local"> in salon time

function Table({ head, children, empty }) {
  if (!children || children.length === 0) return <p>{empty || "Nothing to show."}</p>;
  return (
    <div className="scroll">
      <table>
        <thead><tr>{head.map((h) => <th key={h}>{h}</th>)}</tr></thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}

function Field({ label, ...props }) {
  return (
    <label className="field">
      {label}
      <input {...props} />
    </label>
  );
}

function Affected({ rows }) {
  if (!rows?.length) return null;
  return (
    <section className="card warn">
      <h2>{rows.length} booking(s) need attention</h2>
      <p>They are still booked. Contact these customers, or move or cancel the bookings.</p>
      <Table head={["When", "Customer", "Stylist", "Why"]}>
        {rows.map((a) => (
          <tr key={a.id}>
            <td>{formatDateTime(a.start_at)}</td>
            <td>{a.customer_name}<br />{a.customer_phone}</td>
            <td>{a.stylist_name}</td>
            <td>{a.reasons.join(", ")}</td>
          </tr>
        ))}
      </Table>
    </section>
  );
}

function ScheduleTab() {
  const [day, setDay] = useState(salonDate());
  const [span, setSpan] = useState(1);
  const { data, error, run } = useData(
    () => api(`/appointments?from=${day}&to=${addDays(day, span - 1)}`), [day, span]);
  const mark = (a, status) => {
    if (status === "CANCELLED" && !window.confirm(`Cancel ${a.customer_name}'s booking? The customer is told.`)) return;
    run(() => api(`/appointments/${a.id}/status`, { method: "POST", body: { status } }));
  };
  const started = (a) => new Date(a.start_at) <= new Date();
  return (
    <section className="card">
      <div className="row">
        <Field label="From" type="date" value={day} onChange={(e) => e.target.value && setDay(e.target.value)} />
        <label className="field">
          Show
          <select value={span} onChange={(e) => setSpan(Number(e.target.value))}>
            <option value={1}>One day</option>
            <option value={7}>One week</option>
          </select>
        </label>
        <button type="button" className="secondary" onClick={() => setDay(addDays(day, -span))}>Earlier</button>
        <button type="button" className="secondary" onClick={() => setDay(addDays(day, span))}>Later</button>
      </div>
      <Problem text={error} />
      <Table head={[span > 1 ? "Day and time" : "Time", "Customer", "Services", "Stylist", "Status", ""]} empty="No bookings.">
        {data?.map((a) => (
          <tr key={a.id}>
            <td>{span > 1 && <>{formatDate(a.start_at)}<br /></>}{formatTime(a.start_at)}</td>
            <td>{a.customer_name}<br />{a.customer_phone}</td>
            <td>{a.services.join(", ")}<br />{formatPrice(a.total_amount)}</td>
            <td>{a.stylist_name}</td>
            <td><Status value={a.status} /></td>
            <td>
              <div className="actions">
                {a.status !== "CANCELLED" && started(a) && <>
                  {a.status !== "COMPLETED" && <button type="button" className="chip" onClick={() => mark(a, "COMPLETED")}>Completed</button>}
                  {a.status !== "NO_SHOW" && <button type="button" className="chip" onClick={() => mark(a, "NO_SHOW")}>No-show</button>}
                </>}
                {a.status === "CONFIRMED" && <button type="button" className="chip" onClick={() => mark(a, "CANCELLED")}>Cancel</button>}
              </div>
            </td>
          </tr>
        ))}
      </Table>
    </section>
  );
}

function CustomerDetail({ id, others, onMerged }) {
  const { data, error, run } = useData(() => api(`/customers/${id}`), [id]);
  const [notes, setNotes] = useState("");
  const [source, setSource] = useState("");
  useEffect(() => { setNotes(data?.staff_notes || ""); }, [data]);
  if (!data) return <Problem text={error} />;
  const merge = async () => {
    const duplicate = others.find((c) => c.id === source);
    if (!window.confirm(`Move everything from ${duplicate.name} (${duplicate.phone}) into ${data.name} (${data.phone}) and remove the duplicate?`)) return;
    if (await run(() => api(`/customers/${id}/merge`, { method: "POST", body: { source_id: source } }))) {
      setSource("");
      onMerged();
    }
  };
  return (
    <section className="card">
      <h2>{data.name}</h2>
      <p>{data.phone}{data.email && ` · ${data.email}`}</p>
      <Problem text={error} />
      {data.preferences.map((p) => (
        <p key={p.email}>
          {p.email}: {p.preferred_stylist ? `prefers ${p.preferred_stylist}` : "no preferred stylist"}
          {p.notes && ` · "${p.notes}"`} · {p.marketing_consent ? "wants offers" : "no offers"}
        </p>
      ))}
      <label className="field">
        Staff notes (the customer does not see these)
        <textarea maxLength={1000} value={notes} onChange={(e) => setNotes(e.target.value)} />
      </label>
      <div className="actions">
        <button type="button" onClick={() => run(() => api(`/customers/${id}/notes`, { method: "PUT", body: { staff_notes: notes || null } }))}>
          Save notes
        </button>
      </div>
      <div className="row">
        <label className="field">
          Merge a duplicate into this customer
          <select value={source} onChange={(e) => setSource(e.target.value)}>
            <option value="">Choose from the search results</option>
            {others.filter((c) => c.id !== id).map((c) => <option key={c.id} value={c.id}>{c.name} · {c.phone}</option>)}
          </select>
        </label>
        <button type="button" className="secondary" disabled={!source} onClick={merge}>Merge</button>
      </div>
      <Table head={["When", "Services", "Stylist", "Status", "Amount"]} empty="No bookings.">
        {data.appointments.map((a) => (
          <tr key={a.id}>
            <td>{formatDateTime(a.start_at)}</td>
            <td>{a.services.join(", ")}</td>
            <td>{a.stylist_name}</td>
            <td><Status value={a.status} /></td>
            <td>{formatPrice(a.total_amount)}</td>
          </tr>
        ))}
      </Table>
    </section>
  );
}

function CustomersTab() {
  const [query, setQuery] = useState("");
  const [picked, setPicked] = useState(null);
  const { data, error, run } = useData(() => api(`/customers?q=${encodeURIComponent(query)}`), [query]);
  return (
    <>
      <section className="card">
        <Field label="Search name, phone or email" value={query} onChange={(e) => setQuery(e.target.value)} />
        <Problem text={error} />
        <Table head={["Name", "Phone", "Email"]} empty="No customers found.">
          {data?.map((c) => (
            <tr key={c.id}>
              <td><button type="button" className="link" onClick={() => setPicked(c.id)}>{c.name}</button></td>
              <td>{c.phone}</td>
              <td>{c.email}</td>
            </tr>
          ))}
        </Table>
      </section>
      {picked && <CustomerDetail key={picked} id={picked} others={data || []} onMerged={() => run(async () => true)} />}
    </>
  );
}

const NEW_SERVICE = { name: "", category: "", duration_minutes: 30, buffer_minutes: 0, price: 0, is_active: true, description: "" };

function ServiceForm({ service, onSave, onClose }) {
  const [form, setForm] = useState(service);
  const set = (key) => (e) => setForm({ ...form, [key]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  return (
    <form className="card" onSubmit={(e) => { e.preventDefault(); onSave({ ...form, description: form.description || null }); }}>
      <h2>{service.id ? `Edit ${service.name}` : "New service"}</h2>
      <div className="row">
        <Field label="Name" required minLength={2} value={form.name} onChange={set("name")} />
        <Field label="Category" required minLength={2} value={form.category} onChange={set("category")} />
        <Field label="Minutes" type="number" required min={1} max={600} value={form.duration_minutes} onChange={set("duration_minutes")} />
        <Field label="Buffer minutes" type="number" required min={0} max={120} value={form.buffer_minutes} onChange={set("buffer_minutes")} />
        <Field label="Price (₹)" type="number" required min={0} step="0.01" value={form.price} onChange={set("price")} />
      </div>
      <Field label="Description" value={form.description || ""} onChange={set("description")} />
      <label><input type="checkbox" checked={form.is_active} onChange={set("is_active")} /> Offered to customers</label>
      <div className="actions">
        <button type="submit">Save</button>
        <button type="button" className="secondary" onClick={onClose}>Close</button>
      </div>
    </form>
  );
}

function ServicesTab() {
  const { data, error, run } = useData(() => api("/services"), []);
  const [editing, setEditing] = useState(null);
  const save = async ({ id, ...body }) => {
    if (await run(() => api(id ? `/services/${id}` : "/services", { method: id ? "PUT" : "POST", body }))) setEditing(null);
  };
  return (
    <>
      <section className="card">
        <div className="actions"><button type="button" onClick={() => setEditing(NEW_SERVICE)}>Add service</button></div>
        <Problem text={error} />
        <Table head={["Service", "Category", "Minutes", "Price", "Offered"]}>
          {data?.map((s) => (
            <tr key={s.id}>
              <td><button type="button" className="link" onClick={() => setEditing(s)}>{s.name}</button></td>
              <td>{s.category}</td>
              <td>{s.duration_minutes} + {s.buffer_minutes}</td>
              <td>{formatPrice(s.price)}</td>
              <td>{s.is_active ? "Yes" : "No"}</td>
            </tr>
          ))}
        </Table>
      </section>
      {editing && <ServiceForm key={editing.id || "new"} service={editing} onSave={save} onClose={() => setEditing(null)} />}
    </>
  );
}

const NEW_STYLIST = { name: "", email: "", phone: "", google_calendar_id: "", is_active: true };

function StylistEditor({ stylist, services, run, onCreated }) {
  const [form, setForm] = useState(stylist);
  const [skills, setSkills] = useState(stylist.service_ids || []);
  // One shift per day here; split shifts already stored are kept unless hours are saved.
  const [week, setWeek] = useState(() => DAYS.map((_, i) => {
    const shift = stylist.shifts?.find((s) => s.day_of_week === i + 1);
    return { on: Boolean(shift), start_time: shift?.start_time || "09:00", end_time: shift?.end_time || "18:00" };
  }));
  const [leave, setLeave] = useState({ starts_at: "", ends_at: "", reason: "" });
  const [affected, setAffected] = useState([]);
  const set = (key) => (e) => setForm({ ...form, [key]: e.target.type === "checkbox" ? e.target.checked : e.target.value });

  const change = async (path, method, body) => {
    const result = await run(() => api(path, { method, body }));
    if (result) setAffected(result.affected_appointments || []);
    return result;
  };

  const saveDetails = async (event) => {
    event.preventDefault();
    const { name, email, phone, google_calendar_id, is_active } = form;
    const body = { name, email: email || null, phone: phone || null, google_calendar_id: google_calendar_id || null, is_active };
    const result = await change(stylist.id ? `/stylists/${stylist.id}` : "/stylists", stylist.id ? "PUT" : "POST", body);
    if (result && !stylist.id) onCreated(result.id);
  };

  const saveWeek = () => change(`/stylists/${stylist.id}/schedule`, "PUT", {
    shifts: week.map((d, i) => ({ ...d, day_of_week: i + 1 })).filter((d) => d.on)
      .map(({ day_of_week, start_time, end_time }) => ({ day_of_week, start_time, end_time })),
  });

  const addLeave = async (event) => {
    event.preventDefault();
    const body = { starts_at: atSalon(leave.starts_at), ends_at: atSalon(leave.ends_at), reason: leave.reason || null };
    if (await change(`/stylists/${stylist.id}/leave`, "POST", body)) setLeave({ starts_at: "", ends_at: "", reason: "" });
  };

  return (
    <>
      <Affected rows={affected} />
      <form className="card" onSubmit={saveDetails}>
        <h2>{stylist.id ? stylist.name : "New stylist"}</h2>
        <div className="row">
          <Field label="Name" required minLength={2} value={form.name} onChange={set("name")} />
          <Field label="Email" type="email" value={form.email || ""} onChange={set("email")} />
          <Field label="Phone" value={form.phone || ""} onChange={set("phone")} />
          <Field label="Google Calendar ID" value={form.google_calendar_id || ""} onChange={set("google_calendar_id")} />
        </div>
        <label><input type="checkbox" checked={form.is_active} onChange={set("is_active")} /> Takes bookings</label>
        <div className="actions"><button type="submit">Save details</button></div>
      </form>
      {stylist.id && <>
        <section className="card">
          <h2>Skills</h2>
          <div className="row">
            {services.map((s) => (
              <label key={s.id}>
                <input type="checkbox" checked={skills.includes(s.id)}
                       onChange={(e) => setSkills(e.target.checked ? [...skills, s.id] : skills.filter((x) => x !== s.id))} /> {s.name}
              </label>
            ))}
          </div>
          <div className="actions">
            <button type="button" onClick={() => change(`/stylists/${stylist.id}/services`, "PUT", { service_ids: skills })}>Save skills</button>
          </div>
        </section>
        <section className="card">
          <h2>Weekly hours</h2>
          {week.map((d, i) => {
            const update = (patch) => setWeek(week.map((x, j) => (j === i ? { ...x, ...patch } : x)));
            return (
              <div className="row middle" key={DAYS[i]}>
                <label style={{ width: "8rem" }}>
                  <input type="checkbox" checked={d.on} onChange={(e) => update({ on: e.target.checked })} /> {DAYS[i]}
                </label>
                <input aria-label={`${DAYS[i]} start`} type="time" disabled={!d.on} value={d.start_time}
                       onChange={(e) => update({ start_time: e.target.value })} />
                <input aria-label={`${DAYS[i]} end`} type="time" disabled={!d.on} value={d.end_time}
                       onChange={(e) => update({ end_time: e.target.value })} />
              </div>
            );
          })}
          <div className="actions"><button type="button" onClick={saveWeek}>Save hours</button></div>
        </section>
        <form className="card" onSubmit={addLeave}>
          <h2>Leave</h2>
          <Table head={["From", "To", "Reason", ""]} empty="No upcoming leave.">
            {stylist.leave?.map((l) => (
              <tr key={l.id}>
                <td>{formatDateTime(l.starts_at)}</td>
                <td>{formatDateTime(l.ends_at)}</td>
                <td>{l.reason}</td>
                <td><button type="button" className="link" onClick={() => change(`/leave/${l.id}`, "DELETE")}>Remove</button></td>
              </tr>
            ))}
          </Table>
          <div className="row">
            <Field label="From" type="datetime-local" required value={leave.starts_at} onChange={(e) => setLeave({ ...leave, starts_at: e.target.value })} />
            <Field label="To" type="datetime-local" required value={leave.ends_at} onChange={(e) => setLeave({ ...leave, ends_at: e.target.value })} />
            <Field label="Reason" value={leave.reason} onChange={(e) => setLeave({ ...leave, reason: e.target.value })} />
            <button type="submit">Add leave</button>
          </div>
        </form>
      </>}
    </>
  );
}

function StylistsTab() {
  const { data, error, run } = useData(async () => ({ stylists: await api("/stylists"), services: await api("/services") }), []);
  const [picked, setPicked] = useState(null);
  const stylist = picked === "new" ? NEW_STYLIST : data?.stylists.find((s) => s.id === picked);
  return (
    <>
      <section className="card">
        <div className="chips">
          {data?.stylists.map((s) => (
            <button type="button" key={s.id} className="chip" aria-pressed={picked === s.id} onClick={() => setPicked(s.id)}>
              {s.name}{!s.is_active && " (inactive)"}
            </button>
          ))}
          <button type="button" className="chip" aria-pressed={picked === "new"} onClick={() => setPicked("new")}>Add stylist</button>
        </div>
        <Problem text={error} />
      </section>
      {stylist && <StylistEditor key={picked} stylist={stylist} services={data.services} run={run} onCreated={setPicked} />}
    </>
  );
}

function HolidaysTab() {
  const { data, error, run } = useData(
    async () => ({ holidays: await api("/holidays"), conflicts: await api("/conflicts") }), []);
  const [form, setForm] = useState({ day: "", name: "" });
  const add = async (event) => {
    event.preventDefault();
    if (await run(() => api("/holidays", { method: "POST", body: form }))) setForm({ day: "", name: "" });
  };
  return (
    <>
      <Affected rows={data?.conflicts} />
      <form className="card" onSubmit={add}>
        <h2>Salon holidays</h2>
        <Problem text={error} />
        <Table head={["Day", "Name", ""]} empty="No upcoming holidays.">
          {data?.holidays.map((h) => (
            <tr key={h.day}>
              <td>{formatDate(`${h.day}T12:00:00+05:30`)}</td>
              <td>{h.name}</td>
              <td><button type="button" className="link" onClick={() => run(() => api(`/holidays/${h.day}`, { method: "DELETE" }))}>Remove</button></td>
            </tr>
          ))}
        </Table>
        <div className="row">
          <Field label="Day" type="date" required min={salonDate()} value={form.day} onChange={(e) => setForm({ ...form, day: e.target.value })} />
          <Field label="Name" required minLength={2} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
          <button type="submit">Add holiday</button>
        </div>
      </form>
    </>
  );
}

function ReportsTab() {
  const [from, setFrom] = useState(salonDate(-30));
  const [to, setTo] = useState(salonDate());
  const { data, error } = useData(() => api(`/reports?from=${from}&to=${to}`), [from, to]);
  return (
    <section className="card">
      <div className="row">
        <Field label="From" type="date" value={from} onChange={(e) => e.target.value && setFrom(e.target.value)} />
        <Field label="To" type="date" value={to} onChange={(e) => e.target.value && setTo(e.target.value)} />
      </div>
      <Problem text={error} />
      {data && <>
        <dl>
          <div><dt>Bookings</dt><dd>{data.bookings}</dd></div>
          <div><dt>Earned</dt><dd>{formatPrice(data.revenue_completed) || "₹0"} (completed visits)</dd></div>
          <div><dt>Expected</dt><dd>{formatPrice(data.revenue_expected) || "₹0"} (still booked)</dd></div>
          <div><dt>Cancelled</dt><dd>{data.by_status.CANCELLED} ({data.cancellation_percent}%)</dd></div>
          <div><dt>Completed</dt><dd>{data.by_status.COMPLETED}</dd></div>
          <div><dt>No-shows</dt><dd>{data.by_status.NO_SHOW}</dd></div>
        </dl>
        <h2>Utilisation</h2>
        <Table head={["Stylist", "Booked hours", "Available hours", "Used"]}>
          {data.utilisation.map((u) => (
            <tr key={u.stylist}>
              <td>{u.stylist}</td>
              <td>{(u.booked_minutes / 60).toFixed(1)}</td>
              <td>{(u.available_minutes / 60).toFixed(1)}</td>
              <td>{u.percent === null ? "–" : `${u.percent}%`}</td>
            </tr>
          ))}
        </Table>
      </>}
    </section>
  );
}

function AuditTab() {
  const { data, error } = useData(() => api("/audit"), []);
  return (
    <section className="card">
      <Problem text={error} />
      <Table head={["When", "Who", "Action", "Target"]}>
        {data?.map((e, i) => (
          <tr key={i}>
            <td>{formatDateTime(e.at)}</td>
            <td>{e.actor}</td>
            <td>{e.action}</td>
            <td>{e.target}</td>
          </tr>
        ))}
      </Table>
    </section>
  );
}

function Login({ onDone }) {
  const [form, setForm] = useState({ username: "", password: "" });
  const [error, setError] = useState("");
  const submit = async (event) => {
    event.preventDefault();
    try {
      const { token, username } = await api("/login", { method: "POST", body: form });
      saveToken(token);
      sessionStorage.setItem(USER, username);
      onDone();
    } catch (problem) {
      setError(problem.message);
    }
  };
  return (
    <main className="signin">
      <form className="card" onSubmit={submit}>
        <fieldset>
          <legend>Salon admin</legend>
          <Field label="Username" required autoComplete="username" value={form.username}
                 onChange={(e) => setForm({ ...form, username: e.target.value })} />
          <Field label="Password" type="password" required autoComplete="current-password" value={form.password}
                 onChange={(e) => setForm({ ...form, password: e.target.value })} />
          {error && <p role="alert">{error}</p>}
          <div className="actions"><button type="submit">Sign in</button></div>
        </fieldset>
      </form>
    </main>
  );
}

const TABS = {
  Dashboard: ["dashboard", Dashboard], Appointments: ["calendar", ScheduleTab], Clients: ["clients", CustomersTab],
  Stylists: ["scissors", StylistsTab], Services: ["services", ServicesTab], Holidays: ["holidays", HolidaysTab],
  Reports: ["reports", ReportsTab], Activity: ["activity", AuditTab],
};

export default function Admin() {
  const [signedIn, setSignedIn] = useState(() => Boolean(savedToken()));
  const [tab, setTab] = useState("Dashboard");
  const [range, setRange] = useState("week");
  if (!signedIn) return <Login onDone={() => setSignedIn(true)} />;
  const Current = TABS[tab][1];
  const user = sessionStorage.getItem(USER) || "Admin";
  return (
    <div className="admin">
      <aside className="side">
        <div className="logo">Salon<span>.</span></div>
        <nav aria-label="Sections">
          {Object.entries(TABS).map(([name, [icon]]) => (
            <button type="button" key={name} aria-current={tab === name ? "page" : undefined} onClick={() => setTab(name)}>
              <Icon name={icon} />{name}
            </button>
          ))}
        </nav>
      </aside>
      <main className="main">
        <header className="card bar">
          <h1>{tab === "Dashboard" ? "Overview" : tab}</h1>
          {tab === "Dashboard" && (
            <select aria-label="Period" value={range} onChange={(e) => setRange(e.target.value)}>
              <option value="week">This week</option>
              <option value="month">This month</option>
              <option value="30">Last 30 days</option>
            </select>
          )}
          <div className="who">
            <Avatar name={user} blue />
            <div><strong>{user}</strong><small>Staff</small></div>
            <button type="button" className="secondary" onClick={() => { saveToken(null); setSignedIn(false); }}>Sign out</button>
          </div>
        </header>
        <Current {...(tab === "Dashboard" && { range, onOpen: setTab })} />
      </main>
    </div>
  );
}
