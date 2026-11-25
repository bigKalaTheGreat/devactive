"use client";

import * as React from "react";

export type AlertVariant = "default" | "destructive" | "info" | "success" | "warning";

export interface AlertProps extends React.HTMLAttributes<HTMLDivElement> {
  variant?: AlertVariant;
  children?: React.ReactNode;
}

const variantClasses: Record<AlertVariant, string> = {
  default: "alert alert-default",
  destructive: "alert alert-destructive",
  info: "alert alert-info",
  success: "alert alert-success",
  warning: "alert alert-warning",
};

export function Alert({
  className,
  variant = "default",
  children,
  ...props
}: AlertProps) {
  return (
    <div
      role="alert"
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
    </div>
  );
}

Alert.displayName = "Alert";
