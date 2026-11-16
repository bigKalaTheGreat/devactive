/**
 * Firebase hybrid runtime tests (mocked Firebase SDK).
 *
 * Every Firebase call here is a mock: no network request is made, no
 * Firebase project is contacted, and no on-device inference is performed
 * or implied. These tests prove the runtime's rules — fail-closed App
 * Check, PREFER_ON_DEVICE model wiring, non-fatal device preparation,
 * and faithful handling of Firebase's own inference-origin metadata.
 */

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  assertAppCheckReady,
  createHybridModelFactory,
  prepareHybridModel,
  runHybridGeneration,
  type HybridRuntimeDeps,
  type HybridSdk,
  type HybridSdkModel,
} from "./hybrid-runtime.ts";
import type { OnDeviceCapability } from "./capabilities.ts";

interface FakeSdk {
  sdk: HybridSdk;
  calls: {
    getAI: Array<{ app: unknown; options: unknown }>;
    getGenerativeModel: Array<{ ai: unknown; params: unknown }>;
    initializeDeviceModel: number;
    generateContent: number;
    prompts: string[];
  };
  model: HybridSdkModel;
}

function fakeSdk(
  options: {
    inferenceSource?: unknown;
    text?: string;
    initializeError?: Error;
    generateError?: Error;
  } = {},
): FakeSdk {
  const calls = {
    getAI: [] as Array<{ app: unknown; options: unknown }>,
    getGenerativeModel: [] as Array<{ ai: unknown; params: unknown }>,
    initializeDeviceModel: 0,
    generateContent: 0,
    prompts: [] as string[],
  };

  const model: HybridSdkModel = {
    initializeDeviceModel: async (onProgress) => {
      calls.initializeDeviceModel += 1;
      if (options.initializeError) throw options.initializeError;
      onProgress?.(0.5);
    },
    generateContent: async (prompt) => {
      calls.generateContent += 1;
      calls.prompts.push(prompt);
      if (options.generateError) throw options.generateError;
      return {
        response: {
          text: () => options.text ?? "analysis",
          inferenceSource: options.inferenceSource,
        },
      };
    },
  };

  const sdk: HybridSdk = {
    getAI: (app, aiOptions) => {
      calls.getAI.push({ app, options: aiOptions });
      return { ai: true };
    },
    getGenerativeModel: (ai, params) => {
      calls.getGenerativeModel.push({ ai, params });
      return model;
    },
    createBackend: () => ({ backend: "GoogleAIBackend" }),
  };

  return { sdk, calls, model };
}

function depsWith(
  fake: FakeSdk,
  overrides: Partial<HybridRuntimeDeps> & {
    appCheckError?: string | null;
    onDevice?: OnDeviceCapability;
  } = {},
): HybridRuntimeDeps {
  return {
    createApp: () => ({ app: true }),
    appCheckStatus: () => ({ error: overrides.appCheckError ?? null }),
    sdk: fake.sdk,
    onDeviceCapability: async () => overrides.onDevice ?? "available",
    cloudModel: "gemini-3.5-flash-lite",
    inferenceMode: "prefer_on_device",
    getModel: () => fake.model,
  };
}

describe("model initialization", () => {
  it("builds the hybrid model with PREFER_ON_DEVICE and the configured cloud model", () => {
    const fake = fakeSdk();
    const factory = createHybridModelFactory(fake.sdk, {
      createApp: () => ({ app: true }),
      inferenceMode: "prefer_on_device",
      cloudModel: "gemini-3.5-flash-lite",
      useLimitedUseAppCheckTokens: true,
    });

    factory();

    assert.equal(fake.calls.getAI.length, 1);
    const aiOptions = fake.calls.getAI[0].options as {
      backend: unknown;
      useLimitedUseAppCheckTokens?: boolean;
    };
    assert.ok(aiOptions.backend, "the Gemini Developer API backend is required");
    assert.equal(aiOptions.useLimitedUseAppCheckTokens, true);

    assert.equal(fake.calls.getGenerativeModel.length, 1);
    const params = fake.calls.getGenerativeModel[0].params as {
      mode: string;
      inCloudParams?: { model: string };
    };
    assert.equal(params.mode, "prefer_on_device");
    assert.equal(params.inCloudParams?.model, "gemini-3.5-flash-lite");
  });

  it("reuses one model instance across requests", () => {
    const fake = fakeSdk();
    const factory = createHybridModelFactory(fake.sdk, {
      createApp: () => ({ app: true }),
      inferenceMode: "prefer_on_device",
      cloudModel: null,
    });

    factory();
    factory();

    assert.equal(fake.calls.getAI.length, 1);
    assert.equal(fake.calls.getGenerativeModel.length, 1);
  });

  it("omits inCloudParams when no cloud model is configured", () => {
    const fake = fakeSdk();
    const factory = createHybridModelFactory(fake.sdk, {
      createApp: () => ({ app: true }),
      inferenceMode: "prefer_on_device",
      cloudModel: null,
    });

    factory();

    const params = fake.calls.getGenerativeModel[0].params as {
      inCloudParams?: unknown;
    };
    assert.equal(params.inCloudParams, undefined);
  });
});

