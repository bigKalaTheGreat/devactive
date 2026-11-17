/**
 * Dual-Engine Analyzer — engine selection, isolation and origin tests.
 *
 * Both engines are exercised through their real orchestration helpers
 * (analyzeViaBackend, runHybridAnalysis) with injected mock clients /
 * mock model dependencies: no network, no real Firebase SDK, and no
 * real on-device inference is ever performed or implied. Per
 * AGENTS.md §15, these mocked tests never prove genuine on-device
 * execution — they prove dispatch isolation and honest origin labels.
 */

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  DEFAULT_ENGINE,
  ENGINE_LABELS,
  originBadgeText,
  runEngineAnalysis,
  runEngineAssistance,
  type AnalyzerEngine,
  type EngineAnalyzeInput,
  type EngineAssistInput,
  type EngineAssistResult,
  type EngineDispatchResult,
} from "./engine.ts";
import {
  analyzeViaBackend,
  type BackendAnalysisResult,
  type BackendApiResponse,
  type BackendClient,
} from "./backend-analysis.ts";
import {
  runHybridAnalysis,
  type HybridAnalysisResult,
  type HybridModelDeps,
} from "./hybrid-analysis.ts";

const INPUT: EngineAnalyzeInput = {
  code: "def add(a, b):\n    return a + b\n",
  language: "python",
  instruction: "Find bugs.",
};

const API_RESPONSE: BackendApiResponse = {
  analysis_text: "No bugs found.",
  provider: "baseten",
  model_name: "meta-models/muse-spark-open-1026",
  latency_ms: 1234,
};

function clientWith(
  impl: BackendClient,
): BackendClient & { calls: Array<{ endpoint: string; token: string }> } {
  const calls: Array<{ endpoint: string; token: string }> = [];
  const client = (async (
    endpoint: string,
    options: { method: string; token: string; body: string },
  ) => {
    calls.push({ endpoint, token: options.token });
    return impl(endpoint, options);
  }) as BackendClient & { calls: typeof calls };
  client.calls = calls;
  return client;
}

/**
 * Engine dependencies that count how many times each engine was
 * invoked. Without an override, invoking a dependency fails the test
 * loudly instead of silently substituting another engine.
 */
function countingDeps(overrides: Partial<EngineDeps> = {}): {
  deps: EngineDeps;
  counts: { backend: number; firebase: number };
} {
  const counts = { backend: 0, firebase: 0 };
  const deps: EngineDeps = {
    backend: async (input) => {
      counts.backend += 1;
      if (!overrides.backend) {
        throw new Error("backend dependency invoked unexpectedly");
      }
      return overrides.backend(input);
    },
    firebase: async (input) => {
      counts.firebase += 1;
      if (!overrides.firebase) {
        throw new Error("firebase dependency invoked unexpectedly");
      }
      return overrides.firebase(input);
    },
  };
  return { deps, counts };
}

function realBackend(
  client: BackendClient,
): (input: EngineAnalyzeInput) => Promise<BackendAnalysisResult> {
  return (input) => analyzeViaBackend("token-123", input, client);
}

function realFirebase(
  overrides: Partial<HybridModelDeps> = {},
): (input: EngineAnalyzeInput) => Promise<HybridAnalysisResult> {
  const modelDeps: HybridModelDeps = {
    isSupported: () => true,
    ensureModel: async () => {},
    generate: async () => ({
      text: "No bugs found.",
      inferenceSource: "on_device",
    }),
    now: () => 1000,
    ...overrides,
  };
  return (input) => runHybridAnalysis(modelDeps, input);
}

function successOf(out: EngineDispatchResult): true {
  assert.equal(out.result.ok, true, "expected a successful result");
  return true;
}

describe("engine selection defaults", () => {
  it("defaults to the DevActive Backend engine with fixed labels", () => {
    assert.equal(DEFAULT_ENGINE, "backend");
    assert.equal(ENGINE_LABELS.backend, "DevActive Backend");
    assert.equal(ENGINE_LABELS.firebase, "Firebase Hybrid");
  });
});

describe("backend engine dispatch", () => {
  it("runs the real analyzeViaBackend helper against a mock client and never calls the Firebase engine", async () => {
    const client = clientWith(async () => API_RESPONSE);
    const { deps, counts } = countingDeps({ backend: realBackend(client) });

    const out = await runEngineAnalysis("backend", INPUT, deps);

    assert.equal(out.engine, "backend");
    assert.equal(counts.backend, 1);
    assert.equal(counts.firebase, 0);
    assert.equal(client.calls.length, 1);
    assert.equal(client.calls[0].endpoint, "/analyzer/analyze");
    assert.equal(client.calls[0].token, "token-123");
    successOf(out);
    const result = out.result;
    assert.equal(result.analysisText, "No bugs found.");
    assert.equal(result.provider, "baseten");
    assert.equal(result.latencyMs, 1234);
    assert.ok(
      !("inferenceOrigin" in result),
      "backend results must never carry a Firebase origin field",
    );
  });

  it("returns a backend failure untouched without invoking Firebase (no cross-engine fallback)", async () => {
    const client = clientWith(async () => {
      const error = new Error("Invalid token") as Error & { status: number };
      error.status = 401;
      throw error;
    });
    const { deps, counts } = countingDeps({ backend: realBackend(client) });

    const out = await runEngineAnalysis("backend", INPUT, deps);

    assert.equal(out.engine, "backend");
    assert.equal(counts.firebase, 0);
    const result = out.result;
    assert.equal(result.ok, false);
    if (result.ok) assert.fail("expected failure");
    assert.equal(result.code, "unauthenticated");
  });
});

