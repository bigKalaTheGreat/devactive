/**
 * Auth token storage tests.
 *
 * Covers server-side execution (no `localStorage`) where getToken,
 * saveToken, and removeToken must be no-ops that never throw, and
 * browser execution where they read/write/clear localStorage.
 */

import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { getToken, removeToken, saveToken } from "./storage.ts";

function withLocalStorage(shim: Storage | undefined, fn: () => void): void {
  const original = (globalThis as { localStorage?: Storage }).localStorage;
  if (shim === undefined) {
    delete (globalThis as { localStorage?: Storage }).localStorage;
  } else {
    (globalThis as { localStorage?: Storage }).localStorage = shim;
  }
  try {
    fn();
  } finally {
    if (original === undefined) {
      delete (globalThis as { localStorage?: Storage }).localStorage;
    } else {
      (globalThis as { localStorage?: Storage }).localStorage = original;
    }
  }
}

function fakeStorage(getItemValue: string | null): Storage {
  let stored = getItemValue;
  return {
    getItem: () => stored,
    setItem: (_key: string, value: string) => {
      stored = value;
    },
    removeItem: () => {
      stored = null;
    },
    clear: () => {
      stored = null;
    },
    key: () => null,
    length: 0,
  } as Storage;
}

describe("getToken", () => {
  it("returns null when localStorage is unavailable (server-side)", () => {
    withLocalStorage(undefined, () => {
      assert.equal(getToken(), null);
    });
  });

  it("reads the stored token from localStorage in the browser", () => {
    withLocalStorage(fakeStorage("stored-token"), () => {
      assert.equal(getToken(), "stored-token");
    });
  });
});

describe("saveToken", () => {
  it("does not throw when localStorage is unavailable (server-side)", () => {
    withLocalStorage(undefined, () => {
      assert.doesNotThrow(() => saveToken("any-token"));
    });
  });

  it("persists the token to localStorage in the browser", () => {
    const storage = fakeStorage(null);
    withLocalStorage(storage, () => {
      saveToken("browser-token");
      assert.equal(storage.getItem("access_token"), "browser-token");
    });
  });
});

describe("removeToken", () => {
  it("does not throw when localStorage is unavailable (server-side)", () => {
    withLocalStorage(undefined, () => {
      assert.doesNotThrow(() => removeToken());
    });
  });

  it("removes the token from localStorage in the browser", () => {
    const storage = fakeStorage("existing-token");
    withLocalStorage(storage, () => {
      removeToken();
      assert.equal(storage.getItem("access_token"), null);
    });
  });
});
