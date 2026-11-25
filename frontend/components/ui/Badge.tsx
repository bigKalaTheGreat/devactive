"use client";

import * as React from "react";

export type BadgeVariant =
  | "default"
  | "primary"
  | "secondary"
  | "danger"
  | "success"
  | "warning"
  | "outline";

export interface BadgeProps
  extends React.HTMLAttributes<HTMLSpanElement> {
  variant?: BadgeVariant;
  children?: React.ReactNode;
}

const variantClasses: Record<BadgeVariant, string> = {
  default: "badge bg-muted text-muted-foreground",
  primary: "badge badge-primary",
  secondary: "badge badge-secondary",
  danger: "badge badge-danger",
  success: "badge badge-success",
  warning: "badge badge-warning",
  outline: "badge badge-outline",
};

export function Badge({
  className,
  variant = "default",
  children,
  ...props
}: BadgeProps) {
  return (
    <span
      className={[
        variantClasses[variant],
        className,
      ]
        .filter(Boolean)
        .join(" ")
        .trim()}
      {...props}
    >
      {children}
    </span>
  );
}

Badge.displayName = "Badge";
