import { ChevronDown, ChevronUp, ExternalLink, FileText, X } from "lucide-react";
import { useEffect, useState } from "react";

import { documentFileUrl, getChunks } from "../../services/api";
import type { ChunkRecord, SourceRecord } from "../../types/api";
import { pageText } from "./sourceUtils";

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

  const chunks =
    loaded?.key === sourceKey
      ? loaded.chunks
      : source.text
        ? [{ chunk_index: source.chunk_index, text: source.text }]
        : [];

  return (
    <div className="viewer-backdrop" role="presentation" onClick={onClose}>
      <aside
        aria-label="Source"
        aria-modal="true"
        className="viewer-drawer"
        role="dialog"
        onClick={(event) => event.stopPropagation()}
      >
        <header className="viewer-header">
          <div className="viewer-title">
            <FileText size={18} />
            <div>
              <h3>{source.section_title || "Untitled passage"}</h3>
              <p>
                {source.filename}
                {pages ? ` · ${pages}` : ""}
              </p>
            </div>
          </div>

          <div className="viewer-actions">
            <a
              className="viewer-link"
              href={documentFileUrl(source.document_id, pdf ? source.page_index : null)}
              rel="noreferrer"
              target="_blank"
            >
              <ExternalLink size={15} />
              Open file
            </a>
            <button aria-label="Close" className="icon-button" type="button" onClick={onClose}>
              <X size={18} />
            </button>
          </div>
        </header>

        <section className="viewer-passages">
          <h4>Passage</h4>
          {failed && chunks.length === 0 ? (
            <p className="viewer-muted">The passage could not be loaded.</p>
          ) : null}
          {chunks.map((chunk) => (
            <div
              className={`viewer-passage ${chunk.chunk_index === source.chunk_index ? "is-cited" : "is-context"}`}
              key={chunk.chunk_index}
            >
              {chunk.chunk_index === source.chunk_index ? null : (
                <span className="viewer-context-label">
                  {chunk.chunk_index < source.chunk_index ? "Before" : "After"}
                </span>
              )}
              <p>{chunk.text}</p>
            </div>
          ))}
        </section>

        {pdf ? (
          <section className="viewer-page">
            <button className="viewer-toggle" type="button" onClick={() => setShowPage((value) => !value)}>
              {showPage ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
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
      </aside>
    </div>
  );
}
