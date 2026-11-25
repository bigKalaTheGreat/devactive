"use client";

import * as React from "react";
import { useSyncExternalStore } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { getToken } from "@/lib/auth/storage";
import LogoutButton from "@/components/auth/LogoutButton";

type Props = {
  children: React.ReactNode;
  sidebar?: React.ReactNode;
};

const NAV_ITEMS = [
  { href: "/", label: "Chat" },
  { href: "/console", label: "Console" },
  { href: "/analyze", label: "Analyzer" },
];

function readEmailFromToken(token: string): string | null {
  try {
    const payloadPart = token.split(".")[1];
    if (!payloadPart) return null;
    const padded =
      payloadPart + "=".repeat((4 - (payloadPart.length % 4)) % 4);
    const payload: unknown = JSON.parse(
      atob(padded.replace(/-/g, "+").replace(/_/g, "/")),
    );
    if (typeof payload !== "object" || payload === null) return null;
    const email = (payload as { email?: unknown }).email;
    return typeof email === "string" ? email : null;
  } catch {
    return null;
  }
}

const tokenStore = {
  getSnapshot: () => {
    if (typeof window === "undefined") {
      return null;
    }
    try {
      return getToken();
    } catch {
      return null;
    }
  },
  getServerSnapshot: () => null,
  subscribe: (onChange: () => void) => {
    if (typeof window === "undefined") {
      return () => {};
    }
    window.addEventListener("storage", onChange);
    return () => window.removeEventListener("storage", onChange);
  },
};

export function AppShell({ children, sidebar }: Props) {
  const pathname = usePathname();
  const token = useSyncExternalStore(
    tokenStore.subscribe,
    tokenStore.getSnapshot,
    tokenStore.getServerSnapshot,
  );
  const email = token ? readEmailFromToken(token) : null;

  const [mobileMenuOpen, setMobileMenuOpen] = React.useState(false);

  return (
    <div className="flex h-screen flex-col overflow-hidden">
      <header
        className="flex shrink-0 items-center justify-between border-b border-gray-200 bg-white px-4 py-2 sm:px-6"
      >
        <div className="flex items-center gap-4">
          <Link
            href="/"
            className="flex items-center gap-2 font-semibold text-gray-900"
          >
            <span className="text-lg">📋</span>
            <span className="tracking-tight">DevActive</span>
          </Link>
          <nav
            aria-label="Main"
            className="hidden md:flex items-center gap-6"
          >
            {NAV_ITEMS.map((item) => (
              <Link
                key={item.href}
                href={item.href}
                className={`text-sm font-medium transition-colors ${
                  pathname === item.href
                    ? "text-gray-900"
                    : "text-gray-500 hover:text-gray-900"
                }`}
              >
                {item.label}
              </Link>
            ))}
          </nav>
        </div>
        <div className="flex items-center gap-3">
          {email && (
            <span className="hidden md:inline-block truncate max-w-[14rem] text-sm text-gray-600">
              {email}
            </span>
          )}
          <LogoutButton
            className="hidden md:inline-flex rounded border border-gray-300 bg-white px-3 py-1.5 text-sm text-gray-900 transition hover:bg-gray-100"
          />
          <button
            type="button"
            onClick={() => setMobileMenuOpen((open) => !open)}
            className="md:hidden rounded p-2 text-gray-500 hover:bg-gray-100"
            aria-label="Open main menu"
            aria-expanded={mobileMenuOpen}
          >
            ☰
          </button>
        </div>
      </header>

      {mobileMenuOpen && (
        <div className="fixed inset-0 z-50 flex md:hidden">
          <div className="flex w-72 flex-col border-r border-gray-200 bg-white">
            <div className="p-4 flex items-center justify-between">
              <span className="font-semibold text-gray-900">Menu</span>
              <button
                type="button"
                onClick={() => setMobileMenuOpen(false)}
                className="rounded p-2 text-gray-500 hover:bg-gray-100"
                aria-label="Close menu"
              >
                ✕
              </button>
            </div>
            <nav className="p-4 space-y-2" aria-label="Mobile menu">
              {NAV_ITEMS.map((item) => (
                <Link
                  key={item.href}
                  href={item.href}
                  onClick={() => setMobileMenuOpen(false)}
                  className={`rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
                    pathname === item.href
                      ? "bg-gray-100 text-gray-900"
                      : "text-gray-600 hover:bg-gray-50"
                  }`}
                >
                  {item.label}
                </Link>
              ))}
            </nav>
          </div>
          <div
            className="flex-1 bg-black/30"
            onClick={() => setMobileMenuOpen(false)}
          />
        </div>
      )}

      <div className="flex flex-1 overflow-hidden">
        {sidebar && (
          <aside className="hidden md:flex w-72 shrink-0 flex-col border-r border-gray-200 bg-white px-4">
            {sidebar}
          </aside>
        )}
        <main className="flex-1 overflow-y-auto bg-gray-50">
          <div className="p-4 sm:p-6">{children}</div>
        </main>
      </div>
    </div>
  );
}
