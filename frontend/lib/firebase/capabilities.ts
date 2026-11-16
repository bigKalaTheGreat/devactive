/**
 * Browser capability detection for the Hybrid Code Analyzer.
 *
 * Three different questions are answered separately and never conflated:
 *
 *  1. Browser compatibility — can this environment run the Firebase AI
 *     Logic Web SDK at all (cloud fallback included)? This is what gates
 *     the hybrid path; it says nothing about on-device execution.
 *  2. On-device capability — does this browser expose Chrome's Prompt
 *     API (`LanguageModel`) and is the on-device model usable
 *     (available / downloading / downloadable / unavailable)?
 *  3. Inference origin — where a request actually ran. Never inferred
 *     here: it comes only from Firebase response metadata
 *     (`response.inferenceSource`).
 *
 * This module has no imports so it can be unit tested directly.
 */

export type BrowserSupportReason = "no-browser" | "no-fetch";

export interface BrowserSupport {
  supported: boolean;
  reason: BrowserSupportReason | null;
  message: string | null;
}

/**
 * On-device model availability, mirroring Chrome's Prompt API
 * `LanguageModel.availability()` values.
 */
export type OnDeviceCapability =
  | "available"
  | "downloading"
  | "downloadable"
  | "unavailable"
  | "unsupported"
  | "unknown";

export interface CapabilityEnvironment {
  hasWindow: boolean;
  hasFetch: boolean;
  languageModel: {
    availability?: () => Promise<string> | string;
  } | null;
}

/** Read the current environment without touching the network. */
export function readCapabilityEnvironment(): CapabilityEnvironment {
  if (typeof window === "undefined") {
    return { hasWindow: false, hasFetch: false, languageModel: null };
  }

  const scope = window as unknown as {
    LanguageModel?: CapabilityEnvironment["languageModel"];
  };

  return {
    hasWindow: true,
    hasFetch: typeof globalThis.fetch === "function",
    languageModel: scope.LanguageModel ?? null,
  };
}

/**
 * Browser compatibility only. A browser that cannot run on-device
 * inference can still run Firebase's cloud fallback, so this never
 * reports on-device support.
 */
export function detectBrowserSupport(
  env: CapabilityEnvironment,
): BrowserSupport {
  if (!env.hasWindow) {
    return {
      supported: false,
      reason: "no-browser",
      message:
        "Firebase AI Logic runs in the browser only. Open the analyzer in a " +
        "browser to use the Firebase Hybrid engine.",
    };
  }

  if (!env.hasFetch) {
    return {
      supported: false,
      reason: "no-fetch",
      message:
        "This browser environment cannot make network requests, so Firebase " +
        "AI Logic cannot run here.",
    };
  }

  return { supported: true, reason: null, message: null };
}

/**
 * Detect whether on-device inference is possible.
 *
 * "unsupported" means the browser does not expose the Prompt API at all.
 * "unavailable" means the API exists but the model cannot be used on this
 * device. Both still allow Firebase's own cloud fallback under
 * PREFER_ON_DEVICE, so neither disables the hybrid path.
 */
export async function detectOnDeviceCapability(
  env: CapabilityEnvironment,
): Promise<OnDeviceCapability> {
  const languageModel = env.languageModel;
  if (!languageModel || typeof languageModel.availability !== "function") {
    return "unsupported";
  }

  try {
    const raw = await languageModel.availability();
    const value = typeof raw === "string" ? raw.toLowerCase() : "";

    if (
      value === "available" ||
      value === "downloading" ||
      value === "downloadable" ||
      value === "unavailable"
    ) {
      return value;
    }

    return "unknown";
  } catch {
    return "unknown";
  }
}

/**
 * Human-readable capability description. It describes capability only and
 * must never be presented as proof that a request ran on-device.
 */
export function describeOnDeviceCapability(
  capability: OnDeviceCapability,
): string {
  switch (capability) {
    case "available":
      return "On-device model is available in this browser.";
    case "downloading":
      return "On-device model is currently downloading.";
    case "downloadable":
      return "On-device model can be downloaded on demand.";
    case "unavailable":
      return (
        "On-device model is unavailable in this browser; Firebase will use " +
        "its cloud fallback."
      );
    case "unsupported":
      return (
        "This browser does not expose the on-device Prompt API; Firebase " +
        "will use its cloud fallback."
      );
    default:
      return (
        "On-device capability could not be determined; Firebase will use " +
        "its cloud fallback when the on-device model is unavailable."
      );
  }
}
