import { ChevronDown, ChevronUp, ExternalLink, FileText, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import IpuLoader from "../common/IpuLoader";

import { documentFileUrl, getChunks } from "../../services/api";
import type { ChunkRecord, SourceRecord } from "../../types/api";
import { pageText, reflow } from "./sourceUtils";

interface SourceViewerProps {
  source: SourceRecord;
  onClose: () => void;
}

const CONTEXT_CHUNKS = 1;

function isPdf(filename: string): boolean {
  return filename.toLowerCase().endsWith(".pdf");
}

/**
 * Shows where a citation comes from: the passage itself with the text
 * around it, and for PDFs the original page, so the reader can check the
 * answer against the source without leaving the chat.
 */
export default function SourceViewer({ source, onClose }: SourceViewerProps) {
  const [loaded, setLoaded] = useState<{ key: string; chunks: ChunkRecord[] } | null>(null);
  const [showPage, setShowPage] = useState(isPdf(source.filename));
  const [failed, setFailed] = useState(false);
  const citedRef = useRef<HTMLDivElement | null>(null);

  const sourceKey = `${source.document_id}:${source.chunk_index}`;
  const pdf = isPdf(source.filename);
  const pages = pageText(source);

  useEffect(() => {
    let cancelled = false;

    getChunks(source.document_id, source.chunk_index - CONTEXT_CHUNKS, CONTEXT_CHUNKS * 2 + 1)
      .then((chunks) => {
        if (!cancelled) {
          setLoaded({ key: sourceKey, chunks });
          setFailed(false);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setFailed(true);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [source.document_id, source.chunk_index, sourceKey]);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        onClose();
      }
    }

    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  // The text before the citation loads above it; bring the cited passage
  // itself to the top so the reader does not land on the wrong clause.
  const loadedKey = loaded?.key;
  useEffect(() => {
    if (loadedKey === sourceKey) {
      citedRef.current?.scrollIntoView({ block: "start" });
    }
  }, [loadedKey, sourceKey]);

  const chunks =
    loaded?.key === sourceKey
      ? loaded.chunks
      : source.text
        ? [{ chunk_index: source.chunk_index, text: source.text }]
        : [];

  return (
    <>
      <div aria-hidden="true" className="viewer-scrim" onClick={onClose} />
      <aside aria-label="Source" className="viewer" role="dialog">
        <header className="viewer-head">
          <p className="viewer-file">
            <FileText aria-hidden="true" size={14} />
            <span className="viewer-filename">{source.filename}</span>
            {pages ? <span className="viewer-pages">{pages}</span> : null}
          </p>
          <div className="viewer-actions">
            <a
              aria-label="Open file"
              className="icon-btn"
              href={documentFileUrl(source.document_id, pdf ? source.page_index : null)}
              rel="noreferrer"
              target="_blank"
              title="Open the file in a new tab"
            >
              <ExternalLink size={16} />
            </a>
            <button aria-label="Close" autoFocus className="icon-btn" title="Close (Esc)" type="button" onClick={onClose}>
              <X size={18} />
            </button>
          </div>
        </header>

        <div className="viewer-scroll">
          <h2 className="viewer-title">{source.section_title || "Untitled passage"}</h2>

          <section aria-label="Passage" className="viewer-text">
            {failed && chunks.length === 0 ? <p className="viewer-muted">The passage could not be loaded.</p> : null}
            {loaded?.key !== sourceKey && !failed ? (
              <p className="viewer-muted viewer-loading" role="status">
                <IpuLoader size="sm" />
                <span className="shimmer">Loading the text around it...</span>
              </p>
            ) : null}
            {chunks.map((chunk) => {
              const cited = chunk.chunk_index === source.chunk_index;
              return (
                <div
                  className={`viewer-passage ${cited ? "is-cited" : "is-context"}`}
                  key={chunk.chunk_index}
                  ref={cited ? citedRef : undefined}
                >
                  <span className="viewer-label">
                    {cited ? "Cited passage" : chunk.chunk_index < source.chunk_index ? "Before" : "After"}
                  </span>
                  {reflow(chunk.text).map((paragraph, index) => (
                    <p key={index}>{paragraph}</p>
                  ))}
                </div>
              );
            })}
          </section>

          {pdf ? (
            <section className="viewer-page">
              <button aria-expanded={showPage} className="viewer-toggle" type="button" onClick={() => setShowPage((value) => !value)}>
                {showPage ? <ChevronUp aria-hidden="true" size={16} /> : <ChevronDown aria-hidden="true" size={16} />}
                {showPage ? "Hide the original page" : "Show the original page"}
              </button>
              {showPage ? (
                <iframe
                  key={sourceKey}
                  src={documentFileUrl(source.document_id, source.page_index)}
                  title={`${source.filename}${pages ? `, ${pages}` : ""}`}
                />
              ) : null}
            </section>
          ) : null}
        </div>
      </aside>
    </>
  );
}
