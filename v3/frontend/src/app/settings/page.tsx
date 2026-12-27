"use client";

import { useState } from "react";
import { FormError, inputClass } from "@/components/AuthCard";
import Navbar from "@/components/Navbar";
import { primaryButton } from "@/components/ui";
import { errorMessage, updateMe, type User } from "@/lib/api";
import { useAuth } from "@/lib/auth";

function ProfileForm({ user }: { user: User }) {
  const [name, setName] = useState(user.full_name ?? "");
  const [status, setStatus] = useState<"idle" | "saving" | "saved">("idle");
  const [error, setError] = useState("");

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setStatus("saving");
    setError("");
    try {
      await updateMe(name);
      setStatus("saved");
    } catch (err) {
      setError(errorMessage(err));
      setStatus("idle");
    }
  };

  return (
    <form onSubmit={handleSubmit} className="p-6 rounded-xl border border-zinc-800 bg-zinc-900/50 space-y-5">
      <h2 className="text-lg font-semibold text-white">Profile</h2>
      {error && <FormError>{error}</FormError>}
      <div>
        <label htmlFor="name" className="block text-sm font-medium text-zinc-300 mb-1.5">
          Name
        </label>
        <input
          id="name"
          required
          maxLength={200}
          autoComplete="name"
          value={name}
          onChange={(e) => {
            setName(e.target.value);
            setStatus("idle");
          }}
          className={inputClass}
        />
      </div>
      <p className="text-sm text-zinc-400">Email: {user.email}</p>
      <div className="flex items-center gap-4">
        <button type="submit" disabled={status === "saving"} className={primaryButton}>
          {status === "saving" ? "Saving..." : "Save"}
        </button>
        {status === "saved" && <p role="status" className="text-sm text-green-400">Saved.</p>}
      </div>
    </form>
  );
}

export default function SettingsPage() {
  const { user } = useAuth();
  return (
    <div className="min-h-screen">
      <Navbar />
      <main className="max-w-3xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-8">
        <h1 className="text-2xl font-bold text-white">Settings</h1>
        {user && <ProfileForm user={user} />}
      </main>
    </div>
  );
}
