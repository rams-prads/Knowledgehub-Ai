export type RetrievalScope = "session" | "database";

export interface DocumentRecord {
  id: string;
  original_filename: string;
  status: string;
  uploaded_at?: string;
}

export interface SourceRecord {
  document_id: string;
  filename: string;
  chunk_index: number;
  similarity: number;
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
