/**
 * Logout flow tests (source-level).
 *
 * The project has no DOM test runner, so these tests read the actual
 * sources and assert the logout contract: one shared mechanism built
 * on the existing token-storage primitive, a hard navigation to
 * `/login`, honest failure reporting, visible placement in the
 * authenticated navigation, and a session guard that rejects protected
 * routes — including after a back/forward-cache restore — once the
 * token is gone.
 */

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const ROOT = process.cwd();

function read(relativePath: string): string {
  return readFileSync(join(ROOT, relativePath), "utf8");
}

describe("logout mechanism", () => {
  const logoutSource = read("lib/auth/logout.ts");

  it("clears the stored access token through the existing storage primitive", () => {
    assert.ok(
      logoutSource.includes('from "./storage"'),
      "logout must reuse lib/auth/storage.ts",
    );
    assert.ok(
      logoutSource.includes("removeToken()"),
      "logout must remove the stored token",
    );
    assert.ok(
      !logoutSource.includes("localStorage."),
      "logout must not touch storage directly",
    );
    assert.ok(
      !logoutSource.includes(".clear("),
      "logout must not wipe unrelated storage",
    );
  });

  it("navigates to the login page without exposing the token", () => {
    assert.ok(
      logoutSource.includes("window.location.replace"),
      "logout must use a full navigation so no in-memory state survives",
    );
    assert.ok(
      logoutSource.includes('"/login"'),
      "logout must land on the login page",
    );
    assert.ok(
      !/token=/.test(logoutSource),
      "no token may appear in the redirect URL",
    );
  });

  it("does not call the backend or invent a second token flow", () => {
    const body = logoutSource.slice(logoutSource.indexOf("export function logout"));
    assert.ok(
      !body.includes("fetch("),
      "the stateless JWT needs no server logout call",
    );
    assert.ok(
      !/refresh|renew/i.test(body),
      "logout must not renew the session",
    );
  });

  it("propagates storage failures instead of reporting success", () => {
    const body = logoutSource.slice(logoutSource.indexOf("export function logout"));
    assert.ok(
      !body.includes("catch"),
      "logout must not swallow a failed token removal",
    );
  });

  it("leaves persistent user data alone", () => {
    assert.ok(
      !logoutSource.includes("devactive_active_conversation_id"),
      "conversation state is not authentication state",
    );
    assert.ok(
      !/conversation|project|task/i.test(
        logoutSource.slice(logoutSource.indexOf("export function logout")),
      ),
      "logout must not delete conversations, projects or tasks",
    );
  });
});

describe("logout button", () => {
  const buttonSource = read("components/auth/LogoutButton.tsx");

  it("invokes the shared logout mechanism", () => {
    assert.ok(buttonSource.includes("logout()"));
    assert.ok(
      buttonSource.includes('from "@/lib/auth/logout"'),
      "the button must use the shared mechanism, not its own copy",
    );
  });

  it("reports failures instead of showing a successful logout", () => {
    assert.ok(buttonSource.includes("catch"));
    assert.ok(buttonSource.includes('role="alert"'));
    assert.ok(
      /Logout failed/.test(buttonSource),
      "a failed logout must be reported",
    );
    assert.ok(
      buttonSource.includes("disabled={pending}"),
      "the control must not submit twice while logging out",
    );
  });

  it("is labelled Logout", () => {
    assert.ok(buttonSource.includes('"Logout"'));
  });
});

describe("logout placement", () => {
  it("the authenticated sidebar exposes the logout button in the account footer", () => {
    const sidebar = read("components/conversations/ConversationSidebar.tsx");
    const footerIndex = sidebar.indexOf("border-t border-gray-200");
    const logoutIndex = sidebar.indexOf("<LogoutButton");

    assert.ok(footerIndex !== -1, "account footer missing");
    assert.ok(logoutIndex !== -1, "logout button missing from the sidebar");
    assert.ok(
      logoutIndex > footerIndex,
      "the logout button belongs in the account footer",
    );
  });

  it("the agent console page exposes the logout button via AppShell header", () => {
    const appShell = read("components/layout/AppShell.tsx");
    assert.ok(
      appShell.includes("LogoutButton"),
      "logout must be reachable from the AppShell header",
    );
  });
});

describe("post-logout session protection", () => {
  const guard = read("components/auth/RequireSession.tsx");

  it("protected routes are still guarded by the shared session guard", () => {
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

  it("the guard rejects a missing token and clears invalid state", () => {
    assert.ok(guard.includes("removeToken"));
    assert.ok(guard.includes("buildLoginPath"));
    assert.ok(guard.includes('state === "absent"'));
    assert.ok(guard.includes('redirectToLogin("expired")'));
  });

  it("the guard re-validates when the page is restored from back/forward cache", () => {
    assert.ok(
      guard.includes('addEventListener("pageshow"'),
      "a cached restore must re-check the session",
    );
    assert.ok(
      guard.includes("event.persisted"),
      "only persisted restores need re-validation",
    );
  });

  it("automatic token expiry still redirects to login", () => {
    assert.ok(guard.includes("msUntilExpiry"));
    assert.ok(guard.includes("window.setTimeout"));
  });
});
