"use client";

import { FormEvent, useState, useRef, useEffect } from "react";

type MessageInputProps = {
  onSend: (message: string) => void;
  disabled?: boolean;
};

export default function MessageInput({ onSend, disabled }: MessageInputProps) {
  const [message, setMessage] = useState("");
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const adjustHeight = () => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = Math.min(el.scrollHeight, 160) + "px";
  };

  useEffect(() => {
    adjustHeight();
  }, [message]);

  function handleKeyDown(event: React.KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      const trimmed = message.trim();
      if (!trimmed || disabled) return;
      onSend(trimmed);
      setMessage("");
    }
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = message.trim();
    if (!trimmed || disabled) return;
    onSend(trimmed);
    setMessage("");
  }

  return (
    <div className="border-t border-gray-200 bg-white p-3 sm:p-4">
      <form onSubmit={handleSubmit} className="mx-auto flex max-w-4xl items-end gap-2 sm:gap-3 rounded-xl border border-gray-300 bg-white px-3 py-2.5 shadow-sm sm:px-4 sm:py-3 focus-within:border-gray-500 focus-within:ring-2 focus-within:ring-gray-200">
        <textarea
          ref={textareaRef}
          value={message}
          onChange={(event) => setMessage(event.target.value)}
          onKeyDown={handleKeyDown}
          placeholder={disabled ? "Generating response..." : "Ask anything... (Shift+Enter for new line)"}
          rows={1}
          disabled={disabled}
          className="max-h-40 min-h-[24px] flex-1 resize-none bg-transparent text-sm text-gray-900 outline-none placeholder:text-gray-500 selection:bg-gray-300 selection:text-gray-900 disabled:bg-gray-100 disabled:opacity-70"
          style={{ overflowY: "auto" }}
        />
        <button
          type="submit"
          disabled={!message.trim() || disabled}
          className="shrink-0 rounded-lg bg-black px-4 py-2 text-sm font-medium text-white transition hover:bg-gray-800 disabled:cursor-not-allowed disabled:opacity-40"
        >
          {disabled ? (
            <span className="flex items-center gap-2">
              <span className="h-4 w-4 animate-spin rounded-full border-2 border-white border-t-transparent"></span>
              <span className="hidden sm:inline">Sending</span>
            </span>
          ) : (
            "Send"
          )}
        </button>
      </form>
      <p className="mx-auto mt-2 max-w-4xl text-center text-xs text-gray-400">Press Enter to send, Shift+Enter for new line</p>
    </div>
  );
}
