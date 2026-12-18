import { CalendarCheck, ChevronDown, Download, FileText, Gavel, Library, UserCheck } from "lucide-react";
import { isAxiosError } from "axios";
import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";

import {
  conversationExportUrl,
  errorMessage,
  getConversation,
  sendChatMessage,
  sendFeedback,
  streamChatMessage,
} from "../../services/api";
import type { ChatOptions } from "../../services/api";
import type {
  ChatMessageRecord,
  ChatMode,
  DocumentRecord,
  RetrievalScope,
  SourceRecord,
} from "../../types/api";
import ChatInput from "./ChatInput";
import type { ScopeOption } from "./ChatInput";
import ChatMessage from "./ChatMessage";
import SourceViewer from "./SourceViewer";
import IpuLoader from "../common/IpuLoader";
import Thinking from "./Thinking";

interface ChatWindowProps {
  activeDocumentId: string | null;
  documents: DocumentRecord[];
  sessionDocuments: DocumentRecord[];
  retrievalScope: RetrievalScope;
  // The saved conversation to open; null starts a new one. The parent
  // remounts this component (key) whenever it switches conversations.
  initialConversationId: string | null;
  onConversationSaved: (id: string) => void;
  onNewChat: () => void;
  /** Used in the greeting. */
  userName?: string | null;
  /** Documents that finished indexing, for the empty state. */
  readyCount?: number;
  onOpenLibrary?: () => void;
  /** With both handlers the composer offers a "search in" picker. */
  onScopeChange?: (scope: RetrievalScope) => void;
  onSelectDocument?: (documentId: string | null) => void;
}

const modeStorageKey = "knowledgehub.chatMode";

const suggestions = [
  {
    label: "Minimum attendance required for exams",
    question: "What is the minimum attendance required to sit for the end-term examination?",
    icon: CalendarCheck,
  },
  {
    label: "Who can grant leave of absence",
    question: "Who has the power to grant leave of absence to a student?",
    icon: UserCheck,
  },
  {
    label: "Appealing a disciplinary decision",
    question: "What is the procedure for appealing against a disciplinary decision?",
    icon: Gavel,
  },
];

