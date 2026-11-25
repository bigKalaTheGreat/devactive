"use client";

import Link from "next/link";
import { FormEvent, useState } from "react";

import { forgotPassword } from "../../lib/auth/auth";
import { AuthForm, AuthSubmitButton } from "../../components/auth/AuthForm";
import { Input } from "../../components/ui/Input";

export default function ForgotPasswordPage() {
  const [email, setEmail] = useState("");

  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function handleSubmit(
    event: FormEvent<HTMLFormElement>,
  ) {
    event.preventDefault();

    if (loading) {
      return;
    }

    setError("");
    setNotice("");
    setLoading(true);

    try {
      const response = await forgotPassword(email.trim());

      setNotice(
        response.message ||
          "If this address is registered, a reset link has been sent.",
      );
    } catch (error) {
      setError(
        error instanceof Error
          ? error.message
          : "Could not send the reset email",
      );
    } finally {
      setLoading(false);
    }
  }

  return (
    <AuthForm
      title="Reset your password"
      subtitle="Enter your account email to receive a reset link."
      error={error || undefined}
      notice={notice || undefined}
    >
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

        <AuthSubmitButton loading={loading} loadingLabel="Sending...">
          Send reset link
        </AuthSubmitButton>
      </form>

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
