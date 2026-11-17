import { apiClient } from "./client";

export type AnalyzerAssistInput = {
  code: string;
  language: string;
  analysisText: string;
  instruction: string;
};

export type AnalyzerAssistResponse = {
  assistance_text: string;
  provider: string;
  model_name: string;
  latency_ms: number;
};

export async function assistAnalyzer(
  token: string,
  input: AnalyzerAssistInput,
): Promise<AnalyzerAssistResponse> {
  return apiClient<AnalyzerAssistResponse>("/analyzer/assist", {
    method: "POST",
    token,
    body: JSON.stringify(input),
  });
}
