"use client";

import ProjectCard from "./ProjectCard";
import { ChevronLeft, ChevronRight } from "lucide-react";

interface Project {
  id: string;
  name: string;
  status: string;
  created_at: string;
  cost: number;
  module_count?: number;
}

interface ProjectListProps {
  projects: Project[];
  page?: number;
  totalPages?: number;
  onPageChange?: (page: number) => void;
}

export default function ProjectList({
  projects,
  page = 1,
  totalPages = 1,
  onPageChange,
}: ProjectListProps) {
  if (projects.length === 0) {
    return (
      <div className="text-center py-16">
        <p className="text-zinc-500 text-lg">No projects yet.</p>
        <p className="text-zinc-600 text-sm mt-2">Create your first project to get started.</p>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {projects.map((p) => (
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

      {totalPages > 1 && onPageChange && (
        <div className="flex items-center justify-center gap-2">
          <button
            onClick={() => onPageChange(page - 1)}
            disabled={page <= 1}
            className="p-2 rounded-lg border border-zinc-800 disabled:opacity-30 hover:bg-zinc-800 transition-colors"
          >
            <ChevronLeft className="w-4 h-4" />
          </button>
          <span className="text-sm text-zinc-400">
            Page {page} of {totalPages}
          </span>
          <button
            onClick={() => onPageChange(page + 1)}
            disabled={page >= totalPages}
            className="p-2 rounded-lg border border-zinc-800 disabled:opacity-30 hover:bg-zinc-800 transition-colors"
          >
            <ChevronRight className="w-4 h-4" />
          </button>
        </div>
      )}
    </div>
  );
}
