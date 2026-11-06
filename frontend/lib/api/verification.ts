import { apiClient } from "./client";

export type VerificationCriterion = {
  id: number;
  description: string;
  source_type: string;
  authority: string;
  is_mandatory: boolean;
  requirement_class: string | null;
  weight: number | null;
  status: string;
  checks: Array<{ id: number; description: string; method: string }>;
};

export type VerificationTaskDetail = {
  id: number;
  title: string;
  status: string;
  criteria: VerificationCriterion[];
};

export type EvaluationDetail = {
  id: number;
  task_id: number;
  run_id: number;
  policy_version: string;
  decision: string | null;
  decision_reason: string | null;
  score: number | null;
  coverage: number | null;
  coverage_counts: Record<string, number> | null;
  excluded_criteria: Array<{ criterion_id: number; reason: string }> | null;
  mandatory_summary: Record<string, number> | null;
  criterion_evaluations: Array<{
    id: number;
    criterion_id: number;
    requirement_class_used: string;
    outcome: string;
    mandatory: boolean;
    weight_used: number | null;
    supporting_check_ids: number[] | null;
    contradictory_check_ids: number[] | null;
    evidence_refs: Array<Record<string, unknown>> | null;
    reason: string | null;
    snapshot_definition: Record<string, unknown>;
  }>;
};

export async function getVerificationTask(
  token: string,
  verificationTaskId: number,
): Promise<VerificationTaskDetail> {
  return apiClient<VerificationTaskDetail>(
    `/verification/tasks/${verificationTaskId}`,
    { token },
  );
}

export async function getEvaluation(
  token: string,
  verificationTaskId: number,
  runId: number,
  evaluationId: number,
): Promise<EvaluationDetail> {
  return apiClient<EvaluationDetail>(
    `/verification/tasks/${verificationTaskId}/runs/${runId}/evaluations/${evaluationId}`,
    { token },
  );
}
