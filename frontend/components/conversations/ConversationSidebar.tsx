"use client";

import Link from "next/link";
import LogoutButton from "../auth/LogoutButton";
import { useConversation } from "../../lib/conversation/context";

type Props = {
  onClose?: () => void;
};

export default function ConversationSidebar({ onClose }: Props) {
  const { conversations, activeConversationId, selectConversation, createNewConversation, creating } = useConversation();

  const handleSelect = (id: number) => {
    selectConversation(id);
    onClose?.();
  };

  return (
    <aside className="flex h-full w-72 shrink-0 flex-col border-r border-gray-200 bg-gray-50">
      <div className="p-4">
        <div className="flex items-center justify-between">
          <button
            onClick={createNewConversation}
            disabled={creating}
            className="flex-1 rounded-lg bg-black px-4 py-3 text-sm font-medium text-white transition hover:bg-gray-800 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {creating ? "Creating..." : "+ New Chat"}
          </button>
          {onClose && (
            <button onClick={onClose} className="ml-2 rounded-lg p-2 text-gray-500 hover:bg-gray-200 md:hidden">
              ✕
            </button>
          )}
        </div>
        <div className="mt-2 flex gap-2">
          <Link
            href="/console"
            className="flex-1 rounded-lg border border-gray-300 bg-white px-4 py-3 text-center text-sm font-medium text-gray-900 transition hover:bg-gray-100"
          >
            Agent Console
          </Link>
          <Link
            href="/analyze"
            className="flex-1 rounded-lg border border-gray-300 bg-white px-4 py-3 text-center text-sm font-medium text-gray-900 transition hover:bg-gray-100"
          >
            Analyzer
          </Link>
        </div>
      </div>

      <div className="px-4 pb-2">
        <h2 className="text-xs font-semibold uppercase tracking-wide text-gray-500">Conversations</h2>
      </div>

      <div className="flex-1 overflow-y-auto px-2">
        {conversations.length === 0 ? (
          <p className="px-3 py-6 text-center text-sm text-gray-400">No conversations yet</p>
        ) : (
          conversations.map((conversation) => (
            <button
              key={conversation.id}
              onClick={() => handleSelect(conversation.id)}
              className={`mb-1 w-full rounded-lg px-3 py-3 text-left text-sm transition ${
                activeConversationId === conversation.id ? "bg-gray-200 text-gray-900" : "text-gray-700 hover:bg-gray-100"
              }`}
              title={conversation.title}
            >
              <span className="block truncate">{conversation.title || "New Conversation"}</span>
              <span className="block truncate text-xs text-gray-400">#{conversation.id}</span>
            </button>
          ))
        )}
      </div>

      <div className="border-t border-gray-200 p-4">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-full bg-black text-sm font-semibold text-white">J</div>
          <div className="min-w-0">
            <p className="truncate text-sm font-medium text-gray-900">Account</p>
            <p className="text-xs text-gray-500">Active session</p>
          </div>
        </div>
        <LogoutButton className="mt-3 w-full rounded-lg border border-gray-300 bg-white px-4 py-3 text-center text-sm font-medium text-gray-900 transition hover:bg-gray-100" />
      </div>
    </aside>
  );
}
