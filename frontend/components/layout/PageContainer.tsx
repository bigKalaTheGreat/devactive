"use client";

import * as React from "react";

export interface PageContainerProps {
  title?: string;
  description?: string;
  actions?: React.ReactNode;
  children?: React.ReactNode;
  className?: string;
}

export function PageContainer({
  title,
  description,
  actions,
  children,
  className,
}: PageContainerProps) {
  return (
    <section
      className={[
        "mx-auto max-w-4xl px-4 py-8 sm:px-6",
        className,
      ]
        .filter(Boolean)
        .join(" ")
        .trim()}
    >
      {title || description || actions ? (
        <header
          className="mb-6 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3"
        >
          <div>
            {title && (
              <h1 className="text-xl font-semibold text-gray-900">
                {title}
              </h1>
            )}
            {description && (
              <p className="mt-1 text-sm text-gray-500">{description}</p>
            )}
          </div>
          {actions && (
            <div className="flex items-center gap-2">{actions}</div>
          )}
        </header>
      ) : null}
      {children}
    </section>
  );
}
