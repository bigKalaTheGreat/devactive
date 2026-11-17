/**
 * Firebase public configuration for the Hybrid Code Analyzer.
 *
 * Only public web-app values are read here.
 * Never expose service-account credentials or private API secrets.
 *
 * Spark (no-billing) constraint: the Gemini Developer API backend is used
 * and the cloud-hosted fallback model must be a model that Firebase marks
 * as "billing not required". Models that require the pay-as-you-go Blaze
 * plan are rejected by `sparkCompatibleModelError()` instead of being
 * silently sent to a billable endpoint.
 */

/** Public environment variable holding the reCAPTCHA App Check site key. */
export const APPCHECK_SITE_KEY_ENV = "NEXT_PUBLIC_FIREBASE_APPCHECK_SITE_KEY";

// Explicit references are required for Next.js to inline
// NEXT_PUBLIC_ variables into the browser bundle.
const PUBLIC_ENV = {
  NEXT_PUBLIC_FIREBASE_API_KEY:
    process.env.NEXT_PUBLIC_FIREBASE_API_KEY,
  NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN:
    process.env.NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN,
  NEXT_PUBLIC_FIREBASE_PROJECT_ID:
    process.env.NEXT_PUBLIC_FIREBASE_PROJECT_ID,
  NEXT_PUBLIC_FIREBASE_APP_ID:
    process.env.NEXT_PUBLIC_FIREBASE_APP_ID,
  NEXT_PUBLIC_FIREBASE_APPCHECK_SITE_KEY:
    process.env.NEXT_PUBLIC_FIREBASE_APPCHECK_SITE_KEY,
  NEXT_PUBLIC_FIREBASE_APPCHECK_DEBUG:
    process.env.NEXT_PUBLIC_FIREBASE_APPCHECK_DEBUG,
  NEXT_PUBLIC_FIREBASE_CLOUD_MODEL:
    process.env.NEXT_PUBLIC_FIREBASE_CLOUD_MODEL,
};

/**
 * Public Firebase web configuration. Only browser-safe values.
 */
export interface FirebaseWebConfig {
  apiKey: string;
  authDomain: string;
  projectId: string;
  appId: string;
  appCheckSiteKey: string | null;
  appCheckDebug: boolean;
  /** Resolved cloud-hosted fallback model (environment override or default). */
  cloudModel: string;
  /** True when the model came from the environment rather than the default. */
  cloudModelOverridden: boolean;
}

/**
 * Default cloud-hosted fallback model.
 *
 * `gemini-3.5-flash-lite` is the Firebase AI Logic Web SDK default
 * (SDK v13+) and Firebase documents it as "billing not required", so it
 * is safe on the Spark plan.
 */
export const DEFAULT_CLOUD_MODEL = "gemini-3.5-flash-lite";

/**
 * Models Firebase documents as requiring the pay-as-you-go Blaze plan.
 * They must not be selected while the project stays on Spark.
 *
 * Refresh this list against https://firebase.google.com/docs/ai-logic/models
 * when new model families are released.
 */
const BILLING_REQUIRED_MODELS = new Set([
  "gemini-4-argon",
  "gemini-4-carbon",
  "gemini-nano-banana-2.1",
  "gemini-3.1-flash-image",
  "gemini-3.1-flash-lite-image",
  "gemini-3-pro-image",
]);

const REQUIRED_KEYS = [
  "NEXT_PUBLIC_FIREBASE_API_KEY",
  "NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN",
  "NEXT_PUBLIC_FIREBASE_PROJECT_ID",
  "NEXT_PUBLIC_FIREBASE_APP_ID",
] as const;

function readEnv(name: keyof typeof PUBLIC_ENV): string | null {
  const value = PUBLIC_ENV[name];

  if (typeof value !== "string") return null;

  const trimmed = value.trim();
  return trimmed.length > 0 ? trimmed : null;
}

export function getMissingFirebaseKeys(): string[] {
  return REQUIRED_KEYS.filter((key) => readEnv(key) === null);
}

export function isFirebaseConfigured(): boolean {
  return getMissingFirebaseKeys().length === 0;
}

/** The App Check site key is the only App Check setting the web app needs. */
export function getMissingAppCheckKeys(): string[] {
  return readEnv(APPCHECK_SITE_KEY_ENV) === null ? [APPCHECK_SITE_KEY_ENV] : [];
}

/**
 * Resolve the cloud-hosted fallback model: an explicit environment
 * override when present, otherwise the Spark-safe SDK default.
 */
export function getCloudModel(): string {
  return readEnv("NEXT_PUBLIC_FIREBASE_CLOUD_MODEL") ?? DEFAULT_CLOUD_MODEL;
}

/**
 * Return an error message when the selected model requires billing, or
 * null when the model is safe on the Spark plan. An unset model is
 * resolved to the Spark-safe default first, so it never fails here.
 */
export function sparkCompatibleModelError(model: string): string | null {
  const normalized = model.trim().toLowerCase();

  if (!normalized) {
    return (
      `NEXT_PUBLIC_FIREBASE_CLOUD_MODEL is empty. Set it to a Gemini ` +
      `Developer API model that does not require billing (for example ` +
      `${DEFAULT_CLOUD_MODEL}).`
    );
  }

  if (BILLING_REQUIRED_MODELS.has(normalized)) {
    return (
      `NEXT_PUBLIC_FIREBASE_CLOUD_MODEL (${model}) requires the pay-as-you-go ` +
      `Blaze plan and cannot be used on the Firebase Spark plan. Choose a ` +
      `model Firebase marks as "billing not required" (for example ` +
      `${DEFAULT_CLOUD_MODEL}).`
    );
  }

  return null;
}

/**
 * Fail-closed App Check policy: cloud inference requires App Check, so a
 * missing site key is an error rather than a silent downgrade. Local
 * debug mode (`NEXT_PUBLIC_FIREBASE_APPCHECK_DEBUG=true`) relaxes the site
 * key requirement because the Firebase SDK substitutes a debug token instead
 * of a reCAPTCHA token. Debug mode is never enabled in production.
 */
export function appCheckRequirement(config: {
  appCheckSiteKey: string | null;
  appCheckDebug: boolean;
}): { error: string | null } {
  if (!config.appCheckSiteKey && !config.appCheckDebug) {
    return {
      error:
        `App Check is not configured: ${APPCHECK_SITE_KEY_ENV} is missing. ` +
        `Cloud inference requires App Check.`,
    };
  }

  return { error: null };
}

export function getFirebaseWebConfig(): FirebaseWebConfig | null {
  const apiKey = readEnv("NEXT_PUBLIC_FIREBASE_API_KEY");
  const authDomain = readEnv("NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN");
  const projectId = readEnv("NEXT_PUBLIC_FIREBASE_PROJECT_ID");
  const appId = readEnv("NEXT_PUBLIC_FIREBASE_APP_ID");

  if (!apiKey || !authDomain || !projectId || !appId) {
    return null;
  }

  return {
    apiKey,
    authDomain,
    projectId,
    appId,
    appCheckSiteKey: readEnv(APPCHECK_SITE_KEY_ENV),
    appCheckDebug:
      readEnv("NEXT_PUBLIC_FIREBASE_APPCHECK_DEBUG") === "true",
    cloudModel: getCloudModel(),
    cloudModelOverridden:
      readEnv("NEXT_PUBLIC_FIREBASE_CLOUD_MODEL") !== null,
  };
}
