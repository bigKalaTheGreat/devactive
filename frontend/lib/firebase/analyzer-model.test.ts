/**
 * Firebase analyzer wiring tests (source-level).
 *
 * The Firebase modules import the real SDK and the browser-only config
 * module, so they cannot be executed in this Node test runner. These
 * tests read the sources and assert the architecture that matters:
 * approved backend, PREFER_ON_DEVICE mode, fail-closed App Check,
 * capability detection that is not an origin claim, and no automatic
 * switch to the other engine.
 *
 * No Firebase project is contacted and no on-device inference is
 * performed or implied.
 */

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const ROOT = process.cwd();

function read(relativePath: string): string {
  return readFileSync(join(ROOT, relativePath), "utf8");
}

describe("approved firebase architecture", () => {
  const model = read("lib/firebase/analyzer-model.ts");

  it("uses the Gemini Developer API backend", () => {
    assert.ok(model.includes("GoogleAIBackend"));
    assert.ok(model.includes("new GoogleAIBackend()"));
  });

  it("never uses the billable Agent Platform / Vertex AI backend", () => {
    assert.ok(!model.includes("AgentPlatformBackend"));
    assert.ok(!/vertex/i.test(model));
  });

  it("preserves PREFER_ON_DEVICE so Firebase manages cloud fallback", () => {
    assert.ok(model.includes("InferenceMode.PREFER_ON_DEVICE"));
    assert.ok(!model.includes("InferenceMode.ONLY_ON_DEVICE"));
    assert.ok(!model.includes("InferenceMode.ONLY_IN_CLOUD"));
  });

  it("reads the inference origin only from Firebase response metadata", () => {
    const runtime = read("lib/firebase/hybrid-runtime.ts");
    assert.ok(runtime.includes("inferenceSource"));
    assert.ok(runtime.includes("response.inferenceSource"));
    assert.ok(
      !/"ON_DEVICE"|"IN_CLOUD"/.test(runtime),
      "the runtime must not hardcode an origin value",
    );
  });
});

describe("fail-closed app check", () => {
  const app = read("lib/firebase/app.ts");
  const runtime = read("lib/firebase/hybrid-runtime.ts");
  const model = read("lib/firebase/analyzer-model.ts");

  it("keeps the officially supported reCAPTCHA provider", () => {
    assert.ok(app.includes("ReCaptchaEnterpriseProvider"));
    assert.ok(app.includes("initializeAppCheck"));
  });

  it("reports a missing site key instead of running unprotected", () => {
    assert.ok(app.includes("appCheckRequirement"));
    assert.ok(
      !app.includes("isTokenAutoRefreshEnabled: false"),
      "App Check must not be disabled",
    );
  });

  it("checks App Check before any request is sent", () => {
    const gateIndex = runtime.indexOf("assertAppCheckReady(deps)");
    const generateIndex = runtime.indexOf("deps.getModel()");
    assert.ok(gateIndex !== -1, "the App Check gate is missing");
    assert.ok(generateIndex !== -1);
    assert.ok(
      gateIndex < generateIndex,
      "App Check must be verified before the model is used",
    );
    assert.ok(model.includes("getAppCheckStatus"));
  });

  it("keeps the debug provider restricted to non-production builds", () => {
    assert.ok(app.includes("FIREBASE_APPCHECK_DEBUG_TOKEN"));
    assert.ok(app.includes('process.env.NODE_ENV !== "production"'));
  });

  it("assigns the Firebase debug token before initializeAppCheck()", () => {
    const tokenIndex = app.indexOf("FIREBASE_APPCHECK_DEBUG_TOKEN = true");
    const initIndex = app.indexOf("appCheck = initializeAppCheck(");
    assert.ok(tokenIndex !== -1, "debug token assignment is missing");
    assert.ok(initIndex !== -1, "initializeAppCheck call is missing");
    assert.ok(
      tokenIndex < initIndex,
      "the debug token must be assigned before initializeAppCheck() so the SDK reads it",
    );
  });

  it("only assigns the debug token outside production builds", () => {
    const debugBlock = app.slice(
      app.indexOf("config.appCheckDebug"),
      app.indexOf("isTokenAutoRefreshEnabled: true;", app.indexOf("CustomProvider")),
    );
    assert.ok(
      /process\.env\.NODE_ENV\s*!==\s*"production"/.test(debugBlock),
      "debug token assignment must be gated by a non-production check",
    );
  });

  it("uses CustomProvider (not reCAPTCHA) in debug mode", () => {
    const debugBlock = app.slice(
      app.indexOf("config.appCheckDebug &&"),
      app.indexOf("} else {"),
    );
    assert.ok(debugBlock.includes("new CustomProvider("));
    assert.ok(
      !debugBlock.includes("new ReCaptchaEnterpriseProvider("),
      "debug mode must not construct a reCAPTCHA Enterprise provider",
    );
  });

  it("does not load the reCAPTCHA script in debug mode", () => {
    const debugBlock = app.slice(
      app.indexOf("config.appCheckDebug &&"),
      app.indexOf("} else {"),
    );
    assert.ok(
      !/ReCaptchaEnterpriseProvider|grecaptcha/.test(debugBlock),
      "debug mode must not reference reCAPTCHA initialization",
    );
  });

  it("uses ReCaptchaV3Provider with the configured site key in production", () => {
    const prodBlock = app.slice(
      app.indexOf("} else {"),
      app.indexOf("} catch (error) {"),
    );
    assert.ok(prodBlock.includes("new ReCaptchaEnterpriseProvider("));
    assert.ok(prodBlock.includes("config.appCheckSiteKey"));
  });

  it("requires a site key in production when debug is disabled", () => {
    const config = read("lib/firebase/config.ts");
    assert.ok(config.includes("!config.appCheckSiteKey && !config.appCheckDebug"));
    assert.ok(
      config.includes("Cloud inference requires App Check."),
    );
  });
});

