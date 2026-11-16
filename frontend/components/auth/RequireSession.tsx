"use client";

/**
 * Route-level session guard for authenticated pages.
 *
 * On navigation it treats a missing, malformed, or expired stored
 * token as unauthenticated: the stale state is cleared and the user
 * is replaced onto the login page with the intended destination
 * preserved. While a valid session is mounted, a timer fires at the
 * token's own `exp` so an idle tab also redirects when the token
 * actually expires — this is a convenience layered on top of the
 * backend's authoritative validation, never a replacement for it.
 * No refresh or renewal of any kind happens here.
 */

import { ReactNode, useEffect } from "react";
import { usePathname, useRouter } from "next/navigation";
import { getToken, removeToken } from "@/lib/auth/storage";
import { buildLoginPath, getSessionState, msUntilExpiry } from "@/lib/auth/session";

/** setTimeout ceiling (~24.8 days) in milliseconds. */
const MAX_TIMEOUT_MS = 2_147_483_647;

export default function RequireSession({
  children,
}: {
  children: ReactNode;
}) {
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    const redirectToLogin = (reason?: string) => {
      removeToken();
      router.replace(buildLoginPath(pathname, reason));
    };

    const validate = () => {
      const token = getToken();
      const state = getSessionState(token);

      if (state === "absent") {
        router.replace(buildLoginPath(pathname));
        return null;
      }

      if (state !== "active") {
        // expired or malformed — clear the expired authentication state.
        redirectToLogin("expired");
        return null;
      }

      return token;
    };

    const token = validate();
    if (token === null) return;

    const delay = msUntilExpiry(token);
    let timer: number | undefined;
    if (delay !== null && delay <= MAX_TIMEOUT_MS) {
      timer = window.setTimeout(
        () => redirectToLogin("expired"),
        Math.max(0, delay),
      );
    }

    // A back/forward-cache restore does not remount this component, so
    // re-check the session when the browser brings the document back:
    // after logout the token is gone and the page must not keep
    // presenting an authenticated session.
    const handlePageShow = (event: PageTransitionEvent) => {
      if (!event.persisted) return;
      validate();
    };
    window.addEventListener("pageshow", handlePageShow);

    return () => {
      if (timer !== undefined) window.clearTimeout(timer);
      window.removeEventListener("pageshow", handlePageShow);
    };
  }, [router, pathname]);

  return <>{children}</>;
}
