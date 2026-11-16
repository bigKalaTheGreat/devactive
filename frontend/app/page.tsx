"use client";

import { useState } from "react";
import ConversationSidebar from "@/components/conversations/ConversationSidebar";
import ChatWindow from "@/components/chat/ChatWindow";
import RequireSession from "@/components/auth/RequireSession";
import { ConversationProvider } from "@/lib/conversation/context";

function HomeContent() {
  const [mobileOpen, setMobileOpen] = useState(false);

  return (
    <div className="flex h-screen overflow-hidden">
      {/* Desktop sidebar */}
      <div className="hidden md:flex">
        <ConversationSidebar />
      </div>

      {/* Mobile drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex md:hidden">
          <div className="flex w-72">
            <ConversationSidebar onClose={() => setMobileOpen(false)} />
          </div>
          <div className="flex-1 bg-black/30" onClick={() => setMobileOpen(false)} />
        </div>
      )}

      <ChatWindow onMenuClick={() => setMobileOpen(!mobileOpen)} />
    </div>
  );
}

export default function Home() {
  return (
    <RequireSession>
      <ConversationProvider>
        <HomeContent />
      </ConversationProvider>
    </RequireSession>
  );
}
