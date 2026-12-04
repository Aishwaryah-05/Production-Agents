import { useCallback, useEffect, useRef, useState } from "react";

/** Load data from an async function; re-runs when deps change. */
export function useApi(fn, deps = [], { auto = true } = {}) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(auto);
  const seq = useRef(0);
  const run = useCallback(async (...args) => {
    const id = ++seq.current;
    setLoading(true); setError(null);
    try {
      const d = await fn(...args);
      if (id === seq.current) setData(d);
      return d;
    } catch (e) {
      if (id === seq.current) setError(e.message || String(e));
      return null;
    } finally {
      if (id === seq.current) setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  useEffect(() => { if (auto) run(); }, [run, auto]);
  return { data, setData, error, loading, reload: run };
}
