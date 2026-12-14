import { useEffect, useRef, useState } from "react";
import Account from "./Account.jsx";
import { forgetSession, sendMessage } from "./api.js";
import { AppointmentCard, ConfirmCard, ReceiptCard, ServicesCard, SlotsCard } from "./components/Cards.jsx";
import { setLocale } from "./format.js";

const HISTORY = "salon.history";
const CHOSEN = "salon.chosen";
const GREETING = {
  from: "bot",
  text: "Hello! I can book, check, move or cancel a salon appointment, and answer questions about our services.",
};

// The journeys a customer can start with one tap. Typing freely works too.
const LOOKUPS = {
  reschedule: { label: "Reschedule", say: "I want to reschedule appointment" },
  cancel: { label: "Cancel", say: "I want to cancel appointment" },
  check: { label: "Check appointment", say: "Please show my appointment" },
};

function load(key) {
  try {
    const saved = JSON.parse(sessionStorage.getItem(key));
    if (saved?.messages?.length) return saved;
  } catch {
    // Unreadable history just means a fresh start.
  }
  return { messages: [GREETING], pending: null, changing: null };
}

function LookupForm({ kind, disabled, onSend, onClose }) {
  const [reference, setReference] = useState("");
  const [phone, setPhone] = useState("");
  const submit = (event) => {
    event.preventDefault();
    onClose();
    onSend(`${LOOKUPS[kind].say} ${reference.trim().toUpperCase()}. My phone number is ${phone.trim()}.`);
  };
  return (
    <form className="card lookup" onSubmit={submit}>
      <fieldset disabled={disabled}>
        <legend>{LOOKUPS[kind].label}</legend>
        <label className="field">
          Booking reference
          <input required minLength={6} maxLength={12} value={reference} onChange={(e) => setReference(e.target.value)} />
        </label>
        <label className="field">
          Phone used to book
          <input required type="tel" minLength={7} maxLength={20} value={phone} onChange={(e) => setPhone(e.target.value)} />
        </label>
        <div className="actions">
          <button type="submit">Continue</button>
          <button type="button" className="secondary" onClick={onClose}>Close</button>
        </div>
      </fieldset>
    </form>
  );
}

