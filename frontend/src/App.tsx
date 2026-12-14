import { Library, LogOut, Menu, MessageSquareText, X } from "lucide-react";
import { useEffect, useState } from "react";
import type { ReactNode } from "react";

import { useSession } from "./components/auth/session";
import ChatWindow from "./components/chat/ChatWindow";
import ConversationList from "./components/chat/ConversationList";
import UploadPanel from "./components/upload/UploadPanel";
import { useConversations } from "./hooks/useConversations";
import { useDocuments } from "./hooks/useDocuments";
import { getHealth, getInfo } from "./services/api";
import type { RetrievalScope, ServerInfo } from "./types/api";
import "./App.css";

type View = "ask" | "library";
type BackendStatus = "checking" | "healthy" | "offline";

const scopeStorageKey = "knowledgehub.retrievalScope";
const conversationStorageKey = "knowledgehub.conversationId";

const statusText: Record<BackendStatus, string> = {
  checking: "Connecting to the server",
  healthy: "Server connected",
  offline: "Server offline",
};

export default function App() {
  const session = useSession();
  const [view, setView] = useState<View>("ask");
  const { documents, sessionDocuments, addDocument, replaceDocument, removeDocument } = useDocuments();
  const history = useConversations();
  const [info, setInfo] = useState<ServerInfo | null>(null);
  const [conversationId, setConversationId] = useState<string | null>(() =>
    window.localStorage.getItem(conversationStorageKey),
  );
  // Bumped to remount the chat when switching conversations.
  const [chatKey, setChatKey] = useState(0);
  const [menuOpen, setMenuOpen] = useState(false);
  const [activeDocumentId, setActiveDocumentId] = useState<string | null>(null);
  const [backendStatus, setBackendStatus] = useState<BackendStatus>("checking");
  const [retrievalScope, setRetrievalScope] = useState<RetrievalScope>(() =>
    window.localStorage.getItem(scopeStorageKey) === "session" ? "session" : "database",
  );

  useEffect(() => {
    window.localStorage.setItem(scopeStorageKey, retrievalScope);
  }, [retrievalScope]);

  useEffect(() => {
    if (conversationId) {
      window.localStorage.setItem(conversationStorageKey, conversationId);
    } else {
      window.localStorage.removeItem(conversationStorageKey);
    }
  }, [conversationId]);

  useEffect(() => {
    let isMounted = true;

    getHealth().then((status) => {
      if (isMounted) setBackendStatus(status);
    });

    getInfo().then((loaded) => {
      if (isMounted) setInfo(loaded);
    });

    return () => {
      isMounted = false;
    };
  }, []);

  useEffect(() => {
    if (!menuOpen) return;

    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") setMenuOpen(false);
    }

    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [menuOpen]);

  function go(next: View) {
    setView(next);
    setMenuOpen(false);
  }

  function openConversation(id: string | null) {
    setConversationId(id);
    setChatKey((value) => value + 1);
    go("ask");
  }

  async function deleteConversation(id: string) {
    await history.remove(id);
    if (id === conversationId) {
      openConversation(null);
    }
  }

  function askAbout(documentId: string | null) {
    setActiveDocumentId(documentId);
    if (documentId) go("ask");
  }

  const readyCount = documents.filter((document) => document.status === "ready").length;

  const sidebar = (
    <>
      <div className="side-brand">
        <img alt="Guru Gobind Singh Indraprastha University" src="/ipu-logo.png" />
        <div>
          <strong>KnowledgeHub AI</strong>
          <span>Rules and regulations</span>
        </div>
      </div>

      <nav aria-label="Main" className="side-nav">
        <NavItem active={view === "ask"} icon={<MessageSquareText size={17} />} label="Ask" onClick={() => go("ask")} />
        <NavItem
          active={view === "library"}
          count={documents.length}
          icon={<Library size={17} />}
          label="Library"
          onClick={() => go("library")}
        />
      </nav>

      <ConversationList
        activeId={conversationId}
        conversations={history.conversations}
        search={history.search}
        onDelete={(id) => void deleteConversation(id)}
        onNew={() => openConversation(null)}
        onRename={(id, title) => void history.rename(id, title)}
        onSearch={history.setSearch}
        onSelect={(id) => openConversation(id)}
      />

      <div className="side-foot">
        {session.user ? (
          <div className="side-user">
            <span aria-hidden="true" className="side-user-mark">
              {(session.user.display_name || session.user.username).slice(0, 1).toUpperCase()}
            </span>
            <div>
              <strong>{session.user.display_name || session.user.username}</strong>
              <span>{session.user.role === "admin" ? "Administrator" : "Viewer"}</span>
            </div>
            <button
              aria-label="Sign out"
              className="icon-btn"
              title="Sign out"
              type="button"
              onClick={() => void session.signOut()}
            >
              <LogOut size={16} />
            </button>
          </div>
        ) : null}

        <p
          className={`side-status is-${backendStatus}`}
          title={info ? `Answers are written by ${info.answer_model}` : undefined}
        >
          <span aria-hidden="true" className="side-status-dot" />
          {statusText[backendStatus]}
        </p>
      </div>
    </>
  );

  return (
    <div className="shell">
      <aside className="side">{sidebar}</aside>

      <header className="topbar">
        <button aria-label="Open menu" className="icon-btn" type="button" onClick={() => setMenuOpen(true)}>
          <Menu size={19} />
        </button>
        <img alt="" className="topbar-mark" src="/ipu-logo.png" />
        <strong className="topbar-name">KnowledgeHub AI</strong>
        <div aria-label="Main" className="topbar-switch" role="tablist">
          <button aria-selected={view === "ask"} role="tab" type="button" onClick={() => go("ask")}>
            Ask
          </button>
          <button aria-selected={view === "library"} role="tab" type="button" onClick={() => go("library")}>
            Library
          </button>
        </div>
      </header>

      <main className="main">
        {info && !info.llm_configured ? (
          <p className="notice" role="status">
            Answers are switched off because the server has no Gemini API key. Search still works. Add
            GEMINI_API_KEY to backend/.env and restart the server.
          </p>
        ) : null}

        {/* Both views stay mounted, so an answer keeps streaming while you
            look something up in the library. */}
        <div className="view" hidden={view !== "ask"}>
          <ChatWindow
            activeDocumentId={activeDocumentId}
            documents={documents}
            initialConversationId={conversationId}
            key={chatKey}
            readyCount={readyCount}
            retrievalScope={retrievalScope}
            sessionDocuments={sessionDocuments}
            onConversationSaved={(id) => {
              setConversationId(id);
              history.refresh();
            }}
            onNewChat={() => openConversation(null)}
            onOpenLibrary={() => go("library")}
            onScopeChange={setRetrievalScope}
            onSelectDocument={setActiveDocumentId}
            onShowHistory={() => setMenuOpen(true)}
          />
        </div>

        <div className="view" hidden={view !== "library"}>
          <UploadPanel
            activeDocumentId={activeDocumentId}
            canManage={session.canManage}
            documents={documents}
            onDocumentChanged={replaceDocument}
            onDocumentDeleted={removeDocument}
            onDocumentUploaded={addDocument}
            onSelectDocument={askAbout}
          />
        </div>
      </main>

      {menuOpen ? (
        <div className="scrim" role="presentation" onClick={() => setMenuOpen(false)}>
          <aside
            aria-label="Menu"
            aria-modal="true"
            className="side side-drawer"
            role="dialog"
            onClick={(event) => event.stopPropagation()}
          >
            <button aria-label="Close menu" className="icon-btn side-close" type="button" onClick={() => setMenuOpen(false)}>
              <X size={18} />
            </button>
            {sidebar}
          </aside>
        </div>
      ) : null}
    </div>
  );
}

interface NavItemProps {
  active: boolean;
  count?: number;
  icon: ReactNode;
  label: string;
  onClick: () => void;
}

function NavItem({ active, count, icon, label, onClick }: NavItemProps) {
  return (
    <button
      aria-current={active ? "page" : undefined}
      className={`side-nav-item ${active ? "is-active" : ""}`}
      type="button"
      onClick={onClick}
    >
      {icon}
      <span>{label}</span>
      {count !== undefined ? <span className="side-nav-count">{count}</span> : null}
    </button>
  );
}
