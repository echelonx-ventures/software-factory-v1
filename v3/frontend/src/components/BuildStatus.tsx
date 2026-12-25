"use client";

import { Loader2, CheckCircle, AlertTriangle, Clock } from "lucide-react";

const MODULES = [
  "planning",
  "frontend",
  "backend",
  "database",
  "qa",
  "security",
  "release",
] as const;

type Module = (typeof MODULES)[number];

interface ModuleStatus {
  module: Module;
  status: "pending" | "building" | "completed" | "failed";
  duration?: string;
}

interface BuildStatusProps {
  modules: ModuleStatus[];
  overallProgress?: number;
}

const statusStyles: Record<string, { bg: string; dot: string; label: string; icon: React.ElementType }> = {
  pending: { bg: "bg-zinc-800", dot: "bg-zinc-600", label: "Pending", icon: Clock },
  building: { bg: "bg-blue-900/30 border-blue-800", dot: "bg-blue-400 animate-pulse", label: "Building", icon: Loader2 },
  completed: { bg: "bg-green-900/20 border-green-800", dot: "bg-green-400", label: "Completed", icon: CheckCircle },
  failed: { bg: "bg-red-900/20 border-red-800", dot: "bg-red-400", label: "Failed", icon: AlertTriangle },
};

export default function BuildStatus({ modules, overallProgress }: BuildStatusProps) {
  return (
    <div className="space-y-4">
      {/* Overall progress bar */}
      {overallProgress !== undefined && (
        <div className="space-y-2">
          <div className="flex justify-between text-sm">
            <span className="text-zinc-400">Overall Progress</span>
            <span className="text-white font-medium">{overallProgress}%</span>
          </div>
          <div className="h-2 bg-zinc-800 rounded-full overflow-hidden">
            <div
              className="h-full bg-gradient-to-r from-sky-500 to-blue-500 rounded-full transition-all duration-500"
              style={{ width: `${overallProgress}%` }}
            />
          </div>
        </div>
      )}

      {/* Module grid */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-4 gap-3">
        {MODULES.map((mod) => {
          const ms = modules.find((m) => m.module === mod);
          const style = ms ? statusStyles[ms.status] : statusStyles.pending;
          const Icon = style.icon;

          return (
            <div
              key={mod}
              className={`flex items-center gap-2 p-3 rounded-lg border ${style.bg} capitalize`}
            >
              <div className={`w-2.5 h-2.5 rounded-full ${style.dot}`} />
              <div className="min-w-0">
                <p className="text-sm text-zinc-300 font-medium">{mod}</p>
                <div className="flex items-center gap-1">
                  <Icon className={`w-3 h-3 ${ms?.status === "building" ? "animate-spin" : ""}`} />
                  <span className="text-xs text-zinc-500">{ms ? style.label : "Waiting"}</span>
                </div>
                {ms?.duration && (
                  <span className="text-xs text-zinc-600">{ms.duration}</span>
                )}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
