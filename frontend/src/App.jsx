import { createContext, useContext, useEffect, useState } from "react";
import { NavLink, Route, Routes, useLocation } from "react-router-dom";
import { Activity, BotMessageSquare, CalendarRange, Database, Gauge, Home as HomeIcon, LayoutDashboard, Moon, Plug, Repeat, Settings as Cog, Sun } from "lucide-react";
import { api } from "./api/client";
import AgentDrawer from "./components/AgentDrawer";
import { ToastProvider } from "./components/ui";
import { useTheme } from "./hooks/useTheme";
import Home from "./pages/Home";
import Overview from "./pages/Overview";
import Planning from "./pages/Planning";
import Cycle from "./pages/Cycle";
import Monitoring from "./pages/Monitoring";
import Oee from "./pages/Oee";
import DataHub from "./pages/DataHub";
import Connectors from "./pages/Connectors";
import Settings from "./pages/Settings";

const AgentCtx = createContext({ open: () => {} });
export const useAgentDrawer = () => useContext(AgentCtx);

const PAGE_AGENT = { "/planning": "planning", "/monitoring": "monitoring", "/oee": "oee" };

export default function App() {
  const [theme, toggleTheme] = useTheme();
  const [drawer, setDrawer] = useState(null);
  const [health, setHealth] = useState(null);
  const [ready, setReady] = useState({});
  const loc = useLocation();

  useEffect(() => {
    api.health().then(setHealth).catch(() => setHealth({ ok: false }));
    api.entities().then(d => setReady(d.readiness)).catch(() => {});
  }, [loc.pathname]);

  const pageAgent = PAGE_AGENT[loc.pathname] || "planning";
  const dot = k => (ready[k] ? (ready[k].ready ? "var(--ok)" : "var(--warn)") : "transparent");

  return (
    <ToastProvider>
      <AgentCtx.Provider value={{ open: a => setDrawer(a || pageAgent) }}>
        <div className={"shell" + (drawer ? " drawer-open" : "")}>
          <nav className="rail" aria-label="Main">
            <div className="brand">
              <svg className="brand-mark" viewBox="0 0 32 32" aria-hidden="true">
                <rect width="32" height="32" rx="9" fill="var(--brand-purple)" />
                <rect x="7" y="9" width="12" height="4" rx="2" fill="var(--on-accent)" />
                <rect x="11" y="15" width="14" height="4" rx="2" fill="var(--brand-orange)" />
                <rect x="7" y="21" width="9" height="4" rx="2" fill="var(--sky)" />
              </svg>
              <div><b>Production Agents</b><small>Plan, run, improve</small></div>
            </div>
            <div className="rail-group">
              <NavLink to="/" end className="nav"><HomeIcon size={17} />Home</NavLink>
              <NavLink to="/overview" className="nav"><LayoutDashboard size={17} />Overview</NavLink>
            </div>
            <div className="rail-group">
              <span>Agents</span>
              <NavLink to="/cycle" className="nav"><Repeat size={17} />Agent run</NavLink>
              <NavLink to="/planning" className="nav"><CalendarRange size={17} />Planning<i className="dot" style={{ background: dot("planning") }} /></NavLink>
              <NavLink to="/monitoring" className="nav"><Activity size={17} />Monitoring<i className="dot" style={{ background: dot("monitoring") }} /></NavLink>
              <NavLink to="/oee" className="nav"><Gauge size={17} />OEE performance<i className="dot" style={{ background: dot("oee") }} /></NavLink>
            </div>
            <div className="rail-group">
              <span>Setup</span>
              <NavLink to="/connectors" className="nav"><Plug size={17} />Connectors</NavLink>
              <NavLink to="/data" className="nav"><Database size={17} />Data hub</NavLink>
              <NavLink to="/settings" className="nav"><Cog size={17} />Settings</NavLink>
            </div>
            <div className="rail-foot">
              <div>Database: {health ? (health.database ? "connected" : "not reachable") : "checking"}</div>
              <div>AI: {health?.llm_mode === "domo" ? "Domo AI" : "offline mode"}</div>
            </div>
          </nav>

          <div className="main">
            <header className="topbar">
              <div className="grow" />
              <button className="primary" onClick={() => setDrawer(d => (d ? null : pageAgent))}>
                <BotMessageSquare size={16} />{drawer ? "Close agent" : "Ask the agent"}
              </button>
              <button className="icon-btn" onClick={toggleTheme} aria-label={`Switch to ${theme === "light" ? "dark" : "light"} mode`}>
                {theme === "light" ? <Moon size={18} /> : <Sun size={18} />}
              </button>
            </header>
            <main className={"page" + (loc.pathname === "/" ? " page-fit" : "")}>
              <Routes>
                <Route path="/" element={<Home />} />
                <Route path="/overview" element={<Overview />} />
                <Route path="/cycle" element={<Cycle />} />
                <Route path="/planning" element={<Planning />} />
                <Route path="/monitoring" element={<Monitoring />} />
                <Route path="/oee" element={<Oee />} />
                <Route path="/connectors" element={<Connectors />} />
                <Route path="/data" element={<DataHub />} />
                <Route path="/settings" element={<Settings />} />
                <Route path="*" element={<Home />} />
              </Routes>
            </main>
          </div>

          {drawer && <AgentDrawer agent={drawer} onAgentChange={setDrawer} onClose={() => setDrawer(null)} />}
        </div>
      </AgentCtx.Provider>
    </ToastProvider>
  );
}
