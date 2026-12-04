import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import {
  Activity, AlertOctagon, BadgeCheck, BarChart3, BellRing, Boxes, CalendarRange, Calculator, Clock, Cpu, Database, EyeOff,
  Factory, FileCheck2, Gauge, Network, PackageX, Send, Server, Share2, ShieldCheck, Siren, Workflow,
} from "lucide-react";
import { useAgentDrawer } from "../App";
import ItemDetail from "../components/ItemDetail";

/* Architecture of the application, sized to fit one screen. Every card opens live data. */

const STAGES = [
  {
    key: "source", num: 1, tone: "orange", icon: Database, title: "Source systems", sub: "Team tables, mapped",
    items: [
      { id: "erp", ic: "--depth-2", name: "ERP and supply", hint: "Orders, BOM, POs", icon: Boxes },
      { id: "mes", ic: "--depth-3", name: "MES and shop floor", hint: "Actuals, downtime", icon: Factory },
      { id: "quality", ic: "--depth-4", name: "Quality and people", hint: "Inspections, shifts", icon: BadgeCheck },
    ],
    detail: {
      heading: "Source systems",
      text: "Each team keeps its own tables. The Data hub maps them to canonical entities, so no table or column name is hard-coded.",
      protocols: "Neon PostgreSQL, CSV upload, POST /api/integration/demand-orders",
      tables: "demand_orders, lines, routing, bom, inventory, production_actuals, downtime_events, quality_inspections",
      steps: [
        "Pick an entity in the Data hub and point it at any table, or upload a CSV.",
        "The auto-mapper proposes column matches; you confirm them.",
        "Required entities unlock an agent; optional ones add features.",
      ],
    },
  },
  {
    key: "api", num: 2, tone: "navy", icon: Network, title: "API and engines", sub: "FastAPI, deterministic",
    items: [
      { id: "gateway", ic: "--depth-7", name: "FastAPI gateway", hint: "/api/<area>", icon: Server },
      { id: "repository", ic: "--depth-1", name: "Data repository", hint: "Cached, refreshed", icon: Database },
      { id: "engines", ic: "--depth-5", name: "Calc engines", hint: "Plan, monitor, OEE", icon: Calculator },
    ],
    detail: {
      heading: "API and calculation engines",
      text: "Every number in the app is calculated here by deterministic engines. The language model never produces a figure.",
      protocols: "REST over HTTPS, JSON, OpenAPI at /docs",
      tables: "Mapped entities through the cached repository; thresholds from Settings",
      steps: [
        "The repository keeps every mapped entity in memory and refreshes it in the background.",
        "Engines compute schedules, attainment, OEE and losses from minutes and units.",
        "Results return with warnings for any optional data that is missing.",
      ],
    },
  },
  {
    key: "agents", num: 3, tone: "purple", icon: Cpu, title: "Multi-agent core", sub: "Investigate, explain",
    items: [
      { id: "agent-planning", ic: "--depth-1", name: "Planning", hint: "Schedule, material", icon: CalendarRange, agent: "planning" },
      { id: "agent-monitoring", ic: "--depth-2", name: "Monitoring", hint: "Plan vs actual", icon: Activity, agent: "monitoring" },
      { id: "agent-oee", ic: "--depth-4", name: "OEE", hint: "Losses, ranking", icon: Gauge, agent: "oee" },
    ],
    detail: {
      heading: "Multi-agent core",
      text: "Three agents call engine tools, read the results and explain them in plain language, citing the tool output they used.",
      protocols: "Tool-calling loop with a step limit; offline mode without a model",
      tables: "Read-only SQL tool: one SELECT, read-only transaction, timeout, row limit",
      steps: [
        "You ask from any page, or a run triggers the agents in sequence.",
        "The agent picks an engine tool, reads its JSON result and may call another.",
        "It returns findings; it never writes plans or external systems.",
      ],
    },
  },
  {
    key: "governance", num: 4, tone: "blue", icon: ShieldCheck, title: "Governance", sub: "Human sign-off",
    items: [
      { id: "approval", ic: "--ok", name: "Approval gate", hint: "Planner signs off", icon: ShieldCheck },
      { id: "acks", ic: "--depth-3", name: "Alert sign-off", hint: "Supervisor confirms", icon: BellRing },
    ],
    detail: {
      heading: "Governance and human approval",
      text: "Agents recommend; people decide. A plan reaches other teams only after a planner approves it, and alerts stay open until acknowledged.",
      protocols: "Pipeline steps pause in an awaiting-approval state",
      tables: "Plan status, pipeline runs, alert acknowledgements (pa_ tables)",
      steps: [
        "The pipeline stops at the approval step and shows what will change.",
        "A planner approves, re-runs with new options, or rejects.",
        "Every decision is kept with the run for audit.",
      ],
    },
  },
  {
    key: "closed", num: 5, tone: "red", icon: Send, title: "Closed loop", sub: "Publish and act",
    items: [
      { id: "published", ic: "--depth-6", name: "Published plan", hint: "Schedule, labour", icon: FileCheck2 },
      { id: "alerts", ic: "--depth-0", name: "Shop-floor alerts", hint: "Tracked to closure", icon: Siren },
      { id: "integration", ic: "--depth-2", name: "Team integration", hint: "pa_out_* tables", icon: Share2 },
    ],
    detail: {
      heading: "Closed-loop execution and sharing",
      text: "Approved outputs go to the teams that act on them; monitoring and OEE then measure the result and feed the next plan.",
      protocols: "Shared Neon tables, GET /api/integration/*",
      tables: "pa_out_* (schedule, material, labour, OEE)",
      steps: [
        "Publishing writes the approved schedule and needs to pa_out_* tables.",
        "Workforce, inventory and maintenance teams read them.",
        "Monitoring follows execution against the plan and raises alerts.",
        "OEE ranks losses; realistic efficiency feeds back into planning.",
      ],
    },
  },
];

