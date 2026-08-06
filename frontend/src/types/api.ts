export type RetrievalScope = "session" | "database";

export interface DocumentRecord {
  id: string;
  original_filename: string;
  status: string;
  error_message?: string | null;
  uploaded_at?: string;
}

export interface SourceRecord {
  document_id: string;
  filename: string;
  chunk_index: number;
  similarity: number;
  section_title?: string | null;
  page_start?: number | null;
  page_end?: number | null;
}

export interface ChatResponse {
  answer: string;
  sources: SourceRecord[];
}

export interface ChatMessageRecord {
  id: string;
  role: "user" | "assistant";
  content: string;
  sources?: SourceRecord[];
}
