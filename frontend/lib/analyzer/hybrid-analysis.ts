/**
 * Hybrid Code Analyzer — SDK-free core.
 *
 * This module contains no Firebase imports so its logic (prompt building,
 * origin reporting, error classification, orchestration) can be unit tested
 * with mocked model dependencies. It never contacts Baseten, Gemini, or any
 * other provider: the only execution path is the injected Firebase hybrid
 * model dependency.
 */

import type { OnDeviceCapability } from "../firebase/capabilities";

/** Inference origin confirmed by the Firebase response. Never fabricated. */
export type InferenceOrigin = "ON_DEVICE" | "IN_CLOUD";

/** Displayed when no genuine `inferenceSource` was present in the response. */
export const ORIGIN_UNCONFIRMED = "UNCONFIRMED" as const;

export type ReportedOrigin = InferenceOrigin | typeof ORIGIN_UNCONFIRMED;

export type AnalyzerErrorCode =
  | "not-configured"
  | "unsupported-browser"
  | "model-unavailable"
  | "app-check"
  | "quota"
  | "network"
  | "unknown";

export interface AnalyzerInput {
  code: string;
  language: string;
  instruction: string;
}

export interface RawModelResponse {
  text: string;
  inferenceSource: unknown;
  modelName?: string | null;
}

export interface HybridModelDeps {
  /**
   * Browser compatibility for the Firebase AI Logic Web SDK (cloud
   * fallback included). This says nothing about on-device execution.
   */
  isSupported: () => boolean | Promise<boolean>;
  /**
   * Prepares the on-device model. Called from the user's click handler.
   * Returns the detected device capability; an unavailable on-device model
   * is reported, not fatal, so Firebase's cloud fallback stays usable.
   */
  ensureModel: (
    onProgress?: (fraction: number) => void,
  ) => Promise<DeviceModelPreparation | void>;
  /** Single-turn generation through the Firebase hybrid model. */
  generate: (prompt: string) => Promise<RawModelResponse>;
  /** Reports whether on-device inference is possible in this browser. */
  onDeviceCapability?: () => Promise<OnDeviceCapability>;
  now: () => number;
}

/**
 * Result of preparing the on-device model. `deviceModelReady` describes
 * preparation only — it is never evidence that a request ran on-device.
 */
export interface DeviceModelPreparation {
  onDevice: OnDeviceCapability;
  deviceModelReady: boolean;
  deviceModelError?: string | null;
}

export interface HybridAnalysisSuccess {
  ok: true;
  analysisText: string;
  inferenceOrigin: ReportedOrigin;
  modelName: string | null;
  latencyMs: number;
  /** Browser capability for on-device inference (not an origin claim). */
  onDevice: OnDeviceCapability;
  /** Whether the on-device model was prepared successfully. */
  deviceModelReady: boolean;
}

export interface HybridAnalysisFailure {
  ok: false;
  code: AnalyzerErrorCode;
  message: string;
  latencyMs: number;
}

export type HybridAnalysisResult =
  | HybridAnalysisSuccess
  | HybridAnalysisFailure;

const MAX_CODE_CHARS = 12000;

/**
 * Build the single-turn prompt sent to the hybrid model. On-device
 * inference supports single-turn text generation only (not chat), so code
 * analysis is expressed as one self-contained prompt.
 */
export function buildAnalysisPrompt(input: AnalyzerInput): string {
  const language = input.language.trim() || "plaintext";
  const instruction = input.instruction.trim() || "Review this code.";
  const code =
    input.code.length > MAX_CODE_CHARS
      ? input.code.slice(0, MAX_CODE_CHARS) + "\n…[truncated]"
      : input.code;

  return [
    "You are a code analysis assistant. Follow the instruction for the",
    `given ${language} code. Be concise and specific.`,
    "",
    `Instruction: ${instruction}`,
    "",
    `Language: ${language}`,
    "",
    "Code:",
    "```",
    code,
    "```",
  ].join("\n");
}

