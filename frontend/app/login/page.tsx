"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { getMe, login } from "../../lib/auth/auth";
import { ApiError } from "../../lib/api/client";
import { removeToken, saveToken } from "../../lib/auth/storage";
import { safeNextPath } from "../../lib/auth/session";
import {
  AuthCard,
  FormError,
  PasswordInput,
  SubmitButton,
  inputClassName,
  labelClassName,
} from "../../components/auth/AuthCard";

function readReason(): string {
  try {
    const value = new URLSearchParams(window.location.search).get(
      "reason",
    );

    if (value === "unverified" || value === "expired") {
      return value;
    }
  } catch {
    // Search params unavailable; continue without the notice.
  }

  return "";
}

export default function LoginPage() {
  const router = useRouter();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");

  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    // One-shot read of the external URL on mount (no render cascade).
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setReason(readReason());
  }, []);

  async function handleSubmit(
    event: FormEvent<HTMLFormElement>,
  ) {
    event.preventDefault();

    if (loading) {
      return;
    }

    setError("");
    setLoading(true);

    try {
      const response = await login(email, password);

      saveToken(response.access_token);

      // Do not treat an unverified account as fully authenticated:
      // verified access is confirmed before entering the workspace.
      try {
        await getMe(response.access_token);
      } catch (probeError) {
        if (
          probeError instanceof ApiError &&
          probeError.status === 403
        ) {
          removeToken();
          router.push(
            `/verify?email=${encodeURIComponent(email.trim())}`,
          );
          return;
        }

        throw probeError;
      }

      // Return to the protected page the session guard bounced from.
      // safeNextPath keeps this a same-origin path — never a token.
      const next = safeNextPath(
        new URLSearchParams(window.location.search).get("next"),
      );
      router.push(next ?? "/");
    } catch (error) {
      if (
        error instanceof ApiError &&
        (error.status === 401 || error.status === 403)
      ) {
        removeToken();
      }

      setError(
        error instanceof Error
          ? error.message
          : "Login failed",
      );
    } finally {
      setLoading(false);
    }
  }

  return (
    <AuthCard
      title="Welcome back"
      subtitle="Sign in to Devactive"
    >
      {reason === "unverified" && (
        <div
          role="status"
          className="mb-5 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800"
        >
          Your email is not verified yet. Verify it to access your
          workspace, or{" "}
          <Link href="/verify" className="font-medium underline">
            request a new link
          </Link>
          .
        </div>
      )}

      {reason === "expired" && (
        <div
          role="status"
          className="mb-5 rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800"
        >
          Your session expired. Please sign in again.
        </div>
      )}

      <form onSubmit={handleSubmit} className="space-y-5">
        <div>
          <label htmlFor="email" className={labelClassName}>
            Email
          </label>

          <input
            id="email"
            type="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            required
            autoComplete="email"
            className={inputClassName}
            placeholder="you@example.com"
          />
        </div>

        <PasswordInput
          id="password"
          label="Password"
          value={password}
          onChange={setPassword}
          autoComplete="current-password"
        />

        <FormError message={error} />

        <SubmitButton loading={loading} loadingLabel="Signing in...">
          Sign in
        </SubmitButton>
      </form>

      <div className="mt-6 space-y-2 text-center text-sm text-gray-500">
        <p>
          <Link
            href="/forgot-password"
            className="font-medium text-gray-900 underline"
          >
            Forgot your password?
          </Link>
        </p>

        <p>
          New here?{" "}
          <Link
            href="/register"
            className="font-medium text-gray-900 underline"
          >
            Create an account
          </Link>
        </p>
      </div>
    </AuthCard>
  );
}
