import { useEffect, useRef, useState } from "react";
import { Bot, Send, Settings2, Sparkles, Wifi, WifiOff } from "lucide-react";

type Message = { role: "user" | "assistant"; content: string };
const DEFAULT_API = import.meta.env.VITE_NOVA_API_URL || "http://127.0.0.1:8000";

export default function App() {
  const [apiUrl, setApiUrl] = useState(() => localStorage.getItem("nova4_api_url") || DEFAULT_API);
  const [draft, setDraft] = useState("");
  const [messages, setMessages] = useState<Message[]>([]);
  const [busy, setBusy] = useState(false);
  const [online, setOnline] = useState(false);
  const [settings, setSettings] = useState(false);
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => {
    localStorage.setItem("nova4_api_url", apiUrl);
    const check = () => fetch(apiUrl.replace(/\\/$/, "") + "/health")
      .then(r => r.ok ? r.json() : Promise.reject())
      .then(() => setOnline(true)).catch(() => setOnline(false));
    check();
    const id = window.setInterval(check, 30000);
    return () => window.clearInterval(id);
  }, [apiUrl]);

  useEffect(() => bottom.current?.scrollIntoView({ behavior: "smooth" }), [messages, busy]);

  async function send() {
    const content = draft.trim();
    if (!content || busy) return;
    const next: Message[] = [...messages, { role: "user", content }];
    setMessages(next);
    setDraft("");
    setBusy(true);
    try {
      const response = await fetch(apiUrl.replace(/\\/$/, "") + "/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ messages: next, max_new_tokens: 384 })
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Le serveur a refusé la requête.");
      setMessages([...next, { role: "assistant", content: data.reply }]);
    } catch (error) {
      const reason = error instanceof Error ? error.message : "Erreur inconnue";
      setMessages([...next, { role: "assistant", content: "Je n'arrive pas à joindre le moteur Nova4. Vérifie l'adresse de l'API et son état.\n\nDétail : " + reason }]);
    } finally { setBusy(false); }
  }

  return <main className="shell">
    <aside className="sidebar">
      <div className="brand"><div className="brand-mark"><Sparkles size={21}/></div><div><b>Nova4</b><small>IMORTAL CORP</small></div></div>
      <button className="new-chat" onClick={() => setMessages([])}>＋ Nouvelle conversation</button>
      <div className="side-note"><Bot size={17}/><span>Assistant francophone</span></div>
      <div className="side-bottom">Propulsé par Qwen2.5</div>
    </aside>
    <section className="main">
      <header className="topbar">
        <div><span className="mobile-brand">Nova4</span><span className="model-label">Assistant IA</span></div>
        <div className="top-actions">
          <span className={online ? "connection online" : "connection"}>{online ? <Wifi size={14}/> : <WifiOff size={14}/>} {online ? "API connectée" : "API déconnectée"}</span>
          <button className="icon-btn" aria-label="Réglages API" onClick={() => setSettings(!settings)}><Settings2 size={18}/></button>
        </div>
      </header>
      {settings && <div className="settings"><label>Adresse du serveur Nova4</label><input value={apiUrl} onChange={e => setApiUrl(e.target.value)} placeholder="https://api.exemple.com"/><small>Le site et l'application Android utilisent cette même API.</small></div>}
      <div className="conversation">
        {messages.length === 0 ? <div className="welcome">
          <div className="welcome-icon"><Sparkles size={27}/></div>
          <p className="eyebrow">IMORTAL CORP PRÉSENTE</p>
          <h1>Bonjour, je suis <span>Nova.</span></h1>
          <p className="welcome-copy">Ton assistant IA francophone. Comment puis-je t'aider aujourd'hui ?</p>
          <div className="suggestions">
            {["Explique-moi un concept scientifique","Aide-moi à écrire un programme Python","Comment organiser un projet ?"].map(s => <button key={s} onClick={() => setDraft(s)}>{s}<span>↗</span></button>)}
          </div>
        </div> : <div className="messages">
          {messages.map((m, i) => <article className={"message " + m.role} key={i}><div className="avatar">{m.role === "assistant" ? <Sparkles size={16}/> : "Vous"}</div><div className="bubble"><div className="speaker">{m.role === "assistant" ? "Nova" : "Vous"}</div><p>{m.content}</p></div></article>)}
          {busy && <div className="typing"><span/><span/><span/> Nova réfléchit…</div>}
          <div ref={bottom}/>
        </div>}
      </div>
      <footer className="composer-wrap"><div className="composer">
        <textarea value={draft} onChange={e => setDraft(e.target.value)} onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }} placeholder="Écris ton message à Nova…" rows={1}/>
        <button className="send" onClick={send} disabled={!draft.trim() || busy} aria-label="Envoyer"><Send size={18}/></button>
      </div><p className="disclaimer">Nova peut faire des erreurs. Vérifie les informations importantes.</p></footer>
    </section>
  </main>;
}
