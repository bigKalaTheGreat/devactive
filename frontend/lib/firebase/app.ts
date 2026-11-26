"use client";

/**
 * Firebase app + App Check singletons for the Hybrid Code Analyzer.
 *
 * App Check uses the officially supported reCAPTCHA v3 provider when a
 * site key is configured. For localhost development only, setting
 * `NEXT_PUBLIC_FIREBASE_APPCHECK_DEBUG=true` enables the App Check debug
 * provider; that flag must never be enabled in production builds.
 */

import { initializeApp, getApps, type FirebaseApp } from "firebase/app";
import {
  initializeAppCheck,
  CustomProvider,
  ReCaptchaEnterpriseProvider,
  type AppCheck,
} from "firebase/app-check";
import { appCheckRequirement, getFirebaseWebConfig } from "./config";

let app: FirebaseApp | null = null;
let appCheck: AppCheck | null = null;
let appCheckError: string | null = null;

export function getFirebaseApp(): FirebaseApp {
  if (app) return app;

  const config = getFirebaseWebConfig();
  if (!config) {
    throw new Error(
      "Firebase is not configured. Set the NEXT_PUBLIC_FIREBASE_* " +
        "environment variables before using the Hybrid Code Analyzer.",
    );
  }

  const existing = getApps();
  app =
    existing.length > 0
      ? existing[0]
      : initializeApp({
          apiKey: config.apiKey,
          authDomain: config.authDomain,
          projectId: config.projectId,
          appId: config.appId,
        });

  return app;
}

/**
 * Initialize App Check exactly once. Returns an error message instead of
 * throwing so the UI can distinguish App Check failures from other errors.
 * A null site key means App Check cannot be initialized: cloud inference
 * stays unavailable rather than running unprotected (fail-closed).
 */
export function getAppCheckStatus(): {
  error: string | null;
  initialized: boolean;
} {
  if (appCheck || appCheckError) {
    return { error: appCheckError, initialized: appCheck !== null };
  }

  const config = getFirebaseWebConfig();
  if (!config) {
    return {
      error:
        "Firebase is not configured, so App Check was not initialized.",
      initialized: false,
    };
  }

  const requirement = appCheckRequirement(config);
  if (requirement.error) {
    appCheckError = requirement.error;
    return { error: appCheckError, initialized: false };
  }

  try {
    if (
      config.appCheckDebug &&
      typeof self !== "undefined" &&
      process.env.NODE_ENV !== "production"
    ) {
      // Set the Firebase App Check debug token BEFORE initializeAppCheck().
      // initializeAppCheck() calls initializeDebugMode(), which reads
      // self.FIREBASE_APPCHECK_DEBUG_TOKEN before activating any provider.
      // In debug mode the SDK exchanges the debug token directly and never
      // calls the custom provider's getToken(), so reCAPTCHA is never loaded
      // and no site key is required.
      // Debug mode is restricted to non-production builds.
      (self as unknown as Record<string, unknown>).FIREBASE_APPCHECK_DEBUG_TOKEN = true;

      appCheck = initializeAppCheck(getFirebaseApp(), {
        provider: new CustomProvider({
          getToken: async (): Promise<{
            token: string;
            expireTimeMillis: number;
          }> => ({
            token: "",
            expireTimeMillis: 0,
          }),
        }),
        isTokenAutoRefreshEnabled: true,
      });
    } else {
      appCheck = initializeAppCheck(getFirebaseApp(), {
        provider: new ReCaptchaEnterpriseProvider(config.appCheckSiteKey as string),
        isTokenAutoRefreshEnabled: true,
      });
    }
  } catch (error) {
    appCheckError =
      error instanceof Error ? error.message : String(error);
  }

  return { error: appCheckError, initialized: appCheck !== null };
}

/** Reset the cached App Check singleton (used by tests and hot reload). */
export function __resetAppCheckForTests(): void {
  appCheck = null;
  appCheckError = null;
}
