import { useState } from "react";
import { formatDate, formatDateTime, formatPrice, formatTime, salonDate, spokenDate } from "../format.js";

// Each card turns a click into an ordinary chat message, so the assistant and the
// backend rules stay in charge of what actually happens.

function Details({ rows }) {
  return (
    <dl>
      {rows.filter(([, value]) => value).map(([label, value]) => (
        <div key={label}>
          <dt>{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function DateField({ value, onChange }) {
  return (
    <label className="field">
      Date
      <input type="date" required value={value} min={salonDate()} max={salonDate(90)}
             onChange={(event) => onChange(event.target.value)} />
    </label>
  );
}

export function ServicesCard({ services, disabled, onSend }) {
  const [chosen, setChosen] = useState([]);
  const [date, setDate] = useState("");

  const toggle = (name) =>
    setChosen((now) => (now.includes(name) ? now.filter((n) => n !== name) : [...now, name]));

  const submit = (event) => {
    event.preventDefault();
    onSend(`I'd like to book ${chosen.join(" and ")} on ${spokenDate(date)}. What times are available?`);
  };

  return (
    <form className="card" onSubmit={submit}>
      <fieldset disabled={disabled}>
        <legend>Choose your services</legend>
        <ul className="options">
          {services.map((service) => (
            <li key={service.name}>
              <label>
                <input type="checkbox" checked={chosen.includes(service.name)} onChange={() => toggle(service.name)} />
                <span className="grow">
                  <strong>{service.name}</strong>
                  <small>{service.description}</small>
                </span>
                <span className="meta">{service.duration_minutes} min<br />{formatPrice(service.price)}</span>
              </label>
            </li>
          ))}
        </ul>
        <DateField value={date} onChange={setDate} />
        <button type="submit" disabled={!chosen.length || !date}>Check availability</button>
      </fieldset>
    </form>
  );
}

function groupByDayAndStylist(slots) {
  const days = new Map();
  for (const slot of slots) {
    const day = formatDate(slot.start_at);
    if (!days.has(day)) days.set(day, new Map());
    const stylists = days.get(day);
    if (!stylists.has(slot.stylist_name)) stylists.set(slot.stylist_name, []);
    stylists.get(slot.stylist_name).push(slot);
  }
  return days;
}

export function SlotsCard({ slots, disabled, changing, onSend }) {
  const [slot, setSlot] = useState(null);
  const [contact, setContact] = useState({ name: "", phone: "", email: "" });

  const choose = (picked) => {
    if (!changing) return setSlot(picked);
    onSend(`Please move appointment ${changing} to ${formatDateTime(picked.start_at)} (${picked.start_at}).`);
  };

  const book = (event) => {
    event.preventDefault();
    const email = contact.email ? ` My email is ${contact.email}.` : " I don't want to give an email.";
    onSend(
      `Please book ${formatDateTime(slot.start_at)} (${slot.start_at}) with ${slot.stylist_name}. ` +
      `My name is ${contact.name} and my phone number is ${contact.phone}.${email}`,
    );
  };

  const field = (key, label, props) => (
    <label className="field">
      {label}
      <input value={contact[key]} onChange={(e) => setContact({ ...contact, [key]: e.target.value })} {...props} />
    </label>
  );

  return (
    <div className="card">
      <fieldset disabled={disabled}>
        <legend>{changing ? "Choose a new time" : "Choose a stylist and time"}</legend>
        <div className="slots">
          {[...groupByDayAndStylist(slots)].map(([day, stylists]) => (
            <section key={day}>
              <h3>{day}</h3>
              {[...stylists].map(([stylist, times]) => (
                <div key={stylist}>
                  <h4>{stylist}</h4>
                  <div className="chips">
                    {times.map((time) => (
                      <button type="button" key={time.start_at} className="chip" aria-pressed={slot === time}
                              onClick={() => choose(time)}>
                        {formatTime(time.start_at)}
                      </button>
                    ))}
                  </div>
                </div>
              ))}
            </section>
          ))}
        </div>
      </fieldset>
      {slot && (
        <form onSubmit={book}>
          <fieldset disabled={disabled}>
            <legend>
              Your details — {formatTime(slot.start_at)} with {slot.stylist_name}
              {slot.total_amount && `, ${formatPrice(slot.total_amount)}`}
            </legend>
            {field("name", "Name", { required: true, minLength: 2, maxLength: 150, autoComplete: "name" })}
            {field("phone", "Phone", { required: true, type: "tel", minLength: 7, maxLength: 20, autoComplete: "tel" })}
            {field("email", "Email for confirmation (optional)", { type: "email", maxLength: 255, autoComplete: "email" })}
            <button type="submit">Review booking</button>
          </fieldset>
        </form>
      )}
    </div>
  );
}

export function AppointmentCard({ appointment, disabled, onSend, onReschedule }) {
  const [date, setDate] = useState("");
  const [moving, setMoving] = useState(false);
  const reference = appointment.booking_reference;

  const move = (event) => {
    event.preventDefault();
    onReschedule(reference);
    onSend(`I want to move appointment ${reference} to ${spokenDate(date)}. What times are available?`);
  };

  return (
    <div className="card">
      <h3>Appointment {reference}</h3>
      <Details rows={[
        ["Status", appointment.status],
        ["Services", appointment.services?.join(", ")],
        ["Stylist", appointment.stylist_name],
        ["When", formatDateTime(appointment.start_at)],
        ["Price", formatPrice(appointment.total_amount)],
      ]} />
      {appointment.can_change ? (
        <fieldset disabled={disabled}>
          <div className="actions">
            <button type="button" onClick={() => setMoving(true)}>Reschedule</button>
            <button type="button" className="secondary" onClick={() => onSend(`Please cancel appointment ${reference}.`)}>
              Cancel appointment
            </button>
          </div>
          {moving && (
            <form onSubmit={move}>
              <DateField value={date} onChange={setDate} />
              <button type="submit" disabled={!date}>Show times</button>
            </form>
          )}
        </fieldset>
      ) : (
        <p className="hint">This appointment can't be changed online. Please contact the salon.</p>
      )}
    </div>
  );
}

export function ReceiptCard({ action, booking_reference: reference, start_at: startAt }) {
  const title = { BOOK: "Appointment booked", RESCHEDULE: "Appointment moved", CANCEL: "Appointment cancelled" }[action];
  return (
    <div className="card receipt">
      <h3>✓ {title}</h3>
      <Details rows={[["Reference", reference], ["When", action !== "CANCEL" && formatDateTime(startAt)]]} />
      {action === "BOOK" && <p className="hint">Keep the reference. You need it, with your phone number, to make changes.</p>}
    </div>
  );
}

export function ConfirmCard({ action, disabled, onConfirm, onDecline }) {
  const summary = action.summary || {};
  const current = summary.current || {};
  const booking = action.action_type === "BOOK";
  const title = { BOOK: "Confirm your booking", RESCHEDULE: "Confirm the new time", CANCEL: "Confirm cancellation" };
  const services = summary.services ? summary.services.map((s) => s.name) : current.services;
  return (
    <section className="card confirm" aria-label="Waiting for your approval">
      <h3>{title[action.action_type] || "Please confirm"}</h3>
      <Details rows={[
        ["Reference", current.booking_reference],
        ["Name", summary.customer_name],
        ["Email", summary.customer_email],
        ["Services", services?.join(", ")],
        ["Stylist", summary.stylist || current.stylist_name],
        ["When", formatDateTime(booking ? summary.start_at : current.start_at)],
        ["New time", formatDateTime(summary.new_start_at)],
        ["Price", formatPrice(summary.total_amount)],
      ]} />
      <div className="actions">
        <button type="button" disabled={disabled} onClick={onConfirm}>Confirm</button>
        <button type="button" disabled={disabled} className="secondary" onClick={onDecline}>Don't do this</button>
      </div>
    </section>
  );
}
