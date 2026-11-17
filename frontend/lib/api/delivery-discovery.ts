/**
 * Discovery of existing device deliveries for a console task.
 *
 * Pure helpers and a small async orchestrator used by the Deliver tab of
 * the Agent Console workspace so an already-assigned delivery (and its
 * device execution reports) is re-displayed after a page reload instead of
 * forcing the user to re-assign the task.
 *
 * Device execution reports (ExecutionReport on TaskDelivery) are kept
 * strictly separate from cloud AgentExecutor attempts: this module only
 * matches deliveries whose ``experience_id`` equals the console task id and
 * never touches or fabricates attempt records.
 *
 * The endpoint calls below mirror ``lib/api/deliveries.ts`` (``listProjects``
 * and ``listProjectDeliveries``) but use ``fetch`` directly so this module can
 * be loaded and tested under the Node test runner without pulling the
 * extensionless import chain in ``client.ts``.
 */

const API_BASE_URL =
  typeof process !== "undefined" && process.env.NEXT_PUBLIC_API_URL
    ? process.env.NEXT_PUBLIC_API_URL
    : "http://localhost:8000";

export type Delivery = {
  id: number;
  experience_id: number;
  managed_project_id: number;
  device_id: number;
  status: string;
  cancel_reason: string | null;
  title: string | null;
  description: string | null;
  expires_at: string;
  claimed_at: string | null;
  delivered_at: string | null;
  claim_count: number;
  created_at: string;
};

export type ManagedProject = {
  id: number;
  name: string;
  local_path: string;
  technologies: string[] | null;
  markers: string[] | null;
  status: string;
  device_active: boolean;
  authorized_at: string | null;
  revoked_at: string | null;
  created_at: string;
};

export type DiscoveryResult = {
  projects: ManagedProject[];
  deliveries: Delivery[];
  primary: Delivery | null;
  error: string | null;
};

export type ExecutionReport = {
  id: number;
  delivery_id: number;
  managed_project_id: number;
  device_id: number;
  status: string;
  started_at: string | null;
  completed_at: string | null;
  exit_code: number | null;
  duration_s: number | null;
  summary: string | null;
  changed_files: string[] | null;
  output_excerpt: string | null;
  failure_reason: string | null;
  idempotency_key: string;
  created_at: string;
};

export type DeliveryWithReports = {
  delivery: Delivery;
  reports: ExecutionReport[];
  error: string | null;
};

export type DiscoveryWithReportsResult = {
  projects: ManagedProject[];
  deliveriesWithReports: DeliveryWithReports[];
  error: string | null;
};

async function getJson<T>(path: string, token: string): Promise<T> {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (!response.ok) {
    throw new Error(`API request failed: ${response.status}`);
  }
  return response.json();
}

async function listProjects(token: string): Promise<ManagedProject[]> {
  return getJson("/projects", token);
}

async function listProjectDeliveries(
  token: string,
  projectId: number,
): Promise<Delivery[]> {
  return getJson(`/projects/${projectId}/deliveries`, token);
}

async function listDeliveryExecutions(
  token: string,
  projectId: number,
  deliveryId: number,
): Promise<ExecutionReport[]> {
  return getJson(
    `/projects/${projectId}/deliveries/${deliveryId}/executions`,
    token,
  );
}

/**
 * Rank a delivery by how likely it is to already carry device execution
 * reports. Non-pending deliveries (delivered/claimed) are preferred over
 * pending ones so a pending duplicate never hides an earlier delivery's
 * reports. Ties break to the most recently created delivery.
 */
export function selectPrimaryDelivery(
  deliveries: Delivery[],
): Delivery | null {
  if (deliveries.length === 0) return null;

  const statusRank: Record<string, number> = {
    delivered: 0,
    claimed: 1,
    completed: 2,
    pending: 3,
    cancelled: 4,
    expired: 5,
  };

  return [...deliveries].sort((a, b) => {
    const ra = statusRank[a.status] ?? 99;
    const rb = statusRank[b.status] ?? 99;
    if (ra !== rb) return ra - rb;
    return (
      new Date(b.created_at).getTime() - new Date(a.created_at).getTime()
    );
  })[0];
}

