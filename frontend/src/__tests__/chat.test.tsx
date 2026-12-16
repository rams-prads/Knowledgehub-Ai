import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import ChatWindow from "../components/chat/ChatWindow";
import ConversationList from "../components/chat/ConversationList";
import type { ConversationSummary } from "../types/api";

const api = vi.hoisted(() => ({
  sendFeedback: vi.fn(),
  getChunks: vi.fn(),
  getConversation: vi.fn(),
}));

vi.mock("../services/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../services/api")>()),
  sendFeedback: api.sendFeedback,
  getChunks: api.getChunks,
  getConversation: api.getConversation,
}));

// jsdom has neither of these.
Element.prototype.scrollIntoView = vi.fn();
if (!globalThis.crypto?.randomUUID) {
  let n = 0;
  Object.defineProperty(globalThis, "crypto", { value: { randomUUID: () => `id-${n++}` } });
}

const source = {
  document_id: "doc_1",
  filename: "constitution.pdf",
  chunk_index: 4,
  similarity: 0.71,
  score: 0.93,
  section_title: "Ordinance 11. Attendance",
  page_start: 12,
  page_end: 12,
  page_index: 14,
  is_neighbor: false,
  text: "A student shall attend at least seventy five percent of classes.",
};

const answer =
  "Yes.\n\n> A student shall attend at least seventy five percent of classes.\n\nOrdinance 11 (constitution.pdf, p. 12)";

