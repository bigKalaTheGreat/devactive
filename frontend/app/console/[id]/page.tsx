"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { getToken } from "@/lib/auth/storage";
import RequireSession from "@/components/auth/RequireSession";
import { getMe } from "@/lib/auth/auth";
import {
  correctTask,
  createMemo,
  decideReview,
  getTaskStatus,
  getReviewProposal,
  investigateTask,
  listAttempts,
  listMemos,
  listReviews,
  pendingReviews,
  planTask,
  requestReview,
  startAttempt,
  verifyAttempt,
  type Attempt,
  type Memo,
  type Review,
  type ReviewDecisionInput,
  type ReviewProposal,
  type TaskStatus,
} from "@/lib/api/agent-tasks";
import {
  getEvaluation,
  getVerificationTask,
  type EvaluationDetail,
  type VerificationTaskDetail,
} from "@/lib/api/verification";
import {
  assignTask,
  listProjectDeliveries,
  type Delivery,
  type ManagedProject,
} from "@/lib/api/deliveries";
import {
  discoverTaskDeliveriesWithReports,
  type DeliveryWithReports,
  type DiscoveryWithReportsResult,
} from "@/lib/api/delivery-discovery";
import {
  approveSourceOfTruthEntry,
  createSourceOfTruthEntry,
  getApprovedSourceOfTruth,
  listSourceOfTruth,
  revokeSourceOfTruthEntry,
  syncSourceOfTruth,
  type SourceOfTruthEntry,
  type SourceOfTruthSyncResponse,
} from "@/lib/api/source-of-truth";

type Tab =
  | "overview"
  | "requirements"
  | "investigate"
  | "execution"
  | "deliver"
  | "memos"
  | "verification"
  | "corrections"
  | "reviews";

async function fetchWorkspace(token: string, taskId: number) {
  const [s, a, m, r, me] = await Promise.all([
    getTaskStatus(token, taskId),
    listAttempts(token, taskId),
    listMemos(token, taskId),
    listReviews(token, taskId),
    getMe(token).catch(() => null),
  ]);
  let verification = null;
  let evaluation = null;
  if (s.verification_task_id) {
    verification = await getVerificationTask(token, s.verification_task_id);
  }
  const latest = s.latest_evaluation;
  const withEval = a.find((x) => x.evaluation_id === latest?.id);
  if (latest && withEval?.verification_run_id && s.verification_task_id) {
    evaluation = await getEvaluation(
      token,
      s.verification_task_id,
      withEval.verification_run_id,
      latest.id,
    );
  }
  return {
    status: s,
    attempts: a,
    memos: m,
    reviews: r,
    me,
    verification,
    evaluation,
  };
}

export default function TaskWorkspacePage() {
  return (
    <RequireSession>
      <TaskWorkspaceContent />
    </RequireSession>
  );
}

