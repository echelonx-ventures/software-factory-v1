import { CheckCircle, XCircle } from "lucide-react";
import type { Build } from "@/lib/api";

export default function QAReport({ report }: { report: NonNullable<Build["qa"]> }) {
  return (
    <div className="space-y-3">
      <p className="text-sm text-zinc-400">
        {report.summary}. These checks are automatic; try the app yourself before relying on it.
      </p>
      <ul className="space-y-2">
        {report.checks.map((check) => (
          <li key={check.name} className="flex items-start gap-2 text-sm">
            {check.passed ? (
              <CheckCircle aria-label="Passed" className="w-4 h-4 mt-0.5 shrink-0 text-green-400" />
            ) : (
              <XCircle aria-label="Failed" className="w-4 h-4 mt-0.5 shrink-0 text-red-400" />
            )}
            <div className="min-w-0">
              <p className="text-zinc-300">{check.name}</p>
              {check.errors.map((error) => (
                <p key={error} className="text-xs text-zinc-500 break-words">
                  {check.file}: {error}
                </p>
              ))}
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
