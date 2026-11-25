"use client";

import Link from "next/link";
import { FormEvent, useState } from "react";
import { useRouter } from "next/navigation";

import { register } from "../../lib/auth/auth";
import { PasswordInput } from "../../components/auth/AuthCard";
import { AuthForm, AuthSubmitButton } from "../../components/auth/AuthForm";
import { Input } from "../../components/ui/Input";

export default function RegisterPage() {
  const router = useRouter();

  const [email, setEmail] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");

  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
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

    if (password.length < 8) {
      setError("Password must be at least 8 characters.");
      return;
    }

    setLoading(true);

    try {
      const response = await register(
        email.trim(),
        username.trim(),
        password,
      );

      setNotice(
        response.message ||
          "Check your inbox for a verification email.",
      );
      setPassword("");
    } catch (error) {
      setError(
        error instanceof Error
          ? error.message
          : "Registration failed",
      );
    } finally {
      setLoading(false);
    }
  }

  function passwordStrength(value: string): {
    score: number;
    label: string;
  } {
    let score = 0;
    if (value.length >= 8) score += 1;
    if (/[a-z]/.test(value) && /[A-Z]/.test(value)) score += 1;
    if (/[0-9]/.test(value)) score += 1;
    if (/[^A-Za-z0-9]/.test(value)) score += 1;

    const labels = ["Too weak", "Weak", "Fair", "Good", "Strong"];
    return { score, label: labels[Math.min(score, 4)] };
  }

  const strength = passwordStrength(password);

  return (
    <AuthForm
      title="Create your account"
      subtitle="Sign up to Devactive"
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

        <div>
          <Input
            id="username"
            label="Username"
            type="text"
            value={username}
            onChange={(event) => setUsername(event.target.value)}
            required
            autoComplete="username"
            placeholder="yourname"
          />
        </div>

        <PasswordInput
          id="password"
          label="Password"
          value={password}
          onChange={setPassword}
          autoComplete="new-password"
        />

        <div className="mt-1 flex w-full">
          <span
            className={`h-1.5 flex-1 rounded-full overflow-hidden ${
              password.length > 0 ? "" : "opacity-0"
            }`}
          >
            <span
              className={`h-full ${
                strength.score <= 1
                  ? "bg-red-500"
                  : strength.score <= 2
                    ? "bg-amber-500"
                    : strength.score <= 3
                      ? "bg-yellow-400"
                      : strength.score <= 4
                        ? "bg-green-400"
                        : "bg-green-600"
              } transition-all duration-300`}
              style={{ width: `${Math.min((strength.score / 4) * 100, 100)}%` }}
            />
          </span>
          <span className="ml-2 text-xs font-medium text-gray-500">
            {strength.label}
          </span>
        </div>

        <AuthSubmitButton loading={loading} loadingLabel="Creating account...">
          Create account
        </AuthSubmitButton>
      </form>

      <div className="mt-6 text-center text-sm text-gray-500">
        Already have an account?{" "}
        <Link
          href="/login"
          className="font-medium text-gray-900 underline"
        >
          Sign in
        </Link>
      </div>

      {notice && (
        <p className="mt-3 text-center text-sm text-gray-500">
          <button
            type="button"
            onClick={() => router.push("/login")}
            className="font-medium text-gray-900 underline"
          >
            Back to sign in
          </button>
        </p>
      )}
    </AuthForm>
  );
}
