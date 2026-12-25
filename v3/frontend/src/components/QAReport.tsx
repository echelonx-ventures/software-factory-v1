"use client";

import { CheckCircle, AlertTriangle, XCircle, Info, Shield } from "lucide-react";

interface QAIssue {
  id: string;
  severity: "critical" | "warning" | "info";
  title: string;
  description: string;
  file?: string;
}

interface QAReportProps {
  score: number;
  issues: QAIssue[];
  checks?: { name: string; passed: boolean }[];
}

const severityConfig = {
  critical: {
    icon: XCircle,
    color: "text-red-400",
    bg: "bg-red-900/20 border-red-800",
    label: "Critical",
  },
  warning: {
    icon: AlertTriangle,
    color: "text-yellow-400",
    bg: "bg-yellow-900/20 border-yellow-800",
    label: "Warning",
  },
  info: {
    icon: Info,
    color: "text-blue-400",
    bg: "bg-blue-900/20 border-blue-800",
    label: "Info",
  },
};

export default function QAReport({ score, issues, checks }: QAReportProps) {
  const scoreColor =
    score >= 80 ? "text-green-400" : score >= 60 ? "text-yellow-400" : "text-red-400";
  const scoreBg =
    score >= 80 ? "from-green-500 to-emerald-500" : score >= 60 ? "from-yellow-500 to-amber-500" : "from-red-500 to-rose-500";

  return (
    <div className="space-y-4">
      {/* Score card */}
      <div className="p-4 rounded-xl border border-zinc-800 bg-zinc-900/50">
        <div className="flex items-center gap-3">
          <Shield className="w-6 h-6 text-zinc-500" />
          <div>
            <p className="text-sm text-zinc-500">QA Score</p>
            <p className={`text-2xl font-bold ${scoreColor}`}>{score}%</p>
          </div>
        </div>

        {/* Score bar */}
        <div className="mt-3 h-2 bg-zinc-800 rounded-full overflow-hidden">
          <div
            className={`h-full bg-gradient-to-r ${scoreBg} rounded-full`}
            style={{ width: `${score}%` }}
          />
        </div>
      </div>

      {/* Security checks */}
      {checks && checks.length > 0 && (
        <div className="grid grid-cols-2 gap-2">
          {checks.map((check, i) => (
            <div
              key={i}
              className="flex items-center gap-2 p-2 rounded-lg border border-zinc-800 text-xs"
            >
              {check.passed ? (
                <CheckCircle className="w-3.5 h-3.5 text-green-400" />
              ) : (
                <XCircle className="w-3.5 h-3.5 text-red-400" />
              )}
              <span className="text-zinc-400 truncate">{check.name}</span>
            </div>
          ))}
        </div>
      )}

      {/* Issues list */}
      {issues.length > 0 && (
        <div className="space-y-2">
          <h4 className="text-sm font-medium text-zinc-300">
            Issues ({issues.length})
          </h4>
          {issues.map((issue) => {
            const cfg = severityConfig[issue.severity];
            const Icon = cfg.icon;
            return (
              <div
                key={issue.id}
                className={`p-3 rounded-lg border ${cfg.bg} space-y-1`}
              >
                <div className="flex items-center gap-2">
                  <Icon className={`w-4 h-4 ${cfg.color}`} />
                  <span className={`text-xs ${cfg.color}`}>{cfg.label}</span>
                  <span className="text-sm text-white font-medium">{issue.title}</span>
                </div>
                <p className="text-xs text-zinc-500 ml-6">{issue.description}</p>
                {issue.file && (
                  <p className="text-xs text-zinc-600 ml-6 font-mono">{issue.file}</p>
                )}
              </div>
            );
          })}
        </div>
      )}

      {issues.length === 0 && (
        <div className="flex items-center gap-2 p-3 rounded-lg border border-green-800/50 bg-green-900/10">
          <CheckCircle className="w-5 h-5 text-green-400" />
          <span className="text-sm text-green-400">No issues found. All checks passed!</span>
        </div>
      )}
    </div>
  );
}
