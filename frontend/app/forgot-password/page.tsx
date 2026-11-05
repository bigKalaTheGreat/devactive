"use client";

import Link from "next/link";
import { FormEvent, useState } from "react";

import { forgotPassword } from "../../lib/auth/auth";
import {
  AuthCard,
  FormError,
  SubmitButton,
  inputClassName,
  labelClassName,
} from "../../components/auth/AuthCard";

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
    <AuthCard
      title="Reset your password"
      subtitle="Enter your account email to receive a reset link."
    >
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

        <FormError message={error} />

        {notice && (
          <div
            role="status"
            className="rounded-lg bg-green-50 px-3 py-2 text-sm text-green-700"
          >
            {notice}
          </div>
        )}

        <SubmitButton loading={loading} loadingLabel="Sending...">
          Send reset link
        </SubmitButton>
      </form>

      <p className="mt-6 text-center text-sm text-gray-500">
        <Link
          href="/login"
          className="font-medium text-gray-900 underline"
        >
          Back to sign in
        </Link>
      </p>
    </AuthCard>
  );
}
