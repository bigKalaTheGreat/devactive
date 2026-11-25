import HybridAnalyzer from "@/components/analyzer/HybridAnalyzer";
import RequireSession from "@/components/auth/RequireSession";
import { AppShell } from "@/components/layout/AppShell";

export const metadata = {
  title: "DevActive Code Analyzer — DevActive",
  description:
    "Dual-engine code analysis: DevActive Backend or Firebase AI Logic hybrid inference (PREFER_ON_DEVICE).",
};

export default function AnalyzePage() {
  return (
    <RequireSession>
      <AppShell>
        <HybridAnalyzer />
      </AppShell>
    </RequireSession>
  );
}