function sse(events: Array<[string, unknown]>): string {
  return events.map(([event, data]) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`).join("");
}

function streamResponse(body: string): Response {
  const bytes = new TextEncoder().encode(body);
  const stream = new ReadableStream({
    start(controller) {
      // Split mid-frame to exercise the buffering.
      controller.enqueue(bytes.slice(0, 50));
      controller.enqueue(bytes.slice(50));
      controller.close();
    },
  });
  return new Response(stream, { status: 200, headers: { "Content-Type": "text/event-stream" } });
}

const props = {
  activeDocumentId: null,
  documents: [],
  sessionDocuments: [],
  retrievalScope: "database" as const,
  initialConversationId: null,
  onNewChat: vi.fn(),
};

beforeEach(() => {
  window.localStorage.clear();
  vi.clearAllMocks();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe("ChatWindow", () => {
  it("drops a half-written answer when Gemini writes it again", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        streamResponse(
          sse([
            ["sources", { sources: [source], confidence: { found: true, top_score: 0.93, reranked: true } }],
            ["delta", { text: "Students need ninety" }],
            ["reset", { message: "The answer stopped partway, so it is being written again" }],
            ["delta", { text: "Students need seventy five percent attendance." }],
            ["done", { finish_reason: "stop", conversation_id: "conv_2", message_id: "msg_2" }],
          ]),
        ),
      ),
    );

    render(<ChatWindow {...props} onConversationSaved={vi.fn()} />);

    fireEvent.change(screen.getByRole("textbox"), { target: { value: "What attendance is needed?" } });
    fireEvent.click(screen.getByRole("button", { name: /send message/i }));

    await screen.findByText("Students need seventy five percent attendance.");
    expect(screen.queryByText(/ninety/)).toBeNull();
    expect(screen.queryByText(/interrupted/)).toBeNull();
  });

  it("streams an answer, shows the quote check, opens the source and rates it", async () => {
    const fetchMock = vi.fn().mockResolvedValue(
      streamResponse(
        sse([
          ["status", { stage: "searching", message: "Searching the documents" }],
          ["sources", { sources: [source], confidence: { found: true, top_score: 0.93, reranked: true } }],
          ["delta", { text: answer.slice(0, 20) }],
          ["delta", { text: answer.slice(20) }],
          [
            "verification",
            {
              status: "verified",
              quotes_total: 1,
              quotes_verified: 1,
              quotes: [{ text: source.text, status: "verified", coverage: 1, section_title: source.section_title, page_start: 12 }],
              cited_pages: [12],
              ungrounded_pages: [],
            },
          ],
          ["done", { finish_reason: "stop", conversation_id: "conv_1", message_id: "msg_9" }],
        ]),
      ),
    );
    vi.stubGlobal("fetch", fetchMock);
    api.getChunks.mockResolvedValue([
      { chunk_index: 3, text: "Ordinance 10 text before." },
      { chunk_index: 4, text: source.text },
      { chunk_index: 5, text: "Ordinance 12 text after." },
    ]);
    api.sendFeedback.mockResolvedValue(undefined);
    const onSaved = vi.fn();

    render(<ChatWindow {...props} onConversationSaved={onSaved} />);

    fireEvent.click(screen.getByRole("radio", { name: /dispute analysis/i }));
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "Is 75% attendance required?" } });
    fireEvent.click(screen.getByRole("button", { name: /send message/i }));

    await screen.findByText("1 of 1 quote found word for word in the documents");
    expect(onSaved).toHaveBeenCalledWith("conv_1");

    const body = JSON.parse(fetchMock.mock.calls[0][1].body as string);
    expect(body).toMatchObject({ query: "Is 75% attendance required?", mode: "dispute", conversation_id: null });

    // Export links appear once the conversation is saved.
    expect(screen.getByTitle("Download as a Word document").getAttribute("href")).toBe(
      "/api/conversations/conv_1/export?format=docx",
    );

    fireEvent.click(screen.getByRole("button", { name: /Ordinance 11. Attendance/ }));
    await screen.findByText("Ordinance 12 text after.");
    expect(api.getChunks).toHaveBeenCalledWith("doc_1", 3, 3);
    expect(screen.getByTitle("constitution.pdf, Page 12").getAttribute("src")).toBe(
      "/api/documents/doc_1/file#page=14",
    );
    fireEvent.click(screen.getByRole("button", { name: "Close" }));

    fireEvent.click(screen.getByRole("button", { name: "Not helpful" }));
    fireEvent.change(screen.getByPlaceholderText(/what was wrong/i), { target: { value: "Missed the proviso" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));

    await waitFor(() => expect(api.sendFeedback).toHaveBeenLastCalledWith("msg_9", -1, "Missed the proviso"));
  });

  it("shows the server's error when the stream fails", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(streamResponse(sse([["error", { message: "Gemini is busy. Try again." }]]))),
    );

    render(<ChatWindow {...props} onConversationSaved={vi.fn()} />);
    fireEvent.click(screen.getByText(/minimum attendance required/i));

    // The stream sent nothing useful, so the window falls back to /chat,
    // which also fails here (no server); the first error is shown.
    await screen.findByText(/Gemini is busy|Network Error|failed/i);
  });

  it("opens a saved conversation", async () => {
    api.getConversation.mockResolvedValue({
      id: "conv_2",
      title: "Leave",
      mode: "answer",
      created_at: "2026-12-14T10:00:00",
      updated_at: "2026-12-14T10:00:00",
      message_count: 2,
      messages: [
        { id: "m1", role: "user", content: "How long is medical leave?", created_at: "2026-12-14T10:00:00" },
        { id: "m2", role: "assistant", content: "Up to thirty days.", rating: 1, created_at: "2026-12-14T10:00:01" },
      ],
    });

    render(<ChatWindow {...props} initialConversationId="conv_2" onConversationSaved={vi.fn()} />);

    await screen.findByText("Up to thirty days.");
    expect(screen.getByRole("button", { name: "Helpful" }).getAttribute("aria-pressed")).toBe("true");
  });
});

describe("ConversationList", () => {
  const conversations: ConversationSummary[] = [
    {
      id: "conv_1",
      title: "Attendance rules",
      mode: "dispute",
      created_at: "2026-12-14T10:00:00",
      updated_at: "2026-12-14T10:00:00",
      message_count: 2,
    },
  ];

  it("renames and deletes after confirming", () => {
    const onRename = vi.fn();
    const onDelete = vi.fn();

    render(
      <ConversationList
        activeId={null}
        conversations={conversations}
        search=""
        onDelete={onDelete}
        onNew={vi.fn()}
        onRename={onRename}
        onSearch={vi.fn()}
        onSelect={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByRole("button", { name: "Rename" }));
    fireEvent.change(screen.getByDisplayValue("Attendance rules"), { target: { value: "Attendance dispute" } });
    fireEvent.click(screen.getByRole("button", { name: "Save name" }));
    expect(onRename).toHaveBeenCalledWith("conv_1", "Attendance dispute");

    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(onDelete).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("Delete", { selector: "button.danger" }));
    expect(onDelete).toHaveBeenCalledWith("conv_1");
  });

  it("shows loading, not an empty history, while the server wakes", () => {
    render(
      <ConversationList activeId={null} conversations={[]} search="" status="loading" onDelete={vi.fn()} onRename={vi.fn()} onSearch={vi.fn()} onSelect={vi.fn()} />,
    );

    expect(screen.getByLabelText("Loading your chats")).toBeTruthy();
    expect(screen.queryByText("Your chats will appear here.")).toBeNull();
  });

  it("offers a retry when the list could not be loaded", () => {
    const onRetry = vi.fn();
    render(
      <ConversationList
        activeId={null}
        conversations={conversations}
        search=""
        status="error"
        onDelete={vi.fn()}
        onRename={vi.fn()}
        onRetry={onRetry}
        onSearch={vi.fn()}
        onSelect={vi.fn()}
      />,
    );

    // The last list stays in view.
    expect(screen.getByText("Attendance rules")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /try again/i }));
    expect(onRetry).toHaveBeenCalled();
  });
});
