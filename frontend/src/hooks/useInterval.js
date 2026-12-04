import { useEffect, useRef } from "react";

/** Call `fn` every `ms` milliseconds while `ms` is a positive number; pauses when the tab is hidden. */
export function useInterval(fn, ms) {
  const saved = useRef(fn);
  useEffect(() => { saved.current = fn; }, [fn]);
  useEffect(() => {
    if (!ms || ms <= 0) return undefined;
    const id = setInterval(() => { if (!document.hidden) saved.current(); }, ms);
    return () => clearInterval(id);
  }, [ms]);
}
