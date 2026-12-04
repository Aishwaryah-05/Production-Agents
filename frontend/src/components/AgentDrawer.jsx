import { useEffect, useRef, useState } from "react";
import { History, Plus, Send, Trash2, X } from "lucide-react";
import { api } from "../api/client";
import Markdown from "./Markdown";

const NAMES = { planning: "Production Planning Agent", monitoring: "Production Monitoring Agent", oee: "OEE Performance Agent" };

export default function AgentDrawer({ agent, onClose, onAgentChange }) {
  const [meta, setMeta] = useState([]);
  const [cid, setCid] = useState(null);
  const [msgs, setMsgs] = useState([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [convs, setConvs] = useState([]);
  const endRef = useRef(null);

  useEffect(() => { api.agents().then(setMeta).catch(() => {}); }, []);
  useEffect(() => { setCid(null); setMsgs([]); setShowHistory(false); }, [agent]);
  useEffect(() => { endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [msgs, busy]);
  useEffect(() => { if (showHistory) api.conversations(agent).then(setConvs).catch(() => {}); }, [showHistory, agent]);

  const info = meta.find(m => m.key === agent);

  async function send(message) {
    const m = (message ?? text).trim();
    if (!m || busy) return;
    setText(""); setBusy(true);
    setMsgs(x => [...x, { role: "user", content: m }]);
    try {
      const r = await api.chat(agent, cid, m);
      setCid(r.conversation_id);
      setMsgs(x => [...x, { role: "assistant", content: r.answer, steps: r.steps, mode: r.mode }]);
    } catch (e) {
      setMsgs(x => [...x, { role: "assistant", content: `The agent could not answer: ${e.message}` }]);
    } finally { setBusy(false); }
  }

  async function openConv(id) {
    setCid(id); setShowHistory(false);
    setMsgs(await api.messages(id));
  }

  return (
    <aside className="drawer" aria-label="Agent chat">
      <div className="drawer-head">
        <div style={{ flex: 1, minWidth: 0 }}>
          <select value={agent} onChange={e => onAgentChange(e.target.value)} aria-label="Agent"
            style={{ fontWeight: 600, border: 0, background: "transparent", padding: 0, fontSize: 14 }}>
            {Object.entries(NAMES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <small>Ask in plain English. Answers come from your mapped data.</small>
        </div>
        <button className="icon-btn" title="New chat" aria-label="New chat" onClick={() => { setCid(null); setMsgs([]); }}><Plus size={17} /></button>
        <button className="icon-btn" title="Past chats" aria-label="Past chats" onClick={() => setShowHistory(s => !s)}><History size={17} /></button>
        <button className="icon-btn" title="Close" aria-label="Close chat" onClick={onClose}><X size={17} /></button>
      </div>

      {showHistory ? (
        <div className="chat">
          {!convs.length && <div className="empty small">No past chats with this agent yet.</div>}
          {convs.map(c => (
            <div key={c.id} className="row" style={{ alignItems: "center" }}>
              <button className="ghost" style={{ flex: 1, justifyContent: "flex-start", fontWeight: 500 }} onClick={() => openConv(c.id)}>
                {c.title}
              </button>
              <button className="icon-btn" aria-label="Delete chat"
                onClick={async () => { await api.deleteConversation(c.id); setConvs(cs => cs.filter(x => x.id !== c.id)); }}>
                <Trash2 size={15} />
              </button>
            </div>
          ))}
        </div>
      ) : (
        <div className="chat">
          {!msgs.length && (
            <div className="suggest">
              <div className="small muted" style={{ marginBottom: 4 }}>Try one of these</div>
              {(info?.suggestions || []).map(s => <button key={s} onClick={() => send(s)}>{s}</button>)}
            </div>
          )}
          {msgs.map((m, i) => (
            <div key={i} className={"bubble " + (m.role === "user" ? "user" : "bot")}>
              {m.role === "user" ? m.content : <Markdown text={m.content} />}
              {m.steps?.length > 0 && (
                <details className="steps">
                  <summary>{m.steps.length} tool call{m.steps.length > 1 ? "s" : ""}{m.mode === "offline" ? " (offline mode)" : ""}</summary>
                  {m.steps.map((s, j) => <pre key={j}>{s.tool}({JSON.stringify(s.input)}){"\n"}→ {s.output}</pre>)}
                </details>
              )}
            </div>
          ))}
          {busy && <div className="typing">{NAMES[agent]} is working…</div>}
          <div ref={endRef} />
        </div>
      )}

      <div className="composer">
        <textarea value={text} placeholder="Ask the agent…" aria-label="Message"
          onChange={e => setText(e.target.value)}
          onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }} />
        <button className="primary" disabled={busy || !text.trim()} onClick={() => send()} aria-label="Send"><Send size={15} /></button>
      </div>
    </aside>
  );
}
