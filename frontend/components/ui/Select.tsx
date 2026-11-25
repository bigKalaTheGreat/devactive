"use client";

import * as React from "react";

export interface SelectProps
  extends React.SelectHTMLAttributes<HTMLSelectElement> {
  label?: string;
  error?: boolean;
  required?: boolean;
}

export function Select({
  className,
  label,
  error = false,
  required = false,
  id,
  children,
  ...props
}: SelectProps) {
  const selectId = id || label?.toLowerCase().replace(/\s+/g, "-");

  return (
    <div className="w-full">
      {label && (
        <label
          htmlFor={selectId}
          className="mb-1 block text-sm font-medium text-gray-700"
        >
          {label}
          {required && <span className="ml-1 text-red-500">*</span>}
        </label>
      )}

      <select
        id={selectId}
        required={required}
        className={[
          "select",
          error && "input.error",
          className,
        ]
          .filter(Boolean)
          .join(" ")
          .trim()}
        {...props}
      >
        {children}
      </select>
    </div>
  );
}

Select.displayName = "Select";
