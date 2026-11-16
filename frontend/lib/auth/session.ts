/**
 * Token-bound session helpers (frontend, UX layer).
 *
 * The backend JWT remains the single authoritative arbiter of session
 * validity: every protected request validates signature, `exp`, and the
 * user's `auth_version` before doing work. These helpers only mirror
 * the same `exp` claim client-side so navigation guards can recognize
 * an expired session without waiting for a request to fail. They never
 * verify signatures and never extend, renew, or rewrite a token.
 *
 * There is no refresh-token flow: a session lasts exactly as long as
 * the access token issued at login. A new login issues a new token.
 */

export type SessionState =
  /** No token stored. */
  | "absent"
  /** Token present but not a decodable JWT payload (treated as invalid). */
  | "invalid"
  /** Token decodable but `exp` is in the past. */
  | "expired"
  /** Token decodable and `exp` is in the future. */
  | "active";

/** Read the `exp` claim (epoch seconds) from a JWT payload. No signature check. */
export function readTokenExp(token: string | null): number | null {
  if (!token) return null;

  const parts = token.split(".");
  if (parts.length !== 3 || !parts[1]) return null;

  try {
    const base64Url = parts[1].replace(/-/g, "+").replace(/_/g, "/");
    const padded =
      base64Url + "=".repeat((4 - (base64Url.length % 4)) % 4);
    const payload: unknown = JSON.parse(atob(padded));

    if (typeof payload !== "object" || payload === null) return null;

    const exp = (payload as { exp?: unknown }).exp;
    if (typeof exp !== "number" || !Number.isFinite(exp)) return null;

    return exp;
  } catch {
    return null;
  }
}

/** Classify the stored token at a point in time. */
export function getSessionState(
  token: string | null,
  now: number = Date.now(),
): SessionState {
  if (!token) return "absent";

  const exp = readTokenExp(token);
  if (exp === null) return "invalid";

  // Same boundary as the backend: a token is valid while exp > now.
  return exp * 1000 > now ? "active" : "expired";
}

export function isSessionActive(
  token: string | null,
  now: number = Date.now(),
): boolean {
  return getSessionState(token, now) === "active";
}

/** Milliseconds until the token's `exp`; null when unreadable. */
export function msUntilExpiry(
  token: string | null,
  now: number = Date.now(),
): number | null {
  const exp = readTokenExp(token);
  if (exp === null) return null;
  return exp * 1000 - now;
}

/**
 * Sanitize a post-login destination to a same-origin path only.
 * Rejects absolute URLs, protocol-relative (`//host`) and
 * backslash tricks so login can never bounce elsewhere.
 */
export function safeNextPath(
  raw: string | null | undefined,
): string | null {
  if (!raw) return null;
  if (!raw.startsWith("/")) return null;
  if (raw.startsWith("//") || raw.startsWith("/\\")) return null;
  if (raw.includes("\\")) return null;
  return raw;
}

/**
 * Build the login URL preserving the destination the user was trying
 * to reach (and an optional reason notice shown by the login page).
 * Never place tokens in these parameters — paths only.
 */
export function buildLoginPath(
  nextPath?: string | null,
  reason?: string,
): string {
  const params = new URLSearchParams();
  const next = safeNextPath(nextPath);

  if (next) params.set("next", next);
  if (reason) params.set("reason", reason);

  const query = params.toString();
  return query ? `/login?${query}` : "/login";
}
