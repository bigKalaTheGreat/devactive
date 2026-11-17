import { apiClient } from "./client";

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

export async function listProjects(
  token: string,
): Promise<ManagedProject[]> {
  return apiClient<ManagedProject[]>("/projects", { token });
}

export async function assignTask(
  token: string,
  projectId: number,
  experienceId: number,
): Promise<Delivery> {
  return apiClient<Delivery>(`/projects/${projectId}/deliveries`, {
    method: "POST",
    token,
    body: JSON.stringify({ experience_id: experienceId }),
  });
}

export async function listProjectDeliveries(
  token: string,
  projectId: number,
): Promise<Delivery[]> {
  return apiClient<Delivery[]>(`/projects/${projectId}/deliveries`, {
    token,
  });
}

export async function listProjectExecutions(
  token: string,
  projectId: number,
): Promise<ExecutionReport[]> {
  return apiClient<ExecutionReport[]>(`/projects/${projectId}/executions`, {
    token,
  });
}

export async function listDeliveryExecutions(
  token: string,
  projectId: number,
  deliveryId: number,
): Promise<ExecutionReport[]> {
  return apiClient<ExecutionReport[]>(
    `/projects/${projectId}/deliveries/${deliveryId}/executions`,
    { token },
  );
}
