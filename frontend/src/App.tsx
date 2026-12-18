import { Library, Menu, PanelLeft, Plus, SquarePen } from "lucide-react";
import { useEffect, useState } from "react";

import { useSession } from "./components/auth/session";
import { preloadIpuLoader } from "./components/common/loaderMedia";
import AccountMenu from "./components/chat/AccountMenu";
import ChatWindow from "./components/chat/ChatWindow";
import ConversationList from "./components/chat/ConversationList";
import SettingsPanel from "./components/settings/SettingsPanel";
import UploadPanel from "./components/upload/UploadPanel";
import { useConversations } from "./hooks/useConversations";
import { useDocuments } from "./hooks/useDocuments";
import { readCurrentChat, saveCurrentChat } from "./services/currentChat";
import { useStartup } from "./services/startup";
import type { RetrievalScope, ServerInfo } from "./types/api";
import "./App.css";

type View = "ask" | "library";
export type BackendStatus = "checking" | "healthy" | "offline";

const scopeStorageKey = "knowledgehub.retrievalScope";
const collapsedStorageKey = "knowledgehub.sidebarCollapsed";

export default function App() {
  const session = useSession();
  const [view, setView] = useState<View>("ask");
  const { documents, sessionDocuments, addDocument, replaceDocument, removeDocument } = useDocuments();
  const history = useConversations();
  // Server info and whether it answers come with the opening request.
  const startup = useStartup();
  // Info saved on the Settings page wins until the next start-up answer.
  const [savedInfo, setSavedInfo] = useState<{ info: ServerInfo; at: number } | null>(null);
  const info: ServerInfo | null =
    savedInfo && savedInfo.at > startup.receivedAt ? savedInfo.info : (startup.data?.info ?? null);
  const isAdmin = session.canManage;
  const backendStatus: BackendStatus = startup.reachable ? "healthy" : "offline";
  // Per tab: a reload keeps the chat, a new tab opens a new one.
  const [conversationId, setConversationId] = useState<string | null>(readCurrentChat);
  // Bumped to remount the chat when switching conversations.
  const [chatKey, setChatKey] = useState(0);
  const [menuOpen, setMenuOpen] = useState(false);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [collapsed, setCollapsed] = useState(() => window.localStorage.getItem(collapsedStorageKey) === "true");
  const [activeDocumentId, setActiveDocumentId] = useState<string | null>(null);
  const [retrievalScope, setRetrievalScope] = useState<RetrievalScope>(() =>
    window.localStorage.getItem(scopeStorageKey) === "session" ? "session" : "database",
  );

  useEffect(() => {
    // Fetch the waiting animation once the app is idle, so the first question already has it.
    preloadIpuLoader();
  }, []);

  useEffect(() => {
    window.localStorage.setItem(scopeStorageKey, retrievalScope);
  }, [retrievalScope]);

  useEffect(() => {
    window.localStorage.setItem(collapsedStorageKey, String(collapsed));
  }, [collapsed]);

  useEffect(() => {
    saveCurrentChat(conversationId);
  }, [conversationId]);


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
  const userName = session.user ? session.user.display_name || session.user.username : null;

  function sidebar(inDrawer: boolean) {
    const rail = collapsed && !inDrawer;

    return (
      <>
        <div className="side-top">
          <button
            className="brand"
            title="Knowledge Hub IPU Agent"
            type="button"
            onClick={() => (rail ? setCollapsed(false) : openConversation(null))}
          >
            <img alt="" className="brand-mark" src="/ipu-logo.png" />
            <span className="brand-name">
              <strong>Knowledge Hub</strong>
              <span>IPU Agent</span>
            </span>
          </button>
          {inDrawer ? null : (
            <button
              aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
              aria-expanded={!collapsed}
              className="icon-btn side-toggle"
              title={collapsed ? "Expand sidebar" : "Collapse sidebar"}
              type="button"
              onClick={() => setCollapsed((value) => !value)}
            >
              <PanelLeft size={18} />
            </button>
          )}
        </div>

        <nav aria-label="Main" className="side-nav">
          <button
            className="side-link is-new"
            title="New chat"
            type="button"
            onClick={() => openConversation(null)}
          >
            <span aria-hidden="true" className="side-link-icon">
              <Plus size={16} strokeWidth={2.4} />
            </span>
            <span className="side-link-label">New chat</span>
          </button>
          <button
            aria-current={view === "library" ? "page" : undefined}
            className={`side-link ${view === "library" ? "is-active" : ""}`}
            title="Library"
            type="button"
            onClick={() => go("library")}
          >
            <span aria-hidden="true" className="side-link-icon">
              <Library size={17} />
            </span>
            <span className="side-link-label">Library</span>
            <span className="side-link-count">{documents.length}</span>
          </button>
        </nav>

        {rail ? (
          <div className="side-spacer" />
        ) : (
          <ConversationList
            activeId={view === "ask" ? conversationId : null}
            conversations={history.conversations}
            search={history.search}
            status={history.status}
            onRetry={history.refresh}
            onDelete={(id) => void deleteConversation(id)}
            onRename={(id, title) => void history.rename(id, title)}
            onSearch={history.setSearch}
            onSelect={(id) => openConversation(id)}
          />
        )}

        <div className="side-foot">
          <AccountMenu
            compact={rail}
            info={info}
            role={session.user ? session.user.role : null}
            status={backendStatus}
            userName={userName}
            onOpenSettings={
              isAdmin
                ? () => {
                    setMenuOpen(false);
                    setSettingsOpen(true);
                  }
                : undefined
            }
            onSignOut={session.user ? () => void session.signOut() : undefined}
          />
        </div>
      </>
    );
  }

  return (
    <div className={`shell ${collapsed ? "is-collapsed" : ""}`}>
      <aside className="side">{sidebar(false)}</aside>

      <header className="topbar">
        <button aria-label="Open menu" className="icon-btn" type="button" onClick={() => setMenuOpen(true)}>
          <Menu size={20} />
        </button>
        <span className="topbar-title">
          {view === "library" ? "Library" : "Knowledge Hub"}
        </span>
        <button
          aria-label="New chat"
          className="icon-btn"
          title="New chat"
          type="button"
          onClick={() => openConversation(null)}
        >
          <SquarePen size={18} />
        </button>
      </header>

      <main className="main">
        {info && !info.llm_configured ? (
          <p className="notice" role="status">
            Answers are switched off because the server has no AI model key. Search still works. Add
            GEMINI_API_KEY (or GROQ_API_KEY) to the server settings and restart it.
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
            userName={userName}
            onConversationSaved={(id) => {
              setConversationId(id);
              history.refresh();
            }}
            onNewChat={() => openConversation(null)}
            onOpenLibrary={() => go("library")}
            onScopeChange={setRetrievalScope}
            onSelectDocument={setActiveDocumentId}
          />
        </div>

        <div className="view" hidden={view !== "library"}>
          <UploadPanel
            activeDocumentId={activeDocumentId}
            canManage={session.canManage}
            documents={documents}
            ocrEnabled={info?.ocr_enabled ?? true}
            onDocumentChanged={replaceDocument}
            onDocumentDeleted={removeDocument}
            onDocumentUploaded={addDocument}
            onSelectDocument={askAbout}
          />
        </div>

      </main>

      {isAdmin && settingsOpen ? (
        <SettingsPanel
          authEnabled={session.authEnabled}
          user={session.user}
          onClose={() => setSettingsOpen(false)}
          onInfoChanged={(next) => setSavedInfo({ info: next, at: Date.now() })}
        />
      ) : null}

      {menuOpen ? (
        <div className="scrim is-left" role="presentation" onClick={() => setMenuOpen(false)}>
          <aside
            aria-label="Menu"
            aria-modal="true"
            className="side side-drawer"
            role="dialog"
            onClick={(event) => event.stopPropagation()}
          >
            {sidebar(true)}
          </aside>
        </div>
      ) : null}
    </div>
  );
}
