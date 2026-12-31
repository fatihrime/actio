import { describe, expect, it } from "vitest";

import {
  conversationIn,
  conversationPath,
  go,
  inboxChatPath,
  INSTRUCTIONS,
  placeIn,
} from "./location";

const ID = "01900000-0000-7000-8000-0000000000c1";

describe("placeIn", () => {
  it("knows the three places for the session", () => {
    expect(placeIn("/login")).toEqual({ kind: "login" });
    expect(placeIn("/signup")).toEqual({ kind: "signup" });
    expect(placeIn("/account")).toEqual({ kind: "account" });
    expect(placeIn("/login/")).toEqual({ kind: "login" });
  });

  it("knows the instructions' place", () => {
    expect(placeIn("/instructions")).toEqual({ kind: "instructions" });
    expect(placeIn("/instructions/")).toEqual({ kind: "instructions" });
    expect(placeIn(INSTRUCTIONS)).toEqual({ kind: "instructions" });
    // It alone: nothing is under its address.
    expect(placeIn("/instructions/more")).toEqual({
      kind: "chat",
      conversation: null,
    });
  });

  it("knows the inbox, and the chat of it an address names", () => {
    expect(placeIn("/inbox")).toEqual({ kind: "inbox", chat: null });
    expect(placeIn("/inbox/")).toEqual({ kind: "inbox", chat: null });
    expect(placeIn(`/inbox/${ID}`)).toEqual({ kind: "inbox", chat: ID });
    expect(placeIn(`/inbox/${ID}/`)).toEqual({ kind: "inbox", chat: ID });
    expect(placeIn(inboxChatPath(ID))).toEqual({ kind: "inbox", chat: ID });
    // The same however the id is capitalized, as a conversation's.
    expect(placeIn(`/inbox/${ID.toUpperCase()}`)).toEqual({
      kind: "inbox",
      chat: ID,
    });
  });

  it("takes whatever else is under the inbox's address for its list", () => {
    expect(placeIn("/inbox/not-an-id")).toEqual({ kind: "inbox", chat: null });
    expect(placeIn(`/inbox/${ID}/more`)).toEqual({ kind: "inbox", chat: null });
    // Only what is under it: another word that begins with the same letters isn't.
    expect(placeIn("/inboxes")).toEqual({ kind: "chat", conversation: null });
  });

  it("takes everything else for the chat, with the conversation it names", () => {
    expect(placeIn("/")).toEqual({ kind: "chat", conversation: null });
    expect(placeIn(`/c/${ID}`)).toEqual({ kind: "chat", conversation: ID });
    expect(placeIn("/login/more")).toEqual({
      kind: "chat",
      conversation: null,
    });
  });
});

describe("conversationIn", () => {
  it("reads the conversation a path names", () => {
    expect(conversationIn(`/c/${ID}`)).toBe(ID);
    expect(conversationIn(`/c/${ID}/`)).toBe(ID);
    expect(conversationIn(conversationPath(ID))).toBe(ID);
  });

  it("reads an id the same however it is capitalized", () => {
    expect(conversationIn(`/c/${ID.toUpperCase()}`)).toBe(ID);
  });

  it("finds none in a path that names no conversation", () => {
    expect(conversationIn("/")).toBeNull();
    expect(conversationIn("/c/")).toBeNull();
    expect(conversationIn("/c/not-an-id")).toBeNull();
    expect(conversationIn(`/c/${ID}/more`)).toBeNull();
    expect(conversationIn(`/x/${ID}`)).toBeNull();
  });
});

describe("go", () => {
  it("adds a step to the browser's history, or replaces the current one", () => {
    const steps = window.history.length;

    go(`/c/${ID}`);

    expect(window.location.pathname).toBe(`/c/${ID}`);
    expect(window.history.length).toBe(steps + 1);

    go("/", { replace: true });

    expect(window.location.pathname).toBe("/");
    expect(window.history.length).toBe(steps + 1);
  });

  it("adds no step for the address the page is already at", () => {
    const steps = window.history.length;

    go(window.location.pathname);

    expect(window.history.length).toBe(steps);
  });
});
