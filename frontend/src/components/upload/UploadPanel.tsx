import {
  AlertCircle,
  CheckCircle2,
  FileCheck2,
  FileText,
  Loader2,
  Upload,
} from "lucide-react";
import { useRef, useState } from "react";

import { uploadDocument } from "../../services/api";
import type { DocumentRecord } from "../../types/api";

interface UploadPanelProps {
  documents: DocumentRecord[];
  activeDocumentId: string | null;
  onDocumentUploaded: (document: DocumentRecord) => void;
  onSelectDocument: (documentId: string | null) => void;
}

export default function UploadPanel({
  documents,
  activeDocumentId,
  onDocumentUploaded,
  onSelectDocument,
}: UploadPanelProps) {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [success, setSuccess] = useState<string | null>(null);

  async function handleFiles(files: FileList | null) {
    const file = files?.[0];
    if (!file) {
      return;
    }

    if (file.type !== "application/pdf" && !file.name.toLowerCase().endsWith(".pdf")) {
      setError("Upload a PDF document.");
      setSuccess(null);
      return;
    }

    setIsUploading(true);
    setError(null);
    setSuccess(null);

    try {
      const document = await uploadDocument(file);
      onDocumentUploaded(document);
      setSuccess(`${document.original_filename} is ready for chat.`);
    } catch (uploadError) {
      setError(
        uploadError instanceof Error
          ? uploadError.message
          : "Could not upload the document.",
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

            <h4>{isUploading ? "Uploading and indexing..." : "Drop a PDF here"}</h4>
            <p>
              Drag a file into this window or choose one from your computer. PDF
              files work best with the current parser.
            </p>

            <input
              ref={inputRef}
              type="file"
              accept="application/pdf,.pdf"
              onChange={(event) => void handleFiles(event.target.files)}
            />

            <button disabled={isUploading} type="button" onClick={() => inputRef.current?.click()}>
              <FileText size={17} />
              Choose PDF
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
        <div className="documents-header">
          <div>
            <h3>Documents</h3>
            <p>Select scope for chat.</p>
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
              <p>No uploaded documents shown in this browser yet.</p>
            </div>
          ) : (
            documents.map((document) => (
              <button
                key={document.id}
                className={`document-card ${activeDocumentId === document.id ? "is-selected" : ""}`}
                type="button"
                onClick={() => onSelectDocument(document.id)}
              >
                <div className="document-icon">
                  <FileCheck2 size={20} />
                </div>
                <div>
                  <strong>{document.original_filename}</strong>
                  <span>{document.status}</span>
                </div>
                {activeDocumentId === document.id ? <CheckCircle2 size={18} /> : null}
              </button>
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
