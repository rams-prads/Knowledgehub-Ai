import { Bot, FileText, UserRound } from "lucide-react";
import ReactMarkdown from "react-markdown";
import rehypeKatex from "rehype-katex";
import remarkMath from "remark-math";
import "katex/dist/katex.min.css";

import type { ChatMessageRecord, SourceRecord } from "../../types/api";

/**
 * remark-math only parses $/$$ delimiters, but Gemini often emits the
 * \( ... \) and \[ ... \] LaTeX forms — convert them before rendering.
 */
function normalizeMathDelimiters(content: string): string {
  return content
    .replace(/\\\[([\s\S]+?)\\\]/g, (_, expr: string) => `$$${expr}$$`)
    .replace(/\\\(([\s\S]+?)\\\)/g, (_, expr: string) => `$${expr}$`);
}

interface ChatMessageProps {
  message: ChatMessageRecord;
}

/**
 * Collapses the retrieved chunks into one entry per section, keeping the
 * best-scoring member — but widening the page range across every chunk in
 * the group. Without that union a section spanning pp. 11-14 would show a
 * bare "Page 12", disagreeing with the `Pages: 11-14` header the model was
 * actually given (see context_builder_service._render_run).
 */
function uniqueSources(sources: SourceRecord[]): SourceRecord[] {
  const bySection = new Map<string, SourceRecord>();

  for (const source of sources) {
    const key = `${source.document_id}::${source.section_title ?? source.chunk_index}`;
    const best = bySection.get(key);

    if (!best) {
      bySection.set(key, { ...source });
      continue;
    }

    const merged: SourceRecord =
      source.similarity > best.similarity ? { ...source } : best;

    merged.page_start = minPage(best.page_start, source.page_start);
    merged.page_end = maxPage(best.page_end, source.page_end);

    bySection.set(key, merged);
  }

  return [...bySection.values()].sort((a, b) => b.similarity - a.similarity);
}

function minPage(a?: number | null, b?: number | null): number | null {
  if (a == null) return b ?? null;
  if (b == null) return a;
  return Math.min(a, b);
}

function maxPage(a?: number | null, b?: number | null): number | null {
  if (a == null) return b ?? null;
  if (b == null) return a;
  return Math.max(a, b);
}

function sourceName(source: SourceRecord): string {
  return source.section_title || source.filename || source.document_id;
}

/** "Page 12" / "Pages 3–4", or null when the chunk carries no page data. */
function pageText(source: SourceRecord): string | null {
  if (source.page_start == null) {
    return null;
  }

  if (source.page_end != null && source.page_end !== source.page_start) {
    return `Pages ${source.page_start}–${source.page_end}`;
  }

  return `Page ${source.page_start}`;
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
              <ReactMarkdown
                rehypePlugins={[rehypeKatex]}
                remarkPlugins={[remarkMath]}
              >
                {normalizeMathDelimiters(message.content)}
              </ReactMarkdown>
            </div>
          ) : (
            <p>{message.content}</p>
          )}
        </div>

        {message.sources && message.sources.length > 0 ? (
          <div className="source-list">
            {uniqueSources(message.sources)
              .slice(0, 8)
              .map((source, index) => {
                const name = sourceName(source);
                const pages = pageText(source);

                return (
                  <span
                    className="source-pill"
                    key={`${source.document_id}-${source.chunk_index}`}
                    style={{ animationDelay: `${index * 45}ms` }}
                    title={[
                      ...new Set(
                        [source.filename, name, pages ?? "page unknown"].filter(
                          Boolean,
                        ),
                      ),
                    ].join(" · ")}
                  >
                    <FileText size={11} />
                    <span className="source-name">{name}</span>
                    {pages ? (
                      <span className="source-page">{pages}</span>
                    ) : null}
                  </span>
                );
              })}
          </div>
        ) : null}
      </div>
    </article>
  );
}
