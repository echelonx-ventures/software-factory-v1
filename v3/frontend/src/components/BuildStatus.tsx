import { AlertTriangle, CheckCircle, Clock, Loader2 } from "lucide-react";
import type { BuildModule } from "@/lib/api";

const STEP_LABELS: Record<string, string> = {
  planning: "Plan the app",
  database: "Design the database",
  backend: "Write the backend",
  frontend: "Write the web page",
  qa: "Check and fix the code",
  release: "Package for download",
};

const STATUS = {
  queued: { box: "bg-zinc-800/50 border-zinc-800", color: "text-zinc-500", label: "Waiting", icon: Clock },
  building: { box: "bg-blue-900/30 border-blue-800", color: "text-blue-400", label: "In progress", icon: Loader2 },
  done: { box: "bg-green-900/20 border-green-800", color: "text-green-400", label: "Done", icon: CheckCircle },
  failed: { box: "bg-red-900/20 border-red-800", color: "text-red-400", label: "Failed", icon: AlertTriangle },
};

function duration(ms: number) {
  const seconds = Math.round(ms / 1000);
  return seconds < 60 ? `${seconds}s` : `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
}

export default function BuildStatus({
  modules,
  progress,
}: {
  modules: BuildModule[];
  progress: number;
}) {
  return (
    <div className="space-y-4">
      <div className="space-y-2">
        <div className="flex justify-between text-sm">
          <span className="text-zinc-400">Overall Progress</span>
          <span className="text-white font-medium">{Math.round(progress)}%</span>
        </div>
        <div
          role="progressbar"
          aria-label="Build progress"
          aria-valuenow={Math.round(progress)}
          className="h-2 bg-zinc-800 rounded-full overflow-hidden"
        >
          <div
            className="h-full bg-gradient-to-r from-sky-500 to-blue-500 rounded-full transition-all duration-500"
            style={{ width: `${progress}%` }}
          />
        </div>
      </div>

      <ol className="grid sm:grid-cols-2 lg:grid-cols-3 gap-3">
        {modules.map((step) => {
          const style = STATUS[step.status];
          const Icon = style.icon;
          return (
            <li key={step.module} className={`flex items-center gap-3 p-3 rounded-lg border ${style.box}`}>
              <Icon
                className={`w-4 h-4 shrink-0 ${style.color} ${step.status === "building" ? "animate-spin" : ""}`}
              />
              <div>
                <p className="text-sm text-zinc-300 font-medium">
                  {STEP_LABELS[step.module] || step.module}
                </p>
                <p className="text-xs text-zinc-500">
                  {style.label}
                  {step.duration_ms !== null && ` in ${duration(step.duration_ms)}`}
                </p>
              </div>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
