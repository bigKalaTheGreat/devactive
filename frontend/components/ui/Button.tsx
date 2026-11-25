"use client";

import * as React from "react";

export type ButtonVariant = "primary" | "secondary" | "ghost" | "danger";
export type ButtonSize = "sm" | "md" | "lg";

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  loading?: boolean;
  error?: boolean;
  children?: React.ReactNode;
}

const variantClasses: Record<ButtonVariant, string> = {
  primary: "btn btn-primary",
  secondary: "btn btn-secondary",
  ghost: "btn btn-ghost",
  danger: "btn btn-danger",
};

const sizeClasses: Record<ButtonSize, string> = {
  sm: "btn-sm",
  md: "btn-md",
  lg: "btn-lg",
};

export function Button({
  className,
  variant = "primary",
  size = "md",
  loading = false,
  error = false,
  disabled,
  children,
  ...props
}: ButtonProps) {
  const isDangerVariant = variant === "danger";
  const effectiveError = error || isDangerVariant;

  return (
    <button
      type="button"
      disabled={loading || disabled}
      aria-busy={loading || undefined}
      aria-disabled={loading || disabled || undefined}
      className={[
        variantClasses[variant],
        sizeClasses[size],
        effectiveError ? "btn-danger" : "",
        className,
      ]
        .filter(Boolean)
        .join(" ")
        .trim()}
      {...props}
    >
      {loading ? (
        <>
          <span className="mr-2 h-4 w-4 animate-spin rounded-full border-2 border-current border-r-transparent" />
          {children}
        </>
      ) : (
        children
      )}
    </button>
  );
}

Button.displayName = "Button";
