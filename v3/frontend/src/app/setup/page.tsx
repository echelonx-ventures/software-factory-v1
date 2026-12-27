"use client";

import { useState } from "react";
import AuthCard, { FormError, inputClass, submitClass } from "@/components/AuthCard";
import { completeSetup, errorMessage } from "@/lib/api";
import { useSite } from "@/lib/site";

export default function SetupPage() {
  const { setup_required } = useSite();
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await completeSetup(code);
      window.location.assign("/admin/providers");
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  };

  if (!setup_required) {
    return (
      <AuthCard title="Setup is complete">
        <p className="text-center text-zinc-300">This website already has an administrator.</p>
      </AuthCard>
    );
  }

  return (
    <AuthCard title="Set up this website">
      <form onSubmit={handleSubmit} className="space-y-5">
        <p className="text-zinc-400">
          Enter the setup code to become the administrator. It was shown when the server was
          installed, and is saved as SETUP_CODE in the server&apos;s .env file.
        </p>
        {error && <FormError>{error}</FormError>}
        <div>
          <label htmlFor="code" className="block text-sm font-medium text-zinc-300 mb-1.5">
            Setup code
          </label>
          <input
            id="code"
            required
            autoComplete="off"
            value={code}
            onChange={(e) => setCode(e.target.value)}
            className={inputClass}
          />
        </div>
        <button type="submit" disabled={busy} className={submitClass}>
          {busy ? "Checking..." : "Continue"}
        </button>
      </form>
    </AuthCard>
  );
}
