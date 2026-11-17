"use client";

/**
 * DevActive Code Analyzer workspace — dual-engine.
 *
 * Two independently selectable engines, strictly isolated:
 *   - DevActive Backend: the authenticated backend analyzer
 *     (POST /analyzer/analyze) via analyzeViaBackend().
 *   - Firebase Hybrid: Firebase AI Logic hybrid inference
 *     (GoogleAIBackend + InferenceMode.PREFER_ON_DEVICE) via
 *     runHybridAnalysis(); Firebase manages its cloud fallback.
 *
 * There is no automatic fallback between engines. Firebase
 * inference-origin labels come only from genuine response metadata.
 */

import { useState } from "react";
import { apiClient } from "@/lib/api/client";
import { getToken } from "@/lib/auth/storage";
import { analyzeViaBackend, assistViaBackend } from "@/lib/analyzer/backend-analysis";
import {
  runHybridAnalysis,
  assistHybridAnalysis,
} from "@/lib/analyzer/hybrid-analysis";
import {
  DEFAULT_ENGINE,
  ENGINE_LABELS,
  originBadgeClass,
  originBadgeText,
  runEngineAnalysis,
  runEngineAssistance,
  type AnalyzerEngine,
  type EngineAssistInput,
  type EngineAssistResult,
  type EngineDispatchResult,
} from "@/lib/analyzer/engine";
import {
  getOnDeviceCapability,
  isHybridInferenceSupported,
  ensureHybridModel,
  generateHybridAnalysis,
} from "@/lib/firebase/analyzer-model";
import { describeOnDeviceCapability } from "@/lib/firebase/capabilities";

const LANGUAGES = [
  "python",
  "javascript",
  "typescript",
  "go",
  "java",
  "kotlin",
  "rust",
  "plaintext",
];

