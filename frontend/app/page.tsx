import ConversationSidebar from "@/components/conversations/ConversationSidebar";
import ChatWindow from "@/components/chat/ChatWindow";

export default function Home() {
  return (
    <div className="flex h-screen overflow-hidden">
      <ConversationSidebar />
      <ChatWindow />
    </div>
  );
}