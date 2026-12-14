import { useCallback, useEffect, useState } from "react";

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
