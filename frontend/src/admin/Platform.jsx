import { useState } from "react";
import { platformApi } from "./api.js";
import { Field, Layout, Problem, Table, useData } from "./shared.jsx";

const NEW_SALON = {
  name: "", timezone: "Asia/Kolkata", currency: "INR", slot_interval_minutes: 30, is_active: true,
  sender_name: "", reply_to: "", calendar_id: "", llm_model: "", chat_limit_per_minute: "",
  booking_limit_per_minute: "",
};

function SalonForm({ salon, onSave, onClose }) {
  const [form, setForm] = useState(() =>
    Object.fromEntries(Object.keys(NEW_SALON).map((key) => [key, salon[key] ?? ""])));
  const [key, setKey] = useState("");
  const [removeKey, setRemoveKey] = useState(false);
  const set = (name) => (e) => setForm({ ...form, [name]: e.target.type === "checkbox" ? e.target.checked : e.target.value });

  const submit = async (event) => {
    event.preventDefault();
    const body = Object.fromEntries(Object.entries(form).map(([k, v]) => [k, v === "" ? null : v]));
    body.currency = form.currency.toUpperCase();
    // Left out, the stored key stays as it is; an empty string removes it.
    if (removeKey) body.openai_api_key = "";
    else if (key.trim()) body.openai_api_key = key.trim();
    if (await onSave(body)) {
      setKey("");
      setRemoveKey(false);
    }
  };

  return (
    <form className="card" onSubmit={submit}>
      <h2>{salon.id ? `Settings for ${salon.name}` : "New salon"}</h2>
      <div className="row">
        <Field label="Salon name" required minLength={2} maxLength={160} value={form.name} onChange={set("name")} />
        <Field label="Timezone" required value={form.timezone} onChange={set("timezone")} />
        <Field label="Currency" required pattern="[A-Za-z]{3}" maxLength={3} value={form.currency} onChange={set("currency")} />
        <Field label="Minutes between slots" type="number" required min={5} max={240}
               value={form.slot_interval_minutes} onChange={set("slot_interval_minutes")} />
      </div>
      <label><input type="checkbox" checked={form.is_active} onChange={set("is_active")} /> Active (open to customers and staff)</label>

      <h3>Email and calendar</h3>
      <div className="row">
        <Field label="Sender name on emails" maxLength={120} placeholder={form.name} value={form.sender_name} onChange={set("sender_name")} />
        <Field label="Replies go to" type="email" value={form.reply_to} onChange={set("reply_to")} />
        <Field label="Google Calendar ID" value={form.calendar_id} onChange={set("calendar_id")} />
      </div>

      <h3>Chat assistant</h3>
      <p className="hint">
        {salon.has_openai_key ? "An OpenAI key is saved. It is never shown again." : "No OpenAI key: chat is off for this salon."}
      </p>
      <div className="row">
        <Field label={salon.has_openai_key ? "Replace OpenAI key" : "OpenAI key"} type="password" autoComplete="off"
               disabled={removeKey} value={key} onChange={(e) => setKey(e.target.value)} />
        <Field label="Model" placeholder="default" value={form.llm_model} onChange={set("llm_model")} />
        <Field label="Chat messages per minute" type="number" min={1} placeholder="default"
               value={form.chat_limit_per_minute} onChange={set("chat_limit_per_minute")} />
        <Field label="Booking changes per minute" type="number" min={1} placeholder="default"
               value={form.booking_limit_per_minute} onChange={set("booking_limit_per_minute")} />
      </div>
      {salon.has_openai_key && (
        <label><input type="checkbox" checked={removeKey} onChange={(e) => setRemoveKey(e.target.checked)} /> Remove the saved key</label>
      )}
      <div className="actions">
        <button type="submit">Save salon</button>
        <button type="button" className="secondary" onClick={onClose}>Close</button>
      </div>
    </form>
  );
}

function Logins({ salon }) {
  const path = `/salons/${salon.id}/users`;
  const { data, error, run } = useData(() => platformApi(path), [path]);
  const [username, setUsername] = useState("");
  const [issued, setIssued] = useState(null);

  const add = async (event) => {
    event.preventDefault();
    const result = await run(() => platformApi(path, { method: "POST", body: { username } }));
    if (result) {
      setIssued(result);
      setUsername("");
    }
  };
  const reset = async (user) => {
    if (!window.confirm(`Give ${user.username} a new temporary password? Their current one stops working.`)) return;
    const result = await run(() => platformApi(`${path}/${user.id}/reset`, { method: "POST" }));
    if (result) setIssued(result);
  };
  const remove = (user) => {
    if (window.confirm(`Remove the login ${user.username}?`)) {
      run(() => platformApi(`${path}/${user.id}`, { method: "DELETE" }));
    }
  };

  return (
    <form className="card" onSubmit={add}>
      <h2>Staff logins for {salon.name}</h2>
      <Problem text={error} />
      {issued && (
        <p role="status" className="card warn">
          Temporary password for <strong>{issued.username}</strong>: <code>{issued.temporary_password}</code><br />
          Pass it on now; it is not shown again. They choose their own at first sign-in.
        </p>
      )}
      <Table head={["Username", "Password", ""]} empty="No logins yet.">
        {data?.map((user) => (
          <tr key={user.id}>
            <td>{user.username}</td>
            <td>{user.must_change_password ? "Temporary" : "Set by user"}</td>
            <td>
              <div className="actions">
                <button type="button" className="chip" onClick={() => reset(user)}>Reset password</button>
                <button type="button" className="chip" onClick={() => remove(user)}>Remove</button>
              </div>
            </td>
          </tr>
        ))}
      </Table>
      <div className="row">
        <Field label="New username" required minLength={3} maxLength={60} pattern="[A-Za-z0-9._@\-]+"
               value={username} onChange={(e) => setUsername(e.target.value)} />
        <button type="submit">Create login</button>
      </div>
    </form>
  );
}

export default function Platform({ session, onSignOut }) {
  const { data, error, run } = useData(() => platformApi("/salons"), []);
  const [picked, setPicked] = useState(null);
  const salon = picked === "new" ? NEW_SALON : data?.find((s) => s.id === picked);

  const save = async (body) => {
    const id = salon.id;
    const result = await run(() => platformApi(id ? `/salons/${id}` : "/salons", { method: id ? "PUT" : "POST", body }));
    if (result) setPicked(result.id);
    return result;
  };

  return (
    <Layout brand="Platform" sections={{ Salons: ["services"] }} tab="Salons" onTab={() => setPicked(null)}
            title="Salons" user={session.username} role="Super admin" onSignOut={onSignOut}>
      <section className="card">
        <div className="actions"><button type="button" onClick={() => setPicked("new")}>Add salon</button></div>
        <Problem text={error} />
        <Table head={["Salon", "Timezone", "Currency", "Chat", "Calendar", "Status"]} empty="No salons yet.">
          {data?.map((s) => (
            <tr key={s.id}>
              <td><button type="button" className="link" onClick={() => setPicked(s.id)}>{s.name}</button></td>
              <td>{s.timezone}</td>
              <td>{s.currency}</td>
              <td>{s.has_openai_key ? "On" : "No key"}</td>
              <td>{s.calendar_id ? "Connected" : "None"}</td>
              <td>{s.is_active ? "Active" : "Off"}</td>
            </tr>
          ))}
        </Table>
      </section>
      {salon && <SalonForm key={picked} salon={salon} onSave={save} onClose={() => setPicked(null)} />}
      {salon?.id && <Logins key={`logins-${salon.id}`} salon={salon} />}
    </Layout>
  );
}
