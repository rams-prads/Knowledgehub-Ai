import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import SettingsPanel from "../components/settings/SettingsPanel";
import type { SettingField } from "../types/api";

const field = (over: Partial<SettingField>): SettingField => ({
  key: "K",
  group: "search",
  type: "int",
  label: "Label",
  help: "Help",
  value: 1,
  default: 1,
  changed: false,
  updated_at: null,
  updated_by: null,
  ...over,
});

const fields: SettingField[] = [
  field({ key: "TOP_K", group: "search", label: "Provisions read per answer", unit: "passages", value: 6, default: 6, min: 3, max: 12 }),
  field({ key: "MAX_UPLOAD_MB", group: "documents", label: "Largest upload", help: "The biggest file the library accepts.", unit: "MB", value: 100, default: 100, min: 5, max: 100, step: 5 }),
  field({ key: "RERANKER_ENABLED", group: "search", type: "bool", label: "Re-rank search results", value: true, default: true }),
];

const api = vi.hoisted(() => ({
  getSettings: vi.fn(),
  getAdminOverview: vi.fn(),
  getFeedbackSummary: vi.fn(),
  getUsers: vi.fn(),
  getInfo: vi.fn(),
}));

vi.mock("../services/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../services/api")>()),
  ...api,
}));

afterEach(cleanup);

function renderPanel(onClose = vi.fn()) {
  api.getSettings.mockResolvedValue(fields);
  api.getAdminOverview.mockResolvedValue(null);
  api.getFeedbackSummary.mockResolvedValue(null);
  api.getUsers.mockResolvedValue([]);
  render(<SettingsPanel authEnabled={false} user={null} onClose={onClose} onInfoChanged={vi.fn()} />);
  return onClose;
}

describe("Settings window", () => {
  it("search finds a setting from another section", async () => {
    renderPanel();
    await screen.findByRole("heading", { name: "Overview" });
    fireEvent.change(screen.getByRole("searchbox", { name: "Search settings" }), { target: { value: "upload" } });
    expect(await screen.findByText("Largest upload")).toBeTruthy();
    expect(screen.queryByText("Provisions read per answer")).toBeNull();
  });

  it("shows an empty message when nothing matches", async () => {
    renderPanel();
    await screen.findByRole("heading", { name: "Overview" });
    fireEvent.change(screen.getByRole("searchbox", { name: "Search settings" }), { target: { value: "zzzz" } });
    expect(await screen.findByText("No setting matches that search.")).toBeTruthy();
  });

  it("will not close with unsaved changes, and closes after discard", async () => {
    const onClose = renderPanel();
    fireEvent.click(await screen.findByRole("button", { name: "Search" }));
    fireEvent.click(await screen.findByRole("radio", { name: "Off" }));
    fireEvent.keyDown(window, { key: "Escape" });
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByText("Save or discard your changes first.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Discard" }));
    fireEvent.keyDown(window, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
