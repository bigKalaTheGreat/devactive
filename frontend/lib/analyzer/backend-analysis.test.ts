/**
 * DevActive Code Analyzer — backend flow unit tests.
 *
 * These tests cover the request helper used by HybridAnalyzer.tsx with
 * an injected mock client. No real network or AI request is ever made:
 * every test supplies its own fake client.
 */

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  analyzeViaBackend,
  assistViaBackend,
  type BackendApiResponse,
  type BackendClient,
} from "./backend-analysis.ts";

const INPUT = {
  code: "def add(a, b):\n    return a + b\n",
  language: "python",
  instruction: "Find bugs.",
};

const ASSIST_INPUT = {
  code: "def add(a, b):\n    return a + b\n",
  language: "python",
  analysisText: "The function looks correct.",
  instruction: "Correct this finding.",
};

const API_RESPONSE: BackendApiResponse = {
  analysis_text: "No bugs found.",
  provider: "baseten",
  model_name: "meta-models/muse-spark-open-1026",
  latency_ms: 1234,
};

const ASSIST_API_RESPONSE = {
  assistance_text: "Proposed fix: validate inputs before adding.",
  provider: "baseten",
  model_name: "meta-models/muse-spark-open-1026",
  latency_ms: 567,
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

describe("analyzeViaBackend", () => {
  it("posts to /analyzer/analyze and reports provider, model and latency", async () => {
    const client = clientWith(async () => API_RESPONSE);
    const result = await analyzeViaBackend("token-123", INPUT, client);

    assert.equal(client.calls.length, 1);
    assert.equal(client.calls[0].endpoint, "/analyzer/analyze");
    assert.equal(client.calls[0].token, "token-123");
    if (!result.ok) assert.fail("expected success");
    assert.equal(result.analysisText, "No bugs found.");
    assert.equal(result.provider, "baseten");
    assert.equal(result.modelName, "meta-models/muse-spark-open-1026");
    assert.equal(result.latencyMs, 1234);
  });

  it("requires authentication without calling the backend", async () => {
    const client = clientWith(async () => API_RESPONSE);
    const result = await analyzeViaBackend(null, INPUT, client);

    assert.equal(result.ok, false);
    if (result.ok) assert.fail("expected failure");
    assert.equal(result.code, "unauthenticated");
    assert.equal(client.calls.length, 0);
  });

  it("rejects empty code without calling the backend", async () => {
    const client = clientWith(async () => API_RESPONSE);
    const result = await analyzeViaBackend(
      "token-123",
      { ...INPUT, code: "   " },
      client,
    );

    assert.equal(result.ok, false);
    assert.equal(client.calls.length, 0);
  });

  it("rejects empty language without calling the backend", async () => {
    const client = clientWith(async () => API_RESPONSE);
    const result = await analyzeViaBackend(
      "token-123",
      { ...INPUT, language: "  " },
      client,
    );

    assert.equal(result.ok, false);
    assert.equal(client.calls.length, 0);
  });

  it("rejects empty instruction without calling the backend", async () => {
    const client = clientWith(async () => API_RESPONSE);
    const result = await analyzeViaBackend(
      "token-123",
      { ...INPUT, instruction: " " },
      client,
    );

    assert.equal(result.ok, false);
    assert.equal(client.calls.length, 0);
  });

  it("maps a 401 API error onto an unauthenticated failure", async () => {
    const client = clientWith(async () => {
      const error = new Error("Invalid token") as Error & { status: number };
      error.status = 401;
      throw error;
    });
    const result = await analyzeViaBackend("stale-token", INPUT, client);

    assert.equal(result.ok, false);
    if (result.ok) assert.fail("expected failure");
    assert.equal(result.code, "unauthenticated");
  });

  it("surfaces other API errors with their status and message", async () => {
    const client = clientWith(async () => {
      const error = new Error("Code is too long") as Error & {
        status: number;
      };
      error.status = 422;
      throw error;
    });
    const result = await analyzeViaBackend("token-123", INPUT, client);

    assert.equal(result.ok, false);
    if (result.ok) assert.fail("expected failure");
    assert.equal(result.code, "http-422");
    assert.match(result.message, /too long/);
  });

  it("maps network failures onto a network error without inventing a provider", async () => {
    const client = clientWith(async () => {
      throw new Error("fetch failed");
    });
    const result = await analyzeViaBackend("token-123", INPUT, client);

    assert.equal(result.ok, false);
    if (result.ok) assert.fail("expected failure");
    assert.equal(result.code, "network");
  });
});

describe("assistViaBackend", () => {
  it("posts to /analyzer/assist and reports assistance, provider, model and latency", async () => {
    const client = clientWith(async () =>
      ASSIST_API_RESPONSE as unknown as BackendApiResponse,
    );
    const result = await assistViaBackend("token-123", ASSIST_INPUT, client);

    assert.equal(client.calls.length, 1);
    assert.equal(client.calls[0].endpoint, "/analyzer/assist");
    assert.equal(client.calls[0].token, "token-123");
    if (!result.ok) assert.fail("expected success");
    assert.equal(result.assistanceText, "Proposed fix: validate inputs before adding.");
    assert.equal(result.provider, "baseten");
    assert.equal(result.modelName, "meta-models/muse-spark-open-1026");
    assert.equal(result.latencyMs, 567);
  });

  it("requires authentication without calling the backend", async () => {
    const client = clientWith(async () => ASSIST_API_RESPONSE as unknown as BackendApiResponse);
    const result = await assistViaBackend(null, ASSIST_INPUT, client);

    assert.equal(result.ok, false);
    if (result.ok) assert.fail("expected failure");
    assert.equal(result.code, "unauthenticated");
    assert.equal(client.calls.length, 0);
  });

  it("rejects empty code without calling the backend", async () => {
    const client = clientWith(async () => ASSIST_API_RESPONSE as unknown as BackendApiResponse);
    const result = await assistViaBackend(
      "token-123",
      { ...ASSIST_INPUT, code: "   " },
      client,
    );

    assert.equal(result.ok, false);
    assert.equal(client.calls.length, 0);
  });

  it("rejects empty language without calling the backend", async () => {
    const client = clientWith(async () => ASSIST_API_RESPONSE as unknown as BackendApiResponse);
    const result = await assistViaBackend(
      "token-123",
      { ...ASSIST_INPUT, language: "  " },
      client,
    );

    assert.equal(result.ok, false);
    assert.equal(client.calls.length, 0);
  });

  it("rejects empty analysis text without calling the backend", async () => {
    const client = clientWith(async () => ASSIST_API_RESPONSE as unknown as BackendApiResponse);
    const result = await assistViaBackend(
      "token-123",
      { ...ASSIST_INPUT, analysisText: "  " },
      client,
    );

    assert.equal(result.ok, false);
    assert.equal(client.calls.length, 0);
  });

  it("rejects empty instruction without calling the backend", async () => {
    const client = clientWith(async () => ASSIST_API_RESPONSE as unknown as BackendApiResponse);
    const result = await assistViaBackend(
      "token-123",
      { ...ASSIST_INPUT, instruction: " " },
      client,
    );

    assert.equal(result.ok, false);
    assert.equal(client.calls.length, 0);
  });

  it("maps a 401 API error onto an unauthenticated failure", async () => {
    const client = clientWith(async () => {
      const error = new Error("Invalid token") as Error & { status: number };
      error.status = 401;
      throw error;
    });
    const result = await assistViaBackend("stale-token", ASSIST_INPUT, client);

    assert.equal(result.ok, false);
    if (result.ok) assert.fail("expected failure");
    assert.equal(result.code, "unauthenticated");
  });

  it("surfaces other API errors with their status and message", async () => {
    const client = clientWith(async () => {
      const error = new Error("Assistance is too long") as Error & {
        status: number;
      };
      error.status = 422;
      throw error;
    });
    const result = await assistViaBackend("token-123", ASSIST_INPUT, client);

    assert.equal(result.ok, false);
    if (result.ok) assert.fail("expected failure");
    assert.equal(result.code, "http-422");
    assert.match(result.message, /too long/);
  });

  it("maps network failures onto a network error without inventing a provider", async () => {
    const client = clientWith(async () => {
      throw new Error("fetch failed");
    });
    const result = await assistViaBackend("token-123", ASSIST_INPUT, client);

    assert.equal(result.ok, false);
    if (result.ok) assert.fail("expected failure");
    assert.equal(result.code, "network");
  });
});
