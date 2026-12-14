import { AlertTriangle, Check, ChevronDown, Copy, Scale, ShieldCheck, ThumbsDown, ThumbsUp } from "lucide-react";
import { useState } from "react";
import ReactMarkdown from "react-markdown";
import rehypeKatex from "rehype-katex";
import remarkMath from "remark-math";
import "katex/dist/katex.min.css";

import type { ChatMessageRecord, SourceRecord, Verification } from "../../types/api";
import { pageText, sourceExcerpt, sourceName, uniqueSources } from "./sourceUtils";

/**
 * remark-math only parses $/$$ delimiters, but Gemini often emits the
 * \( ... \) and \[ ... \] LaTeX forms, so convert them before rendering.
 */
function normalizeMathDelimiters(content: string): string {
  return content
    .replace(/\\\[([\s\S]+?)\\\]/g, (_, expr: string) => `$$${expr}$$`)
    .replace(/\\\(([\s\S]+?)\\\)/g, (_, expr: string) => `$${expr}$`);
}

const NOTES_SHOWN = 5;

interface ChatMessageProps {
  message: ChatMessageRecord;
  isStreaming?: boolean;
  pendingText?: string;
  onOpenSource?: (source: SourceRecord) => void;
  onRate?: (message: ChatMessageRecord, rating: -1 | 0 | 1, comment?: string) => void;
}

export default function ChatMessage({
  message,
  isStreaming = false,
  pendingText,
  onOpenSource,
  onRate,
}: ChatMessageProps) {
  if (message.role === "user") {
    return (
      <div className="question">
        {message.mode === "dispute" ? (
          <span className="mode-tag">
            <Scale aria-hidden="true" size={12} />
            Dispute analysis
          </span>
        ) : null}
        <p>{message.content}</p>
      </div>
    );
  }

  return (
    <Answer
      isStreaming={isStreaming}
      message={message}
      pendingText={pendingText}
      onOpenSource={onOpenSource}
      onRate={onRate}
    />
  );
}

