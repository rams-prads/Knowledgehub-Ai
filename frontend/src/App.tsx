import { Database, FileUp, MessageSquareText } from "lucide-react";
import { useEffect, useState } from "react";
import type { ReactNode } from "react";

import ChatWindow from "./components/chat/ChatWindow";
import UploadPanel from "./components/upload/UploadPanel";
import { getHealth } from "./services/api";
import type { DocumentRecord, RetrievalScope } from "./types/api";
import "./App.css";

type AppTab = "upload" | "chat";
type BackendStatus = "checking" | "healthy" | "offline";

const documentsStorageKey = "knowledgehub.documents";
const scopeStorageKey = "knowledgehub.retrievalScope";

export default function App() {
  const [activeTab, setActiveTab] = useState<AppTab>("upload");
  const [documents, setDocuments] = useState<DocumentRecord[]>(() => {
    const storedDocuments = window.localStorage.getItem(documentsStorageKey);
    if (!storedDocuments) {
      return [];
    }

    try {
      return JSON.parse(storedDocuments) as DocumentRecord[];
    } catch {
      return [];
    }
  });
  const [activeDocumentId, setActiveDocumentId] = useState<string | null>(null);
  const [backendStatus, setBackendStatus] = useState<BackendStatus>("checking");
  const [retrievalScope, setRetrievalScope] = useState<RetrievalScope>(() =>
    window.localStorage.getItem(scopeStorageKey) === "session" ? "session" : "database",
  );

  useEffect(() => {
    window.localStorage.setItem(documentsStorageKey, JSON.stringify(documents));
  }, [documents]);

  useEffect(() => {
    window.localStorage.setItem(scopeStorageKey, retrievalScope);
  }, [retrievalScope]);

  useEffect(() => {
    let isMounted = true;

    getHealth().then((status) => {
      if (isMounted) {
        setBackendStatus(status);
      }
    });

    return () => {
      isMounted = false;
    };
  }, []);

  function handleDocumentUploaded(document: DocumentRecord) {
    setDocuments((current) => [
      document,
      ...current.filter((item) => item.id !== document.id),
    ]);
    setActiveDocumentId(document.id);
    setActiveTab("chat");
  }

  return (
    <div className="kh-app">
      <aside className="kh-sidebar">
        <div className="kh-brand">
          <div className="kh-brand-mark">
            <Database size={20} />
          </div>
          <div>
            <h1>KnowledgeHub AI</h1>
            <p>Private document assistant</p>
          </div>
        </div>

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

        <div className="kh-sidebar-note">
          <span className="kh-note-title">RAG pipeline</span>
          <p>PDF parsing, embeddings, pgvector retrieval, and Gemini answers.</p>
        </div>

        <div className="kh-status-card">
          <span>Backend</span>
          <strong className={`kh-status kh-status-${backendStatus}`}>
            {backendStatus}
          </strong>
        </div>
      </aside>

      <main className="kh-main">
        <header className="kh-topbar">
          <div>
            <h2>{activeTab === "upload" ? "Document upload" : "Knowledge chat"}</h2>
            <p>
              {activeTab === "upload"
                ? "Add source material for your assistant."
                : "Ask questions against your indexed documents."}
            </p>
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

        <section className="kh-workspace">
          {activeTab === "upload" ? (
            <UploadPanel
              activeDocumentId={activeDocumentId}
              documents={documents}
              retrievalScope={retrievalScope}
              onDocumentUploaded={handleDocumentUploaded}
              onSelectDocument={setActiveDocumentId}
              onScopeChange={setRetrievalScope}
            />
          ) : (
            <ChatWindow
              activeDocumentId={activeDocumentId}
              documents={documents}
              retrievalScope={retrievalScope}
            />
          )}
        </section>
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
