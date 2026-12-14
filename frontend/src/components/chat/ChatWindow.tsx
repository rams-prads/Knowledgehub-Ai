import { BookOpen, CornerDownLeft, FileDown, History, Plus, Scale } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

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
  onShowHistory?: () => void;
  /** Documents that finished indexing, for the empty state. */
  readyCount?: number;
  onOpenLibrary?: () => void;
  /** With both handlers the composer offers a "search in" picker. */
  onScopeChange?: (scope: RetrievalScope) => void;
  onSelectDocument?: (documentId: string | null) => void;
}

const modeStorageKey = "knowledgehub.chatMode";

const suggestions = [
  "What is the minimum attendance required to sit for the end-term examination?",
  "Who has the power to grant leave of absence to a student?",
  "What is the procedure for appealing against a disciplinary decision?",
];

export default function ChatWindow({
  activeDocumentId,
  documents,
  sessionDocuments,
  retrievalScope,
  initialConversationId,
  onConversationSaved,
  onNewChat,
  onShowHistory,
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

  useEffect(() => {
    if (initialConversationId === null) {
      return;
    }

    let cancelled = false;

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
        setError(errorMessage(loadError, "Could not open this conversation."));
        setConversationId(null);
      })
      .finally(() => {
        if (!cancelled) setIsLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [initialConversationId]);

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
          onVerification: (verification) => updateMessage(assistantId, { verification }),
          onDone: (ids) => saved(ids.conversation_id, ids.message_id, ids.conversation_title),
        },
        controller.signal,
      );
    } catch (streamError) {
      if (controller.signal.aborted) {
        // Stopped by the user: keep what arrived.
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

  return (
    <div className={`ask ${isEmpty && !isLoading ? "is-empty" : ""}`}>
      {isEmpty && !isLoading ? null : (
        <header className="ask-bar">
          <div className="ask-bar-title">
            {/* The first question already heads the page, so the title
                shows here only once it says something different, such as
                after a rename. */}
            <h1 className={title === firstQuestion ? "sr-only" : undefined} title={title}>
              {title}
            </h1>
            <p>
              <BookOpen aria-hidden="true" size={14} />
              <span>{scopeText}</span>
            </p>
          </div>

          <div className="ask-bar-actions">
            {onShowHistory ? (
              <button className="btn ghost only-narrow" type="button" onClick={onShowHistory}>
                <History aria-hidden="true" size={15} />
                History
              </button>
            ) : null}

            {conversationId ? (
              <div className="export" role="group" aria-label="Download this conversation">
                <a className="btn ghost" href={conversationExportUrl(conversationId, "docx")} title="Download as a Word document">
                  <FileDown aria-hidden="true" size={15} />
                  Word
                </a>
                <a className="btn ghost" href={conversationExportUrl(conversationId, "md")} title="Download as Markdown">
                  Markdown
                </a>
              </div>
            ) : null}

            <button className="btn" disabled={isSending} type="button" onClick={onNewChat}>
              <Plus aria-hidden="true" size={15} />
              New chat
            </button>
          </div>
        </header>
      )}

      <div className="ask-scroll" ref={boxRef}>
        <div className="ask-column">
          {isLoading ? (
            <div aria-label="Opening the conversation" className="skeleton" role="status">
              <span />
              <span />
              <span />
            </div>
          ) : null}

          {isEmpty && !isLoading ? (
            <EmptyState
              documents={readyDocuments}
              readyCount={readyCount ?? readyDocuments.length}
              scopeText={scopeText}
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
            <div className="answer is-pending" role="status">
              <div className="answer-body">
                <div className="pending">
                  <span aria-hidden="true" className="pending-bar" />
                  <p>{stage}</p>
                </div>
              </div>
            </div>
          ) : null}

          {error ? (
            <p className="ask-error" role="alert">
              {error}
            </p>
          ) : null}
          <div className="ask-end" ref={scrollRef} />
        </div>
      </div>

      <ChatInput
        disabled={isLoading}
        isSending={isSending}
        mode={mode}
        scope={scopeValue}
        scopeOptions={scopeOptions}
        onModeChange={setMode}
        onScopeChange={onScopeChange && onSelectDocument ? changeScope : undefined}
        onStop={() => abortRef.current?.abort()}
        onSubmit={(message) => void handleSubmit(message)}
      />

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

interface EmptyStateProps {
  documents: DocumentRecord[];
  readyCount: number;
  scopeText: string;
  onAsk: (question: string) => void;
  onOpenLibrary?: () => void;
}

function EmptyState({ documents, readyCount, scopeText, onAsk, onOpenLibrary }: EmptyStateProps) {
  const pages = documents.reduce((total, document) => total + (document.page_count ?? 0), 0);

  return (
    <section className="empty">
      <div className="empty-main">
        <h1>What do the rules say?</h1>
        <p className="empty-lede">
          Ask in plain words. Every answer quotes the provision it rests on, names the section and page, and is
          checked word for word against the documents.
        </p>

        <h2 className="empty-label">Try one of these</h2>
        <ul className="prompts">
          {suggestions.map((suggestion) => (
            <li key={suggestion}>
              <button type="button" onClick={() => onAsk(suggestion)}>
                <span>{suggestion}</span>
                <CornerDownLeft aria-hidden="true" size={15} />
              </button>
            </li>
          ))}
        </ul>

        <p className="empty-tip">
          <Scale aria-hidden="true" size={15} />
          <span>
            For a disagreement, choose <strong>Dispute analysis</strong> below. It gathers every relevant provision,
            points out conflicts and sets out each side&apos;s position.
          </span>
        </p>
      </div>

      <aside aria-label="Library" className="empty-side">
        <h2 className="notes-head">
          In the library <span>{readyCount}</span>
        </h2>
        {documents.length === 0 ? (
          <p className="empty-none">No documents are ready yet. Add the rule books in the library to start asking.</p>
        ) : (
          <ul className="shelf">
            {documents.slice(0, 6).map((document) => (
              <li key={document.id}>
                <BookOpen aria-hidden="true" size={14} />
                <span className="shelf-name">{document.original_filename}</span>
                {document.page_count ? <span className="shelf-pages">{document.page_count} pp.</span> : null}
              </li>
            ))}
          </ul>
        )}
        {pages > 0 ? <p className="shelf-sum">{pages} pages in all. {scopeText}.</p> : null}
        {onOpenLibrary ? (
          <button className="btn ghost shelf-link" type="button" onClick={onOpenLibrary}>
            Open the library
          </button>
        ) : null}
      </aside>
    </section>
  );
}
