"use client";

import Link from "next/link";
import {
  FolderOpen,
  Clock,
  CheckCircle,
  AlertTriangle,
  Loader2,
  Pause,
} from "lucide-react";

interface ProjectCardProps {
  id: string;
  name: string;
  status: string;
  createdAt: string;
}

const statusConfig: Record<string, { color: string; icon: React.ElementType; label: string }> = {
  draft: { color: "text-zinc-400", icon: FolderOpen, label: "Not built" },
  done: { color: "text-green-400", icon: CheckCircle, label: "Ready" },
  building: { color: "text-blue-400", icon: Loader2, label: "Building" },
  failed: { color: "text-red-400", icon: AlertTriangle, label: "Failed" },
  queued: { color: "text-yellow-400", icon: Pause, label: "Queued" },
};

export default function ProjectCard({
  id,
  name,
  status,
  createdAt,
}: ProjectCardProps) {
  const cfg = statusConfig[status] || { color: "text-zinc-400", icon: FolderOpen, label: status };
  const Icon = cfg.icon;

  return (
    <Link
      href={`/projects/${id}`}
      className="block p-4 rounded-xl border border-zinc-800 bg-zinc-900/50 hover:border-zinc-700 hover:bg-zinc-800/50 transition-all group"
    >
      <div className="flex items-start justify-between mb-3">
        <h3 className="font-semibold text-white group-hover:text-sky-400 transition-colors truncate pr-2">
          {name}
        </h3>
        <div className={`flex items-center gap-1 text-sm ${cfg.color} shrink-0`}>
          <Icon className={`w-4 h-4 ${status === "building" ? "animate-spin" : ""}`} />
          <span className="text-xs">{cfg.label}</span>
        </div>
      </div>

      <div className="flex items-center gap-4 text-xs text-zinc-500">
        <span className="flex items-center gap-1">
          <Clock className="w-3 h-3" />
          {new Date(createdAt).toLocaleDateString(undefined, { dateStyle: "medium" })}
        </span>
      </div>
    </Link>
  );
}
