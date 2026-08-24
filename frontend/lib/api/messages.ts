import { apiClient } from "./client";

export type ApiMessage = {
  id: number;
  conversation_id: number;
  role: "user" | "assistant";
  content: string;
  created_at: string;
};

export type SendMessageResponse = {
  user_message: ApiMessage;
  assistant_message: ApiMessage;
};

export async function getMessages(
  conversationId: number,
  token: string,
): Promise<ApiMessage[]> {
  return apiClient<ApiMessage[]>(
    `/conversations/${conversationId}/messages`,
    {
      method: "GET",
      token,
    },
  );
}

export async function sendMessage(
  conversationId: number,
  content: string,
  token: string,
): Promise<SendMessageResponse> {
  return apiClient<SendMessageResponse>(
    `/conversations/${conversationId}/messages`,
    {
      method: "POST",
      token,
      body: JSON.stringify({
        content,
      }),
    },
  );
}