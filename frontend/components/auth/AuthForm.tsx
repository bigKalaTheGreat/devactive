"use client";

import * as React from "react";

import { Alert } from "../ui/Alert";
import { Button } from "../ui/Button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "../ui/Card";

export interface AuthFormProps {
  title: string;
  subtitle: string;
  children: React.ReactNode;
  error?: string;
  notice?: string;
  submit?: React.ReactNode;
  footer?: React.ReactNode;
  className?: string;
}

export function AuthForm({
  title,
  subtitle,
  children,
  error,
  notice,
  submit,
  footer,
  className,
}: AuthFormProps) {
  return (
    <Card className={["bg-white", "max-w-md mx-auto", className].filter(Boolean).join(" ").trim()}>
      <CardHeader className="mb-6">
        <CardTitle className="text-2xl font-semibold text-gray-900">
          {title}
        </CardTitle>
        <CardDescription className="mt-2 text-sm text-gray-500">
          {subtitle}
        </CardDescription>
      </CardHeader>

      <CardContent className="space-y-4">
        {error && (
          <Alert variant="destructive" className="text-sm">
            {error}
          </Alert>
        )}
        {notice && (
          <Alert variant="success" className="text-sm">{notice}</Alert>
        )}
        {children}
      </CardContent>

      {submit && <div className="mt-6">{submit}</div>}

      {footer && (
        <div className="mt-6 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 text-sm text-gray-500">
          {footer}
        </div>
      )}
    </Card>
  );
}

export interface AuthSubmitButtonProps {
  loading?: boolean;
  disabled?: boolean;
  loadingLabel?: string;
  children?: React.ReactNode;
  className?: string;
}

export function AuthSubmitButton({
  loading = false,
  disabled = false,
  loadingLabel,
  children,
  className,
}: AuthSubmitButtonProps) {
  return (
    <Button
      type="submit"
      variant="primary"
      size="lg"
      loading={loading}
      disabled={loading || disabled}
      className={["w-full", className].filter(Boolean).join(" ").trim()}
    >
      {loading ? (loadingLabel ?? children) : children}
    </Button>
  );
}
