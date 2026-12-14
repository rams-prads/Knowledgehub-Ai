import { Download, FileText, History, MessageSquareText, Plus } from "lucide-react";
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
}

const modeStorageKey = "knowledgehub.chatMode";

const welcomeMessage: ChatMessageRecord = {
  id: "welcome",
  role: "assistant",
  content:
    "Hi. Ask me anything about the indexed rules and regulations, and I will answer from the documents with the provision quoted and its section and page. For a disagreement, switch to **Dispute analysis** below: I will gather every relevant provision, point out conflicts, and set out each side's position.",
};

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
}: ChatWindowProps) {
  const [messages, setMessages] = useState<ChatMessageRecord[]>([welcomeMessage]);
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

  useEffect(() => {
    scrollRef.current?.scrollIntoView({ behavior: "smooth" });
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

    const saved = (conversation?: string, messageId?: string) => {
      if (messageId) {
        updateMessage(assistantId, { serverId: messageId });
      }

      if (conversation) {
        setConversationId(conversation);
        onConversationSaved(conversation);
      }
    };

    let streamedAny = false;
    const controller = new AbortController();
    abortRef.current = controller;

    try {
      await streamChatMessage(
        message,
        options,
        {
          onStatus: (status) => setStage(`${status.message}...`),
          onSources: (sources, confidence) => {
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
          onDone: (ids) => saved(ids.conversation_id, ids.message_id),
        },
        controller.signal,
      );
    } catch (streamError) {
      if (controller.signal.aborted) {
        // Stopped by the user: keep what arrived.
      } else if (streamedAny) {
        setError("The answer was interrupted. Ask again to get the full answer.");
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
          saved(response.conversation_id, response.message_id);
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

  const visibleMessages = messages.length === 0 ? [welcomeMessage] : messages;
  const isEmpty = !messages.some((message) => message.role === "user");

  return (
    <div className="chat-panel">
      <header className="chat-header">
        <div className="chat-title">
          <div className="panel-icon">
            <MessageSquareText size={20} />
          </div>
          <div>
            <h3>Knowledge chat</h3>
            <p>
              {activeDocument
                ? activeDocument.original_filename
                : retrievalScope === "session"
                  ? `Searching ${sessionDocuments.length} uploaded document${sessionDocuments.length === 1 ? "" : "s"}`
                  : "Searching the whole database"}
            </p>
          </div>
        </div>

        <div className="chat-header-actions">
          <span className="document-count">
            <FileText size={15} />
            <span>{documents.length} indexed</span>
          </span>

          {onShowHistory ? (
            <button className="header-button history-button" type="button" onClick={onShowHistory}>
              <History size={15} />
              <span>History</span>
            </button>
          ) : null}

          {conversationId ? (
            <span className="export-group">
              <a className="header-button" href={conversationExportUrl(conversationId, "docx")} title="Download as a Word document">
                <Download size={15} />
                <span>Word</span>
              </a>
              <a className="header-button" href={conversationExportUrl(conversationId, "md")} title="Download as Markdown">
                <span>.md</span>
              </a>
            </span>
          ) : null}

          <button className="header-button" disabled={isSending} type="button" onClick={onNewChat}>
            <Plus size={15} />
            <span>New chat</span>
          </button>
        </div>
      </header>

      <div className="chat-thread">
        {isLoading ? <div className="chat-loading">Opening the conversation...</div> : null}

        {visibleMessages.map((message) => (
          <ChatMessage
            isStreaming={message.id === streamingId}
            key={message.id}
            message={message}
            onOpenSource={setOpenSource}
            onRate={(rated, rating, comment) => void handleRate(rated, rating, comment)}
          />
        ))}

        {isEmpty && !isLoading ? (
          <div className="suggestions">
            {suggestions.map((suggestion) => (
              <button key={suggestion} type="button" onClick={() => void handleSubmit(suggestion)}>
                {suggestion}
              </button>
            ))}
          </div>
        ) : null}

        {isSending && streamingId === null ? (
          <div className="message-row assistant">
            <div className="avatar assistant-avatar" />
            <div className="thinking-bubble">
              <span />
              <span />
              <span />
              <p>{stage}</p>
            </div>
          </div>
        ) : null}

        {error ? <div className="chat-error">{error}</div> : null}
        <div ref={scrollRef} />
      </div>

      <ChatInput
        disabled={isLoading}
        isSending={isSending}
        mode={mode}
        onModeChange={setMode}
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
