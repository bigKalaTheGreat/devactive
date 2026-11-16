"use client";

import { useState } from "react";
import { logout } from "@/lib/auth/logout";

type Props = {
  /** Button classes supplied by the surrounding layout's button style. */
  className?: string;
};

const DEFAULT_CLASS =
  "w-full rounded-lg border border-gray-300 bg-white px-4 py-3 text-sm font-medium text-gray-900 transition hover:bg-gray-100";

/**
 * Logout control wired to the shared `logout()` mechanism.
 *
 * A successful logout hard-navigates away, so no success state is
 * ever shown. If clearing the token fails, the user stays on the page
 * and an alert reports the failure instead of faking a signed-out
 * result.
 */
export default function LogoutButton({ className = DEFAULT_CLASS }: Props) {
  const [pending, setPending] = useState(false);
  const [failed, setFailed] = useState(false);

  function handleClick() {
    if (pending) return;
    setFailed(false);
    setPending(true);
    try {
      logout();
    } catch {
      setPending(false);
      setFailed(true);
    }
  }

  return (
    <>
      <button
        type="button"
        onClick={handleClick}
        disabled={pending}
        className={className}
      >
        {pending ? "Logging out…" : "Logout"}
      </button>
      {failed && (
        <p role="alert" className="mt-2 text-xs font-medium text-red-600">
          Logout failed. Please try again.
        </p>
      )}
    </>
  );
}
