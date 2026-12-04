import { apiClient } from "./client";

export type AgentTask = {
  id: number;
  user_id: number | null;
  title: string;
  description: string | null;
  project_root: string | null;
  verification_task_id: number | null;
  status: string;
  attempts_count: number;
  created_at: string;
  updated_at: string;
};

export type CriterionInput = {
  description: string;
  source_type: string;
  source_ref?: string;
  authority?: string;
  is_mandatory?: boolean;
  requirement_class?: string;
  weight?: number;
  checks: Array<{
    description: string;
    method: string;
    target_ref?: string;
  }>;
};

export type TaskStatus = {
  experience_id: number;
  title: string;
  status: string;
  project_root: string | null;
  verification_task_id: number | null;
  has_investigation: boolean;
  has_plan: boolean;
  investigation: Record<string, unknown> | null;
  plan: Record<string, unknown> | null;
  attempts: Array<{
    id: number;
    attempt_number: number;
    attempt_kind: string;
    outcome: string;
    started_at: string | null;
    finished_at: string | null;
    files_changed: string[] | null;
    error_summary: string | null;
    verification_run_id: number | null;
    evaluation_id: number | null;
  }>;
  memos: Array<{
    id: number;
    attempt_id: number;
    generated_by: string;
    created_at: string;
  }>;
  corrections: Array<{
    id: number;
    retry_number: number;
    stop_reason: string;
    detail: string | null;
    parent_attempt_id: number | null;
    correction_attempt_id: number | null;
    evaluation_id: number | null;
  }>;
  reviews: Array<{
    id: number;
    status: string;
    decision: string | null;
    requested_by_user_id: number;
    reviewer_user_id: number | null;
  }>;
  latest_evaluation: {
    id: number;
    decision: string | null;
    decision_reason: string | null;
    score: number | null;
    coverage: number | null;
  } | null;
};

export type Attempt = {
  id: number;
  experience_id: number;
  attempt_number: number;
  attempt_kind: string;
  outcome: string;
  description: string | null;
  files_changed: string[] | null;
  error_summary: string | null;
  tool_operations_count: number;
  started_at: string | null;
  finished_at: string | null;
  verification_run_id: number | null;
  evaluation_id: number | null;
  created_at: string;
};

export type Memo = {
  id: number;
  attempt_id: number;
  experience_id: number;
  task_title: string | null;
  investigation_summary: string | null;
  plan_summary: string | null;
  requirements_addressed: unknown[] | null;
  implementation_performed: string | null;
  files_created: unknown[] | null;
  files_modified: unknown[] | null;
  files_deleted: unknown[] | null;
  tests_executed: unknown[] | null;
  test_results: Record<string, unknown> | null;
  errors: unknown[] | null;
  known_limitations: string | null;
  outstanding_issues: unknown[] | null;
  verification_summary: Record<string, unknown> | null;
  recommended_next_actions: unknown[] | null;
  generated_by: string;
  memo_generation_error: string | null;
  created_at: string;
};

export type Review = {
  id: number;
  experience_id: number;
  evaluation_id: number | null;
  requested_by_user_id: number;
  reviewer_user_id: number | null;
  status: string;
  decision: string | null;
  comment: string | null;
  evidence_refs: Record<string, unknown> | null;
  created_at: string;
  decided_at: string | null;
};

export type ReviewDecisionInput = {
  decision: string;
  comment?: string;
  // Fingerprints of the proposal the reviewer inspected. Required when
  // approving an execution proposal so the backend can bind the approval
  // to the exact proposal state and reject stale submissions.
  plan_digest?: string;
  proposal_digest?: string;
  source_state_fingerprint?: string;
};

export type ProposalReviewSubmitInput = {
  correction_run_id?: number;
  proposal: Record<string, unknown>;
};

export type ReviewProposal = {
  review_id: number;
  status: string;
  decision: string | null;
  requested_by_user_id: number;
  reviewer_user_id: number | null;
  plan_digest: string | null;
  proposal_digest: string | null;
  source_state_fingerprint: string | null;
  proposal: Record<string, unknown> | null;
  correction_run_id: number | null;
  requested_at: string | null;
  decided_at: string | null;
  comment: string | null;
};

export async function listAgentTasks(token: string): Promise<AgentTask[]> {
  return apiClient<AgentTask[]>("/agent-tasks", { token });
}

