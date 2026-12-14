import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import AuthGate from "../components/auth/AuthGate";
import { useSession } from "../components/auth/session";
import UploadPanel from "../components/upload/UploadPanel";
import { signedOutEvent } from "../services/api";

const api = vi.hoisted(() => ({
  getSession: vi.fn(),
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
    api.getSession.mockResolvedValue({ auth_enabled: false, user: null });

    render(
      <AuthGate>
        <Who />
      </AuthGate>,
    );

    expect(await screen.findByText("Open access")).toBeTruthy();
    expect(screen.queryByLabelText("Password")).toBeNull();
  });

  it("asks for a sign-in, explains a refusal, then opens the app", async () => {
    api.getSession.mockResolvedValue({ auth_enabled: true, user: null });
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
    api.getSession.mockResolvedValue({ auth_enabled: true, user: dean });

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

describe("viewer access", () => {
  it("hides upload and document changes from viewers", () => {
    render(
      <UploadPanel
        activeDocumentId={null}
        canManage={false}
        documents={[{ id: "doc_1", original_filename: "rules.pdf", status: "ready", file_type: "pdf" }]}
        retrievalScope="database"
        sessionDocuments={[]}
        onDocumentChanged={vi.fn()}
        onDocumentDeleted={vi.fn()}
        onDocumentUploaded={vi.fn()}
        onScopeChange={vi.fn()}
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
