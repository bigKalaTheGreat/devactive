"use client";

import { ReactNode, useState } from "react";

import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "../ui/Card";
import { Input } from "../ui/Input";

export function AuthCard({
  title,
  subtitle,
  children,
}: {
  title: string;
  subtitle: string;
  children: ReactNode;
}) {
  return (
    <main className="flex min-h-screen items-center justify-center bg-gray-50 px-6">
      <Card className="w-full max-w-md rounded-2xl border border-gray-200 bg-white p-8 shadow-sm">
        <CardHeader className="mb-8">
          <CardTitle className="text-2xl font-semibold text-gray-900">
            {title}
          </CardTitle>

          <CardDescription className="mt-2 text-sm text-gray-500">
            {subtitle}
          </CardDescription>
        </CardHeader>

        <CardContent>{children}</CardContent>
      </Card>
    </main>
  );
}

export function FormError({ message }: { message: string }) {
  if (!message) {
    return null;
  }

  return (
    <Alert variant="destructive" className="px-3 py-2 text-sm">
      {message}
    </Alert>
  );
}

export function FormNotice({ message }: { message: string }) {
  if (!message) {
    return null;
  }

  return (
    <Alert variant="success" className="px-3 py-2 text-sm">
      {message}
    </Alert>
  );
}

export function SubmitButton({
  loading,
  loadingLabel,
  children,
  disabled = false,
}: {
  loading: boolean;
  loadingLabel: string;
  children: ReactNode;
  disabled?: boolean;
}) {
  return (
    <Button
      type="submit"
      variant="primary"
      size="lg"
      loading={loading}
      disabled={loading || disabled}
      className="w-full"
    >
      {loading ? loadingLabel : children}
    </Button>
  );
}

export const inputClassName =
  "w-full rounded-lg border border-gray-300 bg-white px-3 py-2.5 text-sm text-gray-900 outline-none placeholder:text-gray-500 focus:border-black focus:ring-2 focus:ring-gray-200 disabled:cursor-not-allowed disabled:bg-gray-100 disabled:text-gray-500 selection:bg-gray-300 selection:text-gray-900";

export const labelClassName =
  "mb-2 block text-sm font-medium text-gray-700";

export function PasswordInput({
  id,
  label,
  value,
  onChange,
  placeholder = "••••••••",
  autoComplete,
  required = true,
}: {
  id: string;
  label: string;
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  autoComplete?: string;
  required?: boolean;
}) {
  const [visible, setVisible] = useState(false);

  return (
    <div>
      <label htmlFor={id} className={labelClassName}>
        {label}
      </label>

      <div className="relative">
        <Input
          id={id}
          type={visible ? "text" : "password"}
          value={value}
          onChange={(event) => onChange(event.target.value)}
          required={required}
          autoComplete={autoComplete}
          className="pr-16"
          placeholder={placeholder}
        />

        <button
          type="button"
          onClick={() => setVisible((current) => !current)}
          aria-label={visible ? "Hide password" : "Show password"}
          aria-pressed={visible}
          className="absolute right-2 top-1/2 -translate-y-1/2 rounded px-2 py-1 text-xs font-medium text-gray-500 hover:text-gray-900"
        >
          {visible ? "Hide" : "Show"}
        </button>
      </div>
    </div>
  );
}
