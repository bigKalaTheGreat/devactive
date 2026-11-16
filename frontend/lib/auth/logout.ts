/**
 * User-initiated logout — the single client-side logout path.
 *
 * The backend JWT is stateless: there is no server-side session or
 * refresh token to revoke, and no `/auth/logout` endpoint exists.
 * Logout is therefore the client-side counterpart of login, built on
 * the same primitives the 401 handler (`lib/api/client.ts`) and the
 * session guard (`components/auth/RequireSession.tsx`) already use:
 *
 * 1. Remove the stored access token. If storage fails, the error
 *    propagates so the caller can report the failure honestly instead
 *    of pretending the user was signed out.
 * 2. Hard-navigate to the login page. A full document navigation
 *    destroys every in-memory session state (React contexts, module
 *    caches) and replaces this history entry, so browser back cannot
 *    restore an authenticated document.
 *
 * Only the authentication token is removed. Conversations, projects,
 * and other persistent user data are never touched, and no token is
 * ever placed in a URL or log.
 */
import { removeToken } from "./storage";

export const LOGOUT_REDIRECT_PATH = "/login";

export function logout(): void {
  removeToken();
  window.location.replace(LOGOUT_REDIRECT_PATH);
}
