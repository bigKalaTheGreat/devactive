"use client";

import Link from "next/link";
import { FormEvent, useEffect, useRef, useState } from "react";

import {
  clearFragment,
  readFragmentToken,
  resetPassword,
} from "../../lib/auth/auth";
import { removeToken } from "../../lib/auth/storage";
import { PasswordInput } from "../../components/auth/AuthCard";
import { AuthForm, AuthSubmitButton } from "../../components/auth/AuthForm";
import { Alert } from "../../components/ui/Alert";

export default function ResetPasswordPage() {
  const tokenReadRef = useRef(false);
  const [tokenState, setTokenState] = useState<{
    token: string | null;
    ready: boolean;
  }>({ token: null, ready: false });
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");

  const [error, setError] = useState("");
  const [success, setSuccess] = useState(false);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    // Prevent React Strict Mode from consuming the URL fragment twice.
    if (tokenReadRef.current) {
      return;
    }

    tokenReadRef.current = true;

    const value = readFragmentToken();

    // Remove the token from the visible URL after reading it.
    clearFragment();

    // eslint-disable-next-line react-hooks/set-state-in-effect
    setTokenState({ token: value, ready: true });
  }, []);

  const token = tokenState.token;
  const tokenReady = tokenState.ready;
  const missingToken =
    tokenReady && !token && !success
      ? "This page needs a reset link. Request a new one below."
      : "";

  async function handleSubmit(
    event: FormEvent<HTMLFormElement>,
  ) {
    event.preventDefault();

    if (loading || !token) {
      return;
    }

    setError("");

    if (newPassword.length < 8) {
      setError("Password must be at least 8 characters.");
      return;
    }

    if (newPassword !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }

    setLoading(true);

    try {
      await resetPassword(token, newPassword);

      // Any stored session belonged to the old password: drop it so the
      // app cannot keep treating an invalidated JWT as authenticated.
      try {
        removeToken();
      } catch {
        // Storage may be unavailable; login will overwrite it anyway.
      }

      setSuccess(true);
      setNewPassword("");
      setConfirmPassword("");
    } catch (error) {
      setError(
        error instanceof Error
          ? error.message
          : "Password reset failed",
      );
    } finally {
      setLoading(false);
    }
  }

  return (
    <AuthForm
      title="Choose a new password"
      subtitle="Pick a new password for your account."
      error={error || undefined}
    >
      {!tokenReady && (
        <p role="status" className="text-sm text-gray-500">
          Loading reset link...
        </p>
      )}

      {tokenReady && success && (
        <div className="space-y-4">
          <Alert variant="success" className="text-sm">
            Your password has been reset. Please sign in again.
          </Alert>

          <Link
            href="/login"
            className="block w-full rounded-lg bg-black px-4 py-3 text-center text-sm font-medium text-white transition hover:bg-gray-800"
          >
            Sign in
          </Link>
        </div>
      )}

      {tokenReady && !success && (
        <form onSubmit={handleSubmit} className="space-y-5">
          <PasswordInput
            id="new-password"
            label="New password"
            value={newPassword}
            onChange={setNewPassword}
            autoComplete="new-password"
          />

          <PasswordInput
            id="confirm-password"
            label="Confirm new password"
            value={confirmPassword}
            onChange={setConfirmPassword}
            autoComplete="new-password"
          />

          {missingToken && (
            <Alert variant="destructive" className="text-sm">
              {missingToken}
            </Alert>
          )}

          <AuthSubmitButton
            loading={loading}
            loadingLabel="Resetting..."
            disabled={!token}
          >
            Reset password
          </AuthSubmitButton>
        </form>
      )}

      <p className="mt-6 text-center text-sm text-gray-500">
        <Link
          href="/forgot-password"
          className="font-medium text-gray-900 underline"
        >
          Request a new reset link
        </Link>
      </p>
    </AuthForm>
  );
}
