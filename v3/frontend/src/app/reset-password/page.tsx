"use client";

import { useState } from "react";
import AuthCard, { FormError, inputClass, submitClass } from "@/components/AuthCard";
import { ApiError, errorMessage, resetPassword } from "@/lib/api";
import { passwordSchema } from "@/lib/password";
import { useSite } from "@/lib/site";

export default function ResetPasswordPage() {
  const { password_min_length } = useSite();
  const [password, setPassword] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);
  const [error, setError] = useState("");

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const check = passwordSchema(password_min_length).safeParse(password);
    if (!check.success) {
      setError(check.error.issues.map((issue) => issue.message).join(". "));
      return;
    }
    if (password !== confirmation) {
      setError("Passwords don't match");
      return;
    }
    setBusy(true);
    setError("");
    try {
      // The token is after '#', so it never reaches server logs
      await resetPassword(window.location.hash.slice(1), password);
      setDone(true);
    } catch (err) {
      const violations = err instanceof ApiError ? err.violations : [];
      setError(violations.length ? violations.join(". ") : errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthCard title="Choose a new password">
      {done ? (
        <p role="status" className="text-center text-zinc-300">
          Your password has been changed. You can now sign in with it.
        </p>
      ) : (
        <form onSubmit={handleSubmit} className="space-y-5">
          {error && <FormError>{error}</FormError>}
          <div>
            <label htmlFor="password" className="block text-sm font-medium text-zinc-300 mb-1.5">
              New password
            </label>
            <input
              id="password"
              type="password"
              autoComplete="new-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder={`At least ${password_min_length} characters`}
              className={inputClass}
            />
          </div>
          <div>
            <label htmlFor="confirmation" className="block text-sm font-medium text-zinc-300 mb-1.5">
              Confirm new password
            </label>
            <input
              id="confirmation"
              type="password"
              autoComplete="new-password"
              required
              value={confirmation}
              onChange={(e) => setConfirmation(e.target.value)}
              className={inputClass}
            />
          </div>
          <button type="submit" disabled={busy} className={submitClass}>
            {busy ? "Saving..." : "Change password"}
          </button>
        </form>
      )}
    </AuthCard>
  );
}
