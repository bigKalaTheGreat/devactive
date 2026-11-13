/**
 * Firebase public configuration for the Hybrid Code Analyzer.
 *
 * Only public web-app values are read here.
 * Never expose service-account credentials or private API secrets.
 */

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

export interface FirebaseWebConfig {
  apiKey: string;
  authDomain: string;
  projectId: string;
  appId: string;
  appCheckSiteKey: string | null;
  appCheckDebug: boolean;
  cloudModel: string | null;
}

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
    appCheckSiteKey: readEnv(
      "NEXT_PUBLIC_FIREBASE_APPCHECK_SITE_KEY",
    ),
    appCheckDebug:
      readEnv("NEXT_PUBLIC_FIREBASE_APPCHECK_DEBUG") === "true",
    cloudModel: readEnv("NEXT_PUBLIC_FIREBASE_CLOUD_MODEL"),
  };
}