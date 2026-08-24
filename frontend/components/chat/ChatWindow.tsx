"use client";

import { useEffect, useState } from "react";

import MessageInput from "./MessageInput";
import MessageList, { Message } from "./MessageList";

import {
  getConversations,
  createConversation,
} from "../../lib/api/conversations";

import {
  getMessages,
  sendMessage,
} from "../../lib/api/messages";

import { getToken } from "../../lib/auth/storage";

export default function ChatWindow() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [conversationId, setConversationId] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);

  useEffect(() => {
    async function loadConversation() {
      try {
        const token = getToken();

        if (!token) {
          console.error("No access token found.");
          return;
        }

        const conversations = await getConversations(token);

        let conversation;

        if (conversations.length > 0) {
          conversation = conversations[0];
        } else {
          conversation = await createConversation(token);
        }

        setConversationId(conversation.id);

        const existingMessages = await getMessages(
          conversation.id,
          token,
        );

        setMessages(
          existingMessages.map((message) => ({
            id: message.id,
            role: message.role,
            content: message.content,
          })),
        );
      } catch (error) {
        console.error(
          "Failed to load conversation:",
          error,
        );
      } finally {
        setLoading(false);
      }
    }

    loadConversation();
  }, []);

  async function handleSend(message: string) {
    const token = getToken();

    if (!token) {
      console.error("No access token found.");
      return;
    }

    if (!conversationId) {
      console.error("No conversation selected.");
      return;
    }

    const temporaryUserMessage: Message = {
      id: Date.now(),
      role: "user",
      content: message,
    };

    setMessages((currentMessages) => [
      ...currentMessages,
      temporaryUserMessage,
    ]);

    setSending(true);

    try {
      const response = await sendMessage(
        conversationId,
        message,
        token,
      );

      setMessages((currentMessages) => [
        ...currentMessages.filter(
          (msg) => msg.id !== temporaryUserMessage.id,
        ),
        {
          id: response.user_message.id,
          role: response.user_message.role,
          content: response.user_message.content,
        },
        {
          id: response.assistant_message.id,
          role: response.assistant_message.role,
          content: response.assistant_message.content,
        },
      ]);
    } catch (error) {
      console.error(
        "Failed to send message:",
        error,
      );

      setMessages((currentMessages) =>
        currentMessages.filter(
          (msg) => msg.id !== temporaryUserMessage.id,
        ),
      );
    } finally {
      setSending(false);
    }
  }

  if (loading) {
    return (
      <main className="flex min-w-0 flex-1 items-center justify-center bg-white">
        <p className="text-sm text-gray-500">
          Loading conversation...
        </p>
      </main>
    );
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