function TaskWorkspaceContent() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const taskId = Number(params.id);
  const [status, setStatus] = useState<TaskStatus | null>(null);
  const [attempts, setAttempts] = useState<Attempt[]>([]);
  const [memos, setMemos] = useState<Memo[]>([]);
  const [reviews, setReviews] = useState<Review[]>([]);
  const [verification, setVerification] =
    useState<VerificationTaskDetail | null>(null);
  const [evaluation, setEvaluation] = useState<EvaluationDetail | null>(null);
  const [tab, setTab] = useState<Tab>("overview");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [currentUserId, setCurrentUserId] = useState<number | null>(null);

  const token = () => getToken();

  const refresh = useCallback(async () => {
    const t = getToken();
    if (!t) {
      router.push("/login");
      return;
    }
    try {
      const data = await fetchWorkspace(t, taskId);
      setStatus(data.status);
      setAttempts(data.attempts);
      setMemos(data.memos);
      setReviews(data.reviews);
      if (data.me) setCurrentUserId(data.me.id);
      setVerification(data.verification);
      setEvaluation(data.evaluation);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Failed to load task.");
    } finally {
      setLoading(false);
    }
  }, [router, taskId]);

  useEffect(() => {
    const t = getToken();
    if (!t) {
      router.push("/login");
      return;
    }
    async function init() {
      try {
        const data = await fetchWorkspace(t as string, taskId);
        setStatus(data.status);
        setAttempts(data.attempts);
        setMemos(data.memos);
        setReviews(data.reviews);
        if (data.me) setCurrentUserId(data.me.id);
        setVerification(data.verification);
        setEvaluation(data.evaluation);
      } catch (err: unknown) {
        setError(err instanceof Error ? err.message : "Failed to load task.");
      } finally {
        setLoading(false);
      }
    }
    void init();
  }, [router, taskId]);

  async function run(label: string, fn: (t: string) => Promise<unknown>) {
    const t = token();
    if (!t) {
      router.push("/login");
      return;
    }
    setBusy(label);
    setError(null);
    try {
      await fn(t);
      setError(null);
      await refresh();
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : `${label} failed.`);
    } finally {
      setBusy(null);
    }
  }

  if (loading || !status) {
    return (
      <main className="flex min-h-screen items-center justify-center">
        <p className="text-sm text-gray-500">
          {loading ? "Loading task…" : "Task not found."}
        </p>
      </main>
    );
  }

  const latest = status.latest_evaluation;
  const tabs: Array<[Tab, string]> = [
    ["overview", "Overview"],
    ["requirements", "Requirements"],
    ["investigate", "Investigation"],
    ["execution", "Execution"],
    ["deliver", "Deliver"],
    ["memos", "Work memos"],
    ["verification", "Verification"],
    ["corrections", "Corrections"],
    ["reviews", "Human review"],
  ];

  return (
    <main className="mx-auto max-w-5xl px-4 py-8">
      <Link href="/console" className="text-sm text-gray-500 hover:underline">
        ← All tasks
      </Link>
      <div className="mt-2 flex flex-wrap items-center gap-3">
        <h1 className="text-xl font-semibold">{status.title}</h1>
        <span className="rounded bg-gray-100 px-2 py-0.5 text-xs">
          {status.status}
        </span>
        {latest && (
          <span
            className={`rounded px-2 py-0.5 text-xs font-medium ${
              latest.decision === "VERIFIED"
                ? "bg-green-100 text-green-800"
                : latest.decision === "FAILED"
                  ? "bg-red-100 text-red-800"
                  : "bg-yellow-100 text-yellow-800"
            }`}
          >
            {latest.decision ?? "unevaluated"}
            {latest.score != null && ` · score ${latest.score.toFixed(2)}`}
            {latest.coverage != null &&
              ` · coverage ${(latest.coverage * 100).toFixed(0)}%`}
          </span>
        )}
      </div>

      {error && (
        <p role="alert" className="mt-4 rounded bg-red-50 p-3 text-sm text-red-700">
          {error}
        </p>
      )}

      <nav className="mt-6 flex flex-wrap gap-1 border-b">
        {tabs.map(([key, label]) => (
          <button
            key={key}
            onClick={() => setTab(key)}
            className={`px-3 py-2 text-sm ${
              tab === key
                ? "border-b-2 border-black font-medium"
                : "text-gray-500"
            }`}
          >
            {label}
          </button>
        ))}
      </nav>

      <section className="mt-4">
        {tab === "overview" && (
          <div className="space-y-2 text-sm">
            <p>
              <strong>Project root:</strong> {status.project_root ?? "—"}
            </p>
            <p>
              <strong>Attempts:</strong> {status.attempts.length} ·
              <strong> Memos:</strong> {status.memos.length} ·
              <strong> Corrections:</strong> {status.corrections.length} ·
              <strong> Reviews:</strong> {status.reviews.length}
            </p>
            <p>
              <strong>Outstanding issues:</strong>{" "}
              {latest
                ? `${latest.decision_reason ?? latest.decision}`
                : "Not yet evaluated."}
            </p>
          </div>
        )}

        {tab === "requirements" && (
          <div className="space-y-3">
            {!verification ? (
              <p className="text-sm text-gray-500">
                No verification ground truth linked.
              </p>
            ) : (
              verification.criteria.map((c) => (
                <div key={c.id} className="rounded border p-3 text-sm">
                  <p className="font-medium">{c.description}</p>
                  <p className="text-xs text-gray-500">
                    {c.source_type} · {c.authority} ·{" "}
                    {c.requirement_class ?? "unclassified"} ·{" "}
                    {c.is_mandatory ? "mandatory" : "optional"} · {c.status}
                  </p>
                  <ul className="mt-1 list-disc pl-5 text-xs">
                    {c.checks.map((ch) => (
                      <li key={ch.id}>
                        {ch.description} ({ch.method})
                      </li>
                    ))}
                  </ul>
                </div>
              ))
            )}
          </div>
        )}

        {tab === "investigate" && (
          <div className="space-y-3">
            <div className="flex gap-2">
              <button
                disabled={!!busy}
                onClick={() => void run("Investigating…", (t) => investigateTask(t, taskId))}
                className="rounded bg-black px-3 py-1.5 text-sm text-white disabled:opacity-50"
              >
                {busy ?? "Run investigation"}
              </button>
              <button
                disabled={!!busy}
                onClick={() => void run("Planning…", (t) => planTask(t, taskId))}
                className="rounded border px-3 py-1.5 text-sm disabled:opacity-50"
              >
                Generate plan
              </button>
            </div>
            <pre className="overflow-auto rounded bg-gray-50 p-3 text-xs">
              {JSON.stringify(
                { investigation: status.investigation, plan: status.plan },
                null,
                2,
              )}
            </pre>
          </div>
        )}

        {tab === "execution" && (
          <div className="space-y-3">
            <button
              disabled={!!busy}
              onClick={() => void run("Executing…", (t) => startAttempt(t, taskId, {}))}
              className="rounded bg-black px-3 py-1.5 text-sm text-white disabled:opacity-50"
            >
              {busy ?? "Start execution attempt"}
            </button>
            {attempts.length === 0 ? (
              <p className="text-sm text-gray-500">No attempts yet.</p>
            ) : (
              attempts.map((a) => (
                <div key={a.id} className="rounded border p-3 text-sm">
                  <p className="font-medium">
                    Attempt #{a.attempt_number} ({a.attempt_kind}) — {a.outcome}
                  </p>
                  <p className="text-xs text-gray-500">
                    {a.started_at ?? "—"} → {a.finished_at ?? "—"} · files:{" "}
                    {(a.files_changed ?? []).join(", ") || "none"}
                  </p>
                  {a.error_summary && (
                    <p className="mt-1 text-xs text-red-700">{a.error_summary}</p>
                  )}
                  <div className="mt-2 flex flex-wrap gap-2">
                    <button
                      disabled={!!busy}
                      onClick={() =>
                        void run("Memo…", (t) => createMemo(t, taskId, a.id))
                      }
                      className="rounded border px-2 py-1 text-xs disabled:opacity-50"
                    >
                      Generate memo
                    </button>
                    <button
                      disabled={!!busy}
                      onClick={() =>
                        void run("Verifying…", (t) => verifyAttempt(t, taskId, a.id))
                      }
                      className="rounded border px-2 py-1 text-xs disabled:opacity-50"
                    >
                      Verify
                    </button>
                  </div>
                </div>
              ))
            )}
          </div>
        )}

        {tab === "deliver" && <DeliverSection taskId={taskId} />}

        {tab === "memos" && (
          <div className="space-y-3">
            {memos.length === 0 ? (
              <p className="text-sm text-gray-500">No work memos yet.</p>
            ) : (
              memos.map((m) => (
                <MemoCard key={m.id} memoId={m.id} taskId={taskId} />
              ))
            )}
          </div>
        )}

        {tab === "verification" && (
          <VerificationPanel evaluation={evaluation} />
        )}

        {tab === "corrections" && (
          <div className="space-y-3">
            <button
              disabled={!!busy}
              onClick={() => void run("Correcting…", (t) => correctTask(t, taskId, {}))}
              className="rounded bg-black px-3 py-1.5 text-sm text-white disabled:opacity-50"
            >
              {busy ?? "Run correction cycle"}
            </button>
            {status.corrections.length === 0 ? (
              <p className="text-sm text-gray-500">No correction cycles yet.</p>
            ) : (
              status.corrections.map((c) => (
                <div key={c.id} className="rounded border p-3 text-sm">
                  <p className="font-medium">
                    Cycle #{c.retry_number} — {c.stop_reason}
                  </p>
                  <p className="text-xs text-gray-500">
                    parent attempt {c.parent_attempt_id ?? "—"} → correction{" "}
                    {c.correction_attempt_id ?? "—"} · evaluation{" "}
                    {c.evaluation_id ?? "—"}
                  </p>
                  {c.detail && <p className="mt-1 text-xs">{c.detail}</p>}
                </div>
              ))
            )}
          </div>
        )}

        {tab === "reviews" && (
          <ReviewSection
            taskId={taskId}
            reviews={reviews}
            currentUserId={currentUserId}
            onAction={(label, fn) => void run(label, fn)}
            busy={!!busy}
          />
        )}
      </section>
    </main>
  );
}

