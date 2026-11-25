"use client";

import Link from "next/link";
import { FormEvent, useEffect, useState } from "react";

import {
  clearFragment,
  readFragmentToken,
  resendVerification,
  verifyEmail,
} from "../../lib/auth/auth";
import { AuthForm, AuthSubmitButton } from "../../components/auth/AuthForm";
import { Alert } from "../../components/ui/Alert";
import { Input } from "../../components/ui/Input";

type VerifyState =
  | "waiting"
  | "verifying"
  | "success"
  | "failed";

const RESEND_COOLDOWN_SECONDS = 60;

function readEmailPrefill(): string {
  try {
    return new URLSearchParams(window.location.search).get("email") ?? "";
  } catch {
    return "";
  }
}

export default function VerifyPage() {
  const [state, setState] = useState<VerifyState>("waiting");
  const [error, setError] = useState("");
  const [resendEmail, setResendEmail] = useState("");
  const [resendMessage, setResendMessage] = useState("");
  const [resendError, setResendError] = useState("");
  const [resendLoading, setResendLoading] = useState(false);
  const [cooldown, setCooldown] = useState(0);

  useEffect(() => {
    // One-shot read of the external URL on mount (no render cascade).
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setResendEmail(readEmailPrefill());
  }, []);

  useEffect(() => {
    if (cooldown <= 0) {
      return;
    }

    const timer = window.setTimeout(() => {
      setCooldown((current) => current - 1);
    }, 1000);

    return () => window.clearTimeout(timer);
  }, [cooldown]);

  useEffect(() => {
    async function run() {
      const token = readFragmentToken();

      // Strip the fragment immediately so the token leaves the URL/history.
      clearFragment();

      if (!token) {
        return;
      }

      setState("verifying");
      setError("");

      try {
        await verifyEmail(token);
        setState("success");
      } catch (error) {
        setState("failed");
        setError(
          error instanceof Error
            ? error.message
            : "Verification failed",
        );
      }
    }

    run();
  }, []);

  async function handleResend(
    event: FormEvent<HTMLFormElement>,
  ) {
    event.preventDefault();

    if (resendLoading || cooldown > 0) {
      return;
    }

    setResendError("");
    setResendMessage("");
    setResendLoading(true);

    try {
      const response = await resendVerification(resendEmail.trim());

      setResendMessage(
        response.message ||
          "If this address is registered, a verification email has been sent.",
      );
      setCooldown(RESEND_COOLDOWN_SECONDS);
    } catch (error) {
      setResendError(
        error instanceof Error
          ? error.message
          : "Could not resend the verification email",
      );
    } finally {
      setResendLoading(false);
    }
  }

  return (
    <AuthForm
      title="Verify your email"
      subtitle="Confirm your address to unlock your Devactive workspace."
      error={state === "failed" ? error : undefined}
    >
      {state === "verifying" && (
        <p role="status" className="text-sm text-gray-500">
          Verifying your email...
        </p>
      )}

      {state === "success" && (
        <div className="space-y-4">
          <Alert variant="success" className="text-sm">
            Your email is verified. You can now sign in.
          </Alert>

          <Link
            href="/login"
            className="block w-full rounded-lg bg-black px-4 py-3 text-center text-sm font-medium text-white transition hover:bg-gray-800"
          >
            Sign in
          </Link>
        </div>
      )}

      {state === "failed" && (
        <div className="space-y-4">
          <p className="text-sm text-gray-500">
            The link may have expired or already been used. Request a new
            one below.
          </p>
        </div>
      )}

      {state !== "success" && (
        <form onSubmit={handleResend} className="mt-6 space-y-4">
          <div>
            <Input
              id="resend-email"
              label="Email for a new verification link"
              type="email"
              value={resendEmail}
              onChange={(event) => setResendEmail(event.target.value)}
              required
              autoComplete="email"
              placeholder="you@example.com"
            />
          </div>

          {resendError && (
            <Alert variant="destructive" className="text-sm">
              {resendError}
            </Alert>
          )}

          {resendMessage && (
            <Alert variant="success" className="text-sm">
              {resendMessage}
            </Alert>
          )}

          <AuthSubmitButton
            loading={resendLoading}
            loadingLabel="Sending..."
            disabled={cooldown > 0}
          >
            {cooldown > 0
              ? `Wait ${cooldown}s to resend`
              : "Resend verification email"}
          </AuthSubmitButton>
        </form>
      )}

      <p className="mt-6 text-center text-sm text-gray-500">
        <Link
          href="/login"
          className="font-medium text-gray-900 underline"
        >
          Back to sign in
        </Link>
      </p>
    </AuthForm>
  );
}
