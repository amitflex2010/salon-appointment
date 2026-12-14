import { useCallback, useEffect, useState } from "react";
import { Avatar, Icon } from "./ui.jsx";

/** Loads data and offers a reload; `run` performs a change and then reloads. */
export function useData(load, deps) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const reload = useCallback(async () => {
    try {
      setData(await load());
      setError("");
    } catch (problem) {
      setError(problem.message);
    }
  }, deps);
  useEffect(() => { reload(); }, [reload]);
  const run = async (action) => {
    try {
      const result = await action();
      await reload();
      return result;
    } catch (problem) {
      setError(problem.message);
      return null;
    }
  };
  return { data, error, run };
}

export const Problem = ({ text }) => (text ? <p role="alert" className="card warn">{text}</p> : null);

export function addDays(day, count) {
  const date = new Date(`${day}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + count);
  return date.toISOString().slice(0, 10);
}

export function Table({ head, children, empty }) {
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

export function Field({ label, ...props }) {
  return (
    <label className="field">
      {label}
      <input {...props} />
    </label>
  );
}

/** The sidebar and top bar both kinds of administrator work inside. */
export function Layout({ brand, sections, tab, onTab, title, controls, user, role, onSignOut, children }) {
  return (
    <div className="admin">
      <aside className="side">
        <div className="logo">{brand}<span>.</span></div>
        <nav aria-label="Sections">
          {Object.entries(sections).map(([name, [icon]]) => (
            <button type="button" key={name} aria-current={tab === name ? "page" : undefined} onClick={() => onTab(name)}>
              <Icon name={icon} />{name}
            </button>
          ))}
        </nav>
      </aside>
      <main className="main">
        <header className="card bar">
          <h1>{title}</h1>
          {controls}
          <div className="who">
            <Avatar name={user} blue />
            <div><strong>{user}</strong><small>{role}</small></div>
            <button type="button" className="secondary" onClick={onSignOut}>Sign out</button>
          </div>
        </header>
        {children}
      </main>
    </div>
  );
}
