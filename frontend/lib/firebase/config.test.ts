/**
 * Firebase configuration policy tests.
 *
 * The configuration module reads `process.env` once at import time, so
 * each case loads a fresh instance through a cache-busting dynamic import.
 * No credential values are asserted or printed here.
 */

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { appCheckRequirement } from "./config.ts";

const FULL_ENV = {
  NEXT_PUBLIC_FIREBASE_API_KEY: "test-api-key",
  NEXT_PUBLIC_FIREBASE_AUTH_DOMAIN: "demo.firebaseapp.com",
  NEXT_PUBLIC_FIREBASE_PROJECT_ID: "demo-project",
  NEXT_PUBLIC_FIREBASE_APP_ID: "1:123:web:abc",
  NEXT_PUBLIC_FIREBASE_APPCHECK_SITE_KEY: "test-recaptcha-site-key",
  NEXT_PUBLIC_FIREBASE_APPCHECK_DEBUG: "false",
  NEXT_PUBLIC_FIREBASE_CLOUD_MODEL: "",
};

const ENV_KEYS = Object.keys(FULL_ENV);

let loadCounter = 0;

async function loadConfig(overrides: Record<string, string | undefined>) {
  const saved = new Map<string, string | undefined>();
  for (const key of ENV_KEYS) saved.set(key, process.env[key]);

  for (const [key, value] of Object.entries({ ...FULL_ENV, ...overrides })) {
    if (value === undefined) delete process.env[key];
    else process.env[key] = value;
  }

  loadCounter += 1;
  const configModule = await import(`./config.ts?case=${loadCounter}`);

  for (const [key, value] of saved) {
    if (value === undefined) delete process.env[key];
    else process.env[key] = value;
  }

  return configModule;
}

describe("firebase base configuration", () => {
  it("reports missing required keys and refuses to build a config", async () => {
    const config = await loadConfig({
      NEXT_PUBLIC_FIREBASE_API_KEY: undefined,
      NEXT_PUBLIC_FIREBASE_APP_ID: undefined,
    });

    const missing = config.getMissingFirebaseKeys();
    assert.ok(missing.includes("NEXT_PUBLIC_FIREBASE_API_KEY"));
    assert.ok(missing.includes("NEXT_PUBLIC_FIREBASE_APP_ID"));
    assert.equal(config.isFirebaseConfigured(), false);
    assert.equal(config.getFirebaseWebConfig(), null);
  });

  it("resolves a complete configuration", async () => {
    const config = await loadConfig({});

    assert.equal(config.isFirebaseConfigured(), true);
    const web = config.getFirebaseWebConfig();
    assert.ok(web);
    assert.equal(web.projectId, "demo-project");
    assert.equal(web.appCheckSiteKey, "test-recaptcha-site-key");
    assert.equal(web.appCheckDebug, false);
  });
});

describe("cloud-hosted fallback model", () => {
  it("defaults to a model Firebase documents as billing-not-required", async () => {
    const config = await loadConfig({ NEXT_PUBLIC_FIREBASE_CLOUD_MODEL: "" });

    const web = config.getFirebaseWebConfig();
    assert.ok(web);
    assert.equal(web.cloudModel, "gemini-3.5-flash-lite");
    assert.equal(web.cloudModelOverridden, false);
    assert.equal(config.DEFAULT_CLOUD_MODEL, "gemini-3.5-flash-lite");
    assert.equal(config.sparkCompatibleModelError(web.cloudModel), null);
  });

  it("honours an explicit environment override", async () => {
    const config = await loadConfig({
      NEXT_PUBLIC_FIREBASE_CLOUD_MODEL: "gemini-4-hydrogen",
    });

    const web = config.getFirebaseWebConfig();
    assert.ok(web);
    assert.equal(web.cloudModel, "gemini-4-hydrogen");
    assert.equal(web.cloudModelOverridden, true);
    assert.equal(config.sparkCompatibleModelError(web.cloudModel), null);
  });

  it("rejects models that require the pay-as-you-go Blaze plan", async () => {
    const config = await loadConfig({});

    for (const paid of [
      "gemini-4-argon",
      "gemini-4-carbon",
      "gemini-nano-banana-2.1",
    ]) {
      const error = config.sparkCompatibleModelError(paid);
      assert.ok(error, `${paid} must be rejected on the Spark plan`);
      assert.match(error, /Blaze/);
      assert.match(error, /Spark/);
    }
  });
});

describe("app check policy", () => {
  it("names the required public site key variable when it is missing", async () => {
    const config = await loadConfig({
      NEXT_PUBLIC_FIREBASE_APPCHECK_SITE_KEY: "",
    });

    assert.deepEqual(config.getMissingAppCheckKeys(), [
      "NEXT_PUBLIC_FIREBASE_APPCHECK_SITE_KEY",
    ]);

    const requirement = config.appCheckRequirement({
      appCheckSiteKey: null,
      appCheckDebug: false,
    });
    assert.ok(requirement.error);
    assert.match(
      requirement.error,
      /NEXT_PUBLIC_FIREBASE_APPCHECK_SITE_KEY/,
    );
    assert.match(requirement.error, /App Check/);
  });

  it("passes when the public site key is configured", async () => {
    const config = await loadConfig({});

    assert.deepEqual(config.getMissingAppCheckKeys(), []);
    assert.equal(
      config.appCheckRequirement({ appCheckSiteKey: "site-key" }).error,
      null,
    );
    assert.equal(
      config.APPCHECK_SITE_KEY_ENV,
      "NEXT_PUBLIC_FIREBASE_APPCHECK_SITE_KEY",
    );
  });

  it("permits a missing site key when local debug mode is enabled", () => {
    assert.equal(
      appCheckRequirement({
        appCheckSiteKey: null,
        appCheckDebug: true,
      }).error,
      null,
      "debug mode must relax the site-key requirement",
    );
  });

  it("rejects a missing site key when debug mode is disabled", () => {
    const result = appCheckRequirement({
      appCheckSiteKey: null,
      appCheckDebug: false,
    });
    assert.ok(result.error);
    assert.match(result.error, /NEXT_PUBLIC_FIREBASE_APPCHECK_SITE_KEY/);
    assert.match(result.error, /App Check/);
  });

  it("treats appCheckRequirement as driven by the resolved boolean", () => {
    assert.equal(
      appCheckRequirement({
        appCheckSiteKey: null,
        appCheckDebug: true,
      }).error,
      null,
    );
    assert.ok(
      appCheckRequirement({
        appCheckSiteKey: null,
        appCheckDebug: false,
      }).error,
    );
  });
});
