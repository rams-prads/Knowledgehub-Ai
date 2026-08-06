import {
  AlertCircle,
  CheckCircle2,
  Database,
  FileCheck2,
  FileText,
  FolderOpen,
  Loader2,
  Upload,
} from "lucide-react";
import { useRef, useState } from "react";

import { uploadDocuments } from "../../services/api";
import type { DocumentRecord, RetrievalScope } from "../../types/api";

interface UploadPanelProps {
  documents: DocumentRecord[];
  sessionDocuments: DocumentRecord[];
  activeDocumentId: string | null;
  retrievalScope: RetrievalScope;
  onDocumentUploaded: (document: DocumentRecord) => void;
  onSelectDocument: (documentId: string | null) => void;
  onScopeChange: (scope: RetrievalScope) => void;
}

export default function UploadPanel({
  documents,
  sessionDocuments,
  activeDocumentId,
  retrievalScope,
  onDocumentUploaded,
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

    const isPdf = (file: File) =>
      file.type === "application/pdf" || file.name.toLowerCase().endsWith(".pdf");

    const pdfFiles = allFiles.filter(isPdf);
    const rejected = allFiles.filter((file) => !isPdf(file));

    if (pdfFiles.length === 0) {
      setError("Upload PDF documents.");
      setSuccess(null);
      return;
    }

    setIsUploading(true);
    setError(null);
    setSuccess(null);

    try {
      const documents = await uploadDocuments(pdfFiles);
      for (const document of documents) {
        onDocumentUploaded(document);
      }

      setSuccess(
        documents.length === 1
          ? `${documents[0].original_filename} uploaded — indexing in the background.`
          : `${documents.length} documents uploaded — indexing in the background.`,
      );

      if (rejected.length > 0) {
        setError(
          `Skipped (not PDF): ${rejected.map((file) => file.name).join(", ")}`,
        );
      }
    } catch (uploadError) {
      setError(
        uploadError instanceof Error
          ? uploadError.message
          : "Could not upload the documents.",
      );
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
          <h3>Upload your PDFs</h3>
          <p>
            Add source documents to KnowledgeHub. The backend will parse, chunk,
            embed, and store them in PostgreSQL with pgvector.
          </p>
        </header>

        <div className="upload-content">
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

            <h4>{isUploading ? "Uploading and indexing..." : "Drop PDFs here"}</h4>
            <p>
              Drag one or more files into this window or choose them from your
              computer. PDF files work best with the current parser.
            </p>

            <input
              ref={inputRef}
              multiple
              type="file"
              accept="application/pdf,.pdf"
              onChange={(event) => void handleFiles(event.target.files)}
            />

            <button disabled={isUploading} type="button" onClick={() => inputRef.current?.click()}>
              <FileText size={17} />
              Choose PDFs
            </button>
          </div>

          {error ? <StatusMessage tone="error" message={error} /> : null}
          {success ? <StatusMessage tone="success" message={success} /> : null}

          <div className="process-grid">
            <ProcessStep title="1. Parse" text="Extract readable text from each PDF page." />
            <ProcessStep title="2. Embed" text="Create vector embeddings for every chunk." />
            <ProcessStep title="3. Chat" text="Retrieve relevant context for each answer." />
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
            documents.map((document) => {
              const isReady = document.status === "ready" || document.status === "uploaded";
              const isProcessing = document.status === "processing";
              const isFailed = document.status === "failed";

              return (
                <button
                  key={document.id}
                  className={`document-card ${activeDocumentId === document.id ? "is-selected" : ""}`}
                  disabled={!isReady}
                  title={
                    isFailed
                      ? document.error_message ?? "Processing failed"
                      : isProcessing
                        ? "Indexing in progress"
                        : undefined
                  }
                  type="button"
                  onClick={() => onSelectDocument(document.id)}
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
                    <strong>{document.original_filename}</strong>
                    <span>{isProcessing ? "indexing…" : document.status}</span>
                  </div>
                  {activeDocumentId === document.id ? <CheckCircle2 size={18} /> : null}
                </button>
              );
            })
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
