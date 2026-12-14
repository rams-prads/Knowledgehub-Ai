import {
  AlertCircle,
  CheckCircle2,
  Database,
  ExternalLink,
  FileCheck2,
  FileText,
  FolderOpen,
  ListTree,
  Loader2,
  Pencil,
  RefreshCw,
  Trash2,
  Upload,
} from "lucide-react";
import { useRef, useState } from "react";

import {
  deleteDocument,
  documentFileUrl,
  errorMessage,
  getOutline,
  reindexDocument,
  renameDocument,
  uploadDocuments,
} from "../../services/api";
import type { DocumentRecord, OutlineEntry, RetrievalScope } from "../../types/api";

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
  sessionDocuments: DocumentRecord[];
  activeDocumentId: string | null;
  retrievalScope: RetrievalScope;
  onDocumentUploaded: (document: DocumentRecord) => void;
  onDocumentChanged: (document: DocumentRecord) => void;
  onDocumentDeleted: (id: string) => void;
  onSelectDocument: (documentId: string | null) => void;
  onScopeChange: (scope: RetrievalScope) => void;
}

export default function UploadPanel({
  canManage = true,
  documents,
  sessionDocuments,
  activeDocumentId,
  retrievalScope,
  onDocumentUploaded,
  onDocumentChanged,
  onDocumentDeleted,
  onSelectDocument,
  onScopeChange,
}: UploadPanelProps) {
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
        parts.push(
          added === 1
            ? `${documents.find((document) => !document.duplicate)?.original_filename} uploaded and indexing in the background.`
            : `${added} documents uploaded and indexing in the background.`,
        );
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

  return (
    <div className="upload-layout">
      <section className="upload-panel">
        <header className="panel-heading">
          <span>Document intake</span>
          <h3>Upload your documents</h3>
          <p>
            Add the rule books, statutes and ordinances. KnowledgeHub reads them
            section by section, including tables and scanned pages, and indexes
            them for search.
          </p>
        </header>

        <div className="upload-content">
          {canManage ? (
            <div
              className={`drop-zone ${isDragging ? "is-dragging" : ""}`}
              onDragEnter={(event) => {
                event.preventDefault();
                setIsDragging(true);
              }}
              onDragOver={(event) => {
                event.preventDefault();
                setIsDragging(true);
              }}
              onDragLeave={() => setIsDragging(false)}
              onDrop={(event) => {
                event.preventDefault();
                setIsDragging(false);
                void handleFiles(event.dataTransfer.files);
              }}
            >
              <div className="drop-icon">
                {isUploading ? <Loader2 className="spin" size={34} /> : <Upload size={34} />}
              </div>

              <h4>{isUploading ? "Uploading..." : "Drop files here"}</h4>
              <p>
                Drag one or more files into this window or choose them from your
                computer. PDF, Word (.docx), .txt and .md are supported; the same
                file is never indexed twice.
              </p>

              <input
                ref={inputRef}
                multiple
                type="file"
                accept=".pdf,.docx,.txt,.md,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,text/plain,text/markdown"
                onChange={(event) => void handleFiles(event.target.files)}
              />

              <button disabled={isUploading} type="button" onClick={() => inputRef.current?.click()}>
                <FileText size={17} />
                Choose files
              </button>
            </div>
          ) : (
            <div className="drop-zone is-readonly">
              <div className="drop-icon">
                <FileText size={34} />
              </div>
              <h4>Read-only access</h4>
              <p>
                You can search and ask questions about every document listed here. Only an
                administrator can add, rename or remove documents.
              </p>
            </div>
          )}

          {error ? <StatusMessage tone="error" message={error} /> : null}
          {success ? <StatusMessage tone="success" message={success} /> : null}

          <div className="process-grid">
            <ProcessStep title="1. Read" text="Text, tables and scanned pages, split at each section heading." />
            <ProcessStep title="2. Index" text="Meaning-based and exact-word search over every section." />
            <ProcessStep title="3. Answer" text="Quoted provisions with section and page, checked against the source." />
          </div>
        </div>
      </section>

      <aside className="documents-panel">
        <div className="scope-section">
          <h3>Chat scope</h3>
          <p>Choose what the assistant searches when answering.</p>

          <div className="scope-toggle" role="radiogroup" aria-label="Chat retrieval scope">
            <button
              aria-checked={retrievalScope === "session"}
              className={retrievalScope === "session" ? "is-selected" : ""}
              role="radio"
              type="button"
              onClick={() => onScopeChange("session")}
            >
              <FolderOpen size={18} />
              <span className="scope-name">Uploaded files only</span>
              <span className="scope-hint">
                Just the {sessionDocuments.length} document
                {sessionDocuments.length === 1 ? "" : "s"} uploaded from this browser
              </span>
            </button>

            <button
              aria-checked={retrievalScope === "database"}
              className={retrievalScope === "database" ? "is-selected" : ""}
              role="radio"
              type="button"
              onClick={() => onScopeChange("database")}
            >
              <Database size={18} />
              <span className="scope-name">Whole database</span>
              <span className="scope-hint">
                Every document indexed in PostgreSQL, including older uploads
              </span>
            </button>
          </div>
        </div>

        <div className="documents-header">
          <div>
            <h3>Documents</h3>
            <p>Everything indexed in PostgreSQL. Optionally narrow chat to one file.</p>
          </div>

          <button
            className={activeDocumentId === null ? "is-selected" : ""}
            type="button"
            onClick={() => onSelectDocument(null)}
          >
            All
          </button>
        </div>

        <div className="documents-list">
          {documents.length === 0 ? (
            <div className="empty-documents">
              <FileText size={28} />
              <p>No documents indexed in the database yet.</p>
            </div>
          ) : (
            documents.map((document) => (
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
                onSelect={() => onSelectDocument(document.id)}
              />
            ))
          )}
        </div>
      </aside>
    </div>
  );
}

