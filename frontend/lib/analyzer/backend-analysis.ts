/**
 * DevActive Code Analyzer — backend request helper.
 *
 * Sends code analysis through the authenticated DevActive backend
 * (POST /analyzer/analyze) instead of any in-browser inference.
 * The HTTP client is injected so tests can use a mock and never
 * perform a real network request.
 */

export interface BackendAnalyzerInput {
  code: string;
  language: string;
  instruction: string;
}

export interface BackendApiResponse {
  analysis_text: string;
  provider: string;
  model_name: string;
  latency_ms: number;
  session_id: number | null;
  persisted: boolean;
}

export interface BackendAnalysisSuccess {
  ok: true;
  analysisText: string;
  provider: string;
  modelName: string;
  latencyMs: number;
  sessionId: number | null;
  persisted: boolean;
}

export interface BackendAnalysisFailure {
  ok: false;
  code: string;
  message: string;
}

export type BackendAnalysisResult =
  | BackendAnalysisSuccess
  | BackendAnalysisFailure;

/** Request for interactive assistance via the backend analyzer. */
export interface BackendAssistInput {
  code: string;
  language: string;
  analysisText: string;
  instruction: string;
  parentSessionId?: number | null;
}

/** Response from the backend analyzer assistance endpoint. */
export interface BackendAssistResponse {
  assistance_text: string;
  provider: string;
  model_name: string;
  latency_ms: number;
  session_id: number | null;
  persisted: boolean;
}

/** Successful assistance result from the backend. */
export interface BackendAssistSuccess {
  ok: true;
  assistanceText: string;
  provider: string;
  modelName: string;
  latencyMs: number;
  sessionId: number | null;
  persisted: boolean;
}

/** Failed assistance result from the backend. */
export interface BackendAssistFailure {
  ok: false;
  code: string;
  message: string;
  latencyMs: number;
}

export type BackendAssistResult =
  | BackendAssistSuccess
  | BackendAssistFailure;

/** Minimal shape of the client used to reach the backend. */
export type BackendClient = (
  endpoint: string,
  options: { method: string; token: string; body: string },
) => Promise<BackendApiResponse>;

function messageOf(error: unknown): string {
  if (error instanceof Error && error.message.trim()) return error.message;
  return String(error ?? "");
}

function statusOf(error: unknown): number | null {
  if (
    typeof error === "object" &&
    error !== null &&
    "status" in error &&
    typeof (error as { status: unknown }).status === "number"
  ) {
    return (error as { status: number }).status;
  }
  return null;
}

/**
 * Run one analysis through the DevActive backend. Throws nothing: all
 * failures (missing auth, invalid input, API or network errors) are
 * returned as data so the UI can render them explicitly.
 */
export async function analyzeViaBackend(
  token: string | null,
  input: BackendAnalyzerInput,
  client: BackendClient,
): Promise<BackendAnalysisResult> {
  if (!token) {
    return {
      ok: false,
      code: "unauthenticated",
      message: "You are not signed in. Please log in and try again.",
    };
  }
  if (!input.code.trim()) {
    return {
      ok: false,
      code: "empty-code",
      message: "Paste source code before running the analysis.",
    };
  }
  if (!input.language.trim()) {
    return {
      ok: false,
      code: "empty-language",
      message: "Select a language before running the analysis.",
    };
  }
  if (!input.instruction.trim()) {
    return {
      ok: false,
      code: "empty-instruction",
      message: "Enter an instruction before running the analysis.",
    };
  }

  let response: BackendApiResponse;
  try {
    response = await client("/analyzer/analyze", {
      method: "POST",
      token,
      body: JSON.stringify(input),
    });
  } catch (error) {
    const status = statusOf(error);
    if (status === 401) {
      return {
        ok: false,
        code: "unauthenticated",
        message: "Your session has expired. Please log in and try again.",
      };
    }
    if (status !== null) {
      const detail = messageOf(error);
      return {
        ok: false,
        code: `http-${status}`,
        message:
          detail.trim().length > 0
            ? detail
            : `Analysis failed with status ${status}.`,
      };
    }
    return {
      ok: false,
      code: "network",
      message:
        "A network error prevented the analysis request. Check connectivity and try again.",
    };
  }

  return {
    ok: true,
    analysisText: response.analysis_text,
    provider: response.provider,
    modelName: response.model_name,
    latencyMs: response.latency_ms,
    sessionId: response.session_id ?? null,
    persisted: response.persisted === true,
  };
}

/**
 * Run one interactive assistance request through the DevActive backend
 * (POST /analyzer/assist). Throws nothing: all failures are returned
 * as data so the UI can render them explicitly.
 */
export async function assistViaBackend(
  token: string | null,
  input: BackendAssistInput,
  client: BackendClient,
): Promise<BackendAssistResult> {
  if (!token) {
    return {
      ok: false,
      code: "unauthenticated",
      message: "You are not signed in. Please log in and try again.",
      latencyMs: 0,
    };
  }
  if (!input.code.trim()) {
    return {
      ok: false,
      code: "empty-code",
      message: "Paste source code before requesting assistance.",
      latencyMs: 0,
    };
  }
  if (!input.language.trim()) {
    return {
      ok: false,
      code: "empty-language",
      message: "Select a language before requesting assistance.",
      latencyMs: 0,
    };
  }
  if (!input.analysisText.trim()) {
    return {
      ok: false,
      code: "empty-analysis",
      message: "An analysis is required before requesting assistance.",
      latencyMs: 0,
    };
  }
  if (!input.instruction.trim()) {
    return {
      ok: false,
      code: "empty-instruction",
      message: "Enter an instruction before requesting assistance.",
      latencyMs: 0,
    };
  }

  let response: BackendAssistResponse;
  try {
    const { parentSessionId, ...rest } = input;
    response = (await client("/analyzer/assist", {
      method: "POST",
      token,
      body: JSON.stringify({
        ...rest,
        ...(parentSessionId !== undefined
          ? { parent_session_id: parentSessionId }
          : {}),
      }),
    })) as unknown as BackendAssistResponse;
  } catch (error) {
    const status = statusOf(error);
    if (status === 401) {
      return {
        ok: false,
        code: "unauthenticated",
        message: "Your session has expired. Please log in and try again.",
        latencyMs: 0,
      };
    }
    if (status !== null) {
      const detail = messageOf(error);
      return {
        ok: false,
        code: `http-${status}`,
        message:
          detail.trim().length > 0
            ? detail
            : `Assistance failed with status ${status}.`,
        latencyMs: 0,
      };
    }
    return {
      ok: false,
      code: "network",
      message:
        "A network error prevented the assistance request. Check connectivity and try again.",
      latencyMs: 0,
    };
  }

  return {
    ok: true,
    assistanceText: response.assistance_text,
    provider: response.provider,
    modelName: response.model_name,
    latencyMs: response.latency_ms,
    sessionId: response.session_id ?? null,
    persisted: response.persisted === true,
  };
}