export default function ChatWindow({
  activeDocumentId,
  documents,
  sessionDocuments,
  retrievalScope,
  initialConversationId,
  onConversationSaved,
  userName,
  readyCount,
  onOpenLibrary,
  onScopeChange,
  onSelectDocument,
}: ChatWindowProps) {
  const [messages, setMessages] = useState<ChatMessageRecord[]>([]);
  const [savedTitle, setSavedTitle] = useState<string | null>(null);
  const [conversationId, setConversationId] = useState<string | null>(initialConversationId);
  const [isLoading, setIsLoading] = useState(initialConversationId !== null);
  const [isSending, setIsSending] = useState(false);
  const [streamingId, setStreamingId] = useState<string | null>(null);
  const [stage, setStage] = useState<string>("Searching your documents...");
  const [error, setError] = useState<string | null>(null);
  const [openSource, setOpenSource] = useState<SourceRecord | null>(null);
  const [mode, setMode] = useState<ChatMode>(() =>
    window.localStorage.getItem(modeStorageKey) === "dispute" ? "dispute" : "answer",
  );
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const boxRef = useRef<HTMLDivElement | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const activeDocument = documents.find((document) => document.id === activeDocumentId);

  useEffect(() => {
    window.localStorage.setItem(modeStorageKey, mode);
  }, [mode]);

  // Opening a saved chat can fail while the server wakes up or the network
  // is down; the chat then stays this tab's chat and can be tried again.
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [loadFailed, setLoadFailed] = useState(false);

  useEffect(() => {
    if (initialConversationId === null) {
      return;
    }

    let cancelled = false;

    if (loadAttempt > 0) {
      // A retry shows the loading state again before it asks.
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setIsLoading(true);
      setError(null);
      setLoadFailed(false);
    }

    getConversation(initialConversationId)
      .then((conversation) => {
        if (cancelled) return;
        setSavedTitle(conversation.title);
        setMessages(
          conversation.messages.map((message) => ({
            ...message,
            serverId: message.id,
          })),
        );
      })
      .catch((loadError: unknown) => {
        if (cancelled) return;
        if (isAxiosError(loadError) && loadError.response?.status === 404) {
          // Deleted (perhaps in another tab): start fresh here.
          setError("This chat no longer exists. Ask a question to start a new one.");
          setConversationId(null);
          return;
        }
        setLoadFailed(true);
        setError("Couldn’t open this chat. Check your connection and try again.");
      })
      .finally(() => {
        if (!cancelled) setIsLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [initialConversationId, loadAttempt]);

  // Follow the answer as it streams, but only while the reader is already
  // at the bottom: scrolling back up to read stops the follow.
  const followRef = useRef(true);

  useEffect(() => {
    const box = boxRef.current;
    if (!box) return;

    function onScroll() {
      if (!box) return;
      followRef.current = box.scrollHeight - box.scrollTop - box.clientHeight < 96;
    }

    box.addEventListener("scroll", onScroll, { passive: true });
    return () => box.removeEventListener("scroll", onScroll);
  }, []);

  useEffect(() => {
    if (followRef.current && messages.length > 0) {
      scrollRef.current?.scrollIntoView({ block: "end", behavior: isSending ? "auto" : "smooth" });
    }
  }, [messages, isSending]);

  useEffect(() => () => abortRef.current?.abort(), []);

  const updateMessage = useCallback((id: string, change: Partial<ChatMessageRecord>) => {
    setMessages((current) => current.map((item) => (item.id === id ? { ...item, ...change } : item)));
  }, []);

  async function handleSubmit(message: string) {
    const userMessage: ChatMessageRecord = {
      id: crypto.randomUUID(),
      role: "user",
      content: message,
      mode,
    };

    const assistantId = crypto.randomUUID();

    followRef.current = true;
    setMessages((current) => [...current, userMessage]);
    setIsSending(true);
    setStreamingId(null);
    setStage("Understanding the question...");
    setError(null);

    const options: ChatOptions = {
      mode,
      conversationId,
      ...(activeDocumentId
        ? { documentId: activeDocumentId }
        : retrievalScope === "session"
          ? { documentIds: sessionDocuments.map((document) => document.id).filter(Boolean) }
          : {}),
    };

    const ensureAssistantMessage = () => {
      setStreamingId(assistantId);
      setMessages((current) =>
        current.some((item) => item.id === assistantId)
          ? current
          : [...current, { id: assistantId, role: "assistant" as const, content: "", mode }],
      );
    };

    const saved = (conversation?: string, messageId?: string, title?: string) => {
      if (title) {
        setSavedTitle(title);
      }

      if (messageId) {
        updateMessage(assistantId, { serverId: messageId });
      }

      if (conversation) {
        setConversationId(conversation);
        onConversationSaved(conversation);
      }
    };

    let streamedAny = false;
    let reachedServer = false;
    const controller = new AbortController();
    abortRef.current = controller;

    try {
      await streamChatMessage(
        message,
        options,
        {
          onStatus: (status) => setStage(`${status.message}...`),
          onSources: (sources, confidence) => {
            reachedServer = true;
            ensureAssistantMessage();
            updateMessage(assistantId, { sources, confidence });
          },
          onQuery: (query) => updateMessage(assistantId, { query }),
          onDelta: (text) => {
            streamedAny = true;
            ensureAssistantMessage();
            setMessages((current) =>
              current.map((item) =>
                item.id === assistantId ? { ...item, content: item.content + text } : item,
              ),
            );
          },
          onReset: (resetMessage) => {
            // The model dropped the answer partway: clear it, the server is
            // writing it again from the start.
            streamedAny = false;
            setStage(`${resetMessage}...`);
            updateMessage(assistantId, { content: "" });
          },
          onVerification: (verification) => updateMessage(assistantId, { verification }),
          onDone: (ids) => saved(ids.conversation_id, ids.message_id, ids.conversation_title),
        },
        controller.signal,
      );
    } catch (streamError) {
      if (controller.signal.aborted) {
        // Stopped by the user: keep what arrived, but drop an answer that
        // never got any text so no empty bubble is left behind.
        if (!streamedAny) {
          setMessages((current) =>
            current.filter((item) => item.id !== assistantId || item.content.trim().length > 0),
          );
        }
      } else if (streamedAny) {
        setError("The answer was interrupted. Ask again to get the full answer.");
      } else if (reachedServer) {
        // The server found sources but could not write the answer (for
        // example Gemini was too busy). Asking again the slow way would only
        // wait a second time, so show the reason instead.
        setMessages((current) => current.filter((item) => item.id !== assistantId));
        setError(streamError instanceof Error ? streamError.message : "Could not get an answer from the server.");
      } else {
        // Nothing rendered yet: try the non-streaming endpoint once.
        setMessages((current) => current.filter((item) => item.id !== assistantId));

        try {
          const response = await sendChatMessage(message, options);
          setMessages((current) => [
            ...current,
            {
              id: assistantId,
              role: "assistant",
              content: response.answer,
              sources: response.sources,
              verification: response.verification,
              confidence: response.confidence,
              mode,
            },
          ]);
          saved(response.conversation_id, response.message_id, response.conversation_title);
        } catch (fallbackError) {
          setError(
            errorMessage(
              fallbackError,
              streamError instanceof Error ? streamError.message : "Could not get an answer from the server.",
            ),
          );
        }
      }
    } finally {
      abortRef.current = null;
      setIsSending(false);
      setStreamingId(null);
    }
  }

  async function handleRate(message: ChatMessageRecord, rating: -1 | 0 | 1, comment?: string) {
    if (!message.serverId) return;

    const previous = { rating: message.rating, feedback: message.feedback };
    updateMessage(message.id, { rating: rating || null, feedback: comment ?? message.feedback });

    try {
      await sendFeedback(message.serverId, rating, comment);
    } catch {
      updateMessage(message.id, previous);
      setError("Could not save your rating.");
    }
  }

  const isEmpty = !messages.some((message) => message.role === "user");
  const firstQuestion = messages.find((message) => message.role === "user")?.content;
  const title = savedTitle || firstQuestion || "New chat";

  const readyDocuments = documents.filter((document) => document.status === "ready");
  const scopeValue = activeDocumentId ? `doc:${activeDocumentId}` : retrievalScope;
  const scopeOptions: ScopeOption[] = [
    { value: "database", label: `All documents (${readyDocuments.length})` },
    ...(sessionDocuments.length > 0 || retrievalScope === "session"
      ? [{ value: "session", label: `Uploaded from this browser (${sessionDocuments.length})` }]
      : []),
    ...readyDocuments.map((document) => ({
      value: `doc:${document.id}`,
      label: document.original_filename,
      group: "One document",
    })),
  ];
  // A document picked in the library that has since gone away.
  if (activeDocumentId && !scopeOptions.some((option) => option.value === scopeValue)) {
    scopeOptions.push({ value: scopeValue, label: activeDocument?.original_filename ?? "Selected document", group: "One document" });
  }

  function changeScope(value: string) {
    if (value.startsWith("doc:")) {
      onSelectDocument?.(value.slice(4));
      return;
    }

    onSelectDocument?.(null);
    onScopeChange?.(value === "session" ? "session" : "database");
  }

  const scopeText = activeDocument
    ? `Searching ${activeDocument.original_filename} only`
    : retrievalScope === "session"
      ? `Searching the ${sessionDocuments.length} document${sessionDocuments.length === 1 ? "" : "s"} uploaded from this browser`
      : `Searching all ${readyDocuments.length} document${readyDocuments.length === 1 ? "" : "s"} in the library`;

  const showEmpty = isEmpty && !isLoading && !loadFailed;

  const composer = (
    <ChatInput
      disabled={isLoading || loadFailed}
      isSending={isSending}
      mode={mode}
      scope={scopeValue}
      scopeOptions={scopeOptions}
      onModeChange={setMode}
      onScopeChange={onScopeChange && onSelectDocument ? changeScope : undefined}
      onStop={() => abortRef.current?.abort()}
      onSubmit={(message) => void handleSubmit(message)}
    />
  );

  return (
    <div className={`ask ${showEmpty ? "is-empty" : ""} ${openSource ? "has-viewer" : ""}`}>
      <div className="ask-main">
        {showEmpty ? null : (
          <header className="ask-bar">
            {/* The first question already heads the page, so the title
                shows here once it says something different, such as after
                a rename or once the server names the chat. */}
            <h1 className="ask-title" title={title}>
              {title}
            </h1>

            <div className="ask-bar-actions">
              {activeDocument ? (
                <span className="ask-scope" title={scopeText}>
                  <FileText aria-hidden="true" size={13} />
                  <span>{activeDocument.original_filename}</span>
                </span>
              ) : null}
              {conversationId ? <DownloadMenu conversationId={conversationId} /> : null}
            </div>
          </header>
        )}

        <div className="ask-scroll" ref={boxRef}>
          <div className="ask-column">
            {isLoading ? (
              <div className="opening" role="status">
                <IpuLoader size="md" />
                <span className="shimmer">Opening the conversation</span>
              </div>
            ) : null}

            {showEmpty ? (
              <Welcome
                composer={composer}
                documents={readyDocuments}
                readyCount={readyCount ?? readyDocuments.length}
                userName={userName}
                onAsk={(question) => void handleSubmit(question)}
                onOpenLibrary={onOpenLibrary}
              />
            ) : null}

            {messages.map((message) => (
              <ChatMessage
                isStreaming={message.id === streamingId}
                key={message.id}
                pendingText={stage}
                message={message}
                onOpenSource={setOpenSource}
                onRate={(rated, rating, comment) => void handleRate(rated, rating, comment)}
              />
            ))}

            {isSending && streamingId === null ? (
              <div className="answer is-pending">
                <Thinking text={stage} />
              </div>
            ) : null}

            {error ? (
              <p className="ask-error" role="alert">
                {error}
                {loadFailed ? (
                  <>
                    {" "}
                    <button className="link-btn" type="button" onClick={() => setLoadAttempt((value) => value + 1)}>
                      Try again
                    </button>
                  </>
                ) : null}
              </p>
            ) : null}
            <div className="ask-end" ref={scrollRef} />
          </div>
        </div>

        {showEmpty ? null : <div className="ask-dock">{composer}</div>}
      </div>

      {openSource ? (
        <SourceViewer
          key={`${openSource.document_id}:${openSource.chunk_index}`}
          source={openSource}
          onClose={() => setOpenSource(null)}
        />
      ) : null}
    </div>
  );
}

function DownloadMenu({ conversationId }: { conversationId: string }) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;

    function onPointer(event: PointerEvent) {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false);
    }

    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") setOpen(false);
    }

    document.addEventListener("pointerdown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("pointerdown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div className="menu-wrap" ref={rootRef}>
      <button
        aria-expanded={open}
        aria-haspopup="true"
        className="btn ghost small"
        title="Download this conversation"
        type="button"
        onClick={() => setOpen((value) => !value)}
      >
        <Download aria-hidden="true" size={15} />
        <span className="hide-narrow">Download</span>
        <ChevronDown aria-hidden="true" className="hide-narrow" size={14} />
      </button>
      <div aria-label="Download this conversation" className="menu is-right" hidden={!open} role="group">
        <a
          className="menu-item"
          href={conversationExportUrl(conversationId, "docx")}
          title="Download as a Word document"
          onClick={() => setOpen(false)}
        >
          <span className="file-tile is-docx" aria-hidden="true">
            W
          </span>
          <span className="menu-item-text">
            <strong>Word document</strong>
            <span>For printing or filing</span>
          </span>
        </a>
        <a
          className="menu-item"
          href={conversationExportUrl(conversationId, "md")}
          title="Download as Markdown"
          onClick={() => setOpen(false)}
        >
          <span className="file-tile is-md" aria-hidden="true">
            M
          </span>
          <span className="menu-item-text">
            <strong>Markdown</strong>
            <span>Plain text with formatting</span>
          </span>
        </a>
      </div>
    </div>
  );
}

