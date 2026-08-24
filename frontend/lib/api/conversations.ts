import { apiClient } from "./client";

export type Conversation = {
  id: number;
  title: string;
  user_id: number;
  created_at: string;
  updated_at?: string;
};

export async function getConversations(
  token: string,
): Promise<Conversation[]> {
  return apiClient<Conversation[]>(
    "/conversations/",
    {
      method: "GET",
      token,
    },
  );
}

export async function createConversation(
  token: string,
): Promise<Conversation> {
  return apiClient<Conversation>(
    "/conversations/",
    {
      method: "POST",
      token,
    },
  );
}