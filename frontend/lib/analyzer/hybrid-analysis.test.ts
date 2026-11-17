/**
 * Hybrid Code Analyzer — core unit tests (mocked model dependencies).
 *
 * These tests prove routing, origin reporting, and error handling of the
 * SDK-free core. They use injected mocks and must never be read as proof of
 * genuine on-device execution: real ON_DEVICE / IN_CLOUD behavior can only
 * be demonstrated manually in a supported browser (see README).
 */

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  ORIGIN_UNCONFIRMED,
  buildAnalysisPrompt,
  buildAssistPrompt,
  classifyAnalyzerError,
  parseInferenceSource,
  runHybridAnalysis,
  assistHybridAnalysis,
  type HybridModelDeps,
  type RawModelResponse,
} from "./hybrid-analysis.ts";

const INPUT = {
  code: "def add(a, b):\n    return a + b\n",
  language: "python",
  instruction: "Find bugs.",
};

function depsWith(
  overrides: Partial<HybridModelDeps> & {
    generate: HybridModelDeps["generate"];
  },
): HybridModelDeps & { calls: { ensure: number; generate: number } } {
  const calls = { ensure: 0, generate: 0 };
  return {
    calls,
    isSupported: () => true,
    ensureModel: async () => {
      calls.ensure += 1;
    },
    now: () => 0,
    ...overrides,
    generate: async (prompt: string) => {
      calls.generate += 1;
      return overrides.generate(prompt);
    },
  };
}

describe("parseInferenceSource", () => {
  it("reports ON_DEVICE only for genuine on-device metadata", () => {
    assert.equal(parseInferenceSource("on_device"), "ON_DEVICE");
    assert.equal(parseInferenceSource("ON_DEVICE"), "ON_DEVICE");
  });

  it("reports IN_CLOUD only for genuine cloud metadata", () => {
    assert.equal(parseInferenceSource("in_cloud"), "IN_CLOUD");
    assert.equal(parseInferenceSource("IN_CLOUD"), "IN_CLOUD");
  });

  it("returns null for anything else so the UI shows UNCONFIRMED", () => {
    for (const value of [
      undefined,
      null,
      "",
      "on-device",
      "cloud",
      "LOCAL",
      0,
      {},
    ]) {
      assert.equal(parseInferenceSource(value), null);
    }
  });
});

describe("buildAnalysisPrompt", () => {
  it("builds a single-turn prompt containing code, language, and instruction", () => {
    const prompt = buildAnalysisPrompt(INPUT);
    assert.match(prompt, /python/);
    assert.match(prompt, /Find bugs\./);
    assert.match(prompt, /def add/);
  });

  it("falls back to safe defaults for blank language and instruction", () => {
    const prompt = buildAnalysisPrompt({
      code: "x",
      language: "   ",
      instruction: "  ",
    });
    assert.match(prompt, /plaintext/);
    assert.match(prompt, /Review this code\./);
  });
});

