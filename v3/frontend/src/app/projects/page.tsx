"use client";

import { useEffect, useState } from "react";
import { useAuth } from "@/lib/auth";
import Navbar from "@/components/Navbar";
import ProjectList from "@/components/ProjectList";
import Link from "next/link";
import { Plus, Search } from "lucide-react";
import { listProjects } from "@/lib/api";

export default function ProjectsPage() {
  const { loading } = useAuth();
  const [projects, setProjects] = useState<any[]>([]);
  const [filtered, setFiltered] = useState<any[]>([]);
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [error, setError] = useState("");
  const perPage = 12;

  useEffect(() => {
    async function load() {
      try {
        const data = await listProjects();
        const list = Array.isArray(data) ? data : data.projects || [];
        setProjects(list);
        setFiltered(list);
      } catch (err: any) {
        setError(err.message || "Failed to load projects");
      }
    }
    if (!loading) load();
  }, [loading]);

  useEffect(() => {
    const q = search.toLowerCase();
    setFiltered(
      projects.filter(
        (p) =>
          p.name.toLowerCase().includes(q) ||
          p.status.toLowerCase().includes(q)
      )
    );
    setPage(1);
  }, [search, projects]);

  const totalPages = Math.ceil(filtered.length / perPage);
  const paged = filtered.slice((page - 1) * perPage, page * perPage);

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

      <main className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-6">
        {/* Header */}
        <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold text-white">Projects</h1>
            <p className="text-zinc-400 text-sm mt-1">
              {filtered.length} project{filtered.length !== 1 ? "s" : ""}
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

        {/* Search */}
        <div className="relative">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-zinc-500" />
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search projects..."
            className="w-full sm:w-80 pl-10 pr-4 py-2.5 rounded-xl bg-zinc-900 border border-zinc-800 text-white placeholder:text-zinc-600 focus:outline-none focus:ring-2 focus:ring-sky-500/50 focus:border-sky-500 transition-all text-sm"
          />
        </div>

        {error && (
          <div className="p-3 rounded-lg bg-red-500/10 border border-red-500/20 text-red-400 text-sm">
            {error}
          </div>
        )}

        {/* Project list */}
        <ProjectList
          projects={paged}
          page={page}
          totalPages={totalPages}
          onPageChange={setPage}
        />
      </main>
    </div>
  );
}