const PROBLEMS = [
  { key: "late", label: "Late orders", icon: Clock, tone: "red", ic: "--depth-0", agents: ["planning", "monitoring"] },
  { key: "blind", label: "Blind spots on the floor", icon: EyeOff, tone: "orange", ic: "--depth-3", agents: ["monitoring"] },
  { key: "bottleneck", label: "Material and labour bottlenecks", icon: PackageX, tone: "purple", ic: "--depth-1", agents: ["planning"] },
  { key: "downtime", label: "Unplanned downtime", icon: AlertOctagon, tone: "blue", ic: "--depth-2", agents: ["monitoring", "oee"] },
  { key: "capacity", label: "Hidden capacity loss", icon: BarChart3, tone: "teal", ic: "--depth-4", agents: ["oee"] },
];

const LIFECYCLE = ["Plan", "Execute", "Measure", "Improve"];
// Heatmap of how much each agent does in each stage: 3 = leads it, 2 = acts in it, 1 = feeds it, 0 = not involved.
const MATRIX = [
  { key: "planning", name: "Planning", icon: CalendarRange, item: "agent-planning",
    cells: [[3, "Builds schedule"], [2, "Publishes plan"], [0, ""], [1, "Uses efficiency"]] },
  { key: "monitoring", name: "Monitoring", icon: Activity, item: "agent-monitoring",
    cells: [[1, "Reads plan"], [3, "Plan vs actual"], [2, "Raises alerts"], [0, ""]] },
  { key: "oee", name: "OEE", icon: Gauge, item: "agent-oee",
    cells: [[0, ""], [1, "Reads actuals"], [3, "OEE, losses"], [2, "Ranks fixes"]] },
];
const HEAT_LEVELS = [[3, "Leads"], [2, "Acts"], [1, "Feeds"], [0, "Not involved"]];

const ALL_ITEMS = Object.fromEntries(STAGES.flatMap(s => s.items.map(it => [it.id, { ...it, tone: s.tone, stage: s.title }])));

