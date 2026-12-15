import { beforeEach, describe, expect, it } from "vitest";

import { readCurrentChat, saveCurrentChat } from "../services/currentChat";

const key = "knowledgehub.conversationId";

beforeEach(() => {
  window.localStorage.clear();
  window.sessionStorage.clear();
});

describe("current chat per tab", () => {
  it("starts a new chat when the tab has nothing saved", () => {
    expect(readCurrentChat()).toBeNull();
  });

  it("keeps the chat across a reload of the same tab", () => {
    saveCurrentChat("conv-1");
    expect(window.sessionStorage.getItem(key)).toBe("conv-1");
    expect(readCurrentChat()).toBe("conv-1");
  });

  it("does not share the chat with other tabs", () => {
    saveCurrentChat("conv-1");
    expect(window.localStorage.getItem(key)).toBeNull();
  });

  it("ignores and clears the old shared copy left by earlier versions", () => {
    window.localStorage.setItem(key, "old-conv");
    expect(readCurrentChat()).toBeNull();
    expect(window.localStorage.getItem(key)).toBeNull();
  });

  it("forgets the chat when a new chat is started", () => {
    saveCurrentChat("conv-1");
    saveCurrentChat(null);
    expect(readCurrentChat()).toBeNull();
  });
});
