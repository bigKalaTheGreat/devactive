"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { getToken } from "@/lib/auth/storage";
import RequireSession from "@/components/auth/RequireSession";
import LogoutButton from "@/components/auth/LogoutButton";
import {
  createAgentTask,
  listAgentTasks,
  type AgentTask,
} from "@/lib/api/agent-tasks";
import { ApiError } from "@/lib/api/client";
import {
  listProjects,
  type ManagedProject,
} from "@/lib/api/deliveries";

function emptyRequirement() {
  return {
    description: "",
    source_type: "user_requirement",
    authority: "authoritative",
    requirement_class: "existence",
    checks: [{ description: "", method: "file_presence", target_ref: "" }],
  };
}

export default function ConsolePage() {
  return (
    <RequireSession>
      <ConsolePageContent />
    </RequireSession>
  );
}

function ConsolePageContent() {
  const router = useRouter();
  const [tasks, setTasks] = useState<AgentTask[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [showForm, setShowForm] = useState(false);
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [projectRoot, setProjectRoot] = useState("");
  const [executionMode, setExecutionMode] = useState<"backend" | "device">(
    "backend",
  );
  const [managedProjectId, setManagedProjectId] = useState<number | null>(
    null,
  );
  const [projects, setProjects] = useState<ManagedProject[]>([]);
  const [projectLoadError, setProjectLoadError] = useState<string | null>(
    null,
  );
  const [requirements, setRequirements] = useState([emptyRequirement()]);
  const [submitting, setSubmitting] = useState(false);

  const eligibleProjects = projects.filter(
    (p) => p.status === "authorized" && p.device_active,
  );

  useEffect(() => {
    const token = getToken();
    if (!token) {
      router.push("/login");
      return;
    }
    let cancelled = false;
    Promise.all([
      listAgentTasks(token).then((t) => {
        if (!cancelled) setTasks(t);
      }),
      listProjects(token)
        .then((all) => {
          if (!cancelled) setProjects(all);
        })
        .catch((err: unknown) => {
          if (!cancelled)
            setProjectLoadError(
              err instanceof Error ? err.message : "Failed to load projects.",
            );
        }),
    ]).catch(() => {
      // Individual handlers above catch their own errors.
    }).finally(() => {
      if (!cancelled) setLoading(false);
    });
    return () => {
      cancelled = true;
    };
  }, [router]);
  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const token = getToken();
    if (!token) {
      router.push("/login");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      let effectiveProjectRoot = projectRoot;
      let effectiveManagedProjectId: number | undefined;
      if (executionMode === "device") {
        if (!managedProjectId) {
          setError(
            "Select an authorized project with an active connected device.",
          );
          setSubmitting(false);
          return;
        }
        const selected = eligibleProjects.find(
          (p) => p.id === managedProjectId,
        );
        if (!selected) {
          setError("Selected project is not authorized or has no active device.");
          setSubmitting(false);
          return;
        }
        effectiveProjectRoot = selected.local_path;
        effectiveManagedProjectId = selected.id;
      }
      const created = await createAgentTask(token, {
        title,
        description,
        project_root: effectiveProjectRoot,
        requirements: requirements.map((r) => ({
          ...r,
          checks: r.checks.filter((c) => c.description && c.method),
        })),
        managed_project_id: effectiveManagedProjectId,
      });
      router.push(`/console/${created.id}`);
    } catch (err: unknown) {
      setError(
        err instanceof ApiError
          ? `Submission failed (${err.status}): ${err.message}`
          : "Submission failed.",
      );
      setSubmitting(false);
    }
  }

  if (loading) {
    return (
      <main className="flex min-h-screen items-center justify-center">
        <p className="text-sm text-gray-500">Loading Agent Console…</p>
      </main>
    );
  }

  return (
    <main className="mx-auto max-w-4xl px-4 py-8">
      <div className="mb-6 flex items-center justify-between">
        <h1 className="text-xl font-semibold">Agent Console</h1>
        <div className="flex gap-2">
          <Link href="/" className="rounded border px-3 py-1.5 text-sm">
            Chat
          </Link>
          <button
            onClick={() => setShowForm((v) => !v)}
            className="rounded bg-black px-3 py-1.5 text-sm text-white"
          >
            {showForm ? "Cancel" : "New task"}
          </button>
          <LogoutButton className="rounded border px-3 py-1.5 text-sm" />
        </div>
      </div>

      {error && (
        <p role="alert" className="mb-4 rounded bg-red-50 p-3 text-sm text-red-700">
          {error}
        </p>
      )}

      {showForm && (
        <form onSubmit={submit} className="mb-8 space-y-4 rounded border p-4">
          <div>
            <label className="text-sm font-medium">Title</label>
            <input
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              required
              className="mt-1 w-full rounded border px-2 py-1.5 text-sm"
            />
          </div>
          <div>
            <label className="text-sm font-medium">Description</label>
            <textarea
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              rows={3}
              className="mt-1 w-full rounded border px-2 py-1.5 text-sm"
            />
          </div>
          <div>
            <label className="text-sm font-medium">Execution mode</label>
            <div className="mt-1 flex gap-2">
              <button
                onClick={() => setExecutionMode("backend")}
                className={`rounded border px-3 py-1.5 text-sm ${
                  executionMode === "backend"
                    ? "bg-black text-white"
                    : "bg-white text-gray-700"
                }`}
              >
                Backend (AgentExecutor)
              </button>
              <button
                onClick={() => setExecutionMode("device")}
                className={`rounded border px-3 py-1.5 text-sm ${
                  executionMode === "device"
                    ? "bg-black text-white"
                    : "bg-white text-gray-700"
                }`}
              >
                Local device (CLI)
              </button>
            </div>
            {executionMode === "backend" && (
              <div className="mt-2">
                <label className="text-sm font-medium">
                  Authorized project root
                </label>
                <input
                  value={projectRoot}
                  onChange={(e) => setProjectRoot(e.target.value)}
                  required
                  placeholder="/authorized/projects/my-project"
                  className="mt-1 w-full rounded border px-2 py-1.5 text-sm"
                />
                <p className="mt-1 text-xs text-gray-500">
                  Root must resolve inside the server-side
                  VERIFICATION_PROJECT_ROOTS allowlist.
                </p>
              </div>
            )}
            {executionMode === "device" && (
              <div className="mt-2 space-y-2">
                <label className="text-sm font-medium">
                  Authorized project with connected device
                </label>
                {projectLoadError && (
                  <p className="text-xs text-red-700">{projectLoadError}</p>
                )}
                {eligibleProjects.length === 0 && (
                  <p className="text-xs text-gray-500">
                    No authorized projects with an active connected
                    device. Register a device, sync a project, and
                    authorize it from the CLI first.
                  </p>
                )}
                <select
                  value={managedProjectId ?? ""}
                  onChange={(e) =>
                    setManagedProjectId(
                      e.target.value ? Number(e.target.value) : null,
                    )
                  }
                  disabled={eligibleProjects.length === 0}
                  className="mt-1 w-full rounded border px-2 py-1.5 text-sm"
                >
                  <option value="">Select a project</option>
                  {eligibleProjects.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name} (#{p.id}) — {p.local_path}
                    </option>
                  ))}
                </select>
                <p className="mt-1 text-xs text-gray-500">
                  Execution is delegated to the connected device through
                  the delivery queue. The cloud never reads local files.
                </p>
              </div>
            )}
          </div>
          {requirements.map((req, i) => (
            <div key={i} className="space-y-2 rounded bg-gray-50 p-3">
              <label className="text-sm font-medium">Requirement {i + 1}</label>
              <input
                value={req.description}
                onChange={(e) => {
                  const next = [...requirements];
                  next[i] = { ...next[i], description: e.target.value };
                  setRequirements(next);
                }}
                required
                placeholder="What must hold"
                className="w-full rounded border px-2 py-1.5 text-sm"
              />
              <div className="flex gap-2">
                <select
                  value={req.requirement_class}
                  onChange={(e) => {
                    const next = [...requirements];
                    next[i] = { ...next[i], requirement_class: e.target.value };
                    setRequirements(next);
                  }}
                  className="rounded border px-2 py-1.5 text-sm"
                >
                  {["existence", "syntax", "behavior", "contract", "persistence", "documentation", "judgment"].map((c) => (
                    <option key={c} value={c}>{c}</option>
                  ))}
                </select>
                <input
                  value={req.checks[0]?.target_ref ?? ""}
                  onChange={(e) => {
                    const next = [...requirements];
                    next[i] = {
                      ...next[i],
                      checks: [
                        {
                          description: next[i].checks[0]?.description || "check",
                          method: "file_presence",
                          target_ref: e.target.value,
                        },
                      ],
                    };
                    setRequirements(next);
                  }}
                  placeholder="target path (e.g. README.md)"
                  className="flex-1 rounded border px-2 py-1.5 text-sm"
                />
              </div>
            </div>
          ))}
          <button
            type="button"
            onClick={() => setRequirements([...requirements, emptyRequirement()])}
            className="rounded border px-3 py-1.5 text-sm"
          >
            Add requirement
          </button>
          <div>
            <button
              type="submit"
              disabled={submitting}
              className="rounded bg-black px-4 py-2 text-sm text-white disabled:opacity-50"
            >
              {submitting ? "Submitting…" : "Submit task"}
            </button>
          </div>
        </form>
      )}

      {tasks.length === 0 ? (
        <p className="text-sm text-gray-500">
          No agent tasks yet. Submit one to begin the lifecycle.
        </p>
      ) : (
        <ul className="space-y-2">
          {tasks.map((task) => (
            <li key={task.id} className="rounded border p-3">
              <a href={`/console/${task.id}`} className="font-medium hover:underline">
                {task.title}
              </a>
              <p className="text-xs text-gray-500">
                #{task.id} · {task.status} ·{" "}
                {new Date(task.created_at).toLocaleString()}
              </p>
            </li>
          ))}
        </ul>
      )}
    </main>
  );
}
