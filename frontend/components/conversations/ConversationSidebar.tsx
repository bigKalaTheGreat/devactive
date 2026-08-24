"use client";

import { useState } from "react";

const conversations = [
  {
    id: 1,
    title: "Project Help",
  },
  {
    id: 2,
    title: "Python",
  },
  {
    id: 3,
    title: "AI Engineering",
  },
  {
    id: 4,
    title: "Backend Development",
  },
];

export default function ConversationSidebar() {
  const [activeConversation, setActiveConversation] = useState(1);

  return (
    <aside className="flex h-full w-72 flex-col border-r border-gray-200 bg-gray-50">
      <div className="p-4">
        <button className="w-full rounded-lg bg-black px-4 py-3 text-sm font-medium text-white transition hover:bg-gray-800">
          + New Chat
        </button>
      </div>

      <div className="px-4 pb-2">
        <h2 className="text-xs font-semibold uppercase tracking-wide text-gray-500">
          Conversations
        </h2>
      </div>

      <div className="flex-1 overflow-y-auto px-2">
        {conversations.map((conversation) => (
          <button
            key={conversation.id}
            onClick={() => setActiveConversation(conversation.id)}
            className={`mb-1 w-full rounded-lg px-3 py-3 text-left text-sm transition ${
              activeConversation === conversation.id
                ? "bg-gray-200 text-gray-900"
                : "text-gray-700 hover:bg-gray-100"
            }`}
          >
            {conversation.title}
          </button>
        ))}
      </div>

      <div className="border-t border-gray-200 p-4">
        <div className="flex items-center gap-3">
          <div className="flex h-9 w-9 items-center justify-center rounded-full bg-black text-sm font-semibold text-white">
            J
          </div>

          <div className="min-w-0">
            <p className="truncate text-sm font-medium text-gray-900">
              John
            </p>
            <p className="text-xs text-gray-500">Account</p>
          </div>
        </div>
      </div>
    </aside>
  );
}