/**
 * Return the reported origin only when the response carries a genuine,
 * exact `inferenceSource` value. Anything else yields null so the UI must
 * show UNCONFIRMED instead of inventing ON_DEVICE or IN_CLOUD.
 */
export function parseInferenceSource(value: unknown): InferenceOrigin | null {
  // The installed Firebase AI Logic SDK types `inferenceSource` as
  // "on_device" | "in_cloud"; documentation renders them uppercase. Accept
  // only these exact genuine values and normalize to the display labels.
  if (value === "on_device" || value === "ON_DEVICE") {
    return "ON_DEVICE";
  }
  if (value === "in_cloud" || value === "IN_CLOUD") {
    return "IN_CLOUD";
  }
  return null;
}

function messageOf(error: unknown): string {
  if (error instanceof Error) return error.message;
  return String(error);
}

/**
 * Classify a generation failure into a user-facing error. There is
 * deliberately no fallback to another provider: every branch is terminal
 * and reported to the user.
 */
export function classifyAnalyzerError(error: unknown): {
  code: AnalyzerErrorCode;
  message: string;
} {
  const raw = messageOf(error);
  const text = raw.toLowerCase();

  // Incomplete Firebase configuration is reported as its own terminal
  // error (never retried on another engine) with the underlying detail
  // preserved so the user can see which setting is missing.
  if (
    text.includes("not configured") ||
    text.includes("next_public_firebase")
  ) {
    return {
      code: "not-configured",
      message:
        raw.trim().length > 0
          ? raw
          : "Firebase configuration is incomplete. Set the required NEXT_PUBLIC_FIREBASE_* environment variables.",
    };
  }

  if (
    text.includes("app check") ||
    text.includes("appcheck") ||
    text.includes("app_check") ||
    text.includes("attestation") ||
    text.includes("failed-precondition")
  ) {
    return {
      code: "app-check",
      message:
        "Firebase App Check rejected the request. The app must be registered " +
        "with an App Check attestation provider before cloud inference can run.",
    };
  }

  if (
    text.includes("quota") ||
    text.includes("429") ||
    text.includes("resource-exhausted") ||
    text.includes("resource exhausted")
  ) {
    return {
      code: "quota",
      message:
        "The cloud model quota is exhausted or rate-limited. Try again later. " +
        "No other provider was used as a substitute.",
    };
  }

  if (
    text.includes("network") ||
    text.includes("fetch failed") ||
    text.includes("failed to fetch") ||
    text.includes("offline") ||
    text.includes("econnrefused") ||
    text.includes("timeout")
  ) {
    return {
      code: "network",
      message:
        "A network error prevented the analysis request. Check connectivity " +
        "and try again.",
    };
  }

  if (
    text.includes("not supported") ||
    text.includes("unsupported") ||
    text.includes("prompt api") ||
    text.includes("languagemodel")
  ) {
    return {
      code: "unsupported-browser",
      message:
        "The on-device model is not supported in this browser. On-device " +
        "inference requires desktop Chrome 139 or later with the Prompt API " +
        "and the required model capabilities.",
    };
  }

  if (
    text.includes("model") &&
    (text.includes("unavailable") ||
      text.includes("not available") ||
      text.includes("not found") ||
      text.includes("download"))
  ) {
    return {
      code: "model-unavailable",
      message:
        "The hybrid model is unavailable: the on-device model could not be " +
        "used and cloud fallback did not succeed. See the underlying error " +
        "for details.",
    };
  }

  return {
    code: "unknown",
    message:
      raw.trim().length > 0
        ? raw
        : "Analysis failed with an unknown error. No other provider was used.",
  };
}

/**
 * Run one analysis through the injected hybrid model dependency and report
 * the genuine inference origin. Throws nothing: all failures are returned
 * as data so the UI can render them explicitly.
 */
