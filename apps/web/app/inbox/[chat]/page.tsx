import type { Metadata } from "next";

import { ChatApp } from "@/components/chat/chat-app";

export const metadata: Metadata = { title: "Inbox · Actio" };

/** One chat of the inbox. Which one is read from the address in the browser, by the
 * same component the home page shows: see `ChatApp`. */
export default function InboxChatPage() {
  return <ChatApp />;
}