describe("runHybridAnalysis", () => {
  it("reports genuine ON_DEVICE origin from response metadata", async () => {
    const response: RawModelResponse = {
      text: "No bugs found.",
      inferenceSource: "on_device",
      modelName: null,
    };
    const deps = depsWith({ generate: async () => response });
    const result = await runHybridAnalysis(deps, INPUT);

    if (!result.ok) assert.fail("expected success");
    assert.equal(result.inferenceOrigin, "ON_DEVICE");
    assert.equal(result.analysisText, "No bugs found.");
  });

  it("reports genuine IN_CLOUD origin (cloud fallback) from metadata", async () => {
    const deps = depsWith({
      generate: async () => ({
        text: "Looks fine.",
        inferenceSource: "in_cloud",
        modelName: "gemini-3.5-flash-lite",
      }),
    });
    const result = await runHybridAnalysis(deps, INPUT);

    if (!result.ok) assert.fail("expected success");
    assert.equal(result.inferenceOrigin, "IN_CLOUD");
    assert.equal(result.modelName, "gemini-3.5-flash-lite");
  });

  it("shows UNCONFIRMED when the response carries no genuine origin", async () => {
    const deps = depsWith({
      generate: async () => ({ text: "Fine.", inferenceSource: undefined }),
    });
    const result = await runHybridAnalysis(deps, INPUT);

    if (!result.ok) assert.fail("expected success");
    assert.equal(result.inferenceOrigin, ORIGIN_UNCONFIRMED);
  });

  it("never fabricates an origin: no recognized metadata means UNCONFIRMED", async () => {
    const deps = depsWith({
      generate: async () => ({ text: "Fine.", inferenceSource: "LOCAL_GPU" }),
    });
    const result = await runHybridAnalysis(deps, INPUT);
    assert.equal(result.inferenceOrigin, ORIGIN_UNCONFIRMED);
  });

  it("rejects unsupported browsers without calling the model", async () => {
    const deps = depsWith({
      isSupported: () => false,
      generate: async () => ({ text: "x", inferenceSource: "on_device" }),
    });
    const result = await runHybridAnalysis(deps, INPUT);

    assert.equal(result.ok, false);
    if (!result.ok) {
      assert.equal(result.code, "unsupported-browser");
    }
    assert.equal(deps.calls.generate, 0);
    assert.equal(deps.calls.ensure, 0);
  });

  it("rejects empty code without calling the model", async () => {
    const deps = depsWith({
      generate: async () => ({ text: "x", inferenceSource: "on_device" }),
    });
    const result = await runHybridAnalysis(deps, { ...INPUT, code: "   " });

    assert.equal(result.ok, false);
    assert.equal(deps.calls.generate, 0);
  });

  it("does not silently fall back: a generation failure is terminal", async () => {
    let calls = 0;
    const deps = depsWith({
      generate: async () => {
        calls += 1;
        throw new Error("quota exceeded (429)");
      },
    });
    const result = await runHybridAnalysis(deps, INPUT);

    assert.equal(calls, 1);
    assert.equal(result.ok, false);
    if (!result.ok) {
      assert.equal(result.code, "quota");
    }
  });

  it("surfaces App Check failures explicitly", async () => {
    const deps = depsWith({
      ensureModel: async () => {
        throw new Error("Firebase App Check token is invalid");
      },
      generate: async () => ({ text: "x", inferenceSource: "in_cloud" }),
    });
    const result = await runHybridAnalysis(deps, INPUT);

    assert.equal(result.ok, false);
    if (!result.ok) {
      assert.equal(result.code, "app-check");
    }
    assert.equal(deps.calls.generate, 0);
  });

  it("surfaces network failures explicitly", async () => {
    const deps = depsWith({
      generate: async () => {
        throw new Error("fetch failed");
      },
    });
    const result = await runHybridAnalysis(deps, INPUT);

    assert.equal(result.ok, false);
    if (!result.ok) {
      assert.equal(result.code, "network");
    }
  });
});

describe("classifyAnalyzerError", () => {
  it("never maps any failure onto another provider", () => {
    for (const message of [
      "quota exceeded",
      "network timeout",
      "App Check attestation failed",
      "on-device model unavailable",
      "something completely unexpected",
    ]) {
      const classified = classifyAnalyzerError(new Error(message));
      assert.notEqual(classified.code, "baseten");
      assert.notEqual(classified.code, "gemini");
    }
  });
});

describe("buildAssistPrompt", () => {
  const ASSIST_INPUT = {
    code: "def add(a, b):\n    return a + b\n",
    language: "python",
    analysisText: "No bugs found.",
    instruction: "Correct this finding.",
  };

  it("builds an assistance prompt containing code, language, analysis, and instruction", () => {
    const prompt = buildAssistPrompt(ASSIST_INPUT);
    assert.match(prompt, /python/);
    assert.match(prompt, /Correct this finding\./);
    assert.match(prompt, /def add/);
    assert.match(prompt, /No bugs found\./);
    assert.match(prompt, /Previous analysis/);
    assert.match(prompt, /User request/);
  });

  it("instructs the model not to claim corrections were applied", () => {
    const prompt = buildAssistPrompt(ASSIST_INPUT);
    assert.match(prompt, /proposed correction/i);
    assert.match(prompt, /project files/i);
  });

  it("falls back to safe defaults for blank fields", () => {
    const prompt = buildAssistPrompt({
      code: "x",
      language: "   ",
      analysisText: "  ",
      instruction: "  ",
    });
    assert.match(prompt, /plaintext/);
    assert.match(prompt, /Help me improve this code\./);
  });
});

