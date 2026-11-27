/**
 * DevActive Code Analyzer — history API tests.
 *
 * These tests cover the API service functions in lib/api/analyzer.ts with
 * an injected mock client. No real network request is ever made.
 */

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  listSessions,
  getSession,
  deleteSession,
  persistSession,
  assistAnalyzer,
  type AnalyzerSessionListResponse,
  type AnalyzerSessionItem,
  type AnalyzerClient,
} from "./analyzer.ts";

const SESSION: AnalyzerSessionItem = {
  id: 7,
  engine: "backend",
  title: "Test session",
  code: "def add(a, b):\n    return a + b\n",
  language: "python",
  instruction: "Review this code.",
  result: "No bugs found.",
  provider: "baseten",
  model_name: "meta-models/muse-spark-open-1026",
  latency_ms: 1234,
  inference_source: null,
  parent_session_id: null,
  created_at: "2026-01-15T10:30:00+00:00",
};

const LIST_RESPONSE: AnalyzerSessionListResponse = {
  items: [SESSION],
  total: 1,
  limit: 20,
  offset: 0,
  has_more: false,
};

function capturingClient(
  impl: AnalyzerClient,
): AnalyzerClient & { calls: Array<{ endpoint: string; token: string; method: string; body?: string }> } {
  const calls: Array<{ endpoint: string; token: string; method: string; body?: string }> = [];
  const client = (async <T>(
    endpoint: string,
    options: { method: string; token: string; body?: string },
  ): Promise<T> => {
    calls.push({ endpoint, token: options.token, method: options.method, body: options.body });
    return impl(endpoint, options) as Promise<T>;
  }) as AnalyzerClient & { calls: typeof calls };
  client.calls = calls;
  return client;
}

describe("listSessions", () => {
  it("GETs /analyzer/sessions with limit and offset", async () => {
    const client = capturingClient(async () => LIST_RESPONSE);

    const result = await listSessions("tok-123", { limit: 10, offset: 5 }, client);

    assert.equal(client.calls.length, 1);
    assert.equal(client.calls[0].endpoint, "/analyzer/sessions?limit=10&offset=5");
    assert.equal(client.calls[0].token, "tok-123");
    assert.equal(client.calls[0].method, "GET");
    assert.deepEqual(result, LIST_RESPONSE);
  });

  it("GETs /analyzer/sessions without query params when none given", async () => {
    const client = capturingClient(async () => LIST_RESPONSE);

    await listSessions("tok-123", {}, client);

    assert.equal(client.calls[0].endpoint, "/analyzer/sessions");
  });
});

describe("getSession", () => {
  it("GETs /analyzer/sessions/{id} and returns the session", async () => {
    const client = capturingClient(async () => SESSION);

    const result = await getSession("tok-123", 7, client);

    assert.equal(client.calls[0].endpoint, "/analyzer/sessions/7");
    assert.equal(client.calls[0].method, "GET");
    assert.deepEqual(result, SESSION);
  });
});

describe("deleteSession", () => {
  it("DELETEs /analyzer/sessions/{id} and returns ok", async () => {
    const client = capturingClient(async () => ({ ok: true, message: "Session deleted." }));

    const result = await deleteSession("tok-123", 7, client);

    assert.equal(client.calls[0].endpoint, "/analyzer/sessions/7");
    assert.equal(client.calls[0].method, "DELETE");
    assert.deepEqual(result, { ok: true, message: "Session deleted." });
  });
});

describe("persistSession", () => {
  it("POSTs /analyzer/sessions and returns the created session", async () => {
    const client = capturingClient(async () => ({ ...SESSION, id: 42, engine: "firebase" }));

    const result = await persistSession("tok-123", {
      engine: "firebase",
      code: "def add(a, b):\n    return a + b\n",
      language: "python",
      instruction: "Review.",
      result: "No bugs found.",
      inference_source: "ON_DEVICE",
    }, client);

    assert.equal(client.calls[0].endpoint, "/analyzer/sessions");
    assert.equal(client.calls[0].method, "POST");
    const parsed = JSON.parse(client.calls[0].body ?? "{}");
    assert.equal(parsed.engine, "firebase");
    assert.equal(parsed.inference_source, "ON_DEVICE");
    assert.equal(result.id, 42);
    assert.equal(result.engine, "firebase");
  });
});

describe("assistAnalyzer", () => {
  it("maps session_id and persisted from the backend response", async () => {
    const response = {
      assistance_text: "Proposed fix.",
      provider: "baseten",
      model_name: "meta-models/muse-spark-open-1026",
      latency_ms: 567,
      session_id: 9,
      persisted: true,
    };
    const client = capturingClient(async () => response);

    const result = await assistAnalyzer("tok-123", {
      code: "x = 1\n",
      language: "python",
      analysisText: "ok",
      instruction: "Fix it.",
    }, client);

    assert.equal((result as { session_id: number | null }).session_id, 9);
    assert.equal((result as { persisted: boolean }).persisted, true);
    assert.equal(client.calls[0].body.includes("parentSessionId"), false);
  });

  it("sends parentSessionId when provided", async () => {
    const response = {
      assistance_text: "Proposed fix.",
      provider: "baseten",
      model_name: "meta-models/muse-spark-open-1026",
      latency_ms: 567,
      session_id: null,
      persisted: false,
    };
    const client = capturingClient(async () => response);

    await assistAnalyzer("tok-123", {
      code: "x = 1\n",
      language: "python",
      analysisText: "ok",
      instruction: "Fix it.",
      parentSessionId: 3,
    }, client);

    const parsed = JSON.parse(client.calls[0].body ?? "{}");
    assert.equal(parsed.parent_session_id, 3);
  });
});
