import React, { Component, useEffect, useMemo, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Send, Settings2, Sparkles, Wifi, WifiOff, Plus, Search, MessageSquare, Trash2, Menu, X, Download, Upload } from "lucide-react";


class MarkdownBoundary extends Component<{ children: React.ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  componentDidCatch(error: Error) { console.error("Nova4: erreur de rendu Markdown", error); }
  render() {
    if (this.state.failed) return <p className="render-error">Cette réponse ne peut pas être affichée correctement. Le texte reste conservé dans la conversation.</p>;
    return this.props.children;
  }
}

type Message = { role: "user" | "assistant"; content: string };
type Chat = { id: string; title: string; updatedAt: number; messages: Message[] };
const DEFAULT_API = import.meta.env.VITE_NOVA_API_URL || "http://127.0.0.1:8000";
const STORAGE_KEY = "nova4_conversations_v2"; // Historique local des conversations
const makeChat = (): Chat => ({ id: crypto.randomUUID(), title: "Nouvelle discussion", updatedAt: Date.now(), messages: [] });

// Le stockage local peut être saturé ou indisponible (QuotaExceededError).
// Une erreur de sauvegarde ne doit jamais faire planter l'interface.
function persistLocal(key: string, value: string) {
  try {
    localStorage.setItem(key, value);
    return true;
  } catch (error) {
    console.warn("Nova4: sauvegarde locale impossible", error);
    return false;
  }
}

