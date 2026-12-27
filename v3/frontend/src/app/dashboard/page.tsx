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
  Clock,
  FolderOpen,
  Plus,
  ArrowRight,
  TrendingUp,
} from "lucide-react";
import { errorMessage, getDashboard, listProjects, type Overview, type Project } from "@/lib/api";

export default function DashboardPage() {
  const { loading } = useAuth();
  const [data, setData] = useState<Overview | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    if (loading) return;
    Promise.all([getDashboard(), listProjects()])
      .then(([overview, list]) => {
        setData(overview);
        setProjects(list);
      })
      .catch((err) => setError(errorMessage(err)));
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
          <MetricCard title="Builds This Month" value={data?.builds_this_month ?? "–"} icon={Rocket} />
          <MetricCard title="Successful Builds" value={data?.builds_this_month ? `${data.success_rate}%` : "–"} icon={CheckCircle} />
          <MetricCard title="Building Now" value={data?.active_projects ?? "–"} icon={Clock} />
          <MetricCard title="Projects" value={data?.total_projects ?? "–"} icon={FolderOpen} />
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
      </main>
    </div>
  );
}
