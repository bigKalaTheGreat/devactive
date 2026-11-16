/**
 * Authenticated navigation tests (source-level).
 *
 * The project has no DOM test runner, so these focused tests read the
 * actual route/component sources and assert the navigation contract:
 * Analyzer sits beside Agent Console in the authenticated sidebar,
 * both point at their routes, and the login page carries none of the
 * previously mis-placed entries.
 */

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const ROOT = process.cwd();

function read(relativePath: string): string {
  return readFileSync(join(ROOT, relativePath), "utf8");
}

describe("authenticated navigation (ConversationSidebar)", () => {
  const sidebar = read("components/conversations/ConversationSidebar.tsx");

  it("shows the Agent Console and Analyzer entries beside each other", () => {
    const consoleIndex = sidebar.indexOf('href="/console"');
    const analyzeIndex = sidebar.indexOf('href="/analyze"');

    assert.notEqual(consoleIndex, -1, "Agent Console entry missing");
    assert.notEqual(analyzeIndex, -1, "Analyzer entry missing");
    assert.ok(
      analyzeIndex > consoleIndex,
      "Analyzer entry should sit beside (after) the Agent Console entry",
    );

    // Both must live in the header block, before the conversations list.
    const listHeadingIndex = sidebar.indexOf("Conversations</h2>");
    assert.ok(
      listHeadingIndex === -1 || analyzeIndex < listHeadingIndex,
      "Analyzer must appear in the top navigation block",
    );
    assert.ok(
      analyzeIndex - consoleIndex < 800,
      "entries must be adjacent, not scattered",
    );
  });

  it("links both entries to their correct routes", () => {
    assert.match(sidebar, /href="\/console"/);
    assert.match(sidebar, /href="\/analyze"/);
  });

  it("the linked routes exist", () => {
    assert.match(read("app/analyze/page.tsx"), /HybridAnalyzer/);
    assert.match(read("app/console/page.tsx"), /export default function ConsolePage/);
  });

  it("protected routes are wrapped with the shared session guard", () => {
    for (const page of [
      "app/page.tsx",
      "app/analyze/page.tsx",
      "app/console/page.tsx",
      "app/console/[id]/page.tsx",
    ]) {
      assert.ok(
        read(page).includes("RequireSession"),
        `${page} must use RequireSession`,
      );
    }
  });
});

describe("login page", () => {
  const login = read("app/login/page.tsx");

  it("does not contain the mistakenly added navigation entries", () => {
    assert.ok(!login.includes('href="/analyze"'), "Analyzer entry must not be on the login page");
    assert.ok(!login.includes('href="/console"'), "Console entry must not be on the login page");
  });

  it("preserves existing login functionality", () => {
    assert.ok(login.includes('href="/forgot-password"'));
    assert.ok(login.includes('href="/register"'));
    assert.ok(login.includes("await login(email, password)"));
  });

  it("returns the user to the preserved destination after login", () => {
    assert.ok(login.includes("safeNextPath"));
  });
});