describe("browser capability detection", () => {
  const model = read("lib/firebase/analyzer-model.ts");

  it("uses the shared capability detection instead of a user-agent guess", () => {
    assert.ok(model.includes("detectBrowserSupport"));
    assert.ok(model.includes("detectOnDeviceCapability"));
    assert.ok(
      !model.includes("userAgentData"),
      "the old unconditional user-agent check must be gone",
    );
  });

  it("does not treat browser compatibility as an on-device claim", () => {
    const supportIndex = model.indexOf("export function isHybridInferenceSupported");
    const supportBody = model.slice(supportIndex, supportIndex + 400);
    assert.ok(supportBody.includes("detectBrowserSupport"));
    assert.ok(
      !supportBody.includes("LanguageModel"),
      "browser support must not depend on the Prompt API",
    );
  });
});

describe("engine isolation", () => {
  const component = read("components/analyzer/HybridAnalyzer.tsx");
  const engine = read("lib/analyzer/engine.ts");

  it("keeps both engines selectable", () => {
    assert.ok(engine.includes('"backend"'));
    assert.ok(engine.includes('"firebase"'));
    assert.ok(component.includes('value={option}'));
  });

  it("never switches engines automatically after a Firebase failure", () => {
    assert.ok(
      !/setEngine\(\s*["']backend["']/.test(component),
      "a Firebase failure must not switch the user to the backend engine",
    );
    assert.ok(
      !/setEngine\(\s*["']firebase["']/.test(component),
      "a backend failure must not switch the user to the Firebase engine",
    );
  });

  it("shows the capability separately from the genuine origin badge", () => {
    assert.ok(component.includes("describeOnDeviceCapability"));
    assert.ok(component.includes("originBadgeText"));
    assert.ok(component.includes("getOnDeviceCapability"));
  });
});

describe("spark compatibility", () => {
  const config = read("lib/firebase/config.ts");

  it("pins a billing-not-required default model", () => {
    assert.ok(config.includes("gemini-3.5-flash-lite"));
    assert.ok(config.includes("DEFAULT_CLOUD_MODEL"));
  });

  it("rejects models that require the Blaze plan", () => {
    assert.ok(config.includes("BILLING_REQUIRED_MODELS"));
    assert.ok(config.includes("sparkCompatibleModelError"));
    assert.ok(config.includes("gemini-4-argon"));
    assert.ok(config.includes("gemini-4-carbon"));
  });
});