describe("firebase engine dispatch", () => {
  it("runs the real runHybridAnalysis core with mocked model dependencies and never calls the backend", async () => {
    let generateCalls = 0;
    const { deps, counts } = countingDeps({
      firebase: realFirebase({
        generate: async () => {
          generateCalls += 1;
          return { text: "No bugs found.", inferenceSource: "on_device" };
        },
      }),
    });

    const out = await runEngineAnalysis("firebase", INPUT, deps);

    assert.equal(out.engine, "firebase");
    assert.equal(counts.firebase, 1);
    assert.equal(counts.backend, 0);
    assert.equal(generateCalls, 1);
    successOf(out);
    const result = out.result;
    assert.equal(result.analysisText, "No bugs found.");
    assert.equal(result.inferenceOrigin, "ON_DEVICE");
  });

  it("returns a Firebase failure untouched without invoking the backend (no cross-engine fallback)", async () => {
    const { deps, counts } = countingDeps({
      firebase: realFirebase({
        generate: async () => {
          throw new Error("The model quota is exhausted (429).");
        },
      }),
    });

    const out = await runEngineAnalysis("firebase", INPUT, deps);

    assert.equal(out.engine, "firebase");
    assert.equal(counts.backend, 0);
    const result = out.result;
    assert.equal(result.ok, false);
    if (result.ok) assert.fail("expected failure");
    assert.equal(result.code, "quota");
  });
});

describe("inference origin reporting", () => {
  it("passes genuine on_device metadata through as ON_DEVICE", async () => {
    const { deps } = countingDeps({
      firebase: realFirebase({
        generate: async () => ({
          text: "analysis",
          inferenceSource: "on_device",
          modelName: "gemini-nano",
        }),
      }),
    });

    const out = await runEngineAnalysis("firebase", INPUT, deps);
    successOf(out);
    const result = out.result;
    assert.equal(result.inferenceOrigin, "ON_DEVICE");
    assert.equal(originBadgeText(result.inferenceOrigin), "ON_DEVICE");
    assert.equal(result.modelName, "gemini-nano");
  });

  it("passes genuine in_cloud metadata through as IN_CLOUD", async () => {
    const { deps } = countingDeps({
      firebase: realFirebase({
        generate: async () => ({
          text: "analysis",
          inferenceSource: "in_cloud",
        }),
      }),
    });

    const out = await runEngineAnalysis("firebase", INPUT, deps);
    successOf(out);
    const result = out.result;
    assert.equal(result.inferenceOrigin, "IN_CLOUD");
    assert.equal(originBadgeText(result.inferenceOrigin), "IN_CLOUD");
  });

  it("reports UNCONFIRMED for missing or unknown metadata and never fabricates an origin", async () => {
    const missing = countingDeps({
      firebase: realFirebase({
        generate: async () => ({ text: "analysis", inferenceSource: undefined }),
      }),
    });
    const missingOut = await runEngineAnalysis("firebase", INPUT, missing.deps);
    successOf(missingOut);
    const missingResult = missingOut.result;
    assert.equal(missingResult.inferenceOrigin, "UNCONFIRMED");
    assert.equal(originBadgeText("UNCONFIRMED"), "ORIGIN UNCONFIRMED");

    const unknown = countingDeps({
      firebase: realFirebase({
        generate: async () => ({ text: "analysis", inferenceSource: "local" }),
      }),
    });
    const unknownOut = await runEngineAnalysis("firebase", INPUT, unknown.deps);
    successOf(unknownOut);
    const unknownResult = unknownOut.result;
    assert.equal(unknownResult.inferenceOrigin, "UNCONFIRMED");
  });
});

describe("firebase configuration errors", () => {
  it("classifies a missing-config failure as not-configured without switching engines", async () => {
    const { deps, counts } = countingDeps({
      firebase: realFirebase({
        ensureModel: async () => {
          throw new Error(
            "Firebase is not configured. Set the required NEXT_PUBLIC_FIREBASE_* environment variables.",
          );
        },
      }),
    });

    const out = await runEngineAnalysis("firebase", INPUT, deps);

    assert.equal(out.engine, "firebase");
    assert.equal(counts.backend, 0);
    const result = out.result;
    assert.equal(result.ok, false);
    if (result.ok) assert.fail("expected failure");
    assert.equal(result.code, "not-configured");
    assert.match(result.message, /NEXT_PUBLIC_FIREBASE/);
  });
});

