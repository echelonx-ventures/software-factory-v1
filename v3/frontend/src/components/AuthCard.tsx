"use client";

import Link from "next/link";
import { useSite } from "@/lib/site";

export const inputClass =
  "w-full px-4 py-3 rounded-xl bg-zinc-900 border border-zinc-800 text-white placeholder:text-zinc-600 focus:outline-none focus:ring-2 focus:ring-sky-500/50 focus:border-sky-500 transition-all";

export const submitClass =
  "w-full py-3 rounded-xl bg-gradient-to-r from-sky-500 to-blue-600 text-white font-semibold hover:from-sky-400 hover:to-blue-500 transition-all disabled:opacity-50 disabled:cursor-not-allowed";

export function FormError({ children }: { children: string }) {
  return (
    <div role="alert" className="p-3 rounded-lg bg-red-500/10 border border-red-500/20 text-red-400 text-sm">
      {children}
    </div>
  );
}

/** Centered page for signed-out forms. */
export default function AuthCard({ title, children }: { title: string; children: React.ReactNode }) {
  const { site_name } = useSite();
  return (
    <div className="min-h-screen flex items-center justify-center px-4">
      <div className="w-full max-w-md space-y-8">
        <div className="text-center">
          <Link href="/" className="inline-flex items-center gap-2 text-lg font-bold mb-6">
            <span>{site_name}</span>
          </Link>
          <h1 className="text-2xl font-bold text-white">{title}</h1>
        </div>
        {children}
        <p className="text-center text-sm">
          <Link href="/login" className="text-sky-400 hover:text-sky-300">
            Back to sign in
          </Link>
        </p>
      </div>
    </div>
  );
}