interface StatusMessageProps {
  tone: "success" | "error";
  message: string;
}

function StatusMessage({ tone, message }: StatusMessageProps) {
  const isError = tone === "error";

  return (
    <div className={`status-message ${isError ? "error" : "success"}`}>
      {isError ? <AlertCircle size={18} /> : <CheckCircle2 size={18} />}
      <span>{message}</span>
    </div>
  );
}

interface ProcessStepProps {
  title: string;
  text: string;
}

function ProcessStep({ title, text }: ProcessStepProps) {
  return (
    <div className="process-step">
      <strong>{title}</strong>
      <p>{text}</p>
    </div>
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
  const isPdf = (document.file_type ?? document.original_filename.split(".").pop()) === "pdf";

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

  return (
    <div className={`document-card ${isSelected ? "is-selected" : ""}`}>
      <button
        className="document-select"
        disabled={!isReady}
        title={
          isFailed
            ? document.error_message ?? "Processing failed"
            : isProcessing
              ? "Indexing in progress"
              : "Limit chat to this document"
        }
        type="button"
        onClick={onSelect}
      >
        <div className="document-icon">
          {isProcessing ? (
            <Loader2 className="spin" size={20} />
          ) : isFailed ? (
            <AlertCircle size={20} />
          ) : (
            <FileCheck2 size={20} />
          )}
        </div>
        <div>
          {renaming ? null : <strong>{document.original_filename}</strong>}
          <span>
            {isProcessing ? "indexing…" : isFailed ? "failed" : details.join(" · ") || document.status}
          </span>
        </div>
        {isSelected ? <CheckCircle2 size={18} /> : null}
      </button>

      {renaming ? (
        <form
          className="document-rename"
          onSubmit={(event) => {
            event.preventDefault();
            void act(async () => {
              onChanged(await renameDocument(document.id, name.trim()));
              setRenaming(false);
            });
          }}
        >
          <input autoFocus maxLength={255} value={name} onChange={(event) => setName(event.target.value)} />
          <button disabled={busy || !name.trim()} type="submit">
            Save
          </button>
          <button type="button" onClick={() => setRenaming(false)}>
            Cancel
          </button>
        </form>
      ) : null}

      {isFailed && document.error_message ? <p className="document-problem">{document.error_message}</p> : null}
      {document.warnings ? <p className="document-warning">{document.warnings}</p> : null}
      {problem ? <p className="document-problem">{problem}</p> : null}

      {confirmDelete ? (
        <div className="document-confirm">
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
          <button type="button" onClick={() => setConfirmDelete(false)}>
            Keep
          </button>
        </div>
      ) : (
        <div className="document-actions">
          <a href={documentFileUrl(document.id)} rel="noreferrer" target="_blank" title="Open the original file">
            <ExternalLink size={14} />
          </a>
          {isReady ? (
            <button
              aria-label="Contents"
              aria-pressed={showOutline}
              title="Contents"
              type="button"
              onClick={() => {
                setShowOutline((value) => !value);
                if (outline === null) {
                  void act(async () => setOutline(await getOutline(document.id)));
                }
              }}
            >
              <ListTree size={14} />
            </button>
          ) : null}
          {canManage ? (
            <>
              <button aria-label="Rename" disabled={busy} title="Rename" type="button" onClick={() => setRenaming(true)}>
                <Pencil size={14} />
              </button>
              <button
                aria-label="Index again"
                disabled={busy || isProcessing}
                title="Index again (after a software update, or if it failed)"
                type="button"
                onClick={() => void act(async () => onChanged(await reindexDocument(document.id)))}
              >
                <RefreshCw size={14} />
              </button>
              <button
                aria-label="Delete"
                disabled={busy || isProcessing}
                title="Delete"
                type="button"
                onClick={() => setConfirmDelete(true)}
              >
                <Trash2 size={14} />
              </button>
            </>
          ) : null}
        </div>
      )}

      {showOutline && outline ? (
        <ol className="document-outline">
          {outline.length === 0 ? <li>No section headings were found.</li> : null}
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
    </div>
  );
}