export default function Home() {
  const [stageKey, setStageKey] = useState("closed");
  const [problem, setProblem] = useState(null);
  const [search] = useSearchParams();
  // ?item=<card id> opens a card's data directly, e.g. a link to /?item=erp
  const [item, setItem] = useState(() => (ALL_ITEMS[search.get("item")] ? search.get("item") : null));
  const detailRef = useRef(null);
  const { open } = useAgentDrawer();
  const stage = STAGES.find(s => s.key === stageKey);
  const lit = problem ? PROBLEMS.find(p => p.key === problem).agents : null;
  const StageIcon = stage.icon;

  // Clicking a card shows its data right below the architecture; clicking it again hides it.
  const pick = id => setItem(cur => (cur === id ? null : id));
  useEffect(() => {
    if (item) detailRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [item]);

  return (
    <div className={"home" + (item ? " with-detail" : "")}>
      <div className="home-top">
        <h2 className="home-title"><Workflow size={18} />System architecture</h2>
        <div className="home-meta">
          <span>Engines calculate</span><i /><span>Agents explain</span><i /><span>People approve</span>
        </div>
      </div>

      <div className="home-body">
        <section className="hp hp-arch">
          <div className="hp-head">
            <h3><Workflow size={15} />System architecture pipeline</h3>
            <span className="hp-note">Click a stage for how it works, or a card for its live data</span>
          </div>
          <div className="arch">
            {STAGES.map(s => (
              <div key={s.key} className={`arch-col t-${s.tone}` + (s.key === stageKey ? " sel" : "")}>
                <button className="arch-head" onClick={() => setStageKey(s.key)} aria-pressed={s.key === stageKey}>
                  <b>{s.num}. {s.title}</b><small>{s.sub}</small>
                </button>
                <div className="arch-body">
                  {s.items.map(it => {
                    const ItIcon = it.icon;
                    const dim = lit && it.agent && !lit.includes(it.agent);
                    return (
                      <button key={it.id} className={"arch-item" + (dim ? " dim" : "") + (item === it.id ? " on" : "")}
                        onClick={() => { setStageKey(s.key); pick(it.id); }} aria-expanded={item === it.id}
                        title={`Show live data for ${it.name}`} style={{ "--ic": `var(${it.ic})` }}>
                        <span className="tile"><ItIcon size={14} strokeWidth={2.2} /></span>
                        <span className="txt"><b>{it.name}</b><small>{it.hint}</small></span>
                      </button>
                    );
                  })}
                </div>
              </div>
            ))}
          </div>
        </section>

        <section className="hp hp-prob">
          <div className="hp-head">
            <h3><AlertOctagon size={15} />Problems solved by agents</h3>
            <span className="pill bad">5 core problems</span>
          </div>
          <div className="problems">
            {PROBLEMS.map((p, i) => {
              const Icon = p.icon;
              const on = problem === p.key;
              return (
                <button key={p.key} className={`problem t-${p.tone}` + (on ? " on" : "")} aria-pressed={on}
                  onClick={() => setProblem(on ? null : p.key)} title="Highlight the agents that handle this" style={{ "--ic": `var(${p.ic})` }}>
                  <span className="pn">{String(i + 1).padStart(2, "0")}</span>
                  <span className="pl">{p.label}</span>
                  <span className="tile"><Icon size={14} strokeWidth={2.2} /></span>
                </button>
              );
            })}
          </div>
        </section>

        <section className="hp hp-detail">
          <div className="hp-head">
            <h3><StageIcon size={15} />{stage.num}. {stage.detail.heading}</h3>
            <span className={`pill stage-pill t-${stage.tone}`}>Stage {stage.num} of {STAGES.length}</span>
          </div>
          <p className="stage-text">{stage.detail.text}</p>
          <div className="stage-facts">
            <div><span>Interfaces</span><code>{stage.detail.protocols}</code></div>
            <div><span>Data</span><code>{stage.detail.tables}</code></div>
          </div>
          <h4 className="stage-sub">How it works</h4>
          <ol className="stage-steps">
            {stage.detail.steps.map((t, i) => <li key={i}><b>{i + 1}</b><span>{t}</span></li>)}
          </ol>
        </section>

        <section className="hp hp-matrix">
          <div className="hp-head">
            <h3><Network size={15} />Agent coverage by cycle stage</h3>
            <span className="pill purple">3 agents</span>
          </div>
          <table className="matrix heatmatrix">
            <thead><tr><th>Agent</th>{LIFECYCLE.map(c => <th key={c}>{c}</th>)}</tr></thead>
            <tbody>
              {MATRIX.map(r => {
                const Icon = r.icon;
                return (
                  <tr key={r.key} className={lit && !lit.includes(r.key) ? "dim" : ""}>
                    <td><button className="m-agent" onClick={() => pick(r.item)}><Icon size={13} />{r.name}</button></td>
                    {r.cells.map(([lvl, text], i) => (
                      <td key={i}>
                        <button className={`hm-cell l${lvl}`} onClick={() => pick(r.item)} disabled={!lvl}
                          title={lvl ? `${r.name} agent, ${LIFECYCLE[i].toLowerCase()}: ${text}` : `${r.name} agent is not involved in ${LIFECYCLE[i].toLowerCase()}`}>
                          {text || "–"}
                        </button>
                      </td>
                    ))}
                  </tr>
                );
              })}
            </tbody>
          </table>
          <div className="matrix-foot">
            <div className="legend heat-key">
              {HEAT_LEVELS.map(([l, t]) => <span key={l}><i className={`hm-swatch l${l}`} />{t}</span>)}
            </div>
            <button className="link" onClick={() => open()}>Ask an agent</button>
          </div>
        </section>
      </div>

      {item && (
        <div ref={detailRef} className="home-detail">
          <ItemDetail item={ALL_ITEMS[item]} onClose={() => setItem(null)} />
        </div>
      )}
    </div>
  );
}
