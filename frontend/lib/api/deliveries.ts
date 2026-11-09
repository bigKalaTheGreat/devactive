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
