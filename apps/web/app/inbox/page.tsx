import type { Metadata } from "next";

import { ChatApp } from "@/components/chat/chat-app";

export const metadata: Metadata = { title: "Inbox · Actio" };

/** The chats on the installation's channels that asked for a person. Part of the app's
 * one screen, which reads from the address what to show: see `ChatApp`. */
export default function InboxPage() {
  return <ChatApp />;
}
