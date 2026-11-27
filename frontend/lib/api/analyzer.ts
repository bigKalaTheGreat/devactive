import { apiClient } from "./client";

export type AnalyzerAssistInput = {
  code: string;
  language: string;
  analysisText: string;
  instruction: string;
  parentSessionId?: number | null;
};

export type AnalyzerAssistResponse = {
  assistance_text: string;
  provider: string;
  model_name: string;
  latency_ms: number;
  session_id: number | null;
  persisted: boolean;
};

export type AnalyzerSessionItem = {
  id: number;
  engine: string;
  title: string | null;
  code: string;
  language: string;
  instruction: string;
  result: string;
  provider: string | null;
  model_name: string | null;
  latency_ms: number | null;
  inference_source: string | null;
  parent_session_id: number | null;
  created_at: string;
};

export type AnalyzerSessionListResponse = {
  items: AnalyzerSessionItem[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
};

export type AnalyzerSessionCreateInput = {
  engine: string;
  title?: string | null;
  code: string;
  language: string;
  instruction: string;
  result: string;
  provider?: string | null;
  model_name?: string | null;
  latency_ms?: number | null;
  inference_source?: string | null;
  parent_session_id?: number | null;
};

export type AnalyzerSessionCreateResponse = AnalyzerSessionItem;

/** Minimal client shape used by the analyzer API functions. */
export type AnalyzerClient = <T>(
  endpoint: string,
  options: { method: string; token: string; body?: string },
) => Promise<T>;

async function defaultClient<T>(
  endpoint: string,
  options: { method: string; token: string; body?: string },
): Promise<T> {
  return apiClient<T>(endpoint, options);
}

export async function assistAnalyzer(
  token: string,
  input: AnalyzerAssistInput,
  client: AnalyzerClient = defaultClient,
): Promise<AnalyzerAssistResponse> {
  const { parentSessionId, ...rest } = input;
  return client<AnalyzerAssistResponse>("/analyzer/assist", {
    method: "POST",
    token,
    body: JSON.stringify({
      ...rest,
      ...(parentSessionId !== undefined ? { parent_session_id: parentSessionId } : {}),
    }),
  });
}

export async function listSessions(
  token: string,
  { limit, offset }: { limit?: number; offset?: number } = {},
  client: AnalyzerClient = defaultClient,
): Promise<AnalyzerSessionListResponse> {
  const params = new URLSearchParams();
  if (limit !== undefined) params.set("limit", String(limit));
  if (offset !== undefined) params.set("offset", String(offset));
  const query = params.toString();
  const endpoint = query ? `/analyzer/sessions?${query}` : "/analyzer/sessions";
  return client<AnalyzerSessionListResponse>(endpoint, {
    method: "GET",
    token,
  });
}

export async function getSession(
  token: string,
  sessionId: number,
  client: AnalyzerClient = defaultClient,
): Promise<AnalyzerSessionItem> {
  return client<AnalyzerSessionItem>(`/analyzer/sessions/${sessionId}`, {
    method: "GET",
    token,
  });
}

export async function deleteSession(
  token: string,
  sessionId: number,
  client: AnalyzerClient = defaultClient,
): Promise<{ ok: boolean; message: string }> {
  return client<{ ok: boolean; message: string }>(
    `/analyzer/sessions/${sessionId}`,
    {
      method: "DELETE",
      token,
    },
  );
}

export async function persistSession(
  token: string,
  input: AnalyzerSessionCreateInput,
  client: AnalyzerClient = defaultClient,
): Promise<AnalyzerSessionCreateResponse> {
  return client<AnalyzerSessionCreateResponse>("/analyzer/sessions", {
    method: "POST",
    token,
    body: JSON.stringify(input),
  });
}
