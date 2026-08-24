"use client";

import { useState } from "react";

import MessageInput from "./MessageInput";
import MessageList, { Message } from "./MessageList";

export default function ChatWindow() {
  const [messages, setMessages] = useState<Message[]>([
    {
      id: 1,
      role: "assistant",
      content:
        "Hello John 👋. I'm your AI assistant. How can I help you today?",
    },
    {
      id: 2,
      role: "user",
      content: "Explain generators in Python.",
    },
    {
      id: 3,
      role: "assistant",
      content:
        "Generators are a way to produce values lazily. Instead of creating all the values in memory at once, a generator produces one value at a time using the yield keyword.",
    },
  ]);

  function handleSend(message: string) {
  const userMessage: Message = {
    id: Date.now(),
    role: "user",
    content: message,
  };

  setMessages((currentMessages) => [
    ...currentMessages,
    userMessage,
  ]);

  setTimeout(() => {
    const assistantMessage: Message = {
      id: Date.now() + 1,
      role: "assistant",
      content: `You said: "${message}"`,
    };

    setMessages((currentMessages) => [
      ...currentMessages,
      assistantMessage,
    ]);
  }, 800);
}

  return (
    <main className="flex min-w-0 flex-1 flex-col bg-white">
      <header className="flex h-16 shrink-0 items-center justify-between border-b border-gray-200 px-6">
        <div>
          <h1 className="text-lg font-semibold text-gray-900">
            AI Assistant
          </h1>

          <p className="text-xs text-gray-500">
            Your personal AI workspace
          </p>
        </div>

        <button
          type="button"
          className="rounded-lg p-2 text-gray-500 transition hover:bg-gray-100 hover:text-gray-900"
        >
          ⚙
        </button>
      </header>

      <MessageList messages={messages} />

      <MessageInput onSend={handleSend} />
    </main>
  );
}