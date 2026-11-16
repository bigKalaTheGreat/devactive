"use client";

import React, { createContext, useContext, useEffect, useCallback, useState, useRef } from "react";
import { useRouter } from "next/navigation";
import { ApiError } from "../api/client";
import { getToken, removeToken } from "../auth/storage";
import { buildLoginPath, isSessionActive } from "../auth/session";
import { getConversations, createConversation, Conversation } from "../api/conversations";
import { getMessages, sendMessage, ApiMessage } from "../api/messages";

export type Message = ApiMessage;

type ConversationContextType = {
  conversations: Conversation[];
  activeConversationId: number | null;
  messages: Message[];
  loading: boolean;
  sending: boolean;
  error: string | null;
  creating: boolean;
  selectConversation: (id: number) => void;
  createNewConversation: () => Promise<void>;
  sendCurrentMessage: (content: string) => Promise<void>;
  refreshConversations: () => Promise<void>;
  clearError: () => void;
};

const ConversationContext = createContext<ConversationContextType | null>(null);

const ACTIVE_ID_KEY = "devactive_active_conversation_id";

export function ConversationProvider({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [activeConversationId, setActiveConversationId] = useState<number | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const initializedRef = useRef(false);

  const getAuthToken = useCallback(() => {
    const token = getToken();
    if (!token) {
      router.replace(buildLoginPath("/"));
      return null;
    }
    if (!isSessionActive(token)) {
      // The token's own exp has passed: this login session is over.
      removeToken();
      router.replace(buildLoginPath("/", "expired"));
      return null;
    }
    return token;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const handleAuthFailure = useCallback((err: unknown) => {
    // A password reset invalidates stored JWTs and unverified accounts
    // are gated: stop treating the session as authenticated.
    if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
      if (err.status === 401 && getToken() === null) {
        // apiClient already cleared the rejected session and started
        // the login redirect; do not start a second navigation.
        return true;
      }
      try {
        removeToken();
      } catch {}
      router.push(err.status === 403 ? buildLoginPath("/", "unverified") : buildLoginPath("/", "expired"));
      return true;
    }
    const msg = err instanceof Error ? err.message : "";
    if (msg.includes("401") || msg.includes("Unauthorized") || msg.includes("Invalid token") || msg.includes("403")) {
      if (getToken() === null) return true;
      try {
        removeToken();
      } catch {}
      router.push(buildLoginPath("/", "expired"));
      return true;
    }
    return false;
    // `router` from useRouter is stable; listing it churns callbacks.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const loadMessagesForConversation = useCallback(async (conversationId: number, token: string) => {
    try {
      const msgs = await getMessages(conversationId, token);
      setMessages(msgs);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to load messages";
      setError(msg);
      handleAuthFailure(err);
    }
  }, [handleAuthFailure]);

  const refreshConversations = useCallback(async () => {
    const token = getAuthToken();
    if (!token) {
      setLoading(false);
      return;
    }
    try {
      const convs = await getConversations(token);
      setConversations(convs);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to load conversations";
      setError(msg);
      handleAuthFailure(err);
    }
  }, [getAuthToken, handleAuthFailure]);

  const selectConversation = useCallback(async (id: number) => {
    const token = getAuthToken();
    if (!token) return;
    setActiveConversationId(id);
    try {
      localStorage.setItem(ACTIVE_ID_KEY, String(id));
    } catch {}
    // Update URL without navigation
    try {
      const url = new URL(window.location.href);
      url.searchParams.set("c", String(id));
      window.history.replaceState(null, "", url.toString());
    } catch {}
    setMessages([]);
    setError(null);
    await loadMessagesForConversation(id, token);
  }, [getAuthToken, loadMessagesForConversation]);

  const createNewConversation = useCallback(async () => {
    const token = getAuthToken();
    if (!token) return;
    if (creating) return;
    setCreating(true);
    setError(null);
    try {
      const conv = await createConversation(token);
      setConversations((prev) => [conv, ...prev]);
      setActiveConversationId(conv.id);
      try {
        localStorage.setItem(ACTIVE_ID_KEY, String(conv.id));
        const url = new URL(window.location.href);
        url.searchParams.set("c", String(conv.id));
        window.history.replaceState(null, "", url.toString());
      } catch {}
      setMessages([]);
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to create conversation";
      setError(msg);
    } finally {
      setCreating(false);
    }
  }, [getAuthToken, creating]);

  const sendCurrentMessage = useCallback(async (content: string) => {
    const token = getAuthToken();
    if (!token) return;
    if (!activeConversationId) {
      setError("No conversation selected.");
      return;
    }
    const trimmed = content.trim();
    if (!trimmed) return;

    const tempId = Date.now();
    const tempMsg: Message = {
      id: tempId,
      conversation_id: activeConversationId,
      role: "user",
      content: trimmed,
      created_at: new Date().toISOString(),
    };
    setMessages((prev) => [...prev, tempMsg]);
    setSending(true);
    setError(null);
    try {
      const res = await sendMessage(activeConversationId, trimmed, token);
      setMessages((prev) => [
        ...prev.filter((m) => m.id !== tempId),
        res.user_message,
        res.assistant_message,
      ]);
      // Refresh conversation list to update updated_at ordering / title if needed
      try {
        const convs = await getConversations(token);
        setConversations(convs);
      } catch {}
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Failed to send message";
      setError(msg);
      // Remove temp message on failure but keep error visible
      setMessages((prev) => prev.filter((m) => m.id !== tempId));
    } finally {
      setSending(false);
    }
  }, [getAuthToken, activeConversationId]);

  // Initial load
  useEffect(() => {
    if (initializedRef.current) return;
    initializedRef.current = true;

    async function init() {
      const token = getAuthToken();
      if (!token) {
        setLoading(false);
        return;
      }
      try {
        const convs = await getConversations(token);
        setConversations(convs);

        // Try to restore active ID from URL or localStorage
        let restoredId: number | null = null;
        try {
          const url = new URL(window.location.href);
          const param = url.searchParams.get("c");
          if (param) {
            const parsed = Number(param);
            if (!Number.isNaN(parsed) && convs.some((c) => c.id === parsed)) {
              restoredId = parsed;
            }
          }
          if (!restoredId) {
            const stored = localStorage.getItem(ACTIVE_ID_KEY);
            if (stored) {
              const parsed = Number(stored);
              if (!Number.isNaN(parsed) && convs.some((c) => c.id === parsed)) {
                restoredId = parsed;
              }
            }
          }
        } catch {}

        let target: Conversation | null = null;
        if (restoredId) {
          target = convs.find((c) => c.id === restoredId) || null;
        }
        if (!target && convs.length > 0) {
          target = convs[0];
        }
        if (!target) {
          // No conversations — create one
          try {
            target = await createConversation(token);
            setConversations([target]);
          } catch (e) {
            const msg = e instanceof Error ? e.message : "Failed to create initial conversation";
            setError(msg);
            setLoading(false);
            return;
          }
        }
        if (target) {
          setActiveConversationId(target.id);
          try {
            localStorage.setItem(ACTIVE_ID_KEY, String(target.id));
            const url = new URL(window.location.href);
            url.searchParams.set("c", String(target.id));
            window.history.replaceState(null, "", url.toString());
          } catch {}
          const msgs = await getMessages(target.id, token);
          setMessages(msgs);
        }
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Failed to initialize chat";
        setError(msg);
        handleAuthFailure(err);
      } finally {
        setLoading(false);
      }
    }
    init();
  }, [getAuthToken, handleAuthFailure]);

  const clearError = useCallback(() => setError(null), []);

  return (
    <ConversationContext.Provider
      value={{
        conversations,
        activeConversationId,
        messages,
        loading,
        sending,
        error,
        creating,
        selectConversation,
        createNewConversation,
        sendCurrentMessage,
        refreshConversations,
        clearError,
      }}
    >
      {children}
    </ConversationContext.Provider>
  );
}

export function useConversation() {
  const ctx = useContext(ConversationContext);
  if (!ctx) {
    throw new Error("useConversation must be used within ConversationProvider");
  }
  return ctx;
}
