import { useCallback, useEffect, useState } from "react";
import EnquiryInbox from "./EnquiryInbox.jsx";

export default function App() {
  const [key, setKey] = useState("");
  const [tab, setTab] = useState("appointments");
  const [stats, setStats] = useState({});
  const [rows, setRows] = useState([]);
  const [err, setErr] = useState("");
  const [chat, setChat] = useState({ text: "", log: [] });

  const api = useCallback(async (path, opts = {}) => {
    const r = await fetch("/api" + path, { ...opts, headers: { "X-API-Key": key, ...(opts.headers || {}) } });
    if (!r.ok) throw new Error(r.status === 401 ? "Wrong API key" : "Request failed: " + r.status);
    return r.json();
  }, [key]);
  const load = useCallback(() => {
    setErr("");
    api("/stats").then(setStats).catch((e) => setErr(e.message));
    if (tab !== "chat" && tab !== "enquiries") api("/" + tab).then(setRows).catch(() => setRows([]));
  }, [api, tab]);
  useEffect(load, [load]);

  const upload = async (e) => {
    const fd = new FormData(); fd.append("file", e.target.files[0]);
    try { const r = await api("/documents", { method: "POST", body: fd }); alert(`Indexed ${r.chunks} sections`); load(); }
    catch (x) { setErr(x.message); }
  };
  const send = async () => {
    const r = await api("/test-chat", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text: chat.text }) });
    setChat({ text: "", log: [...chat.log, ["You", chat.text], ["AI", r.reply]] });
  };
  const cols = rows[0] ? Object.keys(rows[0]) : [];
  const S = [
    ["Customers", "customers"],
    ["Enquiries today", "enquiries_24h"],
    ["New enquiries", "new_enquiries"],
    ["Needs human", "human_pending"],
    ["Upcoming appointments", "upcoming_appointments"],
    ["Pending follow-ups", "pending_followups"],
    ["Overdue follow-ups", "overdue_followups"],
    ["Conversion rate", "conversion_rate_percent"],
    ["Documents", "documents"],
  ];

  return (<>
    <header><h1>psAIAssistant</h1>
      <span>API key <input type="password" autoComplete="current-password" placeholder="Enter admin API key" value={key} onChange={(e) => setKey(e.target.value)} /></span></header>
    <main>
      {err && <p role="alert">{err}</p>}
      <div className="stats">{S.map(([l, k]) => <div className="stat" key={k}><b>{stats[k] ?? "–"}{k === "conversion_rate_percent" ? "%" : ""}</b>{l}</div>)}</div>
      <nav>{["enquiries", "appointments", "messages", "followups", "chat"].map((t) =>
        <button key={t} className={t === tab ? "" : "off"} onClick={() => setTab(t)}>{t === "chat" ? "Try the assistant" : t[0].toUpperCase() + t.slice(1)}</button>)}
        <label className="btn">Upload PDF<input hidden type="file" accept="application/pdf" onChange={upload} /></label></nav>
      {tab === "enquiries" ? <EnquiryInbox api={api} /> : tab === "chat" ? <div className="table" style={{ padding: 12 }}>
        {chat.log.map(([w, t], i) => <p key={i}><span className={w === "AI" ? "u" : ""}>{w}:</span> {t}</p>)}
        {!chat.log.length && <p>Type a message in Tamil, English or both to test replies.</p>}
        <div className="row"><input style={{ flex: 1 }} value={chat.text} onChange={(e) => setChat({ ...chat, text: e.target.value })}
          onKeyDown={(e) => e.key === "Enter" && send()} placeholder="நாளைக்கு service booking வேணும்" /><button onClick={send}>Send</button></div>
      </div> : <div className="table">{rows.length ? <table><thead><tr>{cols.map((c) => <th key={c}>{c}</th>)}</tr></thead>
        <tbody>{rows.map((r, i) => <tr key={i}>{cols.map((c) => <td key={c}>{String(r[c])}</td>)}</tr>)}</tbody></table>
        : <p style={{ padding: 12 }}>Nothing here yet. Bookings and messages appear once customers write in on WhatsApp.</p>}</div>}
    </main></>);
}
