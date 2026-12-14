import { useEffect, useState } from "react";
import { formatDateTime, formatMoney } from "./format.js";

const TOKEN = "salon.account";

async function call(salonId, path, { method = "GET", body, token } = {}) {
  const response = await fetch(`/account${path}`, {
    method,
    headers: {
      "X-Salon-ID": salonId,
      ...(body && { "Content-Type": "application/json" }),
      ...(token && { Authorization: `Bearer ${token}` }),
    },
    body: body && JSON.stringify(body),
  });
  const data = await response.json().catch(() => null);
  if (response.ok) return data;
  const error = new Error(typeof data?.detail === "string" ? data.detail : "Please check what you entered and try again.");
  error.status = response.status;
  throw error;
}

function SignIn({ salonId, onToken }) {
  const [phone, setPhone] = useState("");
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [sent, setSent] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (event) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      if (!sent) {
        await call(salonId, "/code", { method: "POST", body: { phone, email } });
        setSent(true);
      } else {
        const { token } = await call(salonId, "/verify", { method: "POST", body: { phone, email, code } });
        onToken(token);
      }
    } catch (problem) {
      setError(problem.message);
    }
    setBusy(false);
  };

  return (
    <form className="card" onSubmit={submit}>
      <fieldset disabled={busy}>
        <legend>See your bookings</legend>
        <label className="field">
          Phone used to book
          <input required type="tel" minLength={7} maxLength={20} value={phone} readOnly={sent}
                 onChange={(e) => setPhone(e.target.value)} />
        </label>
        <label className="field">
          Email used to book
          <input required type="email" value={email} readOnly={sent} onChange={(e) => setEmail(e.target.value)} />
        </label>
        {sent && (
          <label className="field">
            6-digit code
            <input required inputMode="numeric" pattern="\d{6}" maxLength={6} autoFocus value={code}
                   onChange={(e) => setCode(e.target.value)} />
          </label>
        )}
        {sent && <p>If those details match a booking, a code is on its way. It can take a minute.</p>}
        {error && <p role="alert">{error}</p>}
        <div className="actions">
          <button type="submit">{sent ? "Verify" : "Email me a code"}</button>
          {sent && (
            <button type="button" className="secondary" onClick={() => { setSent(false); setCode(""); }}>
              Start again
            </button>
          )}
        </div>
      </fieldset>
    </form>
  );
}

function Bookings({ title, rows, empty }) {
  return (
    <section className="card">
      <h2>{title}</h2>
      {rows.length === 0 && <p>{empty}</p>}
      {rows.map((a) => (
        <p key={a.booking_reference}>
          <strong>{formatDateTime(a.start_at)}</strong><br />
          {a.services.join(", ")} with {a.stylist_name}<br />
          Reference {a.booking_reference} · {a.status.replace("_", " ").toLowerCase()} · {formatMoney(a.total_amount)}
        </p>
      ))}
    </section>
  );
}

export default function Account({ salon }) {
  const key = `${TOKEN}.${salon.id}`;
  const [token, setToken] = useState(() => sessionStorage.getItem(key));
  const [account, setAccount] = useState(null);
  const [stylists, setStylists] = useState([]);
  const [prefs, setPrefs] = useState({ preferred_stylist_id: "", notes: "", marketing_consent: false });
  const [message, setMessage] = useState("");

  const signOut = () => {
    sessionStorage.removeItem(key);
    setToken(null);
    setAccount(null);
  };

  const show = (data) => {
    setAccount(data);
    const saved = data.preferences;
    setPrefs({
      preferred_stylist_id: saved.preferred_stylist_id || "",
      notes: saved.notes || "",
      marketing_consent: saved.marketing_consent,
    });
  };

  const fail = (problem) => {
    if (problem.status === 401) signOut();
    setMessage(problem.message);
  };

  useEffect(() => {
    if (!token) return;
    sessionStorage.setItem(key, token);
    call(salon.id, "/me", { token }).then(show).catch(fail);
    call(salon.id, "/stylists").then(setStylists).catch(() => {});
  }, [token]);

  if (!token) return <SignIn salonId={salon.id} onToken={(value) => { setMessage(""); setToken(value); }} />;
  if (!account) return <p>{message || "Loading…"}</p>;

  const save = async (event) => {
    event.preventDefault();
    setMessage("");
    try {
      const body = { ...prefs, preferred_stylist_id: prefs.preferred_stylist_id || null, notes: prefs.notes || null };
      show(await call(salon.id, "/me", { method: "PATCH", body, token }));
      setMessage("Preferences saved.");
    } catch (problem) {
      fail(problem);
    }
  };

  const erase = async () => {
    if (!window.confirm("Delete your details? Past bookings will no longer be linked to you. This cannot be undone.")) return;
    try {
      await call(salon.id, "/me", { method: "DELETE", token });
      signOut();
      setMessage("");
    } catch (problem) {
      fail(problem);
    }
  };

  return (
    <div className="account">
      <section className="card">
        <h2>{account.name}</h2>
        <p>{account.phone} · {account.email}</p>
        <div className="actions"><button type="button" className="secondary" onClick={signOut}>Sign out</button></div>
      </section>
      <Bookings title="Upcoming" rows={account.upcoming} empty="Nothing booked." />
      <Bookings title="Past" rows={account.past} empty="No earlier visits." />
      <form className="card" onSubmit={save}>
        <fieldset>
          <legend>Preferences</legend>
          <label className="field">
            Preferred stylist
            <select value={prefs.preferred_stylist_id}
                    onChange={(e) => setPrefs({ ...prefs, preferred_stylist_id: e.target.value })}>
              <option value="">No preference</option>
              {stylists.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
          </label>
          <label className="field">
            Notes for your visits
            <textarea maxLength={500} value={prefs.notes} onChange={(e) => setPrefs({ ...prefs, notes: e.target.value })} />
          </label>
          <label>
            <input type="checkbox" checked={prefs.marketing_consent}
                   onChange={(e) => setPrefs({ ...prefs, marketing_consent: e.target.checked })} />{" "}
            Send me offers and news
          </label>
          <div className="actions"><button type="submit">Save</button></div>
        </fieldset>
      </form>
      {message && <p role="status">{message}</p>}
      <div className="actions">
        <button type="button" className="link" onClick={erase}>Delete my data</button>
      </div>
    </div>
  );
}
