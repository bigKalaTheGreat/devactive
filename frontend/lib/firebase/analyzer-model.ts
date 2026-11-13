"use client";

/**
 * Firebase AI Logic hybrid model wiring for the Hybrid Code Analyzer.
 *
 * - Backend choice: Gemini Developer API (`GoogleAIBackend`), as approved
 *   for the initial integration. Switch to the Agent Platform backend only
 *   if the Firebase project configuration requires it.
 * - Inference mode: `PREFER_ON_DEVICE`; Firebase performs cloud fallback.
 * - The reported origin comes exclusively from `response.inferenceSource`
 *   ("ON_DEVICE" or "IN_CLOUD", Firebase AI Logic Web SDK 12.5.0+).
 * - `initializeDeviceModel()` is called from the user's Analyze click, which
 *   satisfies the user-activation requirement.
 */

import {
  getAI,
  getGenerativeModel,
  GoogleAIBackend,
  InferenceMode,
  type GenerativeModel,
} from "firebase/ai";
import { getFirebaseApp, getAppCheckStatus } from "./app";
import { getFirebaseWebConfig } from "./config";
import type { RawModelResponse } from "@/lib/analyzer/hybrid-analysis";

let model: GenerativeModel | null = null;

export function isHybridInferenceSupported(): boolean {
  // Hybrid on-device inference needs Chrome's Prompt API surface, which
  // Firebase AI Logic uses under the hood. Cloud-only paths still require
  // a configured Firebase project.
  if (typeof window === "undefined") return false;
  const w = window as unknown as Record<string, unknown>;
  return (
    typeof w.LanguageModel !== "undefined" ||
    (navigator as Navigator & { userAgentData?: unknown }).userAgent !==
      undefined
  );
}

function getModel(): GenerativeModel {
  if (model) return model;

  const config = getFirebaseWebConfig();
  if (!config) {
    throw new Error(
      "Firebase is not configured. Set the NEXT_PUBLIC_FIREBASE_* " +
        "environment variables before using the Hybrid Code Analyzer.",
    );
  }

  const ai = getAI(getFirebaseApp(), { backend: new GoogleAIBackend() });

  model = getGenerativeModel(ai, {
    mode: InferenceMode.PREFER_ON_DEVICE,
    ...(config.cloudModel
      ? { inCloudParams: { model: config.cloudModel } }
      : {}),
  });

  return model;
}

/**
 * Prepare the hybrid model. Must be called from a user gesture (the
 * Analyze button). Reports download progress for the on-device model when
 * the SDK provides it.
 */
export async function ensureHybridModel(
  onProgress?: (fraction: number) => void,
): Promise<void> {
  const status = getAppCheckStatus();
  if (status.error) {
    throw new Error(status.error);
  }

  const current = getModel();
  await current.initializeDeviceModel((progress: number) => {
    if (typeof progress === "number" && onProgress) {
      onProgress(Math.min(1, Math.max(0, progress)));
    }
  });
}

/**
 * Single-turn code-analysis generation. Returns the raw text, the genuine
 * `inferenceSource` metadata, and the cloud model name when known.
 */
export async function generateHybridAnalysis(
  prompt: string,
): Promise<RawModelResponse> {
  const current = getModel();
  const result = await current.generateContent(prompt);
  const response = result.response as {
    text?: () => string;
    inferenceSource?: unknown;
  };

  const text =
    typeof response.text === "function" ? response.text() : "";

  const config = getFirebaseWebConfig();

  return {
    text,
    inferenceSource: response.inferenceSource,
    modelName: config?.cloudModel ?? null,
  };
}

/** Reset cached singletons (used by tests and hot reload). */
export function __resetHybridModelForTests(): void {
  model = null;
}