export default function App() {
  const [apiUrl, setApiUrl] = useState(() => localStorage.getItem("nova4_api_url") || DEFAULT_API);
  const [chats, setChats] = useState<Chat[]>(() => {
    try { const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || "[]"); return Array.isArray(saved) ? saved : []; }
    catch { return []; }
  });
  const [activeId, setActiveId] = useState<string>(() => {
    try { const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || "[]"); return saved?.[0]?.id || ""; } catch { return ""; }
  });
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [online, setOnline] = useState(false);
  const [settings, setSettings] = useState(false);
  const [query, setQuery] = useState("");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const bottom = useRef<HTMLDivElement>(null);
  const importRef = useRef<HTMLInputElement>(null);
  const activeChat = chats.find(c => c.id === activeId);
  const messages = activeChat?.messages || [];

  useEffect(() => { persistLocal(STORAGE_KEY, JSON.stringify(chats)); }, [chats]);
  useEffect(() => {
    persistLocal("nova4_api_url", apiUrl);
    const check = () => fetch(apiUrl.replace(/\/$/, "") + "/health").then(r => r.ok ? r.json() : Promise.reject()).then(() => setOnline(true)).catch(() => setOnline(false));
    check(); const id = window.setInterval(check, 30000); return () => window.clearInterval(id);
  }, [apiUrl]);
  useEffect(() => bottom.current?.scrollIntoView({ behavior: "smooth" }), [messages, busy]);

  function newChat() {
    const chat = makeChat(); setChats(prev => [chat, ...prev]); setActiveId(chat.id); setDraft(""); setSidebarOpen(false);
  }
  function selectChat(id: string) { setActiveId(id); setSidebarOpen(false); }
  function deleteChat(id: string) {
    const remaining = chats.filter(c => c.id !== id); setChats(remaining);
    if (activeId === id) setActiveId(remaining[0]?.id || "");
  }
  async function send() {
    const content = draft.trim(); if (!content || busy) return;
    let chat = activeChat;
    if (!chat) { chat = makeChat(); setChats(prev => [chat!, ...prev]); setActiveId(chat.id); }
    const next = [...chat.messages, { role: "user" as const, content }];
    const title = chat.messages.length ? chat.title : content.slice(0, 42) + (content.length > 42 ? "…" : "");
    setChats(prev => prev.map(c => c.id === chat!.id ? { ...c, title, messages: next, updatedAt: Date.now() } : c));
    setDraft(""); setBusy(true);
    try {
      const response = await fetch(apiUrl.replace(/\/$/, "") + "/api/chat", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ messages: next, max_new_tokens: 384 }) });
      const data = await response.json(); if (!response.ok) throw new Error(data.detail || "Le serveur a refusé la requête.");
      setChats(prev => prev.map(c => c.id === chat!.id ? { ...c, messages: [...next, { role: "assistant", content: data.reply }], updatedAt: Date.now() } : c));
    } catch (error) {
      const reason = error instanceof Error ? error.message : "Erreur inconnue";
      setChats(prev => prev.map(c => c.id === chat!.id ? { ...c, messages: [...next, { role: "assistant", content: "Je n'arrive pas à joindre le moteur Nova4. Vérifie l'adresse de l'API.\n\nDétail : " + reason }], updatedAt: Date.now() } : c));
    } finally { setBusy(false); }
  }
  function exportHistory() {
    const blob = new Blob([JSON.stringify({ version: 1, exportedAt: new Date().toISOString(), conversations: chats }, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob); const link = document.createElement("a");
    link.href = url; link.download = "nova4-conversations.json"; link.click(); URL.revokeObjectURL(url);
  }
  async function importHistory(file?: File) {
    if (!file) return;
    try {
      const parsed = JSON.parse(await file.text());
      const incoming = Array.isArray(parsed) ? parsed : parsed.conversations;
      if (!Array.isArray(incoming)) throw new Error("Format de sauvegarde invalide.");
      const valid = incoming.filter((c: any) => c && typeof c.title === "string" && Array.isArray(c.messages))
        .map((c: any) => ({ id: crypto.randomUUID(), title: c.title.slice(0, 100), updatedAt: Number(c.updatedAt) || Date.now(),
          messages: c.messages.filter((m: any) => (m.role === "user" || m.role === "assistant") && typeof m.content === "string")
            .map((m: any) => ({ role: m.role, content: m.content.slice(0, 12000) })) }));
      if (!valid.length) throw new Error("Aucune conversation exploitable dans ce fichier.");
      setChats(prev => [...valid, ...prev]); setActiveId(valid[0].id); setQuery("");
    } catch (e) { alert(e instanceof Error ? e.message : "Impossible d'importer cette sauvegarde."); }
    finally { if (importRef.current) importRef.current.value = ""; }
  }
  const filtered = useMemo(() => chats.filter(c => c.title.toLowerCase().includes(query.toLowerCase())).sort((a,b) => b.updatedAt-a.updatedAt), [chats, query]);

  return <main className="shell">
    {sidebarOpen && <button className="mobile-scrim" onClick={() => setSidebarOpen(false)} aria-label="Fermer le menu"/>}
    <aside className={"sidebar " + (sidebarOpen ? "open" : "")}>
      <div className="brand"><div className="brand-mark"><Sparkles size={21}/></div><div><b>Nova4</b><small>IMORTAL CORP</small></div><button className="close-sidebar" onClick={() => setSidebarOpen(false)}><X size={18}/></button></div>
      <button className="new-chat" onClick={newChat}><Plus size={17}/> Nouvelle discussion</button>
      <div className="history-tools"><button onClick={exportHistory} disabled={!chats.length}><Download size={14}/> Exporter</button><button onClick={() => importRef.current?.click()}><Upload size={14}/> Importer</button><input ref={importRef} type="file" accept="application/json,.json" hidden onChange={e => importHistory(e.target.files?.[0])}/></div>
      <div className="history-heading">HISTORIQUE <span>{chats.length}</span></div>
      <div className="history-search"><Search size={15}/><input value={query} onChange={e => setQuery(e.target.value)} placeholder="Rechercher…"/></div>
      <div className="history-list">
        {filtered.map(c => <div key={c.id} className={"history-item " + (c.id === activeId ? "selected" : "")}>
          <button className="history-select" onClick={() => selectChat(c.id)}><MessageSquare size={15}/><span>{c.title}</span></button>
          <button className="delete-chat" onClick={() => deleteChat(c.id)} title="Supprimer"><Trash2 size={14}/></button>
        </div>)}
        {filtered.length === 0 && <p className="empty-history">{query ? "Aucun résultat." : "Tes conversations apparaîtront ici."}</p>}
      </div>
      <div className="side-bottom"><div className="profile-dot">N</div><div><b>Nova4</b><small>Assistant francophone</small></div><span className="version">v1.1</span></div>
    </aside>
    <section className="main">
      <header className="topbar">
        <div className="top-left"><button className="menu-btn" onClick={() => setSidebarOpen(true)}><Menu size={19}/></button><div><span className="mobile-brand">Nova4</span><span className="model-label">{activeChat?.title || "Assistant IA"}</span></div></div>
        <div className="top-actions"><span className={online ? "connection online" : "connection"}>{online ? <Wifi size={14}/> : <WifiOff size={14}/>} {online ? "API connectée" : "API déconnectée"}</span><button className="icon-btn" aria-label="Réglages API" onClick={() => setSettings(!settings)}><Settings2 size={18}/></button></div>
      </header>
      {settings && <div className="settings"><label>Adresse du serveur Nova4</label><input value={apiUrl} onChange={e => setApiUrl(e.target.value)} placeholder="https://api.exemple.com"/><small>Adresse utilisée par le site et l'application Android.</small></div>}
      <div className="conversation">
        {messages.length === 0 ? <div className="welcome"><div className="welcome-icon"><Sparkles size={27}/></div><p className="eyebrow">IMORTAL CORP PRÉSENTE</p><h1>Bonjour, je suis <span>Nova.</span></h1><p className="welcome-copy">Ton assistant IA francophone. Comment puis-je t'aider aujourd'hui ?</p><div className="suggestions">{["Explique-moi un concept scientifique","Aide-moi à écrire un programme Python","Comment organiser un projet ?"].map(s => <button key={s} onClick={() => setDraft(s)}>{s}<span>↗</span></button>)}</div></div> :
          <div className="messages">{messages.map((m,i) => <article className={"message " + m.role} key={i}><div className="avatar">{m.role === "assistant" ? <Sparkles size={16}/> : "Vous"}</div><div className="bubble"><div className="speaker">{m.role === "assistant" ? "Nova" : "Vous"}</div>{m.role === "assistant" ? <MarkdownBoundary><ReactMarkdown remarkPlugins={[remarkGfm]}>{String(m.content ?? "")}</ReactMarkdown></MarkdownBoundary> : <p>{m.content}</p>}</div></article>)}{busy && <div className="typing"><span/><span/><span/> Nova réfléchit…</div>}<div ref={bottom}/></div>}
      </div>
      <footer className="composer-wrap"><div className="composer"><textarea value={draft} onChange={e => setDraft(e.target.value)} onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }} placeholder="Écris ton message à Nova…" rows={1}/><button className="send" onClick={send} disabled={!draft.trim() || busy} aria-label="Envoyer"><Send size={18}/></button></div><p className="disclaimer">Nova peut faire des erreurs. Vérifie les informations importantes.</p></footer>
    </section>
  </main>;
}
