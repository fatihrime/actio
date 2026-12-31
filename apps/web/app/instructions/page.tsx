import type { Metadata } from "next";

import { ChatApp } from "@/components/chat/chat-app";

export const metadata: Metadata = { title: "Your instructions · Actio" };

/** Where whoever has the session, a guest too, writes what every answer is to go by.
 * Part of the app's one screen, which reads from the address what to show: see
 * `ChatApp`. */
export default function InstructionsPage() {
  return <ChatApp />;
}