describe("unknown engine values", () => {
  it("throws explicitly without invoking either engine", async () => {
    const { deps, counts } = countingDeps();

    await assert.rejects(
      runEngineAnalysis("gemini" as unknown as AnalyzerEngine, INPUT, deps),
      /Unknown analyzer engine/,
    );
    assert.equal(counts.backend, 0);
    assert.equal(counts.firebase, 0);
  });
});

describe("engine assistance dispatch", () => {
  const ASSIST_INPUT: EngineAssistInput = {
    code: "def add(a, b):\n    return a + b\n",
    language: "python",
    analysisText: "No bugs found.",
    instruction: "Correct this finding.",
  };

  const ASSIST_RESULT: EngineAssistResult = {
    ok: true,
    assistanceText: "Proposed fix: validate inputs.",
    provider: "baseten",
    modelName: "meta-models/muse-spark-open-1026",
    latencyMs: 567,
  };

  function countingAssistDeps(
    overrides: Partial<EngineAssistDeps> = {},
  ): {
    deps: EngineAssistDeps;
    counts: { backend: number; firebase: number };
  } {
    const counts = { backend: 0, firebase: 0 };
    const deps: EngineAssistDeps = {
      backend: async (input) => {
        counts.backend += 1;
        if (!overrides.backend) {
          throw new Error("backend assistance dependency invoked unexpectedly");
        }
        return overrides.backend(input);
      },
      firebase: async (input) => {
        counts.firebase += 1;
        if (!overrides.firebase) {
          throw new Error("firebase assistance dependency invoked unexpectedly");
        }
        return overrides.firebase(input);
      },
    };
    return { deps, counts };
  }

  it("runs backend assistance without invoking the Firebase engine", async () => {
    const { deps, counts } = countingAssistDeps({
      backend: async () => ASSIST_RESULT,
    });

    const out = await runEngineAssistance("backend", ASSIST_INPUT, deps);

    assert.equal(out.engine, "backend");
    assert.equal(counts.backend, 1);
    assert.equal(counts.firebase, 0);
    assert.equal(out.result.ok, true);
    if (out.result.ok) {
      assert.equal(out.result.assistanceText, "Proposed fix: validate inputs.");
      assert.equal(out.result.provider, "baseten");
      assert.equal(out.result.latencyMs, 567);
    }
  });

  it("runs Firebase assistance without invoking the backend engine", async () => {
    const { deps, counts } = countingAssistDeps({
      firebase: async () => ASSIST_RESULT,
    });

    const out = await runEngineAssistance("firebase", ASSIST_INPUT, deps);

    assert.equal(out.engine, "firebase");
    assert.equal(counts.firebase, 1);
    assert.equal(counts.backend, 0);
    assert.equal(out.result.ok, true);
    if (out.result.ok) {
      assert.equal(out.result.assistanceText, "Proposed fix: validate inputs.");
    }
  });

  it("returns backend assistance failure untouched without invoking Firebase", async () => {
    const failure: EngineAssistResult = {
      ok: false,
      code: "unauthenticated",
      message: "Not signed in.",
      latencyMs: 0,
    };
    const { deps, counts } = countingAssistDeps({
      backend: async () => failure,
    });

    const out = await runEngineAssistance("backend", ASSIST_INPUT, deps);

    assert.equal(out.engine, "backend");
    assert.equal(counts.firebase, 0);
    assert.equal(out.result.ok, false);
    if (!out.result.ok) {
      assert.equal(out.result.code, "unauthenticated");
    }
  });

  it("returns Firebase assistance failure untouched without invoking backend", async () => {
    const failure: EngineAssistResult = {
      ok: false,
      code: "quota",
      message: "Quota exhausted.",
      latencyMs: 0,
    };
    const { deps, counts } = countingAssistDeps({
      firebase: async () => failure,
    });

    const out = await runEngineAssistance("firebase", ASSIST_INPUT, deps);

    assert.equal(out.engine, "firebase");
    assert.equal(counts.backend, 0);
    assert.equal(out.result.ok, false);
    if (!out.result.ok) {
      assert.equal(out.result.code, "quota");
    }
  });

  it("throws for unknown assistance engine without invoking either", async () => {
    const { deps, counts } = countingAssistDeps();

    await assert.rejects(
      runEngineAssistance(
        "gemini" as unknown as AnalyzerEngine,
        ASSIST_INPUT,
        deps,
      ),
      /Unknown analyzer engine/,
    );
    assert.equal(counts.backend, 0);
    assert.equal(counts.firebase, 0);
  });
});

interface EngineAssistDeps {
  backend: (input: EngineAssistInput) => Promise<EngineAssistResult>;
  firebase: (input: EngineAssistInput) => Promise<EngineAssistResult>;
}
