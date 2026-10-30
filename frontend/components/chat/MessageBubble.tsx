import MarkdownContent from "./MarkdownContent";

type MessageBubbleProps = {
  role: "user" | "assistant";
  content: string;
};

export default function MessageBubble({ role, content }: MessageBubbleProps) {
  const isUser = role === "user";

  return (
    <div className={`flex w-full gap-2 ${isUser ? "justify-end" : "justify-start"}`}>
      {!isUser && (
        <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-black text-xs font-semibold text-white">
          AI
        </div>
      )}
      <div
        className={`max-w-2xl rounded-2xl px-4 py-3 text-sm leading-6 ${
          isUser ? "bg-black text-white" : "bg-gray-100 text-gray-900"
        } ${isUser ? "rounded-br-sm" : "rounded-bl-sm"}`}
      >
        <div className="break-words">
          {isUser ? (
            <div className="whitespace-pre-wrap">{content}</div>
          ) : (
            <MarkdownContent content={content} />
          )}
        </div>
      </div>
      {isUser && (
        <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-gray-200 text-xs font-semibold text-gray-700">
          You
        </div>
      )}
    </div>
  );
}