export async function runHybridAnalysis(
  deps: HybridModelDeps,
  input: AnalyzerInput,
  onProgress?: (fraction: number) => void,
): Promise<HybridAnalysisResult> {
  const started = deps.now();

  if (!input.code.trim()) {
    return {
      ok: false,
      code: "unknown",
      message: "Paste source code before running the analysis.",
      latencyMs: Math.max(0, deps.now() - started),
    };
  }

  let supported = false;
  try {
    supported = await deps.isSupported();
  } catch {
    supported = false;
  }
  if (!supported) {
    return {
      ok: false,
      code: "unsupported-browser",
      message:
        "This browser cannot run the Firebase AI Logic Web SDK, so the " +
        "Firebase Hybrid engine is unavailable here. The DevActive Backend " +
        "engine remains available and is never selected automatically.",
      latencyMs: Math.max(0, deps.now() - started),
    };
  }

  // Capability is reported separately from the inference origin: a browser
  // that supports the SDK may still have no usable on-device model.
  let onDevice: OnDeviceCapability = "unknown";
  if (deps.onDeviceCapability) {
    try {
      onDevice = await deps.onDeviceCapability();
    } catch {
      onDevice = "unknown";
    }
  }

  let preparation: DeviceModelPreparation | void;
  try {
    preparation = await deps.ensureModel(onProgress);
  } catch (error) {
    const classified = classifyAnalyzerError(error);
    return {
      ok: false,
      code:
        classified.code === "unknown"
          ? "model-unavailable"
          : classified.code,
      message: classified.message,
      latencyMs: Math.max(0, deps.now() - started),
    };
  }

  const deviceModelReady = preparation?.deviceModelReady ?? false;
  if (preparation?.onDevice) {
    onDevice = preparation.onDevice;
  }

  try {
    const response = await deps.generate(buildAnalysisPrompt(input));
    const origin = parseInferenceSource(response.inferenceSource);
    const analysisText = response.text.trim();

    if (!analysisText) {
      return {
        ok: false,
        code: "unknown",
        message:
          "The model returned an empty analysis. No other provider was used.",
        latencyMs: Math.max(0, deps.now() - started),
      };
    }

    return {
      ok: true,
      analysisText,
      inferenceOrigin: origin ?? ORIGIN_UNCONFIRMED,
      modelName: response.modelName ?? null,
      latencyMs: Math.max(0, deps.now() - started),
      onDevice,
      deviceModelReady,
    };
  } catch (error) {
    const classified = classifyAnalyzerError(error);
    return {
      ok: false,
      code: classified.code,
      message: classified.message,
      latencyMs: Math.max(0, deps.now() - started),
    };
  }
}

/**
 * Build the single-turn prompt sent to the hybrid model for an assistance
 * request (correction, explanation, follow-up). The prompt preserves the
 * original code and prior analysis as context so the response is grounded
 * in the actual submission and findings.
 */
export function buildAssistPrompt(input: {
  code: string;
  language: string;
  analysisText: string;
  instruction: string;
}): string {
  const language = input.language.trim() || "plaintext";
  const instruction = input.instruction.trim() || "Help me improve this code.";
  const analysisText = input.analysisText.trim() || "No prior analysis available.";
  const code =
    input.code.length > MAX_CODE_CHARS
      ? input.code.slice(0, MAX_CODE_CHARS) + "\n…[truncated]"
      : input.code;

  return [
    "You are a code analysis assistant helping a user understand and " +
      "improve their code. Be concise and specific.",
    "",
    `Original code (${language}):`,
    "```",
    code,
    "```",
    "",
    "Previous analysis:",
    analysisText,
    "",
    "User request:",
    instruction,
    "",
    "Provide a helpful response. If you suggest code changes, clearly mark " +
      "them as proposed corrections and explain what they do. Do not claim " +
      "that any changes have been applied to the user's project files, and " +
      "do not claim the correction has been tested or independently verified.",
  ].join("\n");
}

