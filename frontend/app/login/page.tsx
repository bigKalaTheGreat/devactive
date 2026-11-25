"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";
import { useRouter } from "next/navigation";

import { getMe, login } from "../../lib/auth/auth";
import { ApiError } from "../../lib/api/client";
import { removeToken, saveToken } from "../../lib/auth/storage";
import { safeNextPath } from "../../lib/auth/session";
import { PasswordInput } from "../../components/auth/AuthCard";
import { AuthForm, AuthSubmitButton } from "../../components/auth/AuthForm";
import OceanBackground from "../../components/auth/OceanBackground";
import { Alert } from "../../components/ui/Alert";
import { Input } from "../../components/ui/Input";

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
    <main className="relative min-h-screen flex items-center justify-center px-6 overflow-hidden">
      <OceanBackground />

      <div className="relative z-10 flex items-center justify-center w-full pt-10">
        <AuthForm
          title="Welcome back"
          subtitle="Sign in to Devactive"
          error={error || undefined}
          className="max-w-[448px] w-full"
        >
          {reason === "unverified" && (
            <Alert variant="warning" className="text-sm">
              Your email is not verified yet. Verify it to access your
              workspace, or{" "}
              <Link href="/verify" className="font-medium underline">
                request a new link
              </Link>
              .
            </Alert>
          )}

          {reason === "expired" && (
            <Alert variant="warning" className="text-sm">
              Your session expired. Please sign in again.
            </Alert>
          )}

          <form onSubmit={handleSubmit} className="space-y-5">
            <div>
              <Input
                id="email"
                label="Email"
                type="email"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                required
                autoComplete="email"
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

            <AuthSubmitButton loading={loading} loadingLabel="Signing in...">
              Sign in
            </AuthSubmitButton>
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
        </AuthForm>
      </div>
    </main>
  );
}