describe("fail-closed app check", () => {
  it("refuses to prepare a model without App Check", async () => {
    const fake = fakeSdk();
    const deps = depsWith(fake, {
      appCheckError:
        "App Check is not configured: NEXT_PUBLIC_FIREBASE_APPCHECK_SITE_KEY is missing.",
    });

    await assert.rejects(
      prepareHybridModel(deps),
      /NEXT_PUBLIC_FIREBASE_APPCHECK_SITE_KEY/,
    );
    assert.equal(fake.calls.initializeDeviceModel, 0);
    assert.equal(fake.calls.generateContent, 0);
  });

  it("refuses to generate without App Check", async () => {
    const fake = fakeSdk();
    const deps = depsWith(fake, { appCheckError: "App Check token invalid" });

    await assert.rejects(runHybridGeneration(deps, "prompt"), /App Check/);
    assert.equal(fake.calls.generateContent, 0);
  });

  it("throws the exact App Check error through the shared gate", () => {
    const fake = fakeSdk();
    const deps = depsWith(fake, { appCheckError: "attestation failed" });

    assert.throws(() => assertAppCheckReady(deps), /attestation failed/);
  });
});

describe("device preparation and cloud fallback", () => {
  it("skips device preparation when the browser has no Prompt API", async () => {
    const fake = fakeSdk();
    const deps = depsWith(fake, { onDevice: "unsupported" });

    const preparation = await prepareHybridModel(deps);

    assert.equal(preparation.onDevice, "unsupported");
    assert.equal(preparation.deviceModelReady, false);
    assert.equal(preparation.deviceModelError, null);
    assert.equal(fake.calls.initializeDeviceModel, 0);
  });

  it("does not disable the cloud fallback when the on-device model is unavailable", async () => {
    const fake = fakeSdk({ inferenceSource: "in_cloud" });
    const deps = depsWith(fake, { onDevice: "unavailable" });

    const preparation = await prepareHybridModel(deps);
    const response = await runHybridGeneration(deps, "prompt");

    assert.equal(preparation.deviceModelReady, false);
    assert.equal(fake.calls.generateContent, 1);
    assert.equal(response.text, "analysis");
    assert.equal(response.inferenceSource, "in_cloud");
  });

  it("prepares the device model when the capability is available", async () => {
    const fake = fakeSdk();
    const deps = depsWith(fake, { onDevice: "available" });
    const progress: number[] = [];

    const preparation = await prepareHybridModel(deps, (value) =>
      progress.push(value),
    );

    assert.equal(preparation.onDevice, "available");
    assert.equal(preparation.deviceModelReady, true);
    assert.equal(fake.calls.initializeDeviceModel, 1);
    assert.deepEqual(progress, [0.5]);
  });

  it("treats a device-only failure as non-fatal and still allows the cloud fallback", async () => {
    const fake = fakeSdk({
      initializeError: new Error("LanguageModel is not defined"),
      inferenceSource: "in_cloud",
    });
    const deps = depsWith(fake, { onDevice: "available" });

    const preparation = await prepareHybridModel(deps);
    const response = await runHybridGeneration(deps, "prompt");

    assert.equal(preparation.deviceModelReady, false);
    assert.match(preparation.deviceModelError ?? "", /LanguageModel/);
    assert.equal(fake.calls.generateContent, 1);
    assert.equal(response.inferenceSource, "in_cloud");
  });

  it("keeps App Check failures fatal even during device preparation", async () => {
    const fake = fakeSdk({
      initializeError: new Error("Firebase App Check token is invalid"),
    });
    const deps = depsWith(fake, { onDevice: "available" });

    await assert.rejects(prepareHybridModel(deps), /App Check/);
    assert.equal(fake.calls.generateContent, 0);
  });
});

describe("inference origin metadata", () => {
  it("returns the genuine on-device metadata unchanged", async () => {
    const fake = fakeSdk({ inferenceSource: "on_device" });
    const deps = depsWith(fake);

    const response = await runHybridGeneration(deps, "prompt");

    assert.equal(response.inferenceSource, "on_device");
  });

  it("returns the genuine cloud metadata unchanged", async () => {
    const fake = fakeSdk({ inferenceSource: "in_cloud" });
    const deps = depsWith(fake);

    const response = await runHybridGeneration(deps, "prompt");

    assert.equal(response.inferenceSource, "in_cloud");
  });

  it("never invents an origin when the SDK provides none", async () => {
    const fake = fakeSdk({ inferenceSource: undefined });
    const deps = depsWith(fake);

    const response = await runHybridGeneration(deps, "prompt");

    assert.equal(response.inferenceSource, undefined);
  });

  it("reports the configured cloud model name", async () => {
    const fake = fakeSdk();
    const deps = depsWith(fake);

    const response = await runHybridGeneration(deps, "prompt");

    assert.equal(response.modelName, "gemini-3.5-flash-lite");
  });
});

describe("firebase analysis errors", () => {
  it("propagates a Firebase failure to the caller", async () => {
    const fake = fakeSdk({
      generateError: new Error("quota exceeded (429)"),
    });
    const deps = depsWith(fake);

    await assert.rejects(runHybridGeneration(deps, "prompt"), /quota/);
  });
});
