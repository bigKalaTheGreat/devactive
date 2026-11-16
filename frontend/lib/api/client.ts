import { removeToken } from "../auth/storage";
import { buildLoginPath } from "../auth/session";

const API_BASE_URL =
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

type RequestOptions = RequestInit & {
  token?: string;
};

/** API failure carrying the HTTP status for auth handling. */
export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

/** Extract a readable message from an error response body. */
function responseMessage(
  status: number,
  bodyText: string,
): string {
  if (bodyText) {
    try {
      const parsed: unknown = JSON.parse(bodyText);

      if (
        typeof parsed === "object" &&
        parsed !== null &&
        "detail" in parsed
      ) {
        const detail = (parsed as { detail: unknown }).detail;

        if (typeof detail === "string" && detail.length > 0) {
          return detail;
        }

        if (Array.isArray(detail)) {
          const first = detail
            .map((item) =>
              typeof item === "object" && item !== null && "msg" in item
                ? String((item as { msg: unknown }).msg)
                : null,
            )
            .find((text) => text !== null);

          if (first) {
            return first;
          }
        }
      }
    } catch {
      return bodyText;
    }
  }

  return `API request failed: ${status}`;
}

export function isAuthError(
  error: unknown,
): error is ApiError {
  return error instanceof ApiError;
}

/**
 * The backend answered 401: the token is expired, malformed, or its
 * auth_version no longer matches. Treat the local session as dead —
 * clear it and move the user to login, preserving the destination.
 * Login itself is excluded: wrong credentials are a form error, not
 * a session-expiry event.
 */
function handleSessionRejection(endpoint: string): void {
  if (typeof window === "undefined") return;
  if (endpoint.startsWith("/auth/login")) return;

  removeToken();

  if (window.location.pathname.startsWith("/login")) return;

  window.location.replace(
    buildLoginPath(
      window.location.pathname + window.location.search,
      "expired",
    ),
  );
}

export async function apiClient<T>(
  endpoint: string,
  options: RequestOptions = {},
): Promise<T> {
  const { token, ...fetchOptions } = options;

  const response = await fetch(
    `${API_BASE_URL}${endpoint}`,
    {
      ...fetchOptions,
      headers: {
        "Content-Type": "application/json",
        ...(token
          ? {
              Authorization: `Bearer ${token}`,
            }
          : {}),
        ...fetchOptions.headers,
      },
    },
  );

  if (!response.ok) {
    const errorBody = await response.text();

    if (response.status === 401) {
      handleSessionRejection(endpoint);
    }

    throw new ApiError(
      response.status,
      responseMessage(response.status, errorBody),
    );
  }

  return response.json();
}
