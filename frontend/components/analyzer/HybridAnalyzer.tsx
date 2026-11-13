"use client";

/**
 * DevActive Code Analyzer workspace.
 *
 * Analysis runs through the authenticated DevActive backend
 * (POST /analyzer/analyze), which forwards a focused prompt to the
 * configured AI provider. No inference runs in this browser.
 */

import { useState } from "react";
import { apiClient } from "@/lib/api/client";
import { getToken } from "@/lib/auth/storage";
import {
  analyzeViaBackend,
  type BackendAnalysisResult,
} from "@/lib/analyzer/backend-analysis";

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
  const [code, setCode] = useState("");
  const [language, setLanguage] = useState("python");
  const [instruction, setInstruction] = useState("Review this code for bugs.");
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<BackendAnalysisResult | null>(null);

  async function handleRun() {
    if (running) return;
    setRunning(true);
    setResult(null);
    try {
      const outcome = await analyzeViaBackend(
        getToken(),
        { code, language, instruction },
        (endpoint, options) => apiClient(endpoint, options),
      );
      setResult(outcome);
    } finally {
      setRunning(false);
    }
  }

  return (
    <main className="mx-auto flex min-h-screen w-full max-w-4xl flex-col gap-6 px-4 py-8 sm:px-6">
      <header className="border-b border-gray-200 pb-4">
        <h1 className="text-lg font-semibold text-gray-900">
          DevActive Code Analyzer
        </h1>
        <p className="mt-1 text-sm text-gray-500">
          Authenticated analysis through the DevActive backend and its
          configured AI provider.
        </p>
      </header>

      <section className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900">
        <p className="font-medium">Privacy notice</p>
        <p className="mt-1">
          Your submitted source code is transmitted to the DevActive backend
          and the configured AI provider for analysis. Do not submit secrets
          or sensitive code you do not wish to share.
        </p>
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
              className="rounded-xl border border-gray-300 bg-white px-3 py-2.5 text-sm text-gray-900 outline-none placeholder:text-gray-500 focus:border-gray-500 focus:ring-2 focus:ring-gray-200"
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
      </section>

      {result && result.ok && (
        <section className="flex flex-col gap-3 rounded-xl border border-gray-200 bg-white px-4 py-4">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="text-gray-500">
              Provider: {result.provider}
            </span>
            {result.modelName && (
              <span className="text-gray-500">Model: {result.modelName}</span>
            )}
            <span className="text-gray-500">
              {(result.latencyMs / 1000).toFixed(1)}s
            </span>
          </div>
          <p className="whitespace-pre-wrap text-sm text-gray-900">
            {result.analysisText}
          </p>
        </section>
      )}

      {result && !result.ok && (
        <section className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">
          <p className="font-medium">Analysis failed ({result.code}).</p>
          <p className="mt-1">{result.message}</p>
        </section>
      )}
    </main>
  );
}
