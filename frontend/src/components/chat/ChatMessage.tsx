import { AlertTriangle, Check, ChevronDown, Copy, FileText, Scale, ShieldCheck, ThumbsDown, ThumbsUp } from "lucide-react";
import { Children, isValidElement, useState } from "react";
import type { ReactNode } from "react";
import type { Components } from "react-markdown";
import ReactMarkdown from "react-markdown";
import rehypeKatex from "rehype-katex";
import remarkMath from "remark-math";
import "katex/dist/katex.min.css";

import type { ChatMessageRecord, SourceRecord, Verification } from "../../types/api";
import { pageText, sourceName, uniqueSources } from "./sourceUtils";
import Thinking from "./Thinking";

/**
 * remark-math only parses $/$$ delimiters, but Gemini often emits the
 * \( ... \) and \[ ... \] LaTeX forms, so convert them before rendering.
 */
function normalizeMathDelimiters(content: string): string {
  return content
    .replace(/\\\[([\s\S]+?)\\\]/g, (_, expr: string) => `$$${expr}$$`)
    .replace(/\\\(([\s\S]+?)\\\)/g, (_, expr: string) => `$${expr}$`);
}

const NOTES_SHOWN = 4;

function firstText(children: ReactNode): string {
  for (const child of Children.toArray(children)) {
    if (typeof child === "string") return child;
    if (isValidElement<{ children?: ReactNode }>(child)) return firstText(child.props.children);
    return "";
  }
  return "";
}

/**
 * Quoted provisions read as the university's own words: a bordered extract
 * in the serif. A paragraph that opens with a dash under a quote is its
 * citation line.
 */
const markdownComponents: Components = {
  blockquote: ({ children }) => <blockquote className="provision">{children}</blockquote>,
  p: ({ children }) => {
    const text = firstText(children).trimStart();
    const isCitation = /^[—–]\s/.test(text);
    return <p className={isCitation ? "cite-line" : undefined}>{children}</p>;
  },
  table: ({ children }) => (
    <div className="table-wrap">
      <table>{children}</table>
    </div>
  ),
  a: ({ children, href }) => (
    <a href={href} rel="noreferrer" target="_blank">
      {children}
    </a>
  ),
};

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
        <p className="bubble">{message.content}</p>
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
      {isStreaming && !message.content ? (
        <Thinking text={pendingText ?? "Writing the answer..."} />
      ) : (
        <div className="markdown-body">
          <ReactMarkdown components={markdownComponents} rehypePlugins={[rehypeKatex]} remarkPlugins={[remarkMath]}>
            {normalizeMathDelimiters(message.content)}
          </ReactMarkdown>
        </div>
      )}

      {sources.length > 0 && !(isStreaming && !message.content) ? (
        <section aria-label="Sources" className="sources">
          <h3 className="sources-head">
            Sources <span>{sources.length}</span>
          </h3>
          <ol className="sources-list">
            {notes.map((source, index) => {
              const name = sourceName(source);
              const pages = pageText(source);

              return (
                <li key={`${source.document_id}-${source.chunk_index}`} style={{ animationDelay: `${index * 50}ms` }}>
                  <button
                    aria-label={`${name}${pages ? `, ${pages}` : ""}`}
                    className="source-chip"
                    title={`Open the passage in ${source.filename}`}
                    type="button"
                    onClick={() => onOpenSource?.(source)}
                  >
                    <span aria-hidden="true" className="source-num">
                      {index + 1}
                    </span>
                    <span className="source-text">
                      <span className="source-title">{name}</span>
                      <span className="source-meta">
                        <FileText aria-hidden="true" size={11} />
                        <span className="source-file">{source.filename}</span>
                        {pages ? <span className="source-page">{pages.replace(/^Pages? /, "p. ")}</span> : null}
                      </span>
                    </span>
                  </button>
                </li>
              );
            })}
            {sources.length > NOTES_SHOWN ? (
              <li>
                <button className="source-chip is-more" type="button" onClick={() => setAllNotes((value) => !value)}>
                  {allNotes ? "Show fewer" : `+${sources.length - NOTES_SHOWN} more`}
                </button>
              </li>
            ) : null}
          </ol>
        </section>
      ) : null}

      {showFooter ? (
        <div className="answer-foot">
          {message.serverId ? (
            <div className="answer-actions">
              <button
                aria-label="Copy answer"
                className={`icon-btn small ${copied ? "is-done" : ""}`}
                title={copied ? "Copied" : "Copy answer"}
                type="button"
                onClick={() => void copyAnswer()}
              >
                {copied ? <Check size={15} /> : <Copy size={15} />}
                <span aria-live="polite" className="sr-only">
                  {copied ? "Copied" : ""}
                </span>
              </button>
              <button
                aria-label="Helpful"
                aria-pressed={message.rating === 1}
                className="icon-btn small"
                title="Helpful"
                type="button"
                onClick={() => rate(1)}
              >
                <ThumbsUp size={15} />
              </button>
              <button
                aria-label="Not helpful"
                aria-pressed={message.rating === -1}
                className="icon-btn small is-negative"
                title="Not helpful"
                type="button"
                onClick={() => rate(-1)}
              >
                <ThumbsDown size={15} />
              </button>
            </div>
          ) : null}
          {message.verification ? <VerificationBadge verification={message.verification} /> : null}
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
          <button className="btn primary small" type="submit">
            Send
          </button>
        </form>
      ) : null}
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
