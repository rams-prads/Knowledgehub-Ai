import {
  AlertCircle,
  BookOpen,
  Check,
  CheckCircle2,
  ExternalLink,
  FileText,
  ListTree,
  Loader2,
  Lock,
  MessageSquareText,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  Trash2,
  Upload,
} from "lucide-react";
import { useRef, useState } from "react";

import IpuLoader from "../common/IpuLoader";

import {
  deleteDocument,
  documentFileUrl,
  errorMessage,
  getOutline,
  reindexDocument,
  renameDocument,
  uploadDocuments,
} from "../../services/api";
import type { DocumentRecord, OutlineEntry } from "../../types/api";

const SUPPORTED = [".pdf", ".docx", ".txt", ".md"];

function isSupported(file: File): boolean {
  const name = file.name.toLowerCase();
  return SUPPORTED.some((extension) => name.endsWith(extension));
}

function formatSize(bytes?: number | null): string | null {
  if (!bytes) return null;
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

interface UploadPanelProps {
  /** False for signed-in viewers: they can read documents but not change them. */
  canManage?: boolean;
  documents: DocumentRecord[];
  activeDocumentId: string | null;
  onDocumentUploaded: (document: DocumentRecord) => void;
  onDocumentChanged: (document: DocumentRecord) => void;
  onDocumentDeleted: (id: string) => void;
  /** Limits the chat to one document (null for all of them). */
  onSelectDocument: (documentId: string | null) => void;
  /** Whether the server reads scanned pages (OCR). Off on Vercel. */
  ocrEnabled?: boolean;
}

export default function UploadPanel({
  canManage = true,
  documents,
  activeDocumentId,
  onDocumentUploaded,
  onDocumentChanged,
  onDocumentDeleted,
  onSelectDocument,
  ocrEnabled = true,
}: UploadPanelProps) {
  const [filter, setFilter] = useState("");
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  async function handleFiles(files: FileList | null) {
    const allFiles = Array.from(files ?? []);
    if (allFiles.length === 0) {
      return;
    }

    const accepted = allFiles.filter(isSupported);
    const rejected = allFiles.filter((file) => !isSupported(file));

    if (accepted.length === 0) {
      setError("Upload PDF, Word (.docx), .txt or .md files.");
      setSuccess(null);
      return;
    }

    setIsUploading(true);
    setError(null);
    setSuccess(null);

    try {
      const documents = await uploadDocuments(accepted);
      for (const document of documents) {
        onDocumentUploaded(document);
      }

      const duplicates = documents.filter((document) => document.duplicate);
      const added = documents.length - duplicates.length;
      const parts: string[] = [];

      if (added > 0) {
        // Hosts that index during the upload (serverless) answer with the
        // finished status; others are still indexing in the background.
        const fresh = documents.filter((document) => !document.duplicate);
        const failed = fresh.filter((document) => document.status === "failed");
        const working = fresh.filter((document) => document.status !== "failed");
        const finished = working.every((document) => document.status === "ready");
        const state = finished ? "uploaded and indexed." : "uploaded and indexing in the background.";

        if (working.length === 1) {
          parts.push(`${working[0].original_filename} ${state}`);
        } else if (working.length > 1) {
          parts.push(`${working.length} documents ${state}`);
        }

        if (failed.length > 0) {
          parts.push(`Could not index: ${failed.map((document) => document.original_filename).join(", ")}.`);
        }
      }

      if (duplicates.length > 0) {
        parts.push(
          `Already indexed, so not added again: ${duplicates.map((document) => document.original_filename).join(", ")}.`,
        );
      }

      setSuccess(parts.join(" "));

      if (rejected.length > 0) {
        setError(`Skipped (unsupported type): ${rejected.map((file) => file.name).join(", ")}`);
      }
    } catch (uploadError) {
      setError(errorMessage(uploadError, "Could not upload the documents."));
    } finally {
      setIsUploading(false);
      if (inputRef.current) {
        inputRef.current.value = "";
      }
    }
  }

  const ready = documents.filter((document) => document.status === "ready");
  const pages = ready.reduce((total, document) => total + (document.page_count ?? 0), 0);
  const sections = ready.reduce((total, document) => total + (document.chunk_count ?? 0), 0);
  const indexing = documents.filter((document) => document.status === "processing").length;

  const summary =
    documents.length === 0
      ? "Nothing indexed yet."
      : `${plural(ready.length, "document")} ready to search, with ${plural(pages, "page")} in ${plural(sections, "section")}.` +
        (indexing > 0 ? ` ${plural(indexing, "more is", "more are")} being indexed.` : "");

  const needle = filter.trim().toLowerCase();
  const shown = needle
    ? documents.filter((document) => document.original_filename.toLowerCase().includes(needle))
    : documents;

  const fileInput = (
    <input
      ref={inputRef}
      multiple
      className="sr-only"
      tabIndex={-1}
      type="file"
      accept=".pdf,.docx,.txt,.md,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,text/plain,text/markdown"
      onChange={(event) => void handleFiles(event.target.files)}
    />
  );

  return (
    <div className="library">
      <header className="library-head">
        <div className="library-title">
          <h1>Library</h1>
          <p>{summary} Answers come only from these documents.</p>
        </div>
        {canManage ? (
          <button className="btn primary" disabled={isUploading} type="button" onClick={() => inputRef.current?.click()}>
            {isUploading ? <Loader2 aria-hidden="true" className="spin" size={16} /> : <Plus aria-hidden="true" size={16} />}
            {isUploading ? "Uploading..." : "Add documents"}
          </button>
        ) : null}
      </header>

      {canManage ? (
        <div
          className={`intake ${isDragging ? "is-dragging" : ""} ${isUploading ? "is-busy" : ""}`}
          onDragEnter={(event) => {
            event.preventDefault();
            setIsDragging(true);
          }}
          onDragOver={(event) => {
            event.preventDefault();
            setIsDragging(true);
          }}
          onDragLeave={(event) => {
            if (!event.currentTarget.contains(event.relatedTarget as Node | null)) setIsDragging(false);
          }}
          onDrop={(event) => {
            event.preventDefault();
            setIsDragging(false);
            void handleFiles(event.dataTransfer.files);
          }}
        >
          {isUploading ? (
            <IpuLoader className="intake-loader" size="sm" />
          ) : (
            <span aria-hidden="true" className="intake-icon">
              <Upload size={18} />
            </span>
          )}
          <div className="intake-text">
            <strong>{isUploading ? "Reading and indexing..." : isDragging ? "Drop to add these files" : "Drag files here to add them"}</strong>
            <span>
              PDF, Word, .txt or .md.{" "}
              {ocrEnabled
                ? "Tables and scanned pages are read too."
                : "Use PDFs with selectable text; scanned pages are not read on this server."}{" "}
              The same file is never added twice.
            </span>
          </div>
          {fileInput}
        </div>
      ) : (
        <div className="intake is-readonly">
          <span aria-hidden="true" className="intake-icon">
            <Lock size={17} />
          </span>
          <div className="intake-text">
            <strong>Read-only access</strong>
            <span>
              You can search and ask about every document here. Only an administrator can add, rename or remove
              documents.
            </span>
          </div>
        </div>
      )}

      {error ? <StatusMessage tone="error" message={error} /> : null}
      {success ? <StatusMessage tone="success" message={success} /> : null}

      {documents.length === 0 ? (
        <div className="library-empty">
          <span aria-hidden="true" className="library-empty-icon">
            <BookOpen size={22} />
          </span>
          <strong>The library is empty</strong>
          <p>Add the rule books, statutes and ordinances. Each is read section by section and indexed for search.</p>
        </div>
      ) : (
        <section aria-label="Documents" className="doc-section">
          <div className="doc-toolbar">
            <h2>
              Documents <span>{documents.length}</span>
            </h2>
            {documents.length > 3 ? (
              <label className="doc-filter">
                <Search aria-hidden="true" size={14} />
                <span className="sr-only">Filter documents</span>
                <input
                  placeholder="Filter by name"
                  type="search"
                  value={filter}
                  onChange={(event) => setFilter(event.target.value)}
                />
              </label>
            ) : null}
          </div>

          {shown.length === 0 ? <p className="doc-none">No document name contains &ldquo;{filter}&rdquo;.</p> : null}

          <ul aria-label="Documents" className="doc-list">
            {shown.map((document) => (
              <DocumentCard
                canManage={canManage}
                document={document}
                isSelected={activeDocumentId === document.id}
                key={document.id}
                onChanged={onDocumentChanged}
                onDeleted={(id) => {
                  if (activeDocumentId === id) onSelectDocument(null);
                  onDocumentDeleted(id);
                }}
                onSelect={() => onSelectDocument(activeDocumentId === document.id ? null : document.id)}
              />
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function plural(count: number, one: string, many?: string): string {
  const shown = count.toLocaleString("en-IN");
  if (many) return `${shown} ${count === 1 ? one : many}`;
  return `${shown} ${one}${count === 1 ? "" : "s"}`;
}

interface StatusMessageProps {
  tone: "success" | "error";
  message: string;
}

function StatusMessage({ tone, message }: StatusMessageProps) {
  const isError = tone === "error";

  return (
    <p className={`status-line ${isError ? "is-error" : "is-success"}`} role={isError ? "alert" : "status"}>
      {isError ? <AlertCircle aria-hidden="true" size={16} /> : <CheckCircle2 aria-hidden="true" size={16} />}
      <span>{message}</span>
    </p>
  );
}

interface DocumentCardProps {
  canManage: boolean;
  document: DocumentRecord;
  isSelected: boolean;
  onSelect: () => void;
  onChanged: (document: DocumentRecord) => void;
  onDeleted: (id: string) => void;
}

function DocumentCard({ canManage, document, isSelected, onSelect, onChanged, onDeleted }: DocumentCardProps) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [renaming, setRenaming] = useState(false);
  const [name, setName] = useState(document.original_filename);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [outline, setOutline] = useState<OutlineEntry[] | null>(null);
  const [showOutline, setShowOutline] = useState(false);

  const isReady = document.status === "ready" || document.status === "uploaded";
  const isProcessing = document.status === "processing";
  const isFailed = document.status === "failed";
  const extension = (document.file_type ?? document.original_filename.split(".").pop() ?? "").toLowerCase();
  const isPdf = extension === "pdf";
  const typeName = (extension || "file").slice(0, 4).toUpperCase();

  async function act(action: () => Promise<void>) {
    setBusy(true);
    setProblem(null);
    try {
      await action();
    } catch (actionError) {
      setProblem(errorMessage(actionError, "That did not work."));
    } finally {
      setBusy(false);
    }
  }

  const details = [
    document.file_type?.toUpperCase(),
    document.page_count ? `${document.page_count} pages` : null,
    document.chunk_count ? `${document.chunk_count} sections` : null,
    formatSize(document.file_size),
  ].filter(Boolean);

  const state = isProcessing ? "is-processing" : isFailed ? "is-failed" : "is-ready";

  return (
    <li className={`doc ${state} ${isSelected ? "is-selected" : ""}`}>
      <span aria-hidden="true" className={`doc-icon is-${typeName.toLowerCase()}`}>
        {isProcessing ? (
          <IpuLoader size="xs" />
        ) : isFailed ? (
          <AlertCircle size={17} />
        ) : (
          <>
            <FileText size={17} />
            <span className="doc-type">{typeName}</span>
          </>
        )}
      </span>

      <div className="doc-main">
        {renaming ? (
          <form
            className="doc-rename"
            onSubmit={(event) => {
              event.preventDefault();
              void act(async () => {
                onChanged(await renameDocument(document.id, name.trim()));
                setRenaming(false);
              });
            }}
          >
            <label className="sr-only" htmlFor={`name-${document.id}`}>
              New name
            </label>
            <input
              autoFocus
              id={`name-${document.id}`}
              maxLength={255}
              value={name}
              onChange={(event) => setName(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Escape") setRenaming(false);
              }}
            />
            <button className="btn primary small" disabled={busy || !name.trim()} type="submit">
              Save
            </button>
            <button className="btn ghost small" type="button" onClick={() => setRenaming(false)}>
              Cancel
            </button>
          </form>
        ) : (
          <strong className="doc-name" title={document.original_filename}>
            {document.original_filename}
          </strong>
        )}
        <span className="doc-meta">
          {isProcessing ? indexingProgress(document) : isFailed ? "Indexing failed" : details.join(", ") || document.status}
        </span>

        {isFailed && document.error_message ? <p className="doc-note is-bad">{document.error_message}</p> : null}
        {document.warnings ? <p className="doc-note is-warn">{document.warnings}</p> : null}
        {problem ? <p className="doc-note is-bad">{problem}</p> : null}

        {confirmDelete ? (
          <div className="doc-confirm" role="group" aria-label="Confirm delete">
            <span>Delete this document and its index? This cannot be undone.</span>
            <button
              className="danger"
              disabled={busy}
              type="button"
              onClick={() =>
                void act(async () => {
                  await deleteDocument(document.id);
                  onDeleted(document.id);
                })
              }
            >
              Delete
            </button>
            <button className="btn ghost small" type="button" onClick={() => setConfirmDelete(false)}>
              Keep
            </button>
          </div>
        ) : null}
      </div>

      <div className="doc-side">
        {isReady ? (
          <button
            aria-label={isSelected ? "Asking this only" : "Ask about this"}
            aria-pressed={isSelected}
            className={`btn small ${isSelected ? "is-on" : "ghost"}`}
            title={isSelected ? "Search every document again" : "Ask questions about this document only"}
            type="button"
            onClick={onSelect}
          >
            {isSelected ? <Check aria-hidden="true" size={14} /> : <MessageSquareText aria-hidden="true" size={14} />}
            <span className="hide-narrow">{isSelected ? "Asking this only" : "Ask about this"}</span>
          </button>
        ) : null}

        {confirmDelete ? null : (
          <div className="doc-tools">
            <a
              aria-label="Open the original file"
              className="icon-btn"
              href={documentFileUrl(document.id)}
              rel="noreferrer"
              target="_blank"
              title="Open the original file"
            >
              <ExternalLink size={15} />
            </a>
            {isReady ? (
              <button
                aria-label="Contents"
                aria-pressed={showOutline}
                className="icon-btn"
                title="Contents"
                type="button"
                onClick={() => {
                  setShowOutline((value) => !value);
                  if (outline === null) {
                    void act(async () => setOutline(await getOutline(document.id)));
                  }
                }}
              >
                <ListTree size={15} />
              </button>
            ) : null}
            {canManage ? (
              <>
                <button
                  aria-label="Rename"
                  className="icon-btn"
                  disabled={busy}
                  title="Rename"
                  type="button"
                  onClick={() => setRenaming(true)}
                >
                  <Pencil size={15} />
                </button>
                <button
                  aria-label="Index again"
                  className="icon-btn"
                  disabled={busy || isProcessing}
                  title="Index again (after a software update, or if it failed)"
                  type="button"
                  onClick={() => void act(async () => onChanged(await reindexDocument(document.id)))}
                >
                  <RefreshCw size={15} />
                </button>
                <button
                  aria-label="Delete"
                  className="icon-btn is-negative"
                  disabled={busy || isProcessing}
                  title="Delete"
                  type="button"
                  onClick={() => setConfirmDelete(true)}
                >
                  <Trash2 size={15} />
                </button>
              </>
            ) : null}
          </div>
        )}
      </div>

      {showOutline && outline ? (
        <ol aria-label={`Contents of ${document.original_filename}`} className="doc-outline">
          {outline.length === 0 ? <li className="doc-outline-none">No section headings were found.</li> : null}
          {outline.map((entry) => (
            <li key={entry.chunk_index}>
              {isPdf && entry.page_index ? (
                <a href={documentFileUrl(document.id, entry.page_index)} rel="noreferrer" target="_blank">
                  {entry.section_title}
                </a>
              ) : (
                <span>{entry.section_title}</span>
              )}
              {entry.page_start != null ? <em>p. {entry.page_start}</em> : null}
            </li>
          ))}
        </ol>
      ) : null}
    </li>
  );
}

function indexingProgress(document: DocumentRecord): string {
  const total = document.chunk_count ?? 0;
  const done = document.indexed_count ?? 0;
  const scanned = document.scanned_pages ?? 0;
  if (total === 0 && scanned > 0) {
    const read = Math.min(document.pages_read ?? 0, scanned);
    return `Reading scanned pages: ${read} of ${scanned} done. Each page takes several seconds; keep this page open.`;
  }
  if (total > 0) {
    return `Indexing now: ${done.toLocaleString()} of ${total.toLocaleString()} sections done. A long book takes a few minutes; keep this page open.`;
  }
  return "Reading the file. A long book takes a few minutes; keep this page open.";
}
