"use client";

import MessageInput from "./MessageInput";
import MessageList from "./MessageList";
import { useConversation } from "../../lib/conversation/context";

type Props = {
  onMenuClick?: () => void;
};

export default function ChatWindow({ onMenuClick }: Props) {
  const { messages, loading, sending, error, clearError, sendCurrentMessage, activeConversationId } = useConversation();

  if (loading) {
    return (
      <main className="flex min-w-0 flex-1 items-center justify-center bg-white">
        <div className="flex flex-col items-center gap-3">
          <div className="h-6 w-6 animate-spin rounded-full border-2 border-gray-200 border-t-black"></div>
          <p className="text-sm text-gray-500">Loading conversation...</p>
        </div>
      </main>
    );
  }

  return (
    <main className="flex min-w-0 flex-1 flex-col bg-white">
      <header className="flex h-16 shrink-0 items-center justify-between border-b border-gray-200 px-4 sm:px-6">
        <div className="flex items-center gap-3">
          <button onClick={onMenuClick} className="rounded-lg p-2 text-gray-600 hover:bg-gray-100 md:hidden" aria-label="Open menu">
            ☰
          </button>
          <div>
            <h1 className="text-base font-semibold text-gray-900 sm:text-lg">AI Assistant</h1>
            <p className="text-xs text-gray-500">Your personal AI workspace {activeConversationId ? `#${activeConversationId}` : ""}</p>
          </div>
        </div>
        <button type="button" className="rounded-lg p-2 text-gray-500 transition hover:bg-gray-100 hover:text-gray-900">
          ⚙
        </button>
      </header>

      {error && (
        <div className="mx-4 mt-4 flex items-center justify-between rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700 sm:mx-6">
          <span className="break-words">{error}</span>
          <button onClick={clearError} className="ml-4 shrink-0 text-xs font-medium text-red-600 underline">
            Dismiss
          </button>
        </div>
      )}

      <MessageList messages={messages} sending={sending} />

      <MessageInput onSend={sendCurrentMessage} disabled={sending} />
    </main>
  );
}