/**
 * Discover all existing deliveries for ``taskId`` across the user's
 * authorized, device-active projects and pick the primary one to display
 * reports for. Never creates, assigns, claims, or executes anything.
 */
export async function discoverTaskDeliveries(
  token: string,
  taskId: number,
): Promise<DiscoveryResult> {
  let projects: ManagedProject[];
  try {
    projects = await listProjects(token);
  } catch (err) {
    return {
      projects: [],
      deliveries: [],
      primary: null,
      error:
        err instanceof Error ? err.message : "Failed to load projects.",
    };
  }

  const eligible = projects.filter(
    (p) => p.status === "authorized" && p.device_active,
  );

  const deliveries: Delivery[] = [];
  const errors: string[] = [];

  await Promise.all(
    eligible.map(async (project) => {
      try {
        const projectDeliveries = await listProjectDeliveries(
          token,
          project.id,
        );
        for (const delivery of projectDeliveries) {
          if (delivery.experience_id === taskId) {
            deliveries.push(delivery);
          }
        }
      } catch (err) {
        errors.push(
          err instanceof Error
            ? err.message
            : `Failed to load deliveries for project ${project.id}.`,
        );
      }
    }),
  );

  return {
    projects,
    deliveries,
    primary: selectPrimaryDelivery(deliveries),
    error: errors.length ? errors.join("; ") : null,
  };
}

/**
 * Discover all existing deliveries for ``taskId`` across the user's
 * authorized, device-active projects and fetch execution reports for
 * every matching delivery. Reports are grouped per delivery so a pending
 * duplicate never hides reports from an earlier completed delivery.
 *
 * Never creates, assigns, claims, executes, or modifies anything.
 */
export async function discoverTaskDeliveriesWithReports(
  token: string,
  taskId: number,
): Promise<DiscoveryWithReportsResult> {
  let projects: ManagedProject[];
  try {
    projects = await listProjects(token);
  } catch (err) {
    return {
      projects: [],
      deliveriesWithReports: [],
      error:
        err instanceof Error ? err.message : "Failed to load projects.",
    };
  }

  const eligible = projects.filter(
    (p) => p.status === "authorized" && p.device_active,
  );

  const deliveriesWithReports: DeliveryWithReports[] = [];
  const errors: string[] = [];

  await Promise.all(
    eligible.map(async (project) => {
      let projectDeliveries: Delivery[];
      try {
        projectDeliveries = await listProjectDeliveries(token, project.id);
      } catch (err) {
        errors.push(
          err instanceof Error
            ? err.message
            : `Failed to load deliveries for project ${project.id}.`,
        );
        return;
      }

      const matching = projectDeliveries.filter(
        (delivery) => delivery.experience_id === taskId,
      );

      await Promise.all(
        matching.map(async (delivery) => {
          let reports: ExecutionReport[] = [];
          let reportError: string | null = null;
          try {
            reports = await listDeliveryExecutions(
              token,
              project.id,
              delivery.id,
            );
          } catch (err) {
            reportError =
              err instanceof Error
                ? err.message
                : `Failed to load reports for delivery ${delivery.id}.`;
            reports = [];
          }
          deliveriesWithReports.push({
            delivery,
            reports,
            error: reportError,
          });
        }),
      );
    }),
  );

  // Non-pending deliveries first so completed/earlier deliveries are not
  // hidden behind a pending duplicate; ties break by newest created_at.
  deliveriesWithReports.sort((a, b) => {
    const ra = statusRank(a.delivery.status);
    const rb = statusRank(b.delivery.status);
    if (ra !== rb) return ra - rb;
    return (
      new Date(b.delivery.created_at).getTime() -
      new Date(a.delivery.created_at).getTime()
    );
  });

  return {
    projects,
    deliveriesWithReports,
    error: errors.length ? errors.join("; ") : null,
  };
}

function statusRank(status: string): number {
  const rank: Record<string, number> = {
    delivered: 0,
    claimed: 1,
    completed: 2,
    pending: 3,
    cancelled: 4,
    expired: 5,
  };
  return rank[status] ?? 99;
}
