import {
  AlertTriangle,
  Bot,
  Copy,
  FileText,
  Scale,
  ShieldCheck,
  ThumbsDown,
  ThumbsUp,
  UserRound,
} from "lucide-react";
import { useState } from "react";
import ReactMarkdown from "react-markdown";
import rehypeKatex from "rehype-katex";
import remarkMath from "remark-math";
import "katex/dist/katex.min.css";

import type { ChatMessageRecord, SourceRecord, Verification } from "../../types/api";
import { pageText, sourceName, uniqueSources } from "./sourceUtils";

/**
 * remark-math only parses $/$$ delimiters, but Gemini often emits the
 * \( ... \) and \[ ... \] LaTeX forms, so convert them before rendering.
 */
function normalizeMathDelimiters(content: string): string {
  return content
    .replace(/\\\[([\s\S]+?)\\\]/g, (_, expr: string) => `$$${expr}$$`)
    .replace(/\\\(([\s\S]+?)\\\)/g, (_, expr: string) => `$${expr}$`);
}

interface ChatMessageProps {
  message: ChatMessageRecord;
  isStreaming?: boolean;
  onOpenSource?: (source: SourceRecord) => void;
  onRate?: (message: ChatMessageRecord, rating: -1 | 0 | 1, comment?: string) => void;
}

export default function ChatMessage({ message, isStreaming = false, onOpenSource, onRate }: ChatMessageProps) {
  const isAssistant = message.role === "assistant";
  const [copied, setCopied] = useState(false);
  const [askingWhy, setAskingWhy] = useState(false);
  const [comment, setComment] = useState("");

  async function copyAnswer() {
    try {
      await navigator.clipboard.writeText(message.content);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      // Clipboard blocked; nothing to do.
    }
  }

  function rate(rating: -1 | 1) {
    if (!onRate) return;

    if (message.rating === rating) {
      onRate(message, 0);
      setAskingWhy(false);
      return;
    }

    onRate(message, rating);
    setAskingWhy(rating === -1);
  }

  const sources = message.sources ? uniqueSources(message.sources) : [];

  return (
    <article className={`message-row ${isAssistant ? "assistant" : "user"}`}>
      <div className={`avatar ${isAssistant ? "assistant-avatar" : "user-avatar"}`}>
        {isAssistant ? <Bot size={17} /> : <UserRound size={17} />}
      </div>

      <div className="message-stack">
        <span className="message-author">
          {isAssistant ? "KnowledgeHub AI" : "You"}
          {message.mode === "dispute" ? (
            <span className="mode-tag">
              <Scale size={11} />
              Dispute analysis
            </span>
          ) : null}
        </span>
        <div className={`message-bubble ${isAssistant ? "assistant-bubble" : "user-bubble"}`}>
          {isAssistant ? (
            <div className="markdown-body">
              <ReactMarkdown rehypePlugins={[rehypeKatex]} remarkPlugins={[remarkMath]}>
                {normalizeMathDelimiters(message.content)}
              </ReactMarkdown>
            </div>
          ) : (
            <p>{message.content}</p>
          )}
        </div>

        {isAssistant && message.verification && !isStreaming ? (
          <VerificationBadge verification={message.verification} />
        ) : null}

        {sources.length > 0 ? (
          <div className="source-list">
            {sources.slice(0, 8).map((source, index) => {
              const name = sourceName(source);
              const pages = pageText(source);

              return (
                <button
                  className="source-pill"
                  key={`${source.document_id}-${source.chunk_index}`}
                  style={{ animationDelay: `${index * 45}ms` }}
                  title={`Open: ${[...new Set([source.filename, name, pages ?? "page unknown"].filter(Boolean))].join(" · ")}`}
                  type="button"
                  onClick={() => onOpenSource?.(source)}
                >
                  <FileText size={11} />
                  <span className="source-name">{name}</span>
                  {pages ? <span className="source-page">{pages}</span> : null}
                </button>
              );
            })}
          </div>
        ) : null}

        {isAssistant && message.serverId && !isStreaming ? (
          <div className="message-actions">
            <button
              aria-label="Helpful"
              aria-pressed={message.rating === 1}
              className={message.rating === 1 ? "is-active" : ""}
              title="Helpful"
              type="button"
              onClick={() => rate(1)}
            >
              <ThumbsUp size={14} />
            </button>
            <button
              aria-label="Not helpful"
              aria-pressed={message.rating === -1}
              className={message.rating === -1 ? "is-active is-negative" : ""}
              title="Not helpful"
              type="button"
              onClick={() => rate(-1)}
            >
              <ThumbsDown size={14} />
            </button>
            <button aria-label="Copy answer" title="Copy answer" type="button" onClick={() => void copyAnswer()}>
              <Copy size={14} />
              {copied ? <span>Copied</span> : null}
            </button>
          </div>
        ) : null}

        {askingWhy ? (
          <form
            className="feedback-form"
            onSubmit={(event) => {
              event.preventDefault();
              onRate?.(message, -1, comment);
              setAskingWhy(false);
              setComment("");
            }}
          >
            <input
              autoFocus
              maxLength={2000}
              placeholder="What was wrong? (optional)"
              value={comment}
              onChange={(event) => setComment(event.target.value)}
            />
            <button type="submit">Send</button>
          </form>
        ) : null}
      </div>
    </article>
  );
}

function VerificationBadge({ verification }: { verification: Verification }) {
  const [open, setOpen] = useState(false);

  if (verification.quotes_total === 0 && verification.ungrounded_pages.length === 0) {
    return null;
  }

  const allGood = verification.status === "verified";
  const label =
    verification.quotes_total > 0
      ? `${verification.quotes_verified} of ${verification.quotes_total} quote${verification.quotes_total === 1 ? "" : "s"} found word for word in the documents`
      : "Quotes checked";

  return (
    <div className={`verification ${allGood ? "is-verified" : "is-warning"}`}>
      <button type="button" onClick={() => setOpen((value) => !value)}>
        {allGood ? <ShieldCheck size={14} /> : <AlertTriangle size={14} />}
        <span>{label}</span>
        {verification.ungrounded_pages.length > 0 ? (
          <span>
            {" "}
            · page{verification.ungrounded_pages.length === 1 ? "" : "s"} {verification.ungrounded_pages.join(", ")} not
            among the sources
          </span>
        ) : null}
      </button>

      {open ? (
        <ul>
          {verification.quotes.map((quote, index) => (
            <li className={`quote-${quote.status}`} key={index}>
              <strong>
                {quote.status === "verified"
                  ? "Found"
                  : quote.status === "partial"
                    ? "Partly found"
                    : "Not found"}
              </strong>
              <span>“{quote.text}”</span>
              {quote.section_title ? (
                <em>
                  {quote.section_title}
                  {quote.page_start != null ? `, p. ${quote.page_start}` : ""}
                </em>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
