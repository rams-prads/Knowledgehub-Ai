import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import AuthGate from "../components/auth/AuthGate";
import { useSession } from "../components/auth/session";
import UploadPanel from "../components/upload/UploadPanel";
import { signedOutEvent } from "../services/api";

const api = vi.hoisted(() => ({
  getBootstrap: vi.fn(),
  signIn: vi.fn(),
  signOut: vi.fn(),
}));

vi.mock("../services/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../services/api")>()),
  ...api,
}));

const dean = {
  id: "user_1",
  username: "dean",
  display_name: "Dean",
  role: "admin" as const,
  created_at: "2026-12-14T00:00:00",
  last_login_at: null,
};

const info = {
  app_name: "KnowledgeHub",
  llm_configured: true,
  answer_model: "gemini",
  fallback_models: [],
  embedding_model: "bge",
  reranker: null,
  query_rewrite: true,
  auth_enabled: true,
  max_upload_mb: 50,
  ocr_enabled: true,
  ocr_mode: "auto",
};

function opening(session: { auth_enabled: boolean; user: typeof dean | null }) {
  const signedIn = Boolean(session.user) || !session.auth_enabled;
  return { session, info, conversations: signedIn ? [] : null, documents: signedIn ? [] : null };
}

function Who() {
  const session = useSession();
  return <p>{session.user ? `Signed in as ${session.user.username}` : "Open access"}</p>;
}

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe("AuthGate", () => {
  it("shows the app straight away when login is off", async () => {
    api.getBootstrap.mockResolvedValue(opening({ auth_enabled: false, user: null }));

    render(
      <AuthGate>
        <Who />
      </AuthGate>,
    );

    expect(await screen.findByText("Open access")).toBeTruthy();
    expect(screen.queryByLabelText("Password")).toBeNull();
  });

  it("asks for a sign-in, explains a refusal, then opens the app", async () => {
    api.getBootstrap
      .mockResolvedValueOnce(opening({ auth_enabled: true, user: null }))
      .mockResolvedValue(opening({ auth_enabled: true, user: dean }));
    api.signIn.mockRejectedValueOnce(new Error("Wrong username or password.")).mockResolvedValueOnce(dean);

    render(
      <AuthGate>
        <Who />
      </AuthGate>,
    );

    fireEvent.change(await screen.findByLabelText("Username"), { target: { value: "dean" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "bad" } });
    fireEvent.click(screen.getByRole("button", { name: /sign in/i }));

    expect((await screen.findByRole("alert")).textContent).toContain("Wrong username or password.");
    expect((screen.getByLabelText("Password") as HTMLInputElement).value).toBe("");

    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "dean-password" } });
    fireEvent.click(screen.getByRole("button", { name: /sign in/i }));

    expect(await screen.findByText("Signed in as dean")).toBeTruthy();
    expect(api.signIn).toHaveBeenLastCalledWith("dean", "dean-password");
  });

  it("returns to the sign-in screen when the session ends", async () => {
    api.getBootstrap.mockResolvedValue(opening({ auth_enabled: true, user: dean }));

    render(
      <AuthGate>
        <Who />
      </AuthGate>,
    );

    expect(await screen.findByText("Signed in as dean")).toBeTruthy();

    act(() => {
      window.dispatchEvent(new Event(signedOutEvent));
    });

    await waitFor(() => expect(screen.getByLabelText("Password")).toBeTruthy());
  });
});

describe("opening after a quiet spell", () => {
  it("keeps trying while the server wakes, then opens", async () => {
    api.getBootstrap
      .mockRejectedValueOnce(new Error("Network Error"))
      .mockResolvedValue(opening({ auth_enabled: true, user: dean }));

    render(
      <AuthGate>
        <Who />
      </AuthGate>,
    );

    expect(await screen.findByText("Signed in as dean", {}, { timeout: 4000 })).toBeTruthy();
    expect(api.getBootstrap).toHaveBeenCalledTimes(2);
  });

  it("reloads everything on coming back to the tab after a while", async () => {
    api.getBootstrap.mockResolvedValue(opening({ auth_enabled: true, user: dean }));
    const now = vi.spyOn(Date, "now");
    now.mockReturnValue(1_000_000);

    render(
      <AuthGate>
        <Who />
      </AuthGate>,
    );
    expect(await screen.findByText("Signed in as dean")).toBeTruthy();

    const visibility = vi.spyOn(document, "visibilityState", "get");
    visibility.mockReturnValue("hidden");
    act(() => {
      document.dispatchEvent(new Event("visibilitychange"));
    });
    now.mockReturnValue(1_000_000 + 5 * 60_000);
    visibility.mockReturnValue("visible");
    act(() => {
      document.dispatchEvent(new Event("visibilitychange"));
    });

    await waitFor(() => expect(api.getBootstrap).toHaveBeenCalledTimes(2));
    visibility.mockRestore();
    now.mockRestore();
  });
});

describe("viewer access", () => {
  it("hides upload and document changes from viewers", () => {
    render(
      <UploadPanel
        activeDocumentId={null}
        canManage={false}
        documents={[{ id: "doc_1", original_filename: "rules.pdf", status: "ready", file_type: "pdf" }]}
        onDocumentChanged={vi.fn()}
        onDocumentDeleted={vi.fn()}
        onDocumentUploaded={vi.fn()}
        onSelectDocument={vi.fn()}
      />,
    );

    expect(screen.getByText("Read-only access")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /choose files/i })).toBeNull();
    expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Rename" })).toBeNull();
    expect(screen.getByRole("button", { name: "Contents" })).toBeTruthy();
  });
});
