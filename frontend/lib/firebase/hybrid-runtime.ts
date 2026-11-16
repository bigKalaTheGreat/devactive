/**
 * Firebase AI Logic hybrid runtime — SDK-agnostic core.
 *
 * Contains no Firebase imports, so every rule below can be unit tested
 * with a mocked SDK. The real Firebase wiring lives in analyzer-model.ts.
 *
 * Rules enforced here:
 *  - App Check is fail-closed. Without a valid App Check status no
 *    request is ever sent and the failure names the missing setting.
 *  - `PREFER_ON_DEVICE` is preserved and Firebase performs its own cloud
 *    fallback. Nothing here switches providers.
 *  - An unavailable on-device model never disables a supported cloud
 *    fallback: device preparation problems are reported, not fatal.
 *  - The inference origin is taken only from Firebase response metadata.
 *    It is never inferred, defaulted or simulated.
 */

import type { OnDeviceCapability } from "./capabilities";
import type {
  DeviceModelPreparation,
  RawModelResponse,
} from "../analyzer/hybrid-analysis";

export interface HybridSdkModel {
  initializeDeviceModel(
    onProgress?: (progress: number) => void,
  ): Promise<void>;
  generateContent(prompt: string): Promise<{
    response?: {
      text?: () => string;
      inferenceSource?: unknown;
    };
  }>;
}

export interface HybridSdk {
  getAI(
    app: unknown,
    options: { backend: unknown; useLimitedUseAppCheckTokens?: boolean },
  ): unknown;
  getGenerativeModel(
    ai: unknown,
    params: { mode: string; inCloudParams?: { model: string } },
  ): HybridSdkModel;
  /** Creates the Gemini Developer API backend (GoogleAIBackend). */
  createBackend(): unknown;
}

export interface HybridRuntimeDeps {
  /** Creates or returns the Firebase app. Throws when not configured. */
  createApp(): unknown;
  /** Fail-closed App Check status; a non-null error blocks all requests. */
  appCheckStatus(): { error: string | null };
  sdk: HybridSdk;
  /** Reports whether on-device inference is possible in this browser. */
  onDeviceCapability(): Promise<OnDeviceCapability>;
  /** Resolved cloud-hosted fallback model, or null to use the SDK default. */
  cloudModel: string | null;
  /** Inference mode passed to the SDK (PREFER_ON_DEVICE). */
  inferenceMode: string;
  /** Returns the hybrid model instance (usually cached). */
  getModel(): HybridSdkModel;
}

export interface HybridModelOptions {
  createApp: () => unknown;
  inferenceMode: string;
  cloudModel: string | null;
  useLimitedUseAppCheckTokens?: boolean;
}

function messageOf(error: unknown): string {
  if (error instanceof Error) return error.message;
  return String(error ?? "");
}

/**
 * Device-preparation failures that must stay fatal: App Check and
 * configuration problems affect the cloud fallback too. Everything else
 * (unsupported browser, model not downloadable, ...) is a device-only
 * problem that Firebase's own cloud fallback can still serve.
 */
function isFatalDeviceError(error: unknown): boolean {
  const text = messageOf(error).toLowerCase();

  return (
    text.includes("app check") ||
    text.includes("appcheck") ||
    text.includes("app_check") ||
    text.includes("attestation") ||
    text.includes("failed-precondition") ||
    text.includes("not configured") ||
    text.includes("next_public_firebase")
  );
}

/**
 * Fail-closed App Check gate. Throws with the exact configuration error
 * so the caller can report it verbatim.
 */
export function assertAppCheckReady(deps: HybridRuntimeDeps): void {
  const status = deps.appCheckStatus();
  if (status.error) {
    throw new Error(status.error);
  }
}

/**
 * Build a cached model factory around the Firebase SDK.
 *
 * The factory is created once per configuration so the AI instance and
 * its App Check binding are reused across requests.
 */
export function createHybridModelFactory(
  sdk: HybridSdk,
  options: HybridModelOptions,
): () => HybridSdkModel {
  let model: HybridSdkModel | null = null;

  return () => {
    if (model) return model;

    const ai = sdk.getAI(options.createApp(), {
      backend: sdk.createBackend(),
      ...(options.useLimitedUseAppCheckTokens
        ? { useLimitedUseAppCheckTokens: true }
        : {}),
    });

    model = sdk.getGenerativeModel(ai, {
      mode: options.inferenceMode,
      ...(options.cloudModel
        ? { inCloudParams: { model: options.cloudModel } }
        : {}),
    });

    return model;
  };
}

/**
 * Prepare the on-device model after a user gesture.
 *
 * Returns the detected capability and whether the device model became
 * ready. An unsupported or unavailable on-device model is not an error:
 * under PREFER_ON_DEVICE Firebase serves the request from the cloud
 * instead.
 */
export async function prepareHybridModel(
  deps: HybridRuntimeDeps,
  onProgress?: (fraction: number) => void,
): Promise<DeviceModelPreparation> {
  assertAppCheckReady(deps);

  const capability = await deps.onDeviceCapability();

  if (capability === "unsupported" || capability === "unavailable") {
    return {
      onDevice: capability,
      deviceModelReady: false,
      deviceModelError: null,
    };
  }

  const model = deps.getModel();

  try {
    await model.initializeDeviceModel((progress: number) => {
      if (typeof progress === "number" && onProgress) {
        onProgress(Math.min(1, Math.max(0, progress)));
      }
    });

    return {
      onDevice: capability,
      deviceModelReady: true,
      deviceModelError: null,
    };
  } catch (error) {
    if (isFatalDeviceError(error)) {
      throw error;
    }

    // Device-only failure: report it and let Firebase's cloud fallback
    // serve the request.
    return {
      onDevice: capability,
      deviceModelReady: false,
      deviceModelError: messageOf(error),
    };
  }
}

/**
 * Run one single-turn generation through the hybrid model.
 *
 * The returned `inferenceSource` is the genuine Firebase response
 * metadata. When it is absent the caller must display UNCONFIRMED
 * rather than assume where the request ran.
 */
export async function runHybridGeneration(
  deps: HybridRuntimeDeps,
  prompt: string,
): Promise<RawModelResponse> {
  assertAppCheckReady(deps);

  const model = deps.getModel();
  const result = await model.generateContent(prompt);
  const response = result.response ?? {};

  const text = typeof response.text === "function" ? response.text() : "";

  return {
    text,
    inferenceSource: response.inferenceSource,
    modelName: deps.cloudModel,
  };
}