export default function HybridAnalyzer() {
  const [engine, setEngine] = useState<AnalyzerEngine>(DEFAULT_ENGINE);
  const [code, setCode] = useState("");
  const [language, setLanguage] = useState("python");
  const [instruction, setInstruction] = useState("Review this code for bugs.");
  const [running, setRunning] = useState(false);
  const [progress, setProgress] = useState<number | null>(null);
  const [result, setResult] = useState<EngineDispatchResult | null>(null);
  const [assistance, setAssistance] = useState<{
    engine: AnalyzerEngine;
    result: EngineAssistResult;
  } | null>(null);
  const [assistanceRunning, setAssistanceRunning] = useState(false);
  const [assistanceInstruction, setAssistanceInstruction] = useState("");

  async function handleRun() {
    if (running) return;
    setRunning(true);
    setResult(null);
    setProgress(null);
    const input = { code, language, instruction };
    try {
      const outcome = await runEngineAnalysis(engine, input, {
        backend: (inp) =>
          analyzeViaBackend(getToken(), inp, (endpoint, options) =>
            apiClient(endpoint, options),
          ),
        firebase: (inp) =>
          runHybridAnalysis(
            {
              isSupported: isHybridInferenceSupported,
              ensureModel: ensureHybridModel,
              generate: generateHybridAnalysis,
              onDeviceCapability: getOnDeviceCapability,
              now: () => Date.now(),
            },
            inp,
            (fraction) => setProgress(fraction),
          ),
      });
      setResult(outcome);
    } catch (error) {
      // Both engines normally return failures as data; this guard only
      // surfaces unexpected errors, still attributed to the selected
      // engine with no fallback to the other engine.
      const message = error instanceof Error ? error.message : String(error);
      setResult(
        engine === "firebase"
          ? {
              engine: "firebase",
              result: { ok: false, code: "unknown", message, latencyMs: 0 },
            }
          : {
              engine: "backend",
              result: { ok: false, code: "unknown", message },
            },
      );
    } finally {
      setRunning(false);
      setProgress(null);
    }
  }

  async function handleAssistance(action: string) {
    if (assistanceRunning || !result) return;
    const analysis = result.result;
    if (analysis.ok === false) return;

    const baseInstruction = result.engine === "firebase"
      ? (analysis as { analysisText: string }).analysisText
      : (analysis as { analysisText: string }).analysisText;

    let instruction: string;
    switch (action) {
      case "correct-finding":
        instruction =
          "Correct this finding. Show the corrected code snippet and explain what was wrong and how the fix addresses it.";
        break;
      case "correct-function":
        instruction =
          "Show the complete corrected function based on the findings above. Include the full function code with the fix applied.";
        break;
      case "explain-why":
        instruction =
          "Explain why the proposed correction works. Describe the root cause of the issue and how the fix resolves it.";
        break;
      case "alternative":
        instruction =
          "Suggest alternative solutions to address the findings above. Show alternative code approaches and explain the trade-offs of each.";
        break;
      default:
        instruction = assistanceInstruction.trim() || action;
        break;
    }

    const assistInput: EngineAssistInput = {
      code,
      language,
      analysisText: baseInstruction,
      instruction,
    };

    setAssistanceRunning(true);
    setAssistance(null);
    try {
      const outcome = await runEngineAssistance(result.engine, assistInput, {
        backend: (inp) =>
          assistViaBackend(getToken(), inp, (endpoint, options) =>
            apiClient(endpoint, options),
          ),
        firebase: (inp) =>
          assistHybridAnalysis(
            {
              isSupported: isHybridInferenceSupported,
              ensureModel: ensureHybridModel,
              generate: generateHybridAnalysis,
              onDeviceCapability: getOnDeviceCapability,
              now: () => Date.now(),
            },
            inp,
            (fraction) => setProgress(fraction),
          ),
      });
      setAssistance(outcome);
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      setAssistance({
        engine: result.engine,
        result: { ok: false, code: "unknown", message, latencyMs: 0 },
      });
    } finally {
      setAssistanceRunning(false);
      setProgress(null);
    }
  }

  return (
    <main className="mx-auto flex min-h-screen w-full max-w-4xl flex-col gap-6 px-4 py-8 sm:px-6">
      <header className="border-b border-gray-200 pb-4">
        <h1 className="text-lg font-semibold text-gray-900">
          DevActive Code Analyzer
        </h1>
        <p className="mt-1 text-sm text-gray-500">
          Choose an analysis engine: DevActive Backend or Firebase Hybrid.
        </p>
      </header>

      {engine === "backend" ? (
        <section className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          <p className="font-medium">Privacy notice</p>
          <p className="mt-1">
            Your submitted source code is transmitted to the DevActive backend
            and the configured AI provider for analysis. Do not submit secrets
            or sensitive code you do not wish to share.
          </p>
        </section>
      ) : (
        <section className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
          <p className="font-medium">Privacy notice</p>
          <p className="mt-1">
            On-device inference keeps your submitted source code in the
            browser when available. When Firebase falls back to its
            cloud-hosted model, your submitted code is transmitted to that
            model. PREFER_ON_DEVICE is not a guarantee of local execution.
            Cloud inference requires Firebase App Check. Do not submit secrets
            or sensitive code you do not wish to share.
          </p>
        </section>
      )}

      <section className="flex flex-col gap-2">
        <span
          id="analyzer-engine-label"
          className="text-sm font-medium text-gray-900"
        >
          Engine
        </span>
        <div
          role="radiogroup"
          aria-labelledby="analyzer-engine-label"
          className="flex flex-col gap-2 sm:flex-row"
        >
          {(Object.keys(ENGINE_LABELS) as AnalyzerEngine[]).map((option) => (
            <label
              key={option}
              className={`flex cursor-pointer items-start gap-2 rounded-xl border px-4 py-3 text-sm transition ${
                engine === option
                  ? "border-gray-900 bg-gray-50"
                  : "border-gray-300 bg-white hover:bg-gray-50"
              }`}
            >
              <input
                type="radio"
                name="analyzer-engine"
                value={option}
                checked={engine === option}
                onChange={() => setEngine(option)}
                className="mt-1"
              />
              <span>
                <span className="block font-medium text-gray-900">
                  {ENGINE_LABELS[option]}
                </span>
                <span className="mt-0.5 block text-xs text-gray-500">
                  {option === "backend"
                    ? "Runs through the DevActive backend and its configured AI provider."
                    : "Firebase AI Logic hybrid inference (PREFER_ON_DEVICE). Firebase manages cloud fallback; App Check required."}
                </span>
              </span>
            </label>
          ))}
        </div>
      </section>

      <section className="flex flex-col gap-4">
        <label className="flex flex-col gap-2">
          <span className="text-sm font-medium text-gray-900">
            Source code
          </span>
          <textarea
            value={code}
            onChange={(event) => setCode(event.target.value)}
            placeholder="Paste source code here…"
            rows={12}
            spellCheck={false}
            className="w-full resize-y rounded-xl border border-gray-300 bg-white px-3 py-2.5 font-mono text-sm text-gray-900 outline-none placeholder:text-gray-500 focus:border-gray-500 focus:ring-2 focus:ring-gray-200"
          />
        </label>

        <div className="flex flex-col gap-4 sm:flex-row">
          <label className="flex flex-1 flex-col gap-2">
            <span className="text-sm font-medium text-gray-900">Language</span>
            <select
              value={language}
              onChange={(event) => setLanguage(event.target.value)}
              className="rounded-xl border border-gray-300 bg-white px-3 py-2.5 text-sm text-gray-900 outline-none focus:border-gray-500 focus:ring-2 focus:ring-gray-200"
            >
              {LANGUAGES.map((option) => (
                <option key={option} value={option}>
                  {option}
                </option>
              ))}
            </select>
          </label>
          <label className="flex flex-[2] flex-col gap-2">
            <span className="text-sm font-medium text-gray-900">
              Instruction
            </span>
            <input
              value={instruction}
              onChange={(event) => setInstruction(event.target.value)}
              placeholder="Review this code for bugs."
              className="rounded-xl border border-gray-300 bg-white px-3 py-2.5 text-sm text-gray-900 outline-none focus:border-gray-500 focus:ring-2 focus:ring-gray-200"
            />
          </label>
        </div>

        <button
          type="button"
          onClick={handleRun}
          disabled={running || !code.trim()}
          className="shrink-0 self-start rounded-lg bg-black px-5 py-2.5 text-sm font-medium text-white transition hover:bg-gray-800 disabled:cursor-not-allowed disabled:opacity-40"
        >
          {running ? (
            <span className="flex items-center gap-2">
              <span className="h-4 w-4 animate-spin rounded-full border-2 border-white border-t-transparent"></span>
              Analyzing…
            </span>
          ) : (
            "Analyze"
          )}
        </button>

        {running && progress !== null && (
          <p className="text-xs text-gray-500">
            Preparing on-device model… {Math.round(progress * 100)}%
          </p>
        )}
      </section>

      {result && (
        <section className="flex flex-col gap-3 rounded-xl border border-gray-200 bg-white px-4 py-4">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="rounded-full border border-gray-300 bg-gray-50 px-2.5 py-1 font-medium text-gray-900">
              {ENGINE_LABELS[result.engine]}
            </span>
            {result.engine === "backend" && result.result.ok && (
              <>
                <span className="text-gray-500">
                  Provider: {result.result.provider}
                </span>
                {result.result.modelName && (
                  <span className="text-gray-500">
                    Model: {result.result.modelName}
                  </span>
                )}
                <span className="text-gray-500">
                  {(result.result.latencyMs / 1000).toFixed(1)}s
                </span>
              </>
            )}
            {result.engine === "firebase" && result.result.ok && (
              <>
                <span
                  className={originBadgeClass(result.result.inferenceOrigin)}
                >
                  {originBadgeText(result.result.inferenceOrigin)}
                </span>
                {result.result.modelName && (
                  <span className="text-gray-500">
                    Model: {result.result.modelName}
                  </span>
                )}
                <span className="text-gray-500">
                  {(result.result.latencyMs / 1000).toFixed(1)}s
                </span>
              </>
            )}
          </div>
          {result.engine === "firebase" && result.result.ok && (
            <p className="text-xs text-gray-500">
              {describeOnDeviceCapability(result.result.onDevice)}
              {result.result.deviceModelReady
                ? " The on-device model was prepared for this request."
                : ""}
            </p>
          )}
          {result.result.ok ? (
            <p className="whitespace-pre-wrap text-sm text-gray-900">
              {result.result.analysisText}
            </p>
          ) : (
            <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
              <p className="font-medium">
                {ENGINE_LABELS[result.engine]} failed ({result.result.code}).
              </p>
              <p className="mt-1">{result.result.message}</p>
            </div>
          )}
        </section>
      )}

      {result && result.result.ok && (
        <section className="flex flex-col gap-3 rounded-xl border border-gray-200 bg-white px-4 py-4">
          <h2 className="text-sm font-semibold text-gray-900">
            Request assistance
          </h2>
          <p className="text-xs text-gray-500">
            Choose an action or ask a follow-up about the findings above.
          </p>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => handleAssistance("correct-finding")}
              disabled={assistanceRunning}
              className="shrink-0 rounded-lg border border-gray-300 bg-white px-3 py-2 text-xs font-medium text-gray-900 transition hover:bg-gray-50 disabled:opacity-40"
            >
              Correct this finding
            </button>
            <button
              type="button"
              onClick={() => handleAssistance("correct-function")}
              disabled={assistanceRunning}
              className="shrink-0 rounded-lg border border-gray-300 bg-white px-3 py-2 text-xs font-medium text-gray-900 transition hover:bg-gray-50 disabled:opacity-40"
            >
              Show corrected function
            </button>
            <button
              type="button"
              onClick={() => handleAssistance("explain-why")}
              disabled={assistanceRunning}
              className="shrink-0 rounded-lg border border-gray-300 bg-white px-3 py-2 text-xs font-medium text-gray-900 transition hover:bg-gray-50 disabled:opacity-40"
            >
              Explain why
            </button>
            <button
              type="button"
              onClick={() => handleAssistance("alternative")}
              disabled={assistanceRunning}
              className="shrink-0 rounded-lg border border-gray-300 bg-white px-3 py-2 text-xs font-medium text-gray-900 transition hover:bg-gray-50 disabled:opacity-40"
            >
              Suggest alternatives
            </button>
          </div>
          <div className="flex flex-col gap-2">
            <label className="flex flex-col gap-1">
              <span className="text-xs font-medium text-gray-900">
                Or ask a follow-up question
              </span>
              <input
                value={assistanceInstruction}
                onChange={(event) =>
                  setAssistanceInstruction(event.target.value)
                }
                placeholder="Ask about the findings or corrections…"
                disabled={assistanceRunning}
                className="rounded-xl border border-gray-300 bg-white px-3 py-2.5 text-sm text-gray-900 outline-none focus:border-gray-500 focus:ring-2 focus:ring-gray-200 disabled:bg-gray-50"
              />
            </label>
            <button
              type="button"
              onClick={() => handleAssistance(assistanceInstruction)}
              disabled={
                assistanceRunning || !assistanceInstruction.trim()
              }
              className="shrink-0 self-start rounded-lg bg-black px-5 py-2.5 text-sm font-medium text-white transition hover:bg-gray-800 disabled:cursor-not-allowed disabled:opacity-40"
            >
              {assistanceRunning ? "Generating…" : "Ask"}
            </button>
          </div>
        </section>
      )}

      {assistance && (
        <section className="flex flex-col gap-3 rounded-xl border border-blue-200 bg-blue-50 px-4 py-4">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span
              className="rounded-full border border-blue-300 bg-blue-100 px-2.5 py-1 font-medium text-blue-900"
            >
              Proposed correction — {ENGINE_LABELS[assistance.engine]}
            </span>
            {assistance.engine === "backend" && assistance.result.ok && (
              <>
                <span className="text-blue-600">
                  Provider: {assistance.result.provider}
                </span>
                {assistance.result.modelName && (
                  <span className="text-blue-600">
                    Model: {assistance.result.modelName}
                  </span>
                )}
                <span className="text-blue-600">
                  {(assistance.result.latencyMs / 1000).toFixed(1)}s
                </span>
              </>
            )}
            {assistance.engine === "firebase" && assistance.result.ok && (
              <>
                <span
                  className={originBadgeClass(
                    assistance.result.inferenceOrigin ?? "UNCONFIRMED",
                  )}
                >
                  {originBadgeText(
                    assistance.result.inferenceOrigin ?? "UNCONFIRMED",
                  )}
                </span>
                {assistance.result.modelName && (
                  <span className="text-blue-600">
                    Model: {assistance.result.modelName}
                  </span>
                )}
              </>
            )}
          </div>
          <p className="text-xs text-blue-700">
            This is a proposed correction generated by the AI model. It has
            not been applied to your project files, tested, or independently
            verified. Review it before using.
          </p>
          {assistance.result.ok ? (
            <p className="whitespace-pre-wrap text-sm text-gray-900">
              {assistance.result.assistanceText}
            </p>
          ) : (
            <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
              <p className="font-medium">
                Assistance failed ({assistance.result.code}).
              </p>
              <p className="mt-1">{assistance.result.message}</p>
            </div>
          )}
        </section>
      )}
    </main>
  );
}