function Chat({ salon, onChangeSalon }) {
  // Each salon keeps its own conversation.
  const history = `${HISTORY}.${salon.id}`;
  const [state, setState] = useState(() => load(history));
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [lookup, setLookup] = useState(null);
  const [account, setAccount] = useState(false);
  const end = useRef(null);
  const inFlight = useRef(false);
  const { messages, pending, changing } = state;

  useEffect(() => {
    sessionStorage.setItem(history, JSON.stringify({ ...state, messages: state.messages.slice(-60) }));
  }, [state]);

  useEffect(() => {
    end.current?.scrollIntoView?.({ block: "end" });
  }, [messages, pending, busy, lookup]);

  const add = (message, changes) =>
    setState((now) => ({ ...now, ...changes, messages: [...now.messages, message] }));

  // decision is {confirmAction} or {declineAction}, set only by the two buttons.
  async function send(text, decision = {}) {
    // A ref, so a double click cannot send twice before the next render.
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setLookup(null);
    add({ from: "user", text });
    const result = await sendMessage(salon.id, text, decision);
    if (result.reply) {
      const { response, pending_action: next, cards = [] } = result.reply;
      const finished = cards.some((card) => card.type === "receipt");
      add({ from: "bot", text: response, cards }, { pending: next || null, ...(finished && { changing: null }) });
    } else if (result.expired) {
      forgetSession(salon.id);
      setState({ messages: [GREETING, { from: "notice", text: result.notice }], pending: null, changing: null });
    } else {
      add({ from: "notice", text: result.notice }, result.clearPending ? { pending: null } : undefined);
    }
    inFlight.current = false;
    setBusy(false);
  }

  const restart = () => {
    forgetSession(salon.id);
    setLookup(null);
    setState({ messages: [GREETING], pending: null, changing: null });
  };

  const book = () => {
    setState((now) => ({ ...now, changing: null }));
    send("I'd like to book an appointment. What services do you offer?");
  };

  const submit = (event) => {
    event.preventDefault();
    const text = draft.trim();
    if (!text || busy) return;
    setDraft("");
    send(text);
  };

  const renderCard = (card, key, disabled) => {
    const common = { key, disabled, onSend: send };
    switch (card.type) {
      case "services":
        return <ServicesCard {...common} services={card.services} />;
      case "slots":
        // Older cards keep the wording they had when they were offered.
        return <SlotsCard {...common} slots={card.slots} changing={disabled ? null : changing} />;
      case "appointment":
        return <AppointmentCard {...common} appointment={card.appointment}
                                onReschedule={(reference) => setState((now) => ({ ...now, changing: reference }))} />;
      case "receipt":
        return <ReceiptCard key={key} {...card} />;
      default:
        return null;
    }
  };

  // Only the newest reply can be clicked: older choices are out of date.
  const newest = messages.findLastIndex((m) => m.from === "bot");

  return (
    <main className="chat">
      <div className="shell">
      <header className="topbar">
        <div>
          <span className="brand">{salon.name}</span>
          <h1>Salon booking assistant</h1>
        </div>
        <span className="actions">
          <button type="button" className="link" onClick={() => setAccount(!account)}>
            {account ? "Back to chat" : "My account"}
          </button>
          {!account && salon.chat_enabled && (
            <button type="button" className="link" onClick={restart} disabled={busy}>New conversation</button>
          )}
          {onChangeSalon && (
            <button type="button" className="link" onClick={onChangeSalon} disabled={busy}>Change salon</button>
          )}
        </span>
      </header>

      <div className="body">
      {account ? <Account salon={salon} /> : !salon.chat_enabled ? (
        <p className="notice msg">Online booking chat isn't available for {salon.name} yet. Please contact the salon.</p>
      ) : <>

      <div className="log" role="log" aria-live="polite">
        {messages.map((message, index) => (
          <div key={index} className="turn">
            <div className={`msg ${message.from}`}>{message.text}</div>
            {message.cards?.map((card, i) => renderCard(card, `${index}-${i}`, busy || index !== newest))}
          </div>
        ))}
        {pending && (
          <ConfirmCard
            action={pending}
            disabled={busy}
            // Only this button confirms. Typing "yes" never executes anything.
            onConfirm={() => send("Yes, please confirm.", { confirmAction: true })}
            onDecline={() => {
              setState((now) => ({ ...now, pending: null }));
              send("No, please don't do that.", { declineAction: true });
            }}
          />
        )}
        {lookup && <LookupForm key={lookup} kind={lookup} disabled={busy} onSend={send} onClose={() => setLookup(null)} />}
        {busy && <div className="msg bot typing">Checking…</div>}
        <div ref={end} />
      </div>

      <nav className="chips" aria-label="Quick actions">
        <button type="button" className="chip" disabled={busy} onClick={book}>New booking</button>
        {Object.entries(LOOKUPS).map(([kind, { label }]) => (
          <button type="button" key={kind} className="chip" disabled={busy} onClick={() => setLookup(kind)}>{label}</button>
        ))}
        <button type="button" className="chip" disabled={busy}
                onClick={() => send("Tell me about your services, prices and how long they take.")}>
          Service questions
        </button>
      </nav>

      <form className="composer" onSubmit={submit}>
        <input aria-label="Your message" placeholder="Type a message" maxLength={2000} value={draft}
               onChange={(event) => setDraft(event.target.value)} />
        <button type="submit" disabled={busy || !draft.trim()}>Send</button>
      </form>
      </>}
      </div>
      </div>
    </main>
  );
}

function remembered() {
  try {
    return JSON.parse(sessionStorage.getItem(CHOSEN));
  } catch {
    return null;
  }
}

/** One address for every salon: the customer picks theirs first. */
export default function App() {
  const [salon, setSalon] = useState(remembered);
  const [salons, setSalons] = useState(null);
  const [problem, setProblem] = useState("");

  const choose = (next) => {
    if (next) sessionStorage.setItem(CHOSEN, JSON.stringify(next));
    else sessionStorage.removeItem(CHOSEN);
    setSalon(next);
  };

  useEffect(() => {
    fetch("/salons")
      .then(async (response) => {
        if (!response.ok) throw new Error();
        const list = await response.json();
        setSalons(list);
        const saved = remembered();
        const current = list.find((s) => s.id === saved?.id) || (list.length === 1 ? list[0] : null);
        choose(current);
      })
      .catch(() => setProblem("I couldn't reach the salons. Please check your connection and reload."));
  }, []);

  if (salon) {
    setLocale(salon);
    return <Chat key={salon.id} salon={salon} onChangeSalon={salons?.length > 1 ? () => choose(null) : null} />;
  }
  return (
    <main className="chat">
      <div className="shell">
        <header className="topbar"><div><h1>Salon booking assistant</h1></div></header>
        <div className="body">
          {problem && <p role="alert" className="card">{problem}</p>}
          {!salons && !problem && <p>Loading…</p>}
          {salons && (
            <section className="card">
              <h2>Choose your salon</h2>
              {salons.length === 0 && <p>No salon is taking bookings yet.</p>}
              <div className="salons">
                {salons.map((s) => (
                  <button type="button" key={s.id} className="secondary" onClick={() => choose(s)}>{s.name}</button>
                ))}
              </div>
            </section>
          )}
        </div>
      </div>
    </main>
  );
}
