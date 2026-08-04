import { Bot, UserRound } from "lucide-react";
import ReactMarkdown from "react-markdown";

import type { ChatMessageRecord } from "../../types/api";

interface ChatMessageProps {
  message: ChatMessageRecord;
}

export default function ChatMessage({ message }: ChatMessageProps) {
  const isAssistant = message.role === "assistant";

  return (
    <article className={`message-row ${isAssistant ? "assistant" : "user"}`}>
      <div className={`avatar ${isAssistant ? "assistant-avatar" : "user-avatar"}`}>
        {isAssistant ? <Bot size={17} /> : <UserRound size={17} />}
      </div>

      <div className="message-stack">
        <span className="message-author">{isAssistant ? "KnowledgeHub AI" : "You"}</span>
        <div className={`message-bubble ${isAssistant ? "assistant-bubble" : "user-bubble"}`}>
          {isAssistant ? (
            <div className="markdown-body">
              <ReactMarkdown>{message.content}</ReactMarkdown>
            </div>
          ) : (
            <p>{message.content}</p>
          )}
        </div>

        {message.sources && message.sources.length > 0 ? (
          <div className="source-list">
            {message.sources.slice(0, 8).map((source) => (
              <span key={`${source.document_id}-${source.chunk_index}`}>
                Chunk {source.chunk_index} - {Math.round(source.similarity * 100)}%
              </span>
            ))}
          </div>
        ) : null}
      </div>
    </article>
  );
}