function Answer({ message, isStreaming = false, pendingText, onOpenSource, onRate }: ChatMessageProps) {
  const [copied, setCopied] = useState(false);
  const [askingWhy, setAskingWhy] = useState(false);
  const [comment, setComment] = useState("");
  const [allNotes, setAllNotes] = useState(false);

  async function copyAnswer() {
    try {
      await navigator.clipboard.writeText(message.content);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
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
  const notes = allNotes ? sources : sources.slice(0, NOTES_SHOWN);
  const showFooter = !isStreaming && (message.verification || message.serverId);

  return (
    <article aria-busy={isStreaming || undefined} className={`answer ${isStreaming ? "is-streaming" : ""}`}>
      <div className="answer-body">
        {isStreaming && !message.content ? (
          <div className="pending" role="status">
            <span aria-hidden="true" className="pending-bar" />
            <p>{pendingText ?? "Writing the answer..."}</p>
          </div>
        ) : (
          <div className="markdown-body">
            <ReactMarkdown rehypePlugins={[rehypeKatex]} remarkPlugins={[remarkMath]}>
              {normalizeMathDelimiters(message.content)}
            </ReactMarkdown>
          </div>
        )}

        {showFooter ? (
          <div className="answer-foot">
            {message.verification ? <VerificationBadge verification={message.verification} /> : <span />}

            {message.serverId ? (
              <div className="answer-actions">
                <button
                  aria-label="Helpful"
                  aria-pressed={message.rating === 1}
                  className="icon-btn"
                  title="Helpful"
                  type="button"
                  onClick={() => rate(1)}
                >
                  <ThumbsUp size={15} />
                </button>
                <button
                  aria-label="Not helpful"
                  aria-pressed={message.rating === -1}
                  className="icon-btn is-negative"
                  title="Not helpful"
                  type="button"
                  onClick={() => rate(-1)}
                >
                  <ThumbsDown size={15} />
                </button>
                <button
                  aria-label="Copy answer"
                  className={`icon-btn ${copied ? "is-done" : ""}`}
                  title="Copy answer"
                  type="button"
                  onClick={() => void copyAnswer()}
                >
                  {copied ? <Check size={15} /> : <Copy size={15} />}
                  <span aria-live="polite" className="copied">
                    {copied ? "Copied" : ""}
                  </span>
                </button>
              </div>
            ) : null}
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
            <label className="sr-only" htmlFor={`why-${message.id}`}>
              What was wrong with this answer
            </label>
            <input
              autoFocus
              id={`why-${message.id}`}
              maxLength={2000}
              placeholder="What was wrong? (optional)"
              value={comment}
              onChange={(event) => setComment(event.target.value)}
            />
            <button className="btn" type="submit">
              Send
            </button>
          </form>
        ) : null}
      </div>

      {sources.length > 0 ? (
        <aside aria-label="Sources" className="notes">
          <h3 className="notes-head">
            Sources <span>{sources.length}</span>
          </h3>
          <ol>
            {notes.map((source, index) => {
              const name = sourceName(source);
              const pages = pageText(source);
              const excerpt = sourceExcerpt(source);

              return (
                <li key={`${source.document_id}-${source.chunk_index}`} style={{ animationDelay: `${index * 70}ms` }}>
                  <button
                    aria-label={`${name}${pages ? `, ${pages}` : ""}`}
                    className="note"
                    title={`Open the passage in ${source.filename}`}
                    type="button"
                    onClick={() => onOpenSource?.(source)}
                  >
                    <span className="note-page">{pages ? pages.replace(/^Pages? /, "p. ") : "n.p."}</span>
                    <span className="note-body">
                      <span className="note-title">{name}</span>
                      {excerpt ? <span className="note-excerpt">{excerpt}</span> : null}
                      <span className="note-file">{source.filename}</span>
                    </span>
                  </button>
                </li>
              );
            })}
          </ol>
          {sources.length > NOTES_SHOWN ? (
            <button className="notes-more" type="button" onClick={() => setAllNotes((value) => !value)}>
              {allNotes ? "Show fewer" : `Show ${sources.length - NOTES_SHOWN} more`}
            </button>
          ) : null}
        </aside>
      ) : null}
    </article>
  );
}

function VerificationBadge({ verification }: { verification: Verification }) {
  const [open, setOpen] = useState(false);

  if (verification.quotes_total === 0 && verification.ungrounded_pages.length === 0) {
    return <span />;
  }

  const allGood = verification.status === "verified";
  const label =
    verification.quotes_total > 0
      ? `${verification.quotes_verified} of ${verification.quotes_total} quote${verification.quotes_total === 1 ? "" : "s"} found word for word in the documents`
      : "Quotes checked";
  const strayPages =
    verification.ungrounded_pages.length > 0
      ? `Page${verification.ungrounded_pages.length === 1 ? "" : "s"} ${verification.ungrounded_pages.join(", ")} not among the sources`
      : null;

  return (
    <div className={`check ${allGood ? "is-ok" : "is-warn"}`}>
      <button aria-expanded={open} type="button" onClick={() => setOpen((value) => !value)}>
        {allGood ? <ShieldCheck aria-hidden="true" size={15} /> : <AlertTriangle aria-hidden="true" size={15} />}
        <span>{label}</span>
        <ChevronDown aria-hidden="true" className="check-chevron" size={14} />
      </button>
      {strayPages ? <p className="check-extra">{strayPages}</p> : null}

      {open ? (
        <ul>
          {verification.quotes.map((quote, index) => (
            <li className={`is-${quote.status}`} key={index}>
              <strong>
                {quote.status === "verified" ? "Found" : quote.status === "partial" ? "Partly found" : "Not found"}
              </strong>
              <q>{quote.text}</q>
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
