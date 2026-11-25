"use client";

import * as React from "react";

export interface InputProps
  extends React.InputHTMLAttributes<HTMLInputElement> {
  label?: string;
  error?: boolean;
  required?: boolean;
}

export function Input({
  className,
  label,
  error = false,
  required = false,
  id,
  ...props
}: InputProps) {
  const inputId = id || label?.toLowerCase().replace(/\s+/g, "-");

  return (
    <div className="w-full">
      {label && (
        <label
          htmlFor={inputId}
          className="mb-1 block text-sm font-medium text-gray-700"
        >
          {label}
          {required && <span className="ml-1 text-red-500">*</span>}
        </label>
      )}

      <input
        id={inputId}
        required={required}
        className={[
          "input",
          error && "input.error",
          className,
        ]
          .filter(Boolean)
          .join(" ")
          .trim()}
        {...props}
      />
    </div>
  );
}

Input.displayName = "Input";
