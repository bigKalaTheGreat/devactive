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
  ReCaptchaV3Provider,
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
      // Debug provider for localhost development only. The printed debug
      // token must be registered in the Firebase console, and this flag
      // must stay disabled in production builds.
      (self as unknown as Record<string, unknown>).FIREBASE_APPCHECK_DEBUG_TOKEN = true;
    }

    appCheck = initializeAppCheck(getFirebaseApp(), {
      provider: new ReCaptchaV3Provider(config.appCheckSiteKey as string),
      isTokenAutoRefreshEnabled: true,
    });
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
