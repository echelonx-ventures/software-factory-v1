"use client";

import { useEffect, useState } from "react";
import { useAuth } from "@/lib/auth";
import Navbar from "@/components/Navbar";
import MetricCard from "@/components/MetricCard";
import Link from "next/link";
import {
  CreditCard,
  DollarSign,
  FileText,
  ArrowRight,
  CheckCircle,
  Loader2,
} from "lucide-react";

interface BillingData {
  current_plan: string;
  monthly_spend: number;
  included_builds: number;
  used_builds: number;
  invoices?: {
    id: string;
    date: string;
    amount: number;
    status: string;
  }[];
}

export default function BillingPage() {
  const { loading } = useAuth();
  const [data, setData] = useState<BillingData | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    // In production, fetch from /billing API endpoint
    setData({
      current_plan: "Starter",
      monthly_spend: 0,
      included_builds: 3,
      used_builds: 1,
      invoices: [
        { id: "inv_1", date: "2026-04-01", amount: 0, status: "paid" },
        { id: "inv_2", date: "2026-03-01", amount: 0, status: "paid" },
      ],
    });
  }, []);

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <div className="text-zinc-500">Loading...</div>
      </div>
    );
  }

  const usagePercent = data
    ? Math.round((data.used_builds / data.included_builds) * 100)
    : 0;

  return (
    <div className="min-h-screen">
      <Navbar />

      <main className="max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-8">
        <div>
          <h1 className="text-2xl font-bold text-white">Billing</h1>
          <p className="text-zinc-400 text-sm mt-1">
            Manage your subscription and view invoices
          </p>
        </div>

        {error && (
          <div className="p-3 rounded-lg bg-red-500/10 border border-red-500/20 text-red-400 text-sm">
            {error}
          </div>
        )}

        {/* Current plan */}
        <div className="p-6 rounded-xl border border-sky-500/30 bg-sky-500/5 space-y-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-3">
              <CreditCard className="w-6 h-6 text-sky-400" />
              <div>
                <h2 className="text-lg font-semibold text-white">
                  {data?.current_plan || "Starter"} Plan
                </h2>
                <p className="text-sm text-zinc-400">Free tier</p>
              </div>
            </div>
            <Link
              href="/signup"
              className="flex items-center gap-2 px-4 py-2 rounded-lg bg-sky-500/10 text-sky-400 hover:bg-sky-500/20 transition-colors text-sm font-medium"
            >
              Upgrade
              <ArrowRight className="w-4 h-4" />
            </Link>
          </div>

          {/* Usage bar */}
          <div className="space-y-2">
            <div className="flex justify-between text-sm">
              <span className="text-zinc-400">
                Build Usage: {data?.used_builds || 0} /{" "}
                {data?.included_builds || 0}
              </span>
              <span
                className={
                  usagePercent > 90
                    ? "text-red-400"
                    : usagePercent > 60
                    ? "text-yellow-400"
                    : "text-green-400"
                }
              >
                {usagePercent}%
              </span>
            </div>
            <div className="h-2 bg-zinc-800 rounded-full overflow-hidden">
              <div
                className={`h-full rounded-full transition-all ${
                  usagePercent > 90
                    ? "bg-red-500"
                    : usagePercent > 60
                    ? "bg-yellow-500"
                    : "bg-green-500"
                }`}
                style={{ width: `${usagePercent}%` }}
              />
            </div>
          </div>
        </div>

        {/* Spend metrics */}
        <div className="grid sm:grid-cols-3 gap-4">
          <MetricCard
            title="Monthly Spend"
            value={`$${data?.monthly_spend?.toFixed(2) || "0.00"}`}
            icon={DollarSign}
          />
          <MetricCard
            title="Builds Used"
            value={`${data?.used_builds || 0} / ${data?.included_builds || 0}`}
            icon={CheckCircle}
          />
          <MetricCard
            title="Remaining"
            value={
              data
                ? data.included_builds - data.used_builds
                : 0
            }
            icon={FileText}
            subtitle="builds this month"
          />
        </div>

        {/* Invoice history */}
        <div className="p-6 rounded-xl border border-zinc-800 bg-zinc-900/50 space-y-4">
          <h2 className="text-lg font-semibold text-white">Invoice History</h2>

          {data?.invoices && data.invoices.length > 0 ? (
            <div className="space-y-2">
              {data.invoices.map((inv) => (
                <div
                  key={inv.id}
                  className="flex items-center justify-between p-3 rounded-lg border border-zinc-800 hover:bg-zinc-800/50 transition-colors"
                >
                  <div className="flex items-center gap-3">
                    <FileText className="w-4 h-4 text-zinc-500" />
                    <div>
                      <p className="text-sm text-white font-medium">
                        {inv.id}
                      </p>
                      <p className="text-xs text-zinc-500">{inv.date}</p>
                    </div>
                  </div>
                  <div className="flex items-center gap-3">
                    <span className="text-sm text-white font-medium">
                      ${inv.amount.toFixed(2)}
                    </span>
                    <span
                      className={`text-xs px-2 py-1 rounded-full ${
                        inv.status === "paid"
                          ? "bg-green-500/10 text-green-400"
                          : "bg-yellow-500/10 text-yellow-400"
                      }`}
                    >
                      {inv.status}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <p className="text-zinc-500 text-sm text-center py-8">
              No invoices yet
            </p>
          )}
        </div>

        {/* Upgrade CTA */}
        <div className="p-6 rounded-xl border border-zinc-800 bg-zinc-900/50 text-center space-y-4">
          <h3 className="text-lg font-semibold text-white">
            Need more builds?
          </h3>
          <p className="text-zinc-400 text-sm max-w-md mx-auto">
            Upgrade to Pro for unlimited builds, all modules, priority support,
            and team collaboration.
          </p>
          <Link
            href="/signup"
            className="inline-flex items-center gap-2 px-6 py-3 rounded-xl bg-gradient-to-r from-sky-500 to-blue-600 text-white font-semibold hover:from-sky-400 hover:to-blue-500 transition-all"
          >
            Upgrade to Pro
            <ArrowRight className="w-4 h-4" />
          </Link>
        </div>
      </main>
    </div>
  );
}
