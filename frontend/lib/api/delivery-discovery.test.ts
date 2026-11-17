/**
 * Discovery of existing device deliveries for the Agent Console Deliver tab.
 *
 * These tests run against the pure discovery helpers (no React rendering),
 * stubbing ``fetch`` so the API layer is exercised without a backend.
 *
 * Covered:
 * - reload with an existing completed delivery and its report
 * - multiple completed deliveries, each with reports
 * - completed delivery plus pending duplicate (reports not hidden)
 * - multiple reports for one delivery
 * - empty delivery history
 * - failure retrieving one delivery's reports while others remain visible
 * - separation of device deliveries/reports from AgentExecutor attempts
 */

import { describe, it, beforeEach, afterEach } from "node:test";
import assert from "node:assert/strict";
import {
  selectPrimaryDelivery,
  discoverTaskDeliveries,
  discoverTaskDeliveriesWithReports,
  type DiscoveryResult,
  type Delivery,
  type DiscoveryWithReportsResult,
} from "./delivery-discovery.ts";

const ORIGINAL_FETCH = globalThis.fetch;

function delivery(
  overrides: Partial<Delivery> = {},
): Delivery {
  return {
    id: 1,
    experience_id: 10,
    managed_project_id: 1,
    device_id: 1,
    status: "delivered",
    cancel_reason: null,
    title: null,
    description: null,
    expires_at: "2026-01-01T00:00:00Z",
    claimed_at: null,
    delivered_at: null,
    claim_count: 0,
    created_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

function report(
  overrides: Partial<{ id: number; delivery_id: number; status: string }> = {},
) {
  return {
    id: 1,
    delivery_id: 1,
    managed_project_id: 1,
    device_id: 1,
    status: "completed",
    started_at: null,
    completed_at: null,
    exit_code: 0,
    duration_s: 1.5,
    summary: "snapshot done",
    changed_files: [],
    output_excerpt: "ok",
    failure_reason: null,
    idempotency_key: "k1",
    created_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

type MockResponses = Record<string, unknown>;

function mockFetch(responses: MockResponses, opts: { status?: number } = {}) {
  return async (_url: string | URL): Promise<Response> => {
    const pathname = new URL(String(_url)).pathname;
    if (!(pathname in responses)) {
      return new Response(
        JSON.stringify({ detail: "not mocked" }),
        { status: 404, headers: { "content-type": "application/json" } },
      );
    }
    return new Response(JSON.stringify(responses[pathname]), {
      status: opts.status ?? 200,
      headers: { "content-type": "application/json" },
    });
  };
}

beforeEach(() => {
  globalThis.fetch = mockFetch({}) as typeof fetch;
});

afterEach(() => {
  globalThis.fetch = ORIGINAL_FETCH;
});

describe("selectPrimaryDelivery", () => {
  it("prefers a delivered delivery over a pending duplicate", () => {
    const pending = delivery({ id: 59, status: "pending" });
    const delivered = delivery({ id: 58, status: "delivered" });
    const primary = selectPrimaryDelivery([pending, delivered]);
    assert.equal(primary?.id, 58);
    assert.equal(primary?.status, "delivered");
  });

  it("does not hide a completed delivery's reports behind a pending duplicate", () => {
    const pending = delivery({ id: 59, status: "pending" });
    const completed = delivery({ id: 58, status: "delivered" });
    const primary = selectPrimaryDelivery([pending, completed]);
    assert.equal(primary?.id, 58);
  });

  it("breaks ties by most recently created delivery", () => {
    const older = delivery({
      id: 1,
      status: "delivered",
      created_at: "2026-01-01T00:00:00Z",
    });
    const newer = delivery({
      id: 2,
      status: "delivered",
      created_at: "2026-01-02T00:00:00Z",
    });
    const primary = selectPrimaryDelivery([older, newer]);
    assert.equal(primary?.id, 2);
  });

  it("returns null when there are no deliveries", () => {
    assert.equal(selectPrimaryDelivery([]), null);
  });
});

describe("discoverTaskDeliveries", () => {
  const project = {
    id: 1,
    name: "app",
    local_path: "/tmp/app",
    technologies: ["python"],
    markers: ["pyproject.toml"],
    status: "authorized",
    device_active: true,
    authorized_at: null,
    revoked_at: null,
    created_at: "2026-01-01T00:00:00Z",
  };

  it("reloads a task with an existing completed delivery", async () => {
    globalThis.fetch = mockFetch({
      "/projects": [project],
      "/projects/1/deliveries": [delivery({ id: 58, status: "delivered" })],
    }) as typeof fetch;
    const result: DiscoveryResult = await discoverTaskDeliveries("token", 10);
    assert.equal(result.error, null);
    assert.equal(result.deliveries.length, 1);
    assert.equal(result.primary?.id, 58);
    assert.equal(result.primary?.status, "delivered");
  });

  it("provides an empty state when no delivery exists", async () => {
    globalThis.fetch = mockFetch({
      "/projects": [project],
      "/projects/1/deliveries": [],
    }) as typeof fetch;
    const result: DiscoveryResult = await discoverTaskDeliveries("token", 10);
    assert.equal(result.error, null);
    assert.equal(result.deliveries.length, 0);
    assert.equal(result.primary, null);
  });

  it("handles API retrieval failure", async () => {
    globalThis.fetch = (async () => {
      throw new Error("network down");
    }) as typeof fetch;
    const result: DiscoveryResult = await discoverTaskDeliveries("token", 10);
    assert.equal(result.primary, null);
    assert.equal(result.deliveries.length, 0);
    assert.ok(result.error);
    assert.ok(result.error.includes("network down"));
  });

  it("keeps device deliveries separate from AgentExecutor attempts", async () => {
    globalThis.fetch = mockFetch({
      "/projects": [project],
      "/projects/1/deliveries": [
        delivery({ id: 58, experience_id: 999, status: "delivered" }),
      ],
    }) as typeof fetch;
    const result: DiscoveryResult = await discoverTaskDeliveries("token", 10);
    assert.equal(result.deliveries.length, 0);
    assert.equal(result.primary, null);
        assert.ok(!result.error);
  });
});


describe("discoverTaskDeliveriesWithReports", () => {
  const project = {
    id: 1,
    name: "app",
    local_path: "/tmp/app",
    technologies: ["python"],
    markers: ["pyproject.toml"],
    status: "authorized",
    device_active: true,
    authorized_at: null,
    revoked_at: null,
    created_at: "2026-01-01T00:00:00Z",
  };

  function responsesFor(
    deliveries: Delivery[],
    reportsByDelivery: Record<number, unknown[]>,
  ): MockResponses {
    const responses: MockResponses = {
      "/projects": [project],
      [`/projects/${project.id}/deliveries`]: deliveries,
    };
    for (const d of deliveries) {
      responses[
        `/projects/${d.managed_project_id}/deliveries/${d.id}/executions`
      ] = reportsByDelivery[d.id] ?? [];
    }
    return responses;
  }

  async function setup(
    deliveries: Delivery[],
    reportsByDelivery: Record<number, unknown[]>,
  ): Promise<DiscoveryWithReportsResult> {
    globalThis.fetch = mockFetch(
      responsesFor(deliveries, reportsByDelivery),
    ) as typeof fetch;
    return discoverTaskDeliveriesWithReports("token", 10);
  }

  it("fetches reports for every matching delivery", async () => {
    const d58 = delivery({ id: 58, status: "delivered" });
    const d59 = delivery({ id: 59, status: "delivered" });
    const result = await setup(
      [d58, d59],
      {
        58: [report({ id: 18, delivery_id: 58 })],
        59: [report({ id: 19, delivery_id: 59 })],
      },
    );
    assert.equal(result.error, null);
    assert.equal(result.deliveriesWithReports.length, 2);
    assert.equal(result.deliveriesWithReports[0].delivery.id, 58);
    assert.equal(result.deliveriesWithReports[0].reports.length, 1);
    assert.equal(result.deliveriesWithReports[0].reports[0].id, 18);
    assert.equal(result.deliveriesWithReports[1].delivery.id, 59);
    assert.equal(result.deliveriesWithReports[1].reports[0].id, 19);
  });

  it("completed delivery plus pending duplicate: reports not hidden", async () => {
    const completed = delivery({ id: 58, status: "delivered" });
    const pending = delivery({ id: 59, status: "pending" });
    const result = await setup(
      [completed, pending],
      {
        58: [report({ id: 18, delivery_id: 58 })],
        59: [],
      },
    );
    assert.equal(result.error, null);
    assert.equal(result.deliveriesWithReports.length, 2);
    // Completed delivery first.
    assert.equal(result.deliveriesWithReports[0].delivery.id, 58);
    assert.equal(result.deliveriesWithReports[0].delivery.status, "delivered");
    assert.equal(result.deliveriesWithReports[0].reports.length, 1);
    // Pending delivery visible with no reports.
    assert.equal(result.deliveriesWithReports[1].delivery.id, 59);
    assert.equal(result.deliveriesWithReports[1].delivery.status, "pending");
    assert.equal(result.deliveriesWithReports[1].reports.length, 0);
    assert.equal(result.deliveriesWithReports[1].error, null);
  });

  it("refresh after assignment returns all deliveries including the new one, preserving existing reports", async () => {
    const existing = delivery({ id: 58, status: "delivered" });
    const newlyAssigned = delivery({ id: 60, status: "delivered" });
    const result = await setup(
      [existing, newlyAssigned],
      {
        58: [report({ id: 18, delivery_id: 58 })],
        60: [report({ id: 20, delivery_id: 60 })],
      },
    );
    assert.equal(result.error, null);
    assert.equal(result.deliveriesWithReports.length, 2);
    const byId = new Map(
      result.deliveriesWithReports.map((d) => [d.delivery.id, d]),
    );
    // Existing delivery and its report are preserved.
    assert.equal(byId.get(58)?.reports.length, 1);
    assert.equal(byId.get(58)?.reports[0]?.id, 18);
    // Newly assigned delivery and its report are present.
    assert.equal(byId.get(60)?.delivery.id, 60);
    assert.equal(byId.get(60)?.reports.length, 1);
    assert.equal(byId.get(60)?.reports[0]?.id, 20);
  });

  it("multiple reports for one delivery", async () => {
    const d58 = delivery({ id: 58, status: "delivered" });
    const result = await setup(
      [d58],
      {
        58: [
          report({ id: 18, delivery_id: 58, status: "completed" }),
          report({ id: 17, delivery_id: 58, status: "failed" }),
        ],
      },
    );
    assert.equal(result.deliveriesWithReports.length, 1);
    assert.equal(result.deliveriesWithReports[0].reports.length, 2);
    const ids = result.deliveriesWithReports[0].reports.map((r) => r.id);
    assert.ok(ids.includes(18));
    assert.ok(ids.includes(17));
  });

  it("empty delivery history", async () => {
    const result = await setup([], {});
    assert.equal(result.error, null);
    assert.equal(result.deliveriesWithReports.length, 0);
  });

  it("failure retrieving one delivery's reports while others remain visible", async () => {
    const d58 = delivery({ id: 58, status: "delivered" });
    const d59 = delivery({ id: 59, status: "delivered" });
    const responses: MockResponses = {
      "/projects": [project],
      "/projects/1/deliveries": [d58, d59],
      "/projects/1/deliveries/58/executions": [
        report({ id: 18, delivery_id: 58 }),
      ],
      // delivery 59's executions endpoint fails.
    };
    globalThis.fetch = (async (_url: string | URL): Promise<Response> => {
      const pathname = new URL(String(_url)).pathname;
      if (pathname === "/projects/1/deliveries/59/executions") {
        return new Response(
          JSON.stringify({ detail: "server error" }),
          { status: 500, headers: { "content-type": "application/json" } },
        );
      }
      if (!(pathname in responses)) {
        return new Response(
          JSON.stringify({ detail: "not mocked" }),
          { status: 404, headers: { "content-type": "application/json" } },
        );
      }
      return new Response(JSON.stringify(responses[pathname]), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    }) as typeof fetch;
    const result = await discoverTaskDeliveriesWithReports("token", 10);
    assert.equal(result.deliveriesWithReports.length, 2);
    const byId = new Map(
      result.deliveriesWithReports.map((d) => [d.delivery.id, d]),
    );
    assert.equal(byId.get(58)?.reports.length, 1);
    assert.equal(byId.get(58)?.error, null);
    assert.equal(byId.get(59)?.reports.length, 0);
    assert.ok(byId.get(59)?.error);
    assert.ok(byId.get(59)?.error!.includes("500"));
  });

  it("keeps device deliveries separate from AgentExecutor attempts", async () => {
    const result = await setup(
      [delivery({ id: 58, experience_id: 999, status: "delivered" })],
      {},
    );
    assert.equal(result.deliveriesWithReports.length, 0);
    assert.ok(!result.error);
  });
});
