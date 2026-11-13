import HybridAnalyzer from "@/components/analyzer/HybridAnalyzer";

export const metadata = {
  title: "DevActive Code Analyzer — DevActive",
  description:
    "Authenticated code analysis through the DevActive backend and its configured AI provider.",
};

export default function AnalyzePage() {
  return <HybridAnalyzer />;
}
