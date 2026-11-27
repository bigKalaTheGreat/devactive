/**
 * Dual-Engine Analyzer — engine selection and strict dispatch.
 *
 * Two independently selectable engines exist on /analyze:
 *   - "backend":  the DevActive backend analyzer (POST /analyzer/analyze)
 *   - "firebase": Firebase AI Logic hybrid inference (PREFER_ON_DEVICE)
 *
 * Dispatch is strictly isolated: exactly one dependency is invoked per
 * run. There is no automatic fallback between engines and no silent
 * substitution of one provider for the other — a failure is returned as
 * data for the selected engine only.
 *
 * This module contains no Firebase or network imports so its logic can
 * be unit tested with injected mocks. Per AGENTS.md §15, mocked tests
 * never prove genuine on-device inference.
 */
import type { BackendAnalysisResult } from "./backend-analysis";
import type { HybridAnalysisResult, ReportedOrigin } from "./hybrid-analysis";

export type AnalyzerEngine = "backend" | "firebase";

/** Product decision: DevActive Backend is the default selection. */
export const DEFAULT_ENGINE: AnalyzerEngine = "backend";

export const ENGINE_LABELS: Record<AnalyzerEngine, string> = {
  backend: "DevActive Backend",
  firebase: "Firebase Hybrid",
};

export interface EngineAnalyzeInput {
  code: string;
  language: string;
  instruction: string;
}

export interface EngineDeps {
  /** Invoked only when the backend engine is selected. */
  backend: (input: EngineAnalyzeInput) => Promise<BackendAnalysisResult>;
  /** Invoked only when the Firebase engine is selected. */
  firebase: (input: EngineAnalyzeInput) => Promise<HybridAnalysisResult>;
}

export type EngineDispatchResult =
  | { engine: "backend"; result: BackendAnalysisResult }
  | { engine: "firebase"; result: HybridAnalysisResult };

/**
 * Run one analysis on exactly one engine.
 *
 * The selected engine's dependency is the only one called. Failures are
 * returned untouched as that engine's result — never retried on the
 * other engine. An unknown engine value fails explicitly without
 * invoking either dependency.
 */
export async function runEngineAnalysis(
  engine: AnalyzerEngine,
  input: EngineAnalyzeInput,
  deps: EngineDeps,
): Promise<EngineDispatchResult> {
  if (engine === "backend") {
    const result = await deps.backend(input);
    return { engine: "backend", result };
  }
  if (engine === "firebase") {
    const result = await deps.firebase(input);
    return { engine: "firebase", result };
  }
  throw new Error(
    `Unknown analyzer engine: ${String(engine)}. No engine was run.`,
  );
}

/** Input for interactive assistance (correction, explanation, follow-up). */
export interface EngineAssistInput {
  code: string;
  language: string;
  analysisText: string;
  instruction: string;
  parentSessionId?: number | null;
}

/** Successful assistance result. */
export interface EngineAssistSuccess {
  ok: true;
  assistanceText: string;
  provider?: string | null;
  modelName?: string | null;
  latencyMs: number;
  /** Genuine Firebase inference origin (Firebase results only). */
  inferenceOrigin?: ReportedOrigin | null;
}

/** Failed assistance result. */
export interface EngineAssistFailure {
  ok: false;
  code: string;
  message: string;
  latencyMs: number;
}

export type EngineAssistResult =
  | EngineAssistSuccess
  | EngineAssistFailure;

/** Dependencies for engine assistance dispatch. */
export interface EngineAssistDeps {
  /** Invoked only when the backend engine is selected. */
  backend: (input: EngineAssistInput) => Promise<EngineAssistResult>;
  /** Invoked only when the Firebase engine is selected. */
  firebase: (input: EngineAssistInput) => Promise<EngineAssistResult>;
}

/**
 * Run one assistance request on exactly one engine, using the same engine
 * that produced the original analysis. Strictly isolated — no fallback.
 */
export async function runEngineAssistance(
  engine: AnalyzerEngine,
  input: EngineAssistInput,
  deps: EngineAssistDeps,
): Promise<{ engine: AnalyzerEngine; result: EngineAssistResult }> {
  if (engine === "backend") {
    const result = await deps.backend(input);
    return { engine: "backend", result };
  }
  if (engine === "firebase") {
    const result = await deps.firebase(input);
    return { engine: "firebase", result };
  }
  throw new Error(
    `Unknown analyzer engine: ${String(engine)}. No assistance was run.`,
  );
}

/**
 * Display label for a genuine Firebase inference origin.
 *
 * Only the SDK-confirmed values are shown verbatim; missing or unknown
 * metadata is displayed as "ORIGIN UNCONFIRMED" — never fabricated.
 * These labels must only be rendered for Firebase Hybrid results.
 */
export function originBadgeText(origin: ReportedOrigin): string {
  return origin === "UNCONFIRMED" ? "ORIGIN UNCONFIRMED" : origin;
}

/** Styling for the inference-origin badge (Firebase results only). */
export function originBadgeClass(origin: ReportedOrigin): string {
  if (origin === "ON_DEVICE") {
    return "rounded-full border border-green-200 bg-green-50 px-2.5 py-1 font-medium text-green-800";
  }
  if (origin === "IN_CLOUD") {
    return "rounded-full border border-amber-200 bg-amber-50 px-2.5 py-1 font-medium text-amber-800";
  }
  return "rounded-full border border-gray-200 bg-gray-100 px-2.5 py-1 font-medium text-gray-600";
}
