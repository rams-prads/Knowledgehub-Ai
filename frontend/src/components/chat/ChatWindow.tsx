import { FileText, MessageSquareText } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { sendChatMessage, streamChatMessage } from "../../services/api";
import type { ChatScopeOptions } from "../../services/api";
import type { ChatMessageRecord, DocumentRecord, RetrievalScope } from "../../types/api";
import ChatInput from "./ChatInput";
import ChatMessage from "./ChatMessage";

interface ChatWindowProps {
  activeDocumentId: string | null;
  documents: DocumentRecord[];
  sessionDocuments: DocumentRecord[];
  retrievalScope: RetrievalScope;
}

const welcomeMessage: ChatMessageRecord = {
  id: "welcome",
  role: "assistant",
  content:
    "Hi. I am ready to answer questions from your indexed documents. Upload a PDF if you want to add new material, or ask directly if your PostgreSQL database already has documents.",
};

export default function ChatWindow({
  activeDocumentId,
  documents,
  sessionDocuments,
  retrievalScope,
}: ChatWindowProps) {
  const [messages, setMessages] = useState<ChatMessageRecord[]>([welcomeMessage]);
  const [isSending, setIsSending] = useState(false);
  const [isAnswerStreaming, setIsAnswerStreaming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const scrollRef = useRef<HTMLDivElement | null>(null);

  const activeDocument = documents.find((document) => document.id === activeDocumentId);

  useEffect(() => {
    scrollRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, isSending]);

  async function handleSubmit(message: string) {
    const userMessage: ChatMessageRecord = {
      id: crypto.randomUUID(),
      role: "user",
      content: message,
    };

    const assistantId = crypto.randomUUID();

    setMessages((current) => [...current, userMessage]);
    setIsSending(true);
    setIsAnswerStreaming(false);
    setError(null);

    const scope: ChatScopeOptions = activeDocumentId
      ? { documentId: activeDocumentId }
      : retrievalScope === "session"
        ? { documentIds: sessionDocuments.map((document) => document.id).filter(Boolean) }
        : {};

    const ensureAssistantMessage = () => {
      setIsAnswerStreaming(true);
      setMessages((current) =>
        current.some((item) => item.id === assistantId)
          ? current
          : [...current, { id: assistantId, role: "assistant" as const, content: "" }],
      );
    };

    let streamedAny = false;

    try {
      await streamChatMessage(message, scope, {
        onSources: (sources) => {
          ensureAssistantMessage();
          setMessages((current) =>
            current.map((item) =>
              item.id === assistantId ? { ...item, sources } : item,
            ),
          );
        },
        onDelta: (text) => {
          streamedAny = true;
          ensureAssistantMessage();
          setMessages((current) =>
            current.map((item) =>
              item.id === assistantId
                ? { ...item, content: item.content + text }
                : item,
            ),
          );
        },
      });
    } catch (streamError) {
      if (streamedAny) {
        setError("The answer stream was interrupted.");
      } else {
        // Nothing rendered yet — fall back to the non-streaming endpoint.
        setMessages((current) => current.filter((item) => item.id !== assistantId));

        try {
          const response = await sendChatMessage(message, scope);
          setMessages((current) => [
            ...current,
            {
              id: assistantId,
              role: "assistant",
              content: response.answer,
              sources: response.sources,
            },
          ]);
        } catch {
          setError(
            streamError instanceof Error
              ? streamError.message
              : "Could not get an answer from the backend.",
          );
        }
      }
    } finally {
      setIsSending(false);
      setIsAnswerStreaming(false);
    }
  }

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

        <div className="document-count">
          <FileText size={15} />
          <span>{documents.length} indexed</span>
        </div>
      </header>

      <div className="chat-thread">
        {messages.map((message) => (
          <ChatMessage key={message.id} message={message} />
        ))}

        {isSending && !isAnswerStreaming ? (
          <div className="message-row assistant">
            <div className="avatar assistant-avatar" />
            <div className="thinking-bubble">
              <span />
              <span />
              <span />
              <p>Searching your documents...</p>
            </div>
          </div>
        ) : null}

        {error ? <div className="chat-error">{error}</div> : null}
        <div ref={scrollRef} />
      </div>

      <ChatInput isSending={isSending} onSubmit={handleSubmit} />
    </div>
  );
}