/**
 * Result of an interactive assistance request through the hybrid model.
 */
export interface HybridAssistSuccess {
  ok: true;
  assistanceText: string;
  inferenceOrigin: ReportedOrigin;
  modelName: string | null;
  latencyMs: number;
  onDevice: OnDeviceCapability;
  deviceModelReady: boolean;
}

export interface HybridAssistFailure {
  ok: false;
  code: AnalyzerErrorCode;
  message: string;
  latencyMs: number;
}

export type HybridAssistResult =
  | HybridAssistSuccess
  | HybridAssistFailure;

/**
 * Run one assistance request through the injected hybrid model dependency.
 * Preserves the original code and analysis as context, and reports the
 * genuine inference origin. Throws nothing: all failures are returned
 * as data so the UI can render them explicitly.
 */
export async function assistHybridAnalysis(
  deps: HybridModelDeps,
  input: {
    code: string;
    language: string;
    analysisText: string;
    instruction: string;
  },
  onProgress?: (fraction: number) => void,
): Promise<HybridAssistResult> {
  const started = deps.now();

  if (!input.code.trim()) {
    return {
      ok: false,
      code: "unknown",
      message: "Paste source code before requesting assistance.",
      latencyMs: Math.max(0, deps.now() - started),
    };
  }
  if (!input.analysisText.trim()) {
    return {
      ok: false,
      code: "unknown",
      message: "An analysis is required before requesting assistance.",
      latencyMs: Math.max(0, deps.now() - started),
    };
  }
  if (!input.instruction.trim()) {
    return {
      ok: false,
      code: "unknown",
      message: "Enter an instruction before requesting assistance.",
      latencyMs: Math.max(0, deps.now() - started),
    };
  }

  let supported = false;
  try {
    supported = await deps.isSupported();
  } catch {
    supported = false;
  }
  if (!supported) {
    return {
      ok: false,
      code: "unsupported-browser",
      message:
        "This browser cannot run the Firebase AI Logic Web SDK, so the " +
        "Firebase Hybrid engine is unavailable here. The DevActive Backend " +
        "engine remains available and is never selected automatically.",
      latencyMs: Math.max(0, deps.now() - started),
    };
  }

  let onDevice: OnDeviceCapability = "unknown";
  if (deps.onDeviceCapability) {
    try {
      onDevice = await deps.onDeviceCapability();
    } catch {
      onDevice = "unknown";
    }
  }

  let preparation: DeviceModelPreparation | void;
  try {
    preparation = await deps.ensureModel(onProgress);
  } catch (error) {
    const classified = classifyAnalyzerError(error);
    return {
      ok: false,
      code:
        classified.code === "unknown"
          ? "model-unavailable"
          : classified.code,
      message: classified.message,
      latencyMs: Math.max(0, deps.now() - started),
    };
  }

  const deviceModelReady = preparation?.deviceModelReady ?? false;
  if (preparation?.onDevice) {
    onDevice = preparation.onDevice;
  }

  try {
    const response = await deps.generate(buildAssistPrompt(input));
    const origin = parseInferenceSource(response.inferenceSource);
    const assistanceText = response.text.trim();

    if (!assistanceText) {
      return {
        ok: false,
        code: "unknown",
        message:
          "The model returned an empty response. No other provider was used.",
        latencyMs: Math.max(0, deps.now() - started),
      };
    }

    return {
      ok: true,
      assistanceText,
      inferenceOrigin: origin ?? ORIGIN_UNCONFIRMED,
      modelName: response.modelName ?? null,
      latencyMs: Math.max(0, deps.now() - started),
      onDevice,
      deviceModelReady,
    };
  } catch (error) {
    const classified = classifyAnalyzerError(error);
    return {
      ok: false,
      code: classified.code,
      message: classified.message,
      latencyMs: Math.max(0, deps.now() - started),
    };
  }
}
