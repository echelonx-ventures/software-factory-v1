"use client";

import { useState } from "react";
import AuthCard, { FormError, inputClass, submitClass } from "@/components/AuthCard";
import { useAuth } from "@/lib/auth";
import { confirmEmail, errorMessage, sendEmailCode } from "@/lib/api";

export default function ConfirmEmailPage() {
  const { user, loading } = useAuth();
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await action();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  if (loading || !user) return <AuthCard title="Confirm your email address">{null}</AuthCard>;
  if (!user.must_confirm_email) {
    return (
      <AuthCard title="Your email address is confirmed">
        <a href="/dashboard" className={`${submitClass} block text-center`}>
          Continue
        </a>
      </AuthCard>
    );
  }

  return (
    <AuthCard title="Confirm your email address">
      <form
        className="space-y-5"
        onSubmit={(e) => {
          e.preventDefault();
          run(async () => {
            await confirmEmail(code);
            window.location.assign("/dashboard");
          });
        }}
      >
        <p className="text-center text-zinc-300">
          Enter the 6-digit code we sent to <span className="text-white break-all">{user.email}</span>.
        </p>
        {error && <FormError>{error}</FormError>}
        {notice && (
          <p role="status" className="text-center text-sm text-green-400">
            {notice}
          </p>
        )}
        <div>
          <label htmlFor="code" className="block text-sm font-medium text-zinc-300 mb-1.5">
            Code
          </label>
          <input
            id="code"
            required
            autoFocus
            inputMode="numeric"
            autoComplete="one-time-code"
            maxLength={10}
            value={code}
            onChange={(e) => setCode(e.target.value)}
            className={`${inputClass} text-center text-xl tracking-widest`}
          />
        </div>
        <button type="submit" disabled={busy} className={submitClass}>
          {busy ? "One moment..." : "Confirm"}
        </button>
        <p className="text-center text-sm text-zinc-400">
          Nothing arrived? Look in your spam folder, or{" "}
          <button
            type="button"
            disabled={busy}
            className="text-sky-400 hover:text-sky-300"
            onClick={() =>
              run(async () => {
                await sendEmailCode();
                setNotice("We have sent a new code. Earlier codes no longer work.");
              })
            }
          >
            send a new code
          </button>
          .
        </p>
      </form>
    </AuthCard>
  );
}
