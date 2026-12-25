"use client";

import { useEffect, useState } from "react";
import { useAuth } from "@/lib/auth";
import Navbar from "@/components/Navbar";
import MetricCard from "@/components/MetricCard";
import ProjectCard from "@/components/ProjectCard";
import Link from "next/link";
import {
  Rocket,
  CheckCircle,
  DollarSign,
  Clock,
  Plus,
  ArrowRight,
  TrendingUp,
} from "lucide-react";
import { getDashboard, listProjects } from "@/lib/api";

interface DashboardData {
  total_builds: number;
  success_rate: number;
  avg_cost: number;
  queue_depth: number;
  recent_projects?: any[];
}

export default function DashboardPage() {
  const { loading } = useAuth();
  const [data, setData] = useState<DashboardData | null>(null);
  const [projects, setProjects] = useState<any[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    async function loadData() {
      try {
        const [dash, proj] = await Promise.allSettled([
          getDashboard(),
          listProjects(),
        ]);

        if (dash.status === "fulfilled") {
          setData(dash.value);
        }
        if (proj.status === "fulfilled") {
          setProjects(Array.isArray(proj.value) ? proj.value : proj.value.projects || []);
        }
      } catch (err: any) {
        setError(err.message || "Failed to load dashboard");
      }
    }
    if (!loading) loadData();
  }, [loading]);

  if (loading) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <div className="text-zinc-500">Loading...</div>
      </div>
    );
  }

  return (
    <div className="min-h-screen">
      <Navbar />

      <main className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-8">
        {/* Header */}
        <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold text-white">Dashboard</h1>
            <p className="text-zinc-400 text-sm mt-1">
              Overview of your builds and activity
            </p>
          </div>
          <Link
            href="/projects/new"
            className="flex items-center gap-2 px-5 py-2.5 rounded-xl bg-gradient-to-r from-sky-500 to-blue-600 text-white font-semibold hover:from-sky-400 hover:to-blue-500 transition-all text-sm"
          >
            <Plus className="w-4 h-4" />
            New Project
          </Link>
        </div>

        {error && (
          <div className="p-3 rounded-lg bg-red-500/10 border border-red-500/20 text-red-400 text-sm">
            {error}
          </div>
        )}

        {/* Metric cards */}
        <div className="grid sm:grid-cols-2 lg:grid-cols-4 gap-4">
          <MetricCard
            title="Builds This Month"
            value={data?.total_builds || 0}
            icon={Rocket}
            trend={{ value: 12, positive: true }}
            subtitle="vs last month"
          />
          <MetricCard
            title="Success Rate"
            value={`${data?.success_rate || 0}%`}
            icon={CheckCircle}
            trend={{ value: 3, positive: true }}
            subtitle="improving"
          />
          <MetricCard
            title="Avg Cost"
            value={`$${data?.avg_cost?.toFixed(2) || "0.00"}`}
            icon={DollarSign}
            trend={{ value: 5, positive: false }}
            subtitle="per build"
          />
          <MetricCard
            title="Queue Depth"
            value={data?.queue_depth || 0}
            icon={Clock}
            subtitle="pending builds"
          />
        </div>

        {/* Quick actions */}
        <div className="flex flex-wrap gap-3">
          <Link
            href="/projects/new"
            className="flex items-center gap-2 px-4 py-2 rounded-lg border border-zinc-700 text-zinc-300 hover:bg-zinc-800 hover:text-white transition-colors text-sm"
          >
            <Plus className="w-4 h-4" />
            New Project
          </Link>
          <Link
            href="/projects"
            className="flex items-center gap-2 px-4 py-2 rounded-lg border border-zinc-700 text-zinc-300 hover:bg-zinc-800 hover:text-white transition-colors text-sm"
          >
            View All Builds
            <ArrowRight className="w-4 h-4" />
          </Link>
        </div>

        {/* Recent builds */}
        <div>
          <div className="flex items-center justify-between mb-4">
            <h2 className="text-lg font-semibold text-white flex items-center gap-2">
              <TrendingUp className="w-5 h-5 text-zinc-500" />
              Recent Builds
            </h2>
            <Link
              href="/projects"
              className="text-sm text-sky-400 hover:text-sky-300 transition-colors"
            >
              View all
            </Link>
          </div>
          {projects.length > 0 ? (
            <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {projects.slice(0, 6).map((p) => (
                <ProjectCard
                  key={p.id}
                  id={p.id}
                  name={p.name}
                  status={p.status}
                  createdAt={p.created_at}
                  cost={p.cost}
                  moduleCount={p.module_count}
                />
              ))}
            </div>
          ) : (
            <div className="text-center py-12 border border-zinc-800 rounded-xl">
              <Rocket className="w-10 h-10 text-zinc-700 mx-auto mb-3" />
              <p className="text-zinc-500">No builds yet</p>
              <Link
                href="/projects/new"
                className="text-sm text-sky-400 hover:text-sky-300 mt-2 inline-block"
              >
                Create your first project &rarr;
              </Link>
            </div>
          )}
        </div>

        {/* Simple cost chart */}
        <div className="p-6 rounded-xl border border-zinc-800 bg-zinc-900/50">
          <h3 className="text-sm font-medium text-zinc-300 mb-4">
            Weekly Cost (Last 4 Weeks)
          </h3>
          <div className="flex items-end gap-4 h-32">
            {[35, 52, 28, 45].map((val, i) => (
              <div key={i} className="flex-1 flex flex-col items-center gap-2">
                <span className="text-xs text-zinc-500">${val}</span>
                <div
                  className="w-full bg-gradient-to-t from-sky-500 to-blue-500 rounded-t-md transition-all hover:from-sky-400 hover:to-blue-400"
                  style={{ height: `${(val / 60) * 100}%` }}
                />
                <span className="text-xs text-zinc-600">
                  {["W1", "W2", "W3", "W4"][i]}
                </span>
              </div>
            ))}
          </div>
        </div>
      </main>
    </div>
  );
}
