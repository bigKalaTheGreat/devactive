import { apiClient } from "../api/client";

export type LoginResponse = {
  access_token: string;
  token_type: string;
};

export type MessageResponse = {
  message: string;
};

export type CurrentUser = {
  id: number;
  email: string;
  username: string;
  is_vip: boolean;
  user_class: string;
};

export async function login(
  email: string,
  password: string,
): Promise<LoginResponse> {
  const body = new URLSearchParams();

  body.append("username", email);
  body.append("password", password);

  return apiClient<LoginResponse>("/auth/login", {
    method: "POST",
    headers: {
      "Content-Type": "application/x-www-form-urlencoded",
    },
    body: body.toString(),
  });
}

export async function register(
  email: string,
  username: string,
  password: string,
): Promise<MessageResponse> {
  return apiClient<MessageResponse>("/auth/register", {
    method: "POST",
    body: JSON.stringify({ email, username, password }),
  });
}

export async function verifyEmail(
  token: string,
): Promise<MessageResponse> {
  return apiClient<MessageResponse>("/auth/verify", {
    method: "POST",
    body: JSON.stringify({ token }),
  });
}

export async function resendVerification(
  email: string,
): Promise<MessageResponse> {
  return apiClient<MessageResponse>("/auth/resend-verification", {
    method: "POST",
    body: JSON.stringify({ email }),
  });
}

export async function forgotPassword(
  email: string,
): Promise<MessageResponse> {
  return apiClient<MessageResponse>("/auth/forgot-password", {
    method: "POST",
    body: JSON.stringify({ email }),
  });
}

export async function resetPassword(
  token: string,
  newPassword: string,
): Promise<MessageResponse> {
  return apiClient<MessageResponse>("/auth/reset-password", {
    method: "POST",
    body: JSON.stringify({ token, new_password: newPassword }),
  });
}

export async function getMe(
  token: string,
): Promise<CurrentUser> {
  return apiClient<CurrentUser>("/users/me", {
    method: "GET",
    token,
  });
}

/**
 * Read a one-time token from the URL fragment (for example
 * `/verify#token=...`). Returns null when absent. Never logs the token.
 */
export function readFragmentToken(
  key = "token",
): string | null {
  if (typeof window === "undefined") {
    return null;
  }

  const hash = window.location.hash;

  if (!hash || hash.length < 2) {
    return null;
  }

  const params = new URLSearchParams(hash.slice(1));
  const value = params.get(key);

  return value && value.length > 0 ? value : null;
}

/** Remove the URL fragment so the token leaves the visible URL/history. */
export function clearFragment(): void {
  if (typeof window === "undefined") {
    return;
  }

  window.history.replaceState(
    null,
    "",
    window.location.pathname + window.location.search,
  );
}