function greeting(): string {
  const hour = new Date().getHours();
  if (hour < 12) return "Good morning";
  if (hour < 17) return "Good afternoon";
  return "Good evening";
}

interface WelcomeProps {
  composer: ReactNode;
  documents: DocumentRecord[];
  readyCount: number;
  userName?: string | null;
  onAsk: (question: string) => void;
  onOpenLibrary?: () => void;
}

function Welcome({ composer, documents, readyCount, userName, onAsk, onOpenLibrary }: WelcomeProps) {
  const pages = documents.reduce((total, document) => total + (document.page_count ?? 0), 0);
  const firstName = userName && userName.toLowerCase() !== "admin" ? userName.split(/\s+/)[0] : null;

  return (
    <section className="welcome">
      <div className="welcome-head">
        <img alt="" className="welcome-mark" src="/ipu-logo.png" />
        <h1>
          {greeting()}
          {firstName ? `, ${firstName}` : ""}
        </h1>
        <p>Ask about the university&apos;s rules. Every answer quotes the provision it rests on, with its section and page.</p>
      </div>

      {composer}

      <ul aria-label="Example questions" className="chips">
        {suggestions.map(({ label, question, icon: Icon }) => (
          <li key={label}>
            <button title={question} type="button" onClick={() => onAsk(question)}>
              <Icon aria-hidden="true" size={15} />
              {label}
            </button>
          </li>
        ))}
      </ul>

      <p className="welcome-library">
        <Library aria-hidden="true" size={14} />
        {readyCount === 0 ? (
          <span>No documents are ready yet. Add the rule books in the library to start asking.</span>
        ) : (
          <span>
            Answers come from {readyCount} document{readyCount === 1 ? "" : "s"}
            {pages > 0 ? `, ${pages.toLocaleString()} pages in all` : ""}.
          </span>
        )}
        {onOpenLibrary ? (
          <button className="link-btn" type="button" onClick={onOpenLibrary}>
            Open library
          </button>
        ) : null}
      </p>
    </section>
  );
}
