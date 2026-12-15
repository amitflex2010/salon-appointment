import { useEffect, useState } from "react";
import { platformApi, request, saveSession } from "./api.js";
import { AuthShell } from "./Hero.jsx";
import { Field, Problem } from "./shared.jsx";

const PLATFORM = "platform";

/** Staff choose their salon; the super administrator chooses the platform. */
export function Login({ onDone }) {
  const [salons, setSalons] = useState([]);
  const [salonId, setSalonId] = useState("");
  const [form, setForm] = useState({ username: "", password: "" });
  const [error, setError] = useState("");

  useEffect(() => {
    request("/salons")
      .then((list) => {
        setSalons(list);
        if (list.length === 1) setSalonId(list[0].id);
      })
      .catch((problem) => setError(problem.message));
  }, []);

  const submit = async (event) => {
    event.preventDefault();
    const platform = salonId === PLATFORM;
    try {
      const reply = platform
        ? await platformApi("/login", { method: "POST", body: form })
        : await request("/admin/login", { method: "POST", body: { salon_id: salonId, ...form } });
      const session = {
        kind: platform ? "platform" : "staff", token: reply.token, username: reply.username,
        salonId: platform ? null : salonId, mustChange: reply.must_change_password,
      };
      saveSession(session);
      onDone(session);
    } catch (problem) {
      setError(problem.message);
    }
  };

  return (
    <AuthShell>
      <form className="card signin-form" onSubmit={submit}>
        <h1>Welcome back</h1>
        <p className="hint">Sign in to manage your salon.</p>
        <fieldset>
          <legend className="sr-only">Salon admin</legend>
          <label className="field">
            Salon
            <select required value={salonId} onChange={(e) => setSalonId(e.target.value)}>
              <option value="">Choose your salon</option>
              {salons.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
              <option value={PLATFORM}>Platform (super admin)</option>
            </select>
          </label>
          <Field label="Username" required autoComplete="username" value={form.username}
                 onChange={(e) => setForm({ ...form, username: e.target.value })} />
          <Field label="Password" type="password" required autoComplete="current-password" value={form.password}
                 onChange={(e) => setForm({ ...form, password: e.target.value })} />
          <Problem text={error} />
          <button type="submit">Sign in</button>
        </fieldset>
      </form>
    </AuthShell>
  );
}

/** Shown until a temporary password has been replaced. */
export function ChangePassword({ session, onDone, onSignOut }) {
  const [form, setForm] = useState({ current_password: "", new_password: "", again: "" });
  const [error, setError] = useState("");
  const set = (key) => (e) => setForm({ ...form, [key]: e.target.value });

  const submit = async (event) => {
    event.preventDefault();
    if (form.new_password !== form.again) return setError("The two new passwords don't match.");
    try {
      const url = `/${session.kind === "platform" ? "platform" : "admin"}/password`;
      const { current_password, new_password } = form;
      const reply = await request(url, { method: "POST", body: { current_password, new_password } });
      const next = { ...session, token: reply.token, mustChange: false };
      saveSession(next);
      onDone(next);
    } catch (problem) {
      setError(problem.message);
    }
  };

  return (
    <AuthShell>
      <form className="card signin-form" onSubmit={submit}>
        <h1>Choose your own password</h1>
        <p className="hint">You signed in with a temporary password. Pick one only you know.</p>
        <fieldset>
          <legend className="sr-only">Choose your own password</legend>
          <Field label="Temporary password" type="password" required autoComplete="current-password"
                 value={form.current_password} onChange={set("current_password")} />
          <Field label="New password (12+ characters)" type="password" required minLength={12}
                 autoComplete="new-password" value={form.new_password} onChange={set("new_password")} />
          <Field label="New password again" type="password" required minLength={12} autoComplete="new-password"
                 value={form.again} onChange={set("again")} />
          <Problem text={error} />
          <button type="submit">Save password</button>
          <button type="button" className="secondary" onClick={onSignOut}>Sign out</button>
        </fieldset>
      </form>
    </AuthShell>
  );
}
