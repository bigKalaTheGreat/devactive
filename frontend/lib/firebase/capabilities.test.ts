/**
 * Browser capability detection tests.
 *
 * These exercise the pure detection helpers with an injected environment.
 * They prove the *distinction* between browser compatibility and
 * on-device capability. They never prove that any request ran on-device:
 * only Firebase response metadata can establish that.
 */

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  describeOnDeviceCapability,
  detectBrowserSupport,
  detectOnDeviceCapability,
  type CapabilityEnvironment,
} from "./capabilities.ts";

function env(
  overrides: Partial<CapabilityEnvironment> = {},
): CapabilityEnvironment {
  return {
    hasWindow: true,
    hasFetch: true,
    languageModel: null,
    ...overrides,
  };
}

describe("browser compatibility", () => {
  it("reports an environment without a browser as unsupported", () => {
    const support = detectBrowserSupport(
      env({ hasWindow: false, hasFetch: false }),
    );

    assert.equal(support.supported, false);
    assert.equal(support.reason, "no-browser");
    assert.match(support.message ?? "", /browser/i);
  });

  it("reports an environment without fetch as unsupported", () => {
    const support = detectBrowserSupport(env({ hasFetch: false }));

    assert.equal(support.supported, false);
    assert.equal(support.reason, "no-fetch");
  });

  it("treats a browser without the Prompt API as compatible (cloud fallback stays usable)", () => {
    const support = detectBrowserSupport(env({ languageModel: null }));

    assert.equal(support.supported, true);
    assert.equal(support.reason, null);
  });

  it("never reports on-device support as part of browser compatibility", () => {
    const support = detectBrowserSupport(env());

    assert.deepEqual(Object.keys(support).sort(), [
      "message",
      "reason",
      "supported",
    ]);
    assert.equal(
      JSON.stringify(support).toLowerCase().includes("on_device"),
      false,
    );
  });
});

describe("on-device capability", () => {
  it("reports unsupported when the Prompt API is absent", async () => {
    const capability = await detectOnDeviceCapability(env());

    assert.equal(capability, "unsupported");
  });

  it("reports unsupported when availability() is missing", async () => {
    const capability = await detectOnDeviceCapability(
      env({ languageModel: {} }),
    );

    assert.equal(capability, "unsupported");
  });

  for (const value of [
    "available",
    "downloading",
    "downloadable",
    "unavailable",
  ] as const) {
    it(`reports the genuine availability value "${value}"`, async () => {
      const capability = await detectOnDeviceCapability(
        env({
          languageModel: { availability: () => Promise.resolve(value) },
        }),
      );

      assert.equal(capability, value);
    });
  }

  it("normalizes an uppercase availability value", async () => {
    const capability = await detectOnDeviceCapability(
      env({ languageModel: { availability: () => Promise.resolve("AVAILABLE") } }),
    );

    assert.equal(capability, "available");
  });

  it("reports unknown when availability() throws", async () => {
    const capability = await detectOnDeviceCapability(
      env({
        languageModel: {
          availability: () => Promise.reject(new Error("boom")),
        },
      }),
    );

    assert.equal(capability, "unknown");
  });

  it("reports unknown for an unrecognized availability value", async () => {
    const capability = await detectOnDeviceCapability(
      env({ languageModel: { availability: () => Promise.resolve("weird") } }),
    );

    assert.equal(capability, "unknown");
  });
});

describe("capability descriptions", () => {
  it("explains the cloud fallback when on-device is unavailable", () => {
    assert.match(describeOnDeviceCapability("unavailable"), /cloud fallback/i);
    assert.match(describeOnDeviceCapability("unsupported"), /cloud fallback/i);
    assert.match(describeOnDeviceCapability("unknown"), /cloud fallback/i);
  });

  it("does not claim that a request ran on-device", () => {
    for (const capability of [
      "available",
      "downloading",
      "downloadable",
      "unavailable",
      "unsupported",
      "unknown",
    ] as const) {
      const text = describeOnDeviceCapability(capability);
      assert.equal(
        /request (ran|executed)/i.test(text),
        false,
        "a capability description must not claim execution",
      );
    }
  });
});