type DeliverPhase =
  | { kind: "loading" }
  | { kind: "pick" }
  | { kind: "confirm"; project: ManagedProject }
  | { kind: "assigning"; project: ManagedProject }
  | { kind: "success"; delivery: Delivery }
  | { kind: "pending"; delivery: Delivery }
  | { kind: "error"; message: string; project: ManagedProject | null };

function DeliverSection({ taskId }: { taskId: number }) {
  const [phase, setPhase] = useState<DeliverPhase>({ kind: "loading" });
  const [projects, setProjects] = useState<ManagedProject[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [discoveryError, setDiscoveryError] = useState<string | null>(null);
  const [discoveryLoading, setDiscoveryLoading] = useState(true);
  const [deliveriesWithReports, setDeliveriesWithReports] =
    useState<DeliveryWithReports[]>([]);
  const inflight = useRef(false);
  const [sourceOfTruthProjectId, setSourceOfTruthProjectId] =
    useState<number | null>(null);
  const [sourceOfTruthEntries, setSourceOfTruthEntries] =
    useState<SourceOfTruthEntry[]>([]);
  const [sourceOfTruthLoading, setSourceOfTruthLoading] =
    useState(false);
  const [sourceOfTruthError, setSourceOfTruthError] =
    useState<string | null>(null);
  const [sourceOfTruthForm, setSourceOfTruthForm] = useState<{
    file_path: string;
    normalized_path: string;
    scope: string;
    content_hash: string;
    content_snapshot: string;
  }>({
    file_path: "",
    normalized_path: "",
    scope: "requirements",
    content_hash: "",
    content_snapshot: "",
  });
  const [sourceOfTruthFormError, setSourceOfTruthFormError] =
    useState<string | null>(null);
  const [sourceOfTruthSyncInFlight, setSourceOfTruthSyncInFlight] =
    useState(false);
  const [sourceOfTruthSyncResult, setSourceOfTruthSyncResult] =
    useState<SourceOfTruthSyncResponse | null>(null);

  useEffect(() => {
    const t = getToken();
    if (!t) return;
    let cancelled = false;
    (async () => {
      try {
        const result: DiscoveryWithReportsResult =
          await discoverTaskDeliveriesWithReports(t, taskId);
        if (cancelled) return;
        setProjects(result.projects);
        setDiscoveryError(result.error);
        setDeliveriesWithReports(result.deliveriesWithReports);
        const primaryProject =
          result.deliveriesWithReports[0]?.delivery.managed_project_id ??
          null;
        setSelectedId(primaryProject);
        setSourceOfTruthProjectId(primaryProject);

        if (result.deliveriesWithReports.length > 0) {
          setPhase({
            kind: "pending",
            delivery: result.deliveriesWithReports[0].delivery,
          });
        } else {
          setPhase({ kind: "pick" });
        }
      } catch (err) {
        if (cancelled) return;
        setLoadError(
          err instanceof Error ? err.message : "Failed to load deliveries.",
        );
        setPhase({ kind: "pick" });
      } finally {
        if (!cancelled) setDiscoveryLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [taskId]);

  useEffect(() => {
    const t = getToken();
    if (!t || sourceOfTruthProjectId == null) return;
    let cancelled = false;
    (async () => {
      setSourceOfTruthLoading(true);
      setSourceOfTruthError(null);
      try {
        const entries = await listSourceOfTruth(t, sourceOfTruthProjectId);
        if (cancelled) return;
        setSourceOfTruthEntries(entries);
      } catch (err) {
        if (cancelled) return;
        setSourceOfTruthError(
          err instanceof Error ? err.message : "Failed to load Source of Truth entries.",
        );
      } finally {
        if (!cancelled) setSourceOfTruthLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [sourceOfTruthProjectId]);

  async function refreshTaskDeliveries() {
    const t = getToken();
    if (!t) return;
    try {
      const result: DiscoveryWithReportsResult =
        await discoverTaskDeliveriesWithReports(t, taskId);
      setProjects(result.projects);
      setDiscoveryError(result.error);
      const byId = new Map(
        deliveriesWithReports.map((d) => [d.delivery.id, d]),
      );
      const merged = result.deliveriesWithReports.map((dwr) => {
        const existing = byId.get(dwr.delivery.id);
        return {
          delivery: dwr.delivery,
          reports: existing?.reports.length ? existing.reports : dwr.reports,
          error: existing?.error ?? dwr.error,
        };
      });
      setDeliveriesWithReports(merged);
      if (merged.length > 0 && phase.kind !== "success") {
        setPhase({ kind: "pending", delivery: merged[0].delivery });
      }
    } catch {
      // Read-only refresh failures must not mask a successful assignment.
    }
  }

  const eligible = projects.filter(
    (p) => p.status === "authorized" && p.device_active,
  );
  const selected =
    eligible.find((p) => p.id === selectedId) ?? null;

  async function confirm() {
    const t = getToken();
    if (!t || !selected || inflight.current) return;
    inflight.current = true;
    setPhase({ kind: "assigning", project: selected });
    try {
      const delivery = await assignTask(t, selected.id, taskId);
      setPhase({ kind: "success", delivery });
      await refreshTaskDeliveries();
    } catch (err: unknown) {
      const message =
        err instanceof Error ? err.message : "Assignment failed.";
      if (/already has a live delivery/i.test(message)) {
        try {
          const existing = await listProjectDeliveries(t, selected.id);
          const match =
            existing.find((d) => d.experience_id === taskId) ?? null;
          if (match) {
            setPhase({ kind: "pending", delivery: match });
            return;
          }
        } catch {
          // Fall through to the generic error state below.
        }
      }
      setPhase({ kind: "error", message, project: selected });
    } finally {
      inflight.current = false;
    }
  }

  function retry() {
    setPhase({ kind: "pick" });
  }

  return (
    <div className="space-y-3">
      <p className="text-sm text-gray-500">
        Deliver this task to one of your authorized projects with an
        active registered device. The device picks it up with{" "}
        <code>devactive tasks poll</code>.
      </p>
      {discoveryLoading && phase.kind === "pick" && (
        <p className="text-sm text-gray-500">
          Discovering existing deliveries…
        </p>
      )}
      {discoveryError && phase.kind === "pick" && (
        <p role="alert" className="rounded bg-red-50 p-3 text-sm text-red-700">
          {discoveryError}
        </p>
      )}
      {loadError && (
        <p role="alert" className="rounded bg-red-50 p-3 text-sm text-red-700">
          {loadError}
        </p>
      )}
      {(phase.kind === "pick" || phase.kind === "error") && (
        <div className="space-y-2">
          {eligible.length === 0 ? (
            <p className="text-sm text-gray-500">
              No authorized projects with an active device. Authorize
              a project from a registered device first.
            </p>
          ) : (
            <>
              <label className="block text-sm">
                Target project
                <select
                  value={selectedId ?? ""}
                  onChange={(e) => setSelectedId(Number(e.target.value))}
                  className="mt-1 block w-full rounded border px-2 py-1.5 text-sm"
                >
                  {eligible.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name} (#{p.id})
                    </option>
                  ))}
                </select>
              </label>
              <button
                disabled={!selected}
                onClick={() =>
                  selected && setPhase({ kind: "confirm", project: selected })
                }
                className="rounded bg-black px-3 py-1.5 text-sm text-white disabled:opacity-50"
              >
                Assign to project
              </button>
            </>
          )}
          {phase.kind === "error" && (
            <div className="rounded border p-3 text-sm">
              <p role="alert" className="text-red-700">
                {phase.message}
              </p>
              <div className="mt-2 flex gap-2">
                <button
                  onClick={retry}
                  className="rounded border px-2 py-1 text-xs"
                >
                  Try again
                </button>
              </div>
            </div>
          )}
        </div>
      )}
      {phase.kind === "confirm" && (
        <div className="rounded border p-3 text-sm">
          <p>
            Assign task #{taskId} to{" "}
            <strong>
              {phase.project.name} (#{phase.project.id})
            </strong>
            ?
          </p>
          <div className="mt-2 flex gap-2">
            <button
              onClick={() => void confirm()}
              className="rounded bg-black px-3 py-1.5 text-sm text-white"
            >
              Confirm delivery
            </button>
            <button
              onClick={() => setPhase({ kind: "pick" })}
              className="rounded border px-3 py-1.5 text-sm"
            >
              Cancel
            </button>
          </div>
        </div>
      )}
      {phase.kind === "assigning" && (
        <p className="text-sm text-gray-500">
          Delivering to {phase.project.name}…
        </p>
      )}
      {phase.kind === "success" && (
        <div className="rounded border p-3 text-sm">
          <p className="font-medium">
            Delivered (delivery #{phase.delivery.id}, status{" "}
            {phase.delivery.status}).
          </p>
          <p className="text-xs text-gray-500">
            The registered device will receive it on its next{" "}
            <code>devactive tasks poll</code>.
          </p>
        </div>
      )}
      {phase.kind === "pending" && (
        <div className="rounded border p-3 text-sm">
          <p className="font-medium">
            Already assigned (delivery #{phase.delivery.id}, status{" "}
            {phase.delivery.status}).
          </p>
          <p className="text-xs text-gray-500">
            This task already has a live delivery for the project.
          </p>
        </div>
      )}
      {deliveriesWithReports.length > 0 && (
        <div className="mt-4 rounded border p-3 text-sm">
          <h3 className="font-medium mb-2">Execution reports</h3>
          {discoveryError && (
            <p className="text-xs text-red-700 mb-2">
              {discoveryError}
            </p>
          )}
          {deliveriesWithReports.map((dwr) => (
            <div
              key={dwr.delivery.id}
              className="mt-3 rounded border p-2 text-xs"
            >
              <div className="flex flex-wrap justify-between items-start gap-2 mb-1">
                <span className="font-medium">
                  Delivery #{dwr.delivery.id}
                </span>
                <span className="text-xs font-medium">
                  {dwr.delivery.status}
                </span>
              </div>
              <p className="text-[10px] text-gray-500 mb-1">
                Project #{dwr.delivery.managed_project_id} · Device #{dwr.delivery.device_id}
              </p>
              {dwr.error && (
                <p className="text-xs text-red-700 mb-1">
                  Failed to load reports: {dwr.error}
                </p>
              )}
              {dwr.reports.length === 0 && !dwr.error && (
                <p className="text-xs text-gray-500 mb-1">
                  No execution reports yet for this delivery.
                </p>
              )}
              {dwr.reports.map((r) => (
                <div
                  key={r.id}
                  className="mt-2 rounded border p-2 text-xs bg-gray-50"
                >
                  <p className="font-medium">
                    Report #{r.id} — {r.status}
                  </p>
                  <p className="text-[10px] text-gray-500 truncate">
                    {r.summary ?? "(no summary)"}
                  </p>
                  <p className="text-[10px] text-gray-500">
                    {r.exit_code != null ? `exit ${r.exit_code} · ` : ""}
                    {r.duration_s != null
                      ? `${r.duration_s.toFixed(2)}s`
                      : ""}
                    {r.changed_files?.length
                      ? ` · changed: ${r.changed_files.join(", ")}`
                      : ""}
                  </p>
                  {r.output_excerpt && (
                    <p className="mt-1 text-[10px] text-gray-700 truncate">
                      {r.output_excerpt}
                    </p>
                  )}
                  {r.failure_reason && (
                    <p className="mt-1 text-[10px] text-red-700 truncate">
                      {r.failure_reason}
                    </p>
                  )}
                </div>
              ))}
            </div>
          ))}
        </div>
      )}
      {deliveriesWithReports.length === 0 &&
        phase.kind === "pick" &&
        !discoveryLoading &&
        !discoveryError && (
        <p className="text-xs text-gray-500">
          No deliveries found for this task. Use &quot;Assign to project&quot;
          to deliver it to a registered device.
        </p>
      )}
      {sourceOfTruthProjectId != null && (
        <SourceOfTruthSection
          projectId={sourceOfTruthProjectId}
          entries={sourceOfTruthEntries}
          loading={sourceOfTruthLoading}
          error={sourceOfTruthError}
          onError={setSourceOfTruthError}
          onRefresh={setSourceOfTruthEntries}
          form={sourceOfTruthForm}
          setForm={setSourceOfTruthForm}
          formError={sourceOfTruthFormError}
          setFormError={setSourceOfTruthFormError}
        />
      )}
    </div>
  );
}

function SourceOfTruthSection({
  projectId,
  entries,
  loading,
  error,
  onError,
  onRefresh,
  form,
  setForm,
  formError,
  setFormError,
}: {
  projectId: number;
  entries: SourceOfTruthEntry[];
  loading: boolean;
  error: string | null;
  onError: (msg: string) => void;
  onRefresh: (entries: SourceOfTruthEntry[]) => void;
  form: {
    file_path: string;
    normalized_path: string;
    scope: string;
    content_hash: string;
    content_snapshot: string;
  };
  setForm: React.Dispatch<
    React.SetStateAction<{
      file_path: string;
      normalized_path: string;
      scope: string;
      content_hash: string;
      content_snapshot: string;
    }>
  >;
  formError: string | null;
  setFormError: React.Dispatch<React.SetStateAction<string | null>>;
}) {
  const [approveInFlight, setApproveInFlight] = useState<Set<number>>(
    new Set(),
  );
  const [revokeInFlight, setRevokeInFlight] = useState<Set<number>>(
    new Set(),
  );
  const [createInFlight, setCreateInFlight] = useState(false);

  const token = () => getToken();

  const approved = entries.filter((e) => e.status === "approved");
  const pending = entries.filter((e) => e.status === "pending");
  const reviewRequired = entries.filter(
    (e) => e.status === "review_required" || e.review_required,
  );

  async function handleCreate(e: React.FormEvent) {
    e.preventDefault();
    const t = token();
    if (!t) return;
    setCreateInFlight(true);
    setFormError(null);
    try {
      await createSourceOfTruthEntry(t, projectId, {
        file_path: form.file_path,
        normalized_path: form.normalized_path,
        scope: form.scope,
        content_hash: form.content_hash,
        content_snapshot: form.content_snapshot || undefined,
      });
      setForm({
        file_path: "",
        normalized_path: "",
        scope: "requirements",
        content_hash: "",
        content_snapshot: "",
      });
      // Refresh entries.
      const updated = await listSourceOfTruth(t, projectId);
      onRefresh(updated);
    } catch (err) {
      setFormError(
        err instanceof Error ? err.message : "Failed to create entry.",
      );
    } finally {
      setCreateInFlight(false);
    }
  }

  async function handleApprove(entryId: number, basis: string) {
    const t = token();
    if (!t) return;
    setApproveInFlight((s) => new Set([...s, entryId]));
    try {
      await approveSourceOfTruthEntry(t, projectId, entryId, {
        approval_basis: basis,
      });
      const updated = await listSourceOfTruth(t, projectId);
      onRefresh(updated);
    } catch (err) {
      onError(
        err instanceof Error ? err.message : "Failed to approve entry.",
      );
    } finally {
      setApproveInFlight((s) => {
        const n = new Set(s);
        n.delete(entryId);
        return n;
      });
    }
  }

  async function handleRevoke(entryId: number) {
    const t = token();
    if (!t) return;
    setRevokeInFlight((s) => new Set([...s, entryId]));
    try {
      await revokeSourceOfTruthEntry(t, projectId, entryId);
      const updated = await listSourceOfTruth(t, projectId);
      onRefresh(updated);
    } catch (err) {
      onError(
        err instanceof Error ? err.message : "Failed to revoke entry.",
      );
    } finally {
      setRevokeInFlight((s) => {
        const n = new Set(s);
        n.delete(entryId);
        return n;
      });
    }
  }

  async function handleSourceOfTruthSync() {
    const t = getToken();
    if (!t || sourceOfTruthProjectId == null) return;
    setSourceOfTruthSyncInFlight(true);
    setSourceOfTruthSyncResult(null);
    try {
      const items = sourceOfTruthEntries
        .filter((e) => e.status === "approved")
        .map((e) => ({
          normalized_path: e.normalized_path,
          current_hash: e.content_hash,
          status: "current" as const,
        }));
      const result = await syncSourceOfTruth(
        t,
        sourceOfTruthProjectId,
        items,
      );
      if (result) setSourceOfTruthSyncResult(result);
      // Refresh entries so any review_required transitions are reflected.
      const updated = await listSourceOfTruth(t, sourceOfTruthProjectId);
      setSourceOfTruthEntries(updated);
    } catch (err) {
      setSourceOfTruthError(
        err instanceof Error
          ? err.message
          : "Failed to synchronize Source of Truth entries.",
      );
    } finally {
      setSourceOfTruthSyncInFlight(false);
    }
  }

  return (
    <div className="mt-8 border-t pt-6">
      <h3 className="font-medium mb-3">Project Source of Truth</h3>
      <p className="text-xs text-gray-500 mb-4">
        Authoritative files explicitly approved by the project owner.
        Verification uses these approved snapshots as ground truth. A
        changed file requires fresh approval before it is trusted again.
      </p>

      {error && (
        <p role="alert" className="mb-3 rounded bg-red-50 p-2 text-sm text-red-700">
          {error}
        </p>
      )}

      <div className="mb-4">
        <h4 className="text-sm font-semibold mb-2">Approved authoritative files</h4>
        <div className="flex items-center gap-2 mb-2">
          <button
            disabled={sourceOfTruthSyncInFlight || approved.length === 0}
            onClick={handleSourceOfTruthSync}
            className="rounded border px-2 py-1 text-xs disabled:opacity-50"
          >
            {sourceOfTruthSyncInFlight ? "Syncing…" : "Sync hashes"}
          </button>
          <p className="text-[10px] text-gray-500">
            Compares submitted hashes against approved hashes. Changed or
            missing files require fresh owner approval. The browser cannot
            read local project files; run
            <code className="text-[10px]">devactive source-of-truth sync</code>
            from the CLI for real change detection.
          </p>
        </div>
        {sourceOfTruthSyncResult && (
          <div className="mb-2 rounded bg-amber-50 p-2 text-xs text-amber-800 border border-amber-200">
            {`Sync: ${sourceOfTruthSyncResult.approved_current} unchanged, ${sourceOfTruthSyncResult.review_required} review-required, ${sourceOfTruthSyncResult.missing} missing, ${sourceOfTruthSyncResult.unavailable} unavailable.`}
          </div>
        )}
        {approved.length === 0 ? (
          <p className="text-xs text-gray-500">No approved files yet.</p>
        ) : (
          <ul className="space-y-1 text-xs">
            {approved.map((e) => (
              <li key={e.id} className="border rounded p-2">
                <p className="font-medium">{e.file_path}</p>
                <p className="text-[10px] text-gray-500">
                  scope: {e.scope} &middot; version {e.version} &middot;
                  hash: {e.content_hash}
                </p>
                {e.approved_by_username && (
                  <p className="text-[10px] text-gray-500">
                    approved by {e.approved_by_username} at{" "}
                    {e.approved_at ?? "—"}
                  </p>
                )}
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className="mb-4">
        <h4 className="text-sm font-semibold mb-2">Pending approval</h4>
        {pending.length === 0 ? (
          <p className="text-xs text-gray-500">No pending entries.</p>
        ) : (
          <ul className="space-y-1 text-xs">
            {pending.map((e) => (
              <li key={e.id} className="border rounded p-2">
                <p className="font-medium">{e.file_path}</p>
                <p className="text-[10px] text-gray-500">
                  scope: {e.scope} &middot; hash: {e.content_hash}
                </p>
                <div className="mt-2 flex gap-2">
                  <input
                    className="border rounded px-2 py-1 text-xs"
                    defaultValue="Owner reviewed and approved the content above."
                  />
                  <button
                    disabled={approveInFlight.has(e.id)}
                    onClick={() =>
                      handleApprove(
                        e.id,
                        "Owner reviewed and approved the content above.",
                      )
                    }
                    className="rounded bg-black px-2 py-1 text-xs text-white disabled:opacity-50"
                  >
                    {approveInFlight.has(e.id) ? "Approving…" : "Approve"}
                  </button>
                  <button
                    disabled={revokeInFlight.has(e.id)}
                    onClick={() => handleRevoke(e.id)}
                    className="rounded border px-2 py-1 text-xs disabled:opacity-50"
                  >
                    {revokeInFlight.has(e.id) ? "Revoking…" : "Revoke"}
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>

      {reviewRequired.length > 0 && (
        <div className="mb-4 rounded bg-yellow-50 p-3 border border-yellow-200">
          <h4 className="text-sm font-semibold text-yellow-800 mb-2">
            Files requiring re-review
          </h4>
          <p className="text-xs text-yellow-700 mb-2">
            The following approved files no longer match their recorded
            content hash. They require fresh owner approval before being
            trusted again.
          </p>
          <ul className="space-y-1 text-xs">
            {reviewRequired.map((e) => (
              <li key={e.id} className="border border-yellow-200 rounded p-2">
                <p className="font-medium text-yellow-800">
                  {e.file_path}
                </p>
                <p className="text-[10px] text-yellow-700">
                  hash: {e.content_hash}
                </p>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="mt-6 border-t pt-4">
        <h4 className="text-sm font-semibold mb-2">Register a new authoritative file</h4>
        <form onSubmit={handleCreate} className="space-y-2">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <label className="text-xs font-medium block mb-1">
              File path (relative to project root)
            </label>
            <input
              value={form.file_path}
              onChange={(e) =>
                setForm({ ...form, file_path: e.target.value })
              }
              placeholder="e.g. AGENTS.md"
              className="border rounded px-2 py-1 text-xs"
            />
            <label className="text-xs font-medium block mb-1">Scope</label>
            <select
              value={form.scope}
              onChange={(e) => setForm({ ...form, scope: e.target.value })}
              className="border rounded px-2 py-1 text-xs"
            >
              <option value="requirements">requirements</option>
              <option value="architecture">architecture</option>
              <option value="api_contract">api_contract</option>
              <option value="security_policy">security_policy</option>
              <option value="other">other</option>
            </select>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <label className="text-xs font-medium block mb-1">
              Content hash (SHA-256)
            </label>
            <input
              value={form.content_hash}
              onChange={(e) =>
                setForm({ ...form, content_hash: e.target.value })
              }
              placeholder="64 hex chars"
              className="border rounded px-2 py-1 text-xs"
            />
            <label className="text-xs font-medium block mb-1">
              Content snapshot (excerpt)
            </label>
            <textarea
              value={form.content_snapshot}
              onChange={(e) =>
                setForm({ ...form, content_snapshot: e.target.value })
              }
              placeholder="Bounded excerpt of the approved content"
              className="border rounded px-2 py-1 text-xs"
              rows={2}
            />
          </div>
          {formError && (
            <p className="text-[10px] text-red-700">{formError}</p>
          )}
          <button
            type="submit"
            disabled={createInFlight}
            className="rounded bg-black px-3 py-1.5 text-xs text-white disabled:opacity-50"
          >
            {createInFlight ? "Registering…" : "Register pending entry"}
          </button>
          <p className="text-[10px] text-gray-500 mt-1">
            Registering creates a pending entry. It becomes authoritative
            only after explicit approval above. The content hash must be
            computed from the actual file (e.g. by the connected CLI) and
            must match the file at approval time.
          </p>
        </form>
      </div>
    </div>
  );
}

function MemoCard({ memoId, taskId }: { memoId: number; taskId: number }) {
  const [memo, setMemo] = useState<Memo | null>(null);
  useEffect(() => {
    const t = getToken();
    if (!t) return;
    import("@/lib/api/agent-tasks").then(({ listMemos }) =>
      listMemos(t, taskId).then((all) =>
        setMemo(all.find((x) => x.id === memoId) ?? null),
      ),
    );
  }, [memoId, taskId]);
  if (!memo) return <p className="text-xs text-gray-500">Loading memo…</p>;
  return (
    <div className="rounded border p-3 text-sm">
      <p className="font-medium">
        Memo for attempt #{memo.attempt_id} ({memo.generated_by})
      </p>
      {memo.verification_summary && (
        <p className="text-xs text-gray-600">
          Verification:{" "}
          {JSON.stringify(memo.verification_summary)}
        </p>
      )}
      <p className="mt-2 whitespace-pre-wrap text-xs">
        {memo.implementation_performed}
      </p>
      {(memo.errors?.length ?? 0) > 0 && (
        <p className="mt-1 text-xs text-red-700">
          Errors: {JSON.stringify(memo.errors)}
        </p>
      )}
      {(memo.outstanding_issues?.length ?? 0) > 0 && (
        <p className="mt-1 text-xs">
          Outstanding: {JSON.stringify(memo.outstanding_issues)}
        </p>
      )}
      {memo.memo_generation_error && (
        <p className="mt-1 text-xs text-yellow-700">
          Summary fallback: {memo.memo_generation_error}
        </p>
      )}
    </div>
  );
}

function VerificationPanel({
  evaluation,
}: {
  evaluation: EvaluationDetail | null;
}) {
  if (!evaluation) {
    return (
      <p className="text-sm text-gray-500">
        No evaluation yet. Verify an attempt to populate this panel.
      </p>
    );
  }
  return (
    <div className="space-y-3 text-sm">
      <div className="rounded border p-3">
        <p className="font-medium">
          {evaluation.decision}{" "}
          <span className="font-normal text-gray-500">
            ({evaluation.decision_reason})
          </span>
        </p>
        <p className="text-xs">
          score {evaluation.score ?? "—"} · coverage{" "}
          {evaluation.coverage != null
            ? `${(evaluation.coverage * 100).toFixed(0)}%`
            : "—"}{" "}
          · policy {evaluation.policy_version}
        </p>
      </div>
      {evaluation.criterion_evaluations.map((c) => (
        <div key={c.id} className="rounded border p-3">
          <p className="font-medium">
            Criterion #{c.criterion_id} — {c.outcome}
          </p>
          <p className="text-xs text-gray-500">
            {c.requirement_class_used} · {c.mandatory ? "mandatory" : "optional"} ·
            weight {c.weight_used ?? "default"}
          </p>
          {c.reason && <p className="mt-1 text-xs">{c.reason}</p>}
        </div>
      ))}
      {(evaluation.excluded_criteria?.length ?? 0) > 0 && (
        <div className="rounded border p-3">
          <p className="font-medium">Excluded criteria</p>
          <ul className="list-disc pl-5 text-xs">
            {evaluation.excluded_criteria!.map((x) => (
              <li key={x.criterion_id}>
                #{x.criterion_id} — {x.reason}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

function ReviewSection({
  taskId,
  reviews,
  currentUserId,
  onAction,
  busy,
}: {
  taskId: number;
  reviews: Review[];
  currentUserId: number | null;
  onAction: (label: string, fn: (t: string) => Promise<unknown>) => void;
  busy: boolean;
}) {
  const [comment, setComment] = useState("");
  const [proposals, setProposals] = useState<
    Record<number, ReviewProposal | null>
  >({});
  const [expandedReview, setExpandedReview] = useState<number | null>(null);

  const isExecutionProposal = (r: Review) => {
    const refs = r.evidence_refs;
    return (
      refs != null &&
      typeof refs === "object" &&
      (refs as Record<string, unknown>).review_type === "execution_proposal"
    );
  };

  const fetchProposal = async (token: string, reviewId: number) => {
    try {
      const p = await getReviewProposal(token, reviewId);
      setProposals((prev) => ({ ...prev, [reviewId]: p }));
    } catch {
      setProposals((prev) => ({ ...prev, [reviewId]: null }));
    }
  };

  const decideWithFingerprints = (
    token: string,
    reviewId: number,
    decision: string,
  ) => {
    const proposal = proposals[reviewId];
    const input: ReviewDecisionInput = { decision, comment };
    if (proposal?.proposal_digest != null) {
      input.proposal_digest = proposal.proposal_digest;
    }
    if (proposal?.plan_digest != null) {
      input.plan_digest = proposal.plan_digest;
    }
    if (proposal?.source_state_fingerprint != null) {
      input.source_state_fingerprint = proposal.source_state_fingerprint;
    }
    return onAction(`Deciding…`, (t) => decideReview(t, reviewId, input));
  };

  const renderProposalDiff = (proposal: ReviewProposal) => {
    const payload = proposal.proposal;
    if (!payload) return null;
    const operations: Array<{
      order: number;
      op: string;
      target: string;
      source_hash: string | null;
      proposed_hash: string | null;
      proposed_content: string | null;
    }> = Array.isArray(payload.operations) ? payload.operations : [];
    const risks: unknown[] = Array.isArray(payload.risks)
      ? payload.risks
      : [];
    const evidence: unknown[] = Array.isArray(payload.evidence)
      ? payload.evidence
      : [];
    const files: Array<Record<string, unknown>> = Array.isArray(payload.files)
      ? payload.files.filter(
          (file): file is Record<string, unknown> =>
            typeof file === "object" && file !== null,
        )
      : [];
    const criteria =
      payload.verification_criteria_snapshot != null
        ? payload.verification_criteria_snapshot
        : null;

    return (
      <div className="space-y-3">
        <div className="rounded border p-3 text-sm bg-gray-50">
          <p className="font-medium mb-1">
            Proposal digest:{proposal.proposal_digest ?? "—"}
          </p>
          <p className="font-medium mb-1">
            Plan digest:{proposal.plan_digest ?? "—"}
          </p>
          <p className="font-medium mb-1">
            Source-state fingerprint:{proposal.source_state_fingerprint ??
            "—"}
          </p>
          {proposal.requested_at && (
            <p className="text-xs text-gray-500">
              Requested {proposal.requested_at}
            </p>
          )}
          {payload.explanation && (
            <div className="mt-2">
              <p className="text-xs font-medium mb-1">Intended repair</p>
              <p className="text-xs whitespace-pre-wrap">
                {payload.explanation}
              </p>
            </div>
          )}
        </div>

        <div>
          <p className="text-xs font-medium mb-1">
            Proposed file operations ({operations.length})
          </p>
          <div className="rounded border p-2 text-xs max-h-64 overflow-y-auto">
            {operations.length === 0 ? (
              <p className="text-gray-500">No file operations.</p>
            ) : (
              <ul className="space-y-1 list-disc pl-4">
                {operations.map((op) => (
                  <li key={`${op.order}-${op.target}`} className="break-all">
                    {op.order}. {op.op} {op.target}
                    <br />
                    <span className="text-gray-500">
                      source {op.source_hash ?? "—"} → proposed
                      {op.proposed_hash ?? "—"}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>

        <div>
          <p className="text-xs font-medium mb-1">
            Complete file diffs ({files.length})
          </p>
          {files.length === 0 ? (
            <p className="rounded border p-2 text-xs text-red-700">
              Full original and proposed file contents are unavailable; do not
              approve this proposal.
            </p>
          ) : (
            <div className="space-y-2">
              {files.map((file, index) => (
                <details
                  key={`${String(file.path ?? file.target ?? index)}-${index}`}
                  className="rounded border"
                >
                  <summary className="cursor-pointer p-2 text-xs font-medium break-all">
                    {String(file.op ?? "change")}{" "}
                    {String(file.path ?? file.target ?? "unknown target")}
                  </summary>
                  <div className="grid gap-2 border-t p-2 md:grid-cols-2">
                    <div className="min-w-0">
                      <p className="mb-1 text-xs font-medium">Original</p>
                      <pre className="max-h-96 overflow-auto whitespace-pre-wrap break-words rounded bg-red-50 p-2 text-xs">
                        {typeof file.original_content === "string"
                          ? file.original_content
                          : "(original content unavailable)"}
                      </pre>
                    </div>
                    <div className="min-w-0">
                      <p className="mb-1 text-xs font-medium">Proposed</p>
                      <pre className="max-h-96 overflow-auto whitespace-pre-wrap break-words rounded bg-green-50 p-2 text-xs">
                        {typeof file.proposed_content === "string"
                          ? file.proposed_content
                          : "(proposed content unavailable)"}
                      </pre>
                    </div>
                  </div>
                </details>
              ))}
            </div>
          )}
        </div>

        {risks.length > 0 && (
          <div>
            <p className="text-xs font-medium mb-1">Risks</p>
            <ul className="list-disc pl-4 text-xs space-y-1">
              {risks.map((r, i) => (
                <li key={i}>{String(r)}</li>
              ))}
            </ul>
          </div>
        )}

        {evidence.length > 0 && (
          <div>
            <p className="text-xs font-medium mb-1">Supporting evidence</p>
            <ul className="list-disc pl-4 text-xs space-y-1">
              {evidence.map((e, i) => (
                <li key={i}>{JSON.stringify(e)}</li>
              ))}
            </ul>
          </div>
        )}

        {criteria != null && (
          <div>
            <p className="text-xs font-medium mb-1">
              Verification criteria
            </p>
            <pre className="rounded border p-2 text-xs bg-gray-50 overflow-auto">
              {JSON.stringify(criteria, null, 2)}
            </pre>
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="space-y-3">
      <div className="flex gap-2">
        <input
          value={comment}
          onChange={(e) => setComment(e.target.value)}
          placeholder="Review request comment (optional)"
          className="flex-1 rounded border px-2 py-1.5 text-sm"
        />
        <button
          disabled={busy}
          onClick={() =>
            onAction("Requesting…", (t) =>
              requestReview(t, taskId, { comment }),
            )
          }
          className="rounded bg-black px-3 py-1.5 text-sm text-white disabled:opacity-50"
        >
          Request review
        </button>
      </div>
      <PendingQueue />
      {reviews.length === 0 ? (
        <p className="text-sm text-gray-500">No reviews yet.</p>
      ) : (
        reviews.map((r) => {
          const proposal = isExecutionProposal(r)
            ? proposals[r.id] ?? null
            : null;
          const canDecide =
            currentUserId !== null &&
            r.requested_by_user_id !== currentUserId &&
            r.status === "pending";
          return (
            <div
              key={r.id}
              className="rounded border p-3 text-sm"
            >
              <p className="font-medium">
                Review #{r.id} — {r.status}
                {r.decision ? ` (${r.decision})` : ""}
              </p>
              {r.comment && <p className="text-xs">{r.comment}</p>}
              {isExecutionProposal(r) && (
                <div className="mt-2 space-y-2">
                  <button
                    disabled={busy || expandedReview === r.id}
                    onClick={() => {
                      const t = getToken();
                      if (!t) return;
                      setExpandedReview(r.id);
                      fetchProposal(t, r.id);
                    }}
                    className="rounded border px-2 py-1 text-xs disabled:opacity-50"
                  >
                    {expandedReview === r.id
                      ? "Loading proposal…"
                      : "View full proposal"}
                  </button>
                  {proposal && expandedReview === r.id && (
                    <div className="mt-2 rounded border p-3 text-sm">
                      {proposal.status !== "pending" ? (
                        <p className="text-xs text-gray-500">
                          Already decided ({proposal.decision}). Fingerprints
                          shown below are from the reviewed proposal.
                        </p>
                      ) : null}
                      {renderProposalDiff(proposal)}
                      {canDecide && (
                        <div className="mt-3 flex gap-2">
                          <button
                            disabled={busy}
                            onClick={() => {
                              const t = getToken();
                              if (!t) return;
                              decideWithFingerprints(t, r.id, "approved");
                            }}
                            className="rounded bg-black px-3 py-1.5 text-sm text-white disabled:opacity-50"
                          >
                            Approve
                          </button>
                          <button
                            disabled={busy}
                            onClick={() => {
                              const t = getToken();
                              if (!t) return;
                              decideWithFingerprints(t, r.id, "rejected");
                            }}
                            className="rounded border px-3 py-1.5 text-sm disabled:opacity-50"
                          >
                            Reject
                          </button>
                          <button
                            disabled={busy}
                            onClick={() => {
                              const t = getToken();
                              if (!t) return;
                              decideWithFingerprints(t, r.id, "corrections_requested");
                            }}
                            className="rounded border px-3 py-1.5 text-sm disabled:opacity-50"
                          >
                            Request changes
                          </button>
                        </div>
                      )}
                      {!canDecide &&
                        r.status === "pending" && (
                          <p className="text-xs text-gray-500">
                            You requested this review; another reviewer must
                            decide it.
                          </p>
                        )}
                    </div>
                  )}
                </div>
              )}
              {!isExecutionProposal(r) && r.status === "pending" &&
                currentUserId !== null &&
                r.requested_by_user_id !== currentUserId && (
                  <div className="mt-2 flex gap-2">
                    {(["approved", "rejected", "corrections_requested"] as const).map(
                      (d) => (
                        <button
                          key={d}
                          disabled={busy}
                          onClick={() =>
                            onAction(`Deciding…`, (t) =>
                              decideReview(t, r.id, { decision: d }),
                            )
                          }
                          className="rounded border px-2 py-1 text-xs disabled:opacity-50"
                        >
                          {d}
                        </button>
                      ),
                    )}
                  </div>
                )}
            </div>
          );
        })
      )}
    </div>
  );
}

function PendingQueue() {
  const [items, setItems] = useState<
    Array<{
      id: number;
      task_title: string | null;
      evaluation_decision: string | null;
      comment: string | null;
    }>
  >([]);
  useEffect(() => {
    const t = getToken();
    if (!t) return;
    pendingReviews(t).then(setItems).catch(() => setItems([]));
  }, []);
  if (items.length === 0) return null;
  return (
    <div className="rounded border border-yellow-300 p-3 text-sm">
      <p className="font-medium">Reviews awaiting your decision</p>
      <ul className="list-disc pl-5 text-xs">
        {items.map((i) => (
          <li key={i.id}>
            #{i.id} {i.task_title} — {i.evaluation_decision}
          </li>
        ))}
      </ul>
    </div>
  );
}
