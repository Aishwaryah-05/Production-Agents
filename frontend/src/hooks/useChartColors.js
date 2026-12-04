import { useEffect, useState } from "react";

const KEYS = ["chart-c1", "chart-c2", "chart-c3", "chart-c4", "chart-o1", "chart-o2", "chart-o3", "chart-o4", "chart-axis",
  "chart-label", "chart-surface", "brand-purple", "brand-blue", "brand-orange", "ok", "warn", "bad", "text-muted", "depth-0", "cyan"];

/** Read chart colours from CSS tokens so charts follow light/dark mode. */
export function useChartColors() {
  const read = () => {
    const s = getComputedStyle(document.documentElement);
    return Object.fromEntries(KEYS.map(k => [k.replace(/-([a-z0-9])/g, (_, c) => c.toUpperCase()), s.getPropertyValue("--" + k).trim()]));
  };
  const [c, setC] = useState(read);
  useEffect(() => {
    const obs = new MutationObserver(() => setC(read()));
    obs.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
    return () => obs.disconnect();
  }, []);
  return c;
}
