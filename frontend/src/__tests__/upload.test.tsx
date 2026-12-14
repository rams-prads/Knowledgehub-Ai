import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import UploadPanel from "../components/upload/UploadPanel";
import type { DocumentRecord } from "../types/api";

const api = vi.hoisted(() => ({
  uploadDocuments: vi.fn(),
  renameDocument: vi.fn(),
  deleteDocument: vi.fn(),
  getOutline: vi.fn(),
}));

vi.mock("../services/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../services/api")>()),
  ...api,
}));

const document: DocumentRecord = {
  id: "doc_1",
  original_filename: "constitution.pdf",
  status: "ready",
  file_type: "pdf",
  page_count: 424,
  chunk_count: 731,
  file_size: 5_400_000,
  warnings: "3 scanned page(s) were read with OCR; check quotes from them.",
};

function renderPanel(overrides: Partial<Parameters<typeof UploadPanel>[0]> = {}) {
  const handlers = {
    onDocumentUploaded: vi.fn(),
    onDocumentChanged: vi.fn(),
    onDocumentDeleted: vi.fn(),
    onSelectDocument: vi.fn(),
    onScopeChange: vi.fn(),
  };

  render(
    <UploadPanel
      activeDocumentId={null}
      documents={[document]}
      retrievalScope="database"
      sessionDocuments={[]}
      {...handlers}
      {...overrides}
    />,
  );

  return handlers;
}

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("UploadPanel", () => {
  it("shows document details and warnings", () => {
    renderPanel();

    expect(screen.getByText("PDF · 424 pages · 731 sections · 5.1 MB")).toBeTruthy();
    expect(screen.getByText(/read with OCR/)).toBeTruthy();
  });

  it("renames, lists contents and deletes after confirming", async () => {
    api.renameDocument.mockResolvedValue({ ...document, original_filename: "Rules.pdf" });
    api.getOutline.mockResolvedValue([
      { section_title: "Ordinance 11. Attendance", page_start: 12, page_index: 14, chunk_index: 4 },
    ]);
    api.deleteDocument.mockResolvedValue(undefined);
    const handlers = renderPanel();

    fireEvent.click(screen.getByRole("button", { name: "Rename" }));
    fireEvent.change(screen.getByDisplayValue("constitution.pdf"), { target: { value: "Rules.pdf" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(handlers.onDocumentChanged).toHaveBeenCalled());
    expect(api.renameDocument).toHaveBeenCalledWith("doc_1", "Rules.pdf");

    fireEvent.click(screen.getByRole("button", { name: "Contents" }));
    const link = await screen.findByRole("link", { name: "Ordinance 11. Attendance" });
    expect(link.getAttribute("href")).toBe("/api/documents/doc_1/file#page=14");

    fireEvent.click(screen.getByRole("button", { name: "Delete" }));
    expect(api.deleteDocument).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("Delete", { selector: "button.danger" }));
    await waitFor(() => expect(handlers.onDocumentDeleted).toHaveBeenCalledWith("doc_1"));
  });

  it("uploads supported files and reports duplicates", async () => {
    api.uploadDocuments.mockResolvedValue([
      { ...document, id: "doc_2", original_filename: "hostel.docx", status: "processing" },
      { ...document, duplicate: true },
    ]);
    const handlers = renderPanel();

    const input = window.document.querySelector('input[type="file"]') as HTMLInputElement;
    fireEvent.change(input, {
      target: {
        files: [
          new File(["x"], "hostel.docx"),
          new File(["x"], "constitution.pdf"),
          new File(["x"], "virus.exe"),
        ],
      },
    });

    await screen.findByText(/Already indexed, so not added again: constitution.pdf/);
    expect(api.uploadDocuments.mock.calls[0][0].map((file: File) => file.name)).toEqual([
      "hostel.docx",
      "constitution.pdf",
    ]);
    expect(screen.getByText(/Skipped \(unsupported type\): virus.exe/)).toBeTruthy();
    expect(handlers.onDocumentUploaded).toHaveBeenCalledTimes(2);
  });
});