describe("assistHybridAnalysis", () => {
  const ASSIST_INPUT = {
    code: "def add(a, b):\n    return a + b\n",
    language: "python",
    analysisText: "No bugs found.",
    instruction: "Correct this finding.",
  };

  function depsWith(
    overrides: Partial<HybridModelDeps> & {
      generate: HybridModelDeps["generate"];
    },
  ): HybridModelDeps & { calls: { ensure: number; generate: number } } {
    const calls = { ensure: 0, generate: 0 };
    return {
      calls,
      isSupported: () => true,
      ensureModel: async () => {
        calls.ensure += 1;
      },
      now: () => 0,
      ...overrides,
      generate: async (prompt: string) => {
        calls.generate += 1;
        return overrides.generate(prompt);
      },
    };
  }

  it("returns a successful assistance result with genuine origin", async () => {
    const response: RawModelResponse = {
      text: "Proposed fix: validate inputs before adding.",
      inferenceSource: "on_device",
      modelName: null,
    };
    const deps = depsWith({ generate: async () => response });
    const result = await assistHybridAnalysis(deps, ASSIST_INPUT);

    if (!result.ok) assert.fail("expected success");
    assert.equal(result.assistanceText, "Proposed fix: validate inputs before adding.");
    assert.equal(result.inferenceOrigin, "ON_DEVICE");
    assert.equal(deps.calls.generate, 1);
  });

  it("passes genuine IN_CLOUD origin for assistance responses", async () => {
    const deps = depsWith({
      generate: async () => ({
        text: "Alternative approach: use a library.",
        inferenceSource: "in_cloud",
        modelName: "gemini-3.5-flash-lite",
      }),
    });
    const result = await assistHybridAnalysis(deps, ASSIST_INPUT);

    if (!result.ok) assert.fail("expected success");
    assert.equal(result.inferenceOrigin, "IN_CLOUD");
    assert.equal(result.modelName, "gemini-3.5-flash-lite");
  });

  it("shows UNCONFIRMED when no genuine origin is present", async () => {
    const deps = depsWith({
      generate: async () => ({ text: "Fine.", inferenceSource: undefined }),
    });
    const result = await assistHybridAnalysis(deps, ASSIST_INPUT);

    if (!result.ok) assert.fail("expected success");
    assert.equal(result.inferenceOrigin, ORIGIN_UNCONFIRMED);
  });

  it("rejects empty code without calling the model", async () => {
    const deps = depsWith({
      generate: async () => ({ text: "x", inferenceSource: "on_device" }),
    });
    const result = await assistHybridAnalysis(deps, {
      ...ASSIST_INPUT,
      code: "   ",
    });

    assert.equal(result.ok, false);
    assert.equal(deps.calls.generate, 0);
  });

  it("rejects empty analysis text without calling the model", async () => {
    const deps = depsWith({
      generate: async () => ({ text: "x", inferenceSource: "on_device" }),
    });
    const result = await assistHybridAnalysis(deps, {
      ...ASSIST_INPUT,
      analysisText: "   ",
    });

    assert.equal(result.ok, false);
    assert.equal(deps.calls.generate, 0);
  });

  it("rejects empty instruction without calling the model", async () => {
    const deps = depsWith({
      generate: async () => ({ text: "x", inferenceSource: "on_device" }),
    });
    const result = await assistHybridAnalysis(deps, {
      ...ASSIST_INPUT,
      instruction: "   ",
    });

    assert.equal(result.ok, false);
    assert.equal(deps.calls.generate, 0);
  });

  it("does not silently fall back: an assistance generation failure is terminal", async () => {
    const deps = depsWith({
      generate: async () => {
        throw new Error("quota exceeded (429)");
      },
    });
    const result = await assistHybridAnalysis(deps, ASSIST_INPUT);

    assert.equal(result.ok, false);
    if (!result.ok) {
      assert.equal(result.code, "quota");
    }
  });

  it("surfaces App Check failures explicitly during assistance", async () => {
    const deps = depsWith({
      ensureModel: async () => {
        throw new Error("Firebase App Check token is invalid");
      },
      generate: async () => ({ text: "x", inferenceSource: "in_cloud" }),
    });
    const result = await assistHybridAnalysis(deps, ASSIST_INPUT);

    assert.equal(result.ok, false);
    if (!result.ok) {
      assert.equal(result.code, "app-check");
    }
    assert.equal(deps.calls.generate, 0);
  });
});
