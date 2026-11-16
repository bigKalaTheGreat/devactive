/**
 * Token-bound session helper tests.
 *
 * These cover the frontend's session-UX layer: classifying a stored
 * token against its own `exp` claim, clearing/redirect inputs, safe
 * post-login destinations, fresh-login token replacement, and static
 * guarantees that no refresh or renewal flow exists. They never
 * validate signatures — backend JWT validation remains authoritative.
 */

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import {
  buildLoginPath,
  getSessionState,
  isSessionActive,
  msUntilExpiry,
  readTokenExp,
  safeNextPath,
} from "./session.ts";

const ROOT = process.cwd();

function read(relativePath: string): string {
  return readFileSync(join(ROOT, relativePath), "utf8");
}

function makeToken(payload: object): string {
  const encode = (value: object) =>
    Buffer.from(JSON.stringify(value)).toString("base64url");
  return `${encode({ alg: "HS256", typ: "JWT" })}.${encode(payload)}.test-signature`;
}

const NOW_MS = 1_700_000_000_000;
const NOW_S = Math.floor(NOW_MS / 1000);
const ACTIVE_EXP = NOW_S + 3600;
const EXPIRED_EXP = NOW_S - 60;

describe("session state classification", () => {
  it("treats a token with future exp as an active session", () => {
    const token = makeToken({ exp: ACTIVE_EXP });
    assert.equal(getSessionState(token, NOW_MS), "active");
    assert.equal(isSessionActive(token, NOW_MS), true);
    assert.equal(readTokenExp(token), ACTIVE_EXP);
    assert.equal(msUntilExpiry(token, NOW_MS), ACTIVE_EXP * 1000 - NOW_MS);
  });

  it("treats a token with past exp as an expired session", () => {
    const token = makeToken({ exp: EXPIRED_EXP });
    assert.equal(getSessionState(token, NOW_MS), "expired");
    assert.equal(isSessionActive(token, NOW_MS), false);
    assert.equal(msUntilExpiry(token, NOW_MS), EXPIRED_EXP * 1000 - NOW_MS);
  });

  it("treats a missing token as absent", () => {
    assert.equal(getSessionState(null, NOW_MS), "absent");
    assert.equal(isSessionActive(null, NOW_MS), false);
    assert.equal(readTokenExp(null), null);
  });

  it("treats a malformed token as invalid, never active", () => {
    assert.equal(getSessionState("not-a-jwt", NOW_MS), "invalid");
    assert.equal(getSessionState("", NOW_MS), "absent");
    assert.equal(
      getSessionState(makeToken({ exp: "soon" }), NOW_MS),
      "invalid",
    );
    assert.equal(
      getSessionState(["hdr", "!!!not-base64!!!", "sig"].join("."), NOW_MS),
      "invalid",
    );
    assert.equal(isSessionActive("not-a-jwt", NOW_MS), false);
  });

  it("a fresh save replaces the previous session's token", async () => {
    const store = new Map<string, string>();
    const shim = {
      getItem: (key: string) => store.get(key) ?? null,
      setItem: (key: string, value: string) => void store.set(key, value),
      removeItem: (key: string) => void store.delete(key),
      clear: () => store.clear(),
    };
    (globalThis as { localStorage?: unknown }).localStorage = shim;

    const { saveToken, getToken, removeToken } = await import("./storage.ts");

    const firstLogin = makeToken({ exp: ACTIVE_EXP });
    saveToken(firstLogin);
    assert.equal(getToken(), firstLogin);
    assert.equal(isSessionActive(getToken(), NOW_MS), true);

    // A new login issues a new token and supersedes the old session.
    const secondLogin = makeToken({ exp: ACTIVE_EXP + 3600 });
    saveToken(secondLogin);
    assert.equal(getToken(), secondLogin);
    assert.notEqual(getToken(), firstLogin);

    removeToken();
    assert.equal(getToken(), null);
    assert.equal(getSessionState(getToken(), NOW_MS), "absent");
  });
});

describe("post-login destination handling", () => {
  it("accepts same-origin paths", () => {
    assert.equal(safeNextPath("/console"), "/console");
    assert.equal(safeNextPath("/analyze"), "/analyze");
    assert.equal(safeNextPath("/?c=5"), "/?c=5");
  });

  it("rejects external and protocol-relative destinations", () => {
    assert.equal(safeNextPath("//evil.example"), null);
    assert.equal(safeNextPath("/\\evil.example"), null);
    assert.equal(safeNextPath("https://evil.example"), null);
    assert.equal(safeNextPath("javascript:alert(1)"), null);
    assert.equal(safeNextPath(null), null);
    assert.equal(safeNextPath(undefined), null);
    assert.equal(safeNextPath(""), null);
  });

  it("builds login paths preserving the destination and reason", () => {
    assert.equal(buildLoginPath("/console"), "/login?next=%2Fconsole");
    assert.equal(
      buildLoginPath("/analyze", "expired"),
      "/login?next=%2Fanalyze&reason=expired",
    );
    assert.equal(buildLoginPath("/", "expired"), "/login?next=%2F&reason=expired");
    assert.equal(buildLoginPath(), "/login");
    assert.equal(buildLoginPath("//evil.example"), "/login");
  });
});

describe("no silent refresh", () => {
  const authSource = read("lib/auth/auth.ts");
  const storageSource = read("lib/auth/storage.ts");
  const clientSource = read("lib/api/client.ts");
  const sessionSource = read("lib/auth/session.ts");

  it("auth API surface has no refresh-token or renewal flow", () => {
    assert.ok(!/refresh/i.test(authSource), "auth.ts must not reference refresh tokens");
    assert.ok(!/refresh/i.test(storageSource), "storage.ts must not refresh tokens");
    assert.ok(
      authSource.includes("access_token: string"),
      "login response carries only an access token",
    );
    assert.ok(
      !authSource.includes("expires_in") && !authSource.includes("setInterval"),
      "no client-side renewal mechanics",
    );
  });

  it("session helpers never write, renew, or extend tokens", () => {
    assert.ok(!sessionSource.includes("setItem"));
    assert.ok(!sessionSource.includes("saveToken"));
    assert.ok(!sessionSource.includes("localStorage"));
    assert.ok(!sessionSource.includes("jwt.decode"));
  });

  it("a backend 401 clears the session instead of renewing it", () => {
    assert.ok(clientSource.includes("removeToken"));
    assert.ok(clientSource.includes("handleSessionRejection"));
    assert.ok(!/refresh|renew/i.test(clientSource));
  });

  it("the session guard clears state and redirects to login", () => {
    const guard = read("components/auth/RequireSession.tsx");
    assert.ok(guard.includes("removeToken"));
    assert.ok(guard.includes("buildLoginPath"));
    assert.ok(guard.includes("getSessionState"));
    assert.ok(guard.includes('redirectToLogin("expired")'));
  });
});
