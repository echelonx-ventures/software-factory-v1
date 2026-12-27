"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import Navbar from "@/components/Navbar";
import { useAuth } from "@/lib/auth";

const TABS = [
  { href: "/admin/providers", label: "Providers" },
  { href: "/admin/plans", label: "Plans" },
  { href: "/admin/payments", label: "Payments" },
  { href: "/admin/tax", label: "Tax" },
  { href: "/admin/settings", label: "Settings" },
  { href: "/admin/backups", label: "Backups" },
  { href: "/admin/organizations", label: "Organizations" },
];

export default function AdminLayout({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const { user, loading } = useAuth();

  return (
    <div className="min-h-screen">
      <Navbar />
      <main className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-6">
        <h1 className="text-2xl font-bold text-white">Admin</h1>
        {loading ? (
          <p className="text-zinc-500">Loading...</p>
        ) : !user?.is_platform_admin ? (
          <p className="text-zinc-400">Only administrators can open this page.</p>
        ) : (
          <>
            <nav aria-label="Admin sections" className="flex flex-wrap gap-2 border-b border-zinc-800 pb-3">
              {TABS.map((tab) => (
                <Link
                  key={tab.href}
                  href={tab.href}
                  aria-current={pathname === tab.href ? "page" : undefined}
                  className={`px-4 py-2 rounded-lg text-sm transition-colors ${
                    pathname === tab.href
                      ? "bg-sky-500/10 text-sky-400"
                      : "text-zinc-400 hover:text-white hover:bg-zinc-800"
                  }`}
                >
                  {tab.label}
                </Link>
              ))}
            </nav>
            {children}
          </>
        )}
      </main>
    </div>
  );
}
