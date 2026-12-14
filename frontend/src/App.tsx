import { FileUp, LogOut, MessageSquareText } from "lucide-react";
import { useEffect, useState } from "react";
import type { ReactNode } from "react";

import { useSession } from "./components/auth/session";
import ChatWindow from "./components/chat/ChatWindow";
import ConversationList from "./components/chat/ConversationList";
import LandingPage from "./components/landing/LandingPage";
import UploadPanel from "./components/upload/UploadPanel";
import { useConversations } from "./hooks/useConversations";
import { useDocuments } from "./hooks/useDocuments";
import { getHealth, getInfo } from "./services/api";
import type { DocumentRecord, RetrievalScope, ServerInfo } from "./types/api";
import "./App.css";

type AppTab = "landing" | "upload" | "chat";
type BackendStatus = "checking" | "healthy" | "offline";

const scopeStorageKey = "knowledgehub.retrievalScope";
const conversationStorageKey = "knowledgehub.conversationId";

export default function App() {
  const session = useSession();
  const [activeTab, setActiveTab] = useState<AppTab>("landing");
  const { documents, sessionDocuments, addDocument, replaceDocument, removeDocument } = useDocuments();
  const history = useConversations();
  const [info, setInfo] = useState<ServerInfo | null>(null);
  const [conversationId, setConversationId] = useState<string | null>(() =>
    window.localStorage.getItem(conversationStorageKey),
  );
  // Bumped to remount the chat when switching conversations.
  const [chatKey, setChatKey] = useState(0);
  const [historyOpen, setHistoryOpen] = useState(false);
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
      if (isMounted) {
        setBackendStatus(status);
      }
    });

    getInfo().then((loaded) => {
      if (isMounted) {
        setInfo(loaded);
      }
    });

    return () => {
      isMounted = false;
    };
  }, []);

  function openConversation(id: string | null) {
    setConversationId(id);
    setChatKey((value) => value + 1);
    setHistoryOpen(false);
    setActiveTab("chat");
  }

  async function deleteConversation(id: string) {
    await history.remove(id);
    if (id === conversationId) {
      openConversation(null);
    }
  }

  const conversationList = (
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
  );

  function handleDocumentUploaded(document: DocumentRecord) {
    // Documents index in the background now — stay on the upload tab so
    // the user can watch the status flip to "ready".
    addDocument(document);
  }

  if (activeTab === "landing") {
    return (
      <LandingPage
        backendStatus={backendStatus}
        onStart={() => setActiveTab("upload")}
      />
    );
  }

  return (
    <div className="kh-app">
      <aside className="kh-sidebar">
        <button
          className="kh-brand"
          type="button"
          title="Back to the start screen"
          onClick={() => setActiveTab("landing")}
        >
          <span className="kh-brand-mark">
            <img src="/ipu-logo.png" alt="Guru Gobind Singh Indraprastha University" />
          </span>
          {/* Spans, not h1/p: a <button> may only contain phrasing content.
              The page heading lives in the topbar. */}
          <span className="kh-brand-text">
            <span className="kh-brand-name">KnowledgeHub AI</span>
            <span className="kh-brand-tagline">Private document assistant</span>
          </span>
        </button>

        <nav className="kh-nav" aria-label="Main navigation">
          <NavButton
            active={activeTab === "upload"}
            icon={<FileUp size={18} />}
            label="Upload document"
            onClick={() => setActiveTab("upload")}
          />
          <NavButton
            active={activeTab === "chat"}
            icon={<MessageSquareText size={18} />}
            label="Chat bot"
            onClick={() => setActiveTab("chat")}
          />
        </nav>

        {conversationList}

        {session.user ? (
          <div className="kh-user-card">
            <div>
              <strong>{session.user.display_name || session.user.username}</strong>
              <span>{session.user.role === "admin" ? "Administrator" : "Viewer"}</span>
            </div>
            <button
              aria-label="Sign out"
              title="Sign out"
              type="button"
              onClick={() => void session.signOut()}
            >
              <LogOut size={16} />
            </button>
          </div>
        ) : null}

        <div className="kh-status-card" title={info ? `Answers: ${info.answer_model}` : undefined}>
          <span>Backend</span>
          <strong className={`kh-status kh-status-${backendStatus}`}>
            {backendStatus}
          </strong>
        </div>
      </aside>

      <main className="kh-main">
        <header className="kh-topbar">
          <div className="kh-topbar-heading">
            {/* The sidebar (and with it the brand) is hidden below 860px —
                keep the mark visible on small screens. */}
            <button
              className="kh-topbar-mark"
              type="button"
              title="Back to the start screen"
              onClick={() => setActiveTab("landing")}
            >
              <img src="/ipu-logo.png" alt="Guru Gobind Singh Indraprastha University" />
            </button>
            <div>
              <h1>{activeTab === "upload" ? "Document upload" : "Knowledge chat"}</h1>
              <p>
                {activeTab === "upload"
                  ? "Add source material for your assistant."
                  : "Ask questions against your indexed documents."}
              </p>
            </div>
          </div>

          <div className="kh-mobile-tabs">
            <CompactButton
              active={activeTab === "upload"}
              label="Upload"
              onClick={() => setActiveTab("upload")}
            />
            <CompactButton
              active={activeTab === "chat"}
              label="Chat"
              onClick={() => setActiveTab("chat")}
            />
          </div>
        </header>

        {/* Keyed so the cross-fade replays on every tab change. The panels
            already remount on switch, so this costs no extra state. */}
        {info && !info.llm_configured ? (
          <div className="kh-banner">
            No Gemini API key is set on the server, so answers cannot be written yet. Search
            still works. Add GEMINI_API_KEY to backend/.env and restart.
          </div>
        ) : null}

        <section className="kh-workspace" key={activeTab}>
          {activeTab === "upload" ? (
            <UploadPanel
              activeDocumentId={activeDocumentId}
              canManage={session.canManage}
              documents={documents}
              sessionDocuments={sessionDocuments}
              retrievalScope={retrievalScope}
              onDocumentChanged={replaceDocument}
              onDocumentDeleted={removeDocument}
              onDocumentUploaded={handleDocumentUploaded}
              onSelectDocument={setActiveDocumentId}
              onScopeChange={setRetrievalScope}
            />
          ) : (
            <ChatWindow
              activeDocumentId={activeDocumentId}
              documents={documents}
              initialConversationId={conversationId}
              key={chatKey}
              sessionDocuments={sessionDocuments}
              retrievalScope={retrievalScope}
              onConversationSaved={(id) => {
                setConversationId(id);
                history.refresh();
              }}
              onNewChat={() => openConversation(null)}
              onShowHistory={() => setHistoryOpen(true)}
            />
          )}
        </section>

        {historyOpen ? (
          <div className="viewer-backdrop history-backdrop" role="presentation" onClick={() => setHistoryOpen(false)}>
            <div
              aria-label="Chat history"
              aria-modal="true"
              className="history-drawer"
              role="dialog"
              onClick={(event) => event.stopPropagation()}
            >
              {conversationList}
            </div>
          </div>
        ) : null}
      </main>
    </div>
  );
}

interface NavButtonProps {
  active: boolean;
  icon: ReactNode;
  label: string;
  onClick: () => void;
}

function NavButton({ active, icon, label, onClick }: NavButtonProps) {
  return (
    <button className={`kh-nav-button ${active ? "is-active" : ""}`} type="button" onClick={onClick}>
      {icon}
      <span>{label}</span>
    </button>
  );
}

interface CompactButtonProps {
  active: boolean;
  label: string;
  onClick: () => void;
}

function CompactButton({ active, label, onClick }: CompactButtonProps) {
  return (
    <button
      className={`kh-compact-button ${active ? "is-active" : ""}`}
      type="button"
      onClick={onClick}
    >
      {label}
    </button>
  );
}
