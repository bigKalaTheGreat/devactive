"use client";

/**
 * Firebase AI Logic hybrid model wiring for the Hybrid Code Analyzer.
 *
 * - Backend choice: Gemini Developer API (`GoogleAIBackend`), as approved
 *   for the initial integration. The Agent Platform backend is never used:
 *   it requires a billable Google Cloud project, which the Spark plan
 *   forbids.
 * - Inference mode: `PREFER_ON_DEVICE`; Firebase performs cloud fallback.
 * - The reported origin comes exclusively from `response.inferenceSource`
 *   ("ON_DEVICE" or "IN_CLOUD", Firebase AI Logic Web SDK 12.5.0+).
 * - `initializeDeviceModel()` is called from the user's Analyze click, which
 *   satisfies the user-activation requirement.
 * - App Check is fail-closed: without an initialized App Check (and its
 *   public site key) no request is sent at all.
 *
 * Browser support and on-device capability are deliberately separate:
 * `isHybridInferenceSupported()` reports whether the browser can run the
 * Firebase AI Logic Web SDK (cloud fallback included), while
 * `getOnDeviceCapability()` reports whether Chrome's Prompt API can serve
 * an on-device model. Neither is ever presented as proof of where a
 * request ran.
 */

import {
  getAI,
  getGenerativeModel,
  GoogleAIBackend,
  InferenceMode,
  type AI,
  type AIOptions,
  type GenerativeModel,
  type HybridParams,
} from "firebase/ai";
import type { FirebaseApp } from "firebase/app";
import { getFirebaseApp, getAppCheckStatus } from "./app";
import {
  DEFAULT_CLOUD_MODEL,
  getFirebaseWebConfig,
  sparkCompatibleModelError,
} from "./config";
import {
  detectBrowserSupport,
  detectOnDeviceCapability,
  readCapabilityEnvironment,
  type OnDeviceCapability,
} from "./capabilities";
import {
  createHybridModelFactory,
  prepareHybridModel,
  runHybridGeneration,
  type HybridRuntimeDeps,
  type HybridSdk,
  type HybridSdkModel,
} from "./hybrid-runtime";
import type {
  DeviceModelPreparation,
  RawModelResponse,
} from "../../lib/analyzer/hybrid-analysis";

let modelFactory: (() => HybridSdkModel) | null = null;

/** The real Firebase AI Logic SDK, adapted to the runtime contract. */
const firebaseSdk: HybridSdk = {
  getAI: (app, options) =>
    getAI(app as FirebaseApp, options as AIOptions) as AI,
  getGenerativeModel: (ai, params) =>
    getGenerativeModel(
      ai as AI,
      params as unknown as HybridParams,
    ) as unknown as GenerativeModel as HybridSdkModel,
  createBackend: () => new GoogleAIBackend(),
};

function getCloudModel(): string {
  return getFirebaseWebConfig()?.cloudModel ?? DEFAULT_CLOUD_MODEL;
}

function getModelFactory(): () => HybridSdkModel {
  if (modelFactory) return modelFactory;

  const config = getFirebaseWebConfig();
  if (!config) {
    throw new Error(
      "Firebase is not configured. Set the NEXT_PUBLIC_FIREBASE_* " +
        "environment variables before using the Hybrid Code Analyzer.",
    );
  }

  // Spark (no-billing) guard: never send a request to a model that
  // Firebase documents as requiring the pay-as-you-go Blaze plan.
  const modelError = sparkCompatibleModelError(config.cloudModel);
  if (modelError) {
    throw new Error(modelError);
  }

  modelFactory = createHybridModelFactory(firebaseSdk, {
    createApp: () => getFirebaseApp(),
    inferenceMode: InferenceMode.PREFER_ON_DEVICE,
    cloudModel: config.cloudModel,
    // Limited-use App Check tokens keep the integration compatible with
    // replay protection; baseline enforcement is unaffected.
    useLimitedUseAppCheckTokens: true,
  });

  return modelFactory;
}

function createRuntimeDeps(): HybridRuntimeDeps {
  return {
    createApp: () => getFirebaseApp(),
    appCheckStatus: () => getAppCheckStatus(),
    sdk: firebaseSdk,
    onDeviceCapability: getOnDeviceCapability,
    cloudModel: getCloudModel(),
    inferenceMode: InferenceMode.PREFER_ON_DEVICE,
    getModel: () => getModelFactory()(),
  };
}

/**
 * Browser compatibility for the Firebase AI Logic Web SDK.
 *
 * This is deliberately not an on-device claim: a browser without Chrome's
 * Prompt API still supports Firebase's cloud fallback and must not be
 * blocked from the hybrid engine.
 */
export function isHybridInferenceSupported(): boolean {
  return detectBrowserSupport(readCapabilityEnvironment()).supported;
}

/**
 * Whether an on-device model can be used in this browser. This is a
 * capability report, never an inference-origin report.
 */
export async function getOnDeviceCapability(): Promise<OnDeviceCapability> {
  return detectOnDeviceCapability(readCapabilityEnvironment());
}

/**
 * Prepare the hybrid model. Must be called from a user gesture (the
 * Analyze button). Reports download progress for the on-device model when
 * the SDK provides it.
 *
 * An unsupported or unavailable on-device model is reported, not fatal:
 * Firebase serves the request from the cloud under PREFER_ON_DEVICE.
 */
export async function ensureHybridModel(
  onProgress?: (fraction: number) => void,
): Promise<DeviceModelPreparation> {
  return prepareHybridModel(createRuntimeDeps(), onProgress);
}

/**
 * Single-turn code-analysis generation. Returns the raw text, the genuine
 * `inferenceSource` metadata, and the cloud model name when known.
 */
export async function generateHybridAnalysis(
  prompt: string,
): Promise<RawModelResponse> {
  return runHybridGeneration(createRuntimeDeps(), prompt);
}

/** Reset cached singletons (used by tests and hot reload). */
export function __resetHybridModelForTests(): void {
  modelFactory = null;
}