export async function createAgentTask(
  token: string,
  input: {
    title: string;
    description?: string;
    project_root: string;
    requirements: CriterionInput[];
    constraints?: string;
    expected_deliverables?: string;
    managed_project_id?: number;
  },
): Promise<AgentTask> {
  return apiClient<AgentTask>("/agent-tasks", {
    method: "POST",
    token,
    body: JSON.stringify(input),
  });
}

export async function getTaskStatus(
  token: string,
  taskId: number,
): Promise<TaskStatus> {
  return apiClient<TaskStatus>(`/agent-tasks/${taskId}`, { token });
}

export async function investigateTask(
  token: string,
  taskId: number,
): Promise<Record<string, unknown>> {
  return apiClient(`/agent-tasks/${taskId}/investigate`, {
    method: "POST",
    token,
  });
}

export async function planTask(
  token: string,
  taskId: number,
  objective?: string,
): Promise<Record<string, unknown>> {
  return apiClient(`/agent-tasks/${taskId}/plan`, {
    method: "POST",
    token,
    body: JSON.stringify(objective ? { objective } : {}),
  });
}

export async function startAttempt(
  token: string,
  taskId: number,
  input: { kind?: string; instruction?: string; timeout_s?: number },
): Promise<Attempt> {
  return apiClient<Attempt>(`/agent-tasks/${taskId}/attempts`, {
    method: "POST",
    token,
    body: JSON.stringify({ kind: "initial", ...input }),
  });
}

export async function listAttempts(
  token: string,
  taskId: number,
): Promise<Attempt[]> {
  return apiClient<Attempt[]>(`/agent-tasks/${taskId}/attempts`, {
    token,
  });
}

export async function createMemo(
  token: string,
  taskId: number,
  attemptId: number,
): Promise<Memo> {
  return apiClient<Memo>(
    `/agent-tasks/${taskId}/attempts/${attemptId}/memo`,
    { method: "POST", token },
  );
}

export async function listMemos(
  token: string,
  taskId: number,
): Promise<Memo[]> {
  return apiClient<Memo[]>(`/agent-tasks/${taskId}/memos`, { token });
}

export async function verifyAttempt(
  token: string,
  taskId: number,
  attemptId: number,
): Promise<Record<string, unknown>> {
  return apiClient(`/agent-tasks/${taskId}/attempts/${attemptId}/verify`, {
    method: "POST",
    token,
  });
}

export async function correctTask(
  token: string,
  taskId: number,
  input: { instruction?: string; max_attempts?: number; budget_s?: number },
): Promise<Record<string, unknown>> {
  return apiClient(`/agent-tasks/${taskId}/correct`, {
    method: "POST",
    token,
    body: JSON.stringify(input),
  });
}

export async function requestReview(
  token: string,
  taskId: number,
  input: { evaluation_id?: number; comment?: string; correction_run_id?: number; proposal?: Record<string, unknown> },
): Promise<Record<string, unknown>> {
  return apiClient(`/agent-tasks/${taskId}/reviews`, {
    method: "POST",
    token,
    body: JSON.stringify(input),
  });
}

export async function submitProposalReview(
  token: string,
  taskId: number,
  input: ProposalReviewSubmitInput,
): Promise<Record<string, unknown>> {
  return apiClient(`/agent-tasks/${taskId}/reviews`, {
    method: "POST",
    token,
    body: JSON.stringify(input),
  });
}

export async function listReviews(
  token: string,
  taskId: number,
): Promise<Review[]> {
  return apiClient<Review[]>(`/agent-tasks/${taskId}/reviews`, {
    token,
  });
}

export async function getReviewProposal(
  token: string,
  reviewId: number,
): Promise<ReviewProposal> {
  return apiClient<ReviewProposal>(`/reviews/${reviewId}/proposal`, {
    token,
  });
}

export async function pendingReviews(
  token: string,
): Promise<
  Array<{
    id: number;
    task_title: string | null;
    evaluation_decision: string | null;
    evaluation_score: number | null;
    evaluation_coverage: number | null;
    comment: string | null;
    created_at: string;
  }>
> {
  return apiClient("/reviews/pending", { token });
}

export async function decideReview(
  token: string,
  reviewId: number,
  input: ReviewDecisionInput,
): Promise<Review> {
  return apiClient<Review>(`/reviews/${reviewId}/decide`, {
    method: "POST",
    token,
    body: JSON.stringify(input),
  });